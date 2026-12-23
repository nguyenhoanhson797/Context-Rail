"""Loop state, membership and the evidence one recipe step requires.

The compiled recipe is the only ladder: a loop stores which recipe it follows
and which step is current, and every read derives the rest from records. A
handler never parses recipe text and never branches on a recipe name.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from context_rail.context import references as reference_context
from context_rail.kernel.lifecycle import category_of
from context_rail.model.operating import Recipe, RecipeStep
from context_rail.model.primitives import FINISHED_CATEGORIES
from context_rail.store import query
from context_rail.store.results import select_result
from context_rail.store.write import WriteRefused

if TYPE_CHECKING:
    from context_rail.gateway.gateway import Context

__all__ = [
    "CHECK_SELECTION_KIND",
    "LOOPS_CHARS",
    "LOOPS_CHARS_BOUNDS",
    "LoopRow",
    "advance_problem",
    "check_create_start",
    "check_loop_move",
    "check_membership",
    "check_recipe_change",
    "check_recipe_field",
    "check_step_evidence",
    "check_submit_brief",
    "check_task_done",
    "check_task_start",
    "completion_problems",
    "current_step",
    "finished_lanes",
    "finished_loops",
    "finished_map_loops",
    "loop_row",
    "members",
    "read_loops",
    "recipe_for",
    "selection_for",
    "selection_payload",
    "show",
    "step_state",
    "task_loops",
    "task_step",
    "transition_target",
]

_TASK_STEP_KINDS = frozenset({"work", "review", "gate"})
CHECK_SELECTION_KIND = "check.selection"
LOOPS_CHARS = 6000
LOOPS_CHARS_BOUNDS = (200, 32000)


@dataclass(frozen=True)
class LoopRow:
    """One loop document, with the recipe and step it carries."""

    slug: str
    path: str
    title: str | None
    status: str | None
    category: str | None
    preset: str
    recipe: str | None
    step: int
    etag: str


def loop_row(ctx: Context, slug: str) -> LoopRow:
    """The one loop document named ``slug``, refused when it is missing or shared."""
    rows = ctx.index.conn.execute(
        "SELECT path, title, status, category, preset, etag FROM docs "
        "WHERE slug = ? AND primitive = 'loop' AND broken = 0 ORDER BY path",
        (slug,),
    ).fetchall()
    if not rows:
        raise WriteRefused(
            "NOT_FOUND",
            f"no loop is named {slug!r}",
            {"reason": "loop_unknown", "loop": slug},
        )
    if len(rows) > 1:
        raise WriteRefused(
            "CONFLICT",
            f"the slug {slug!r} matches more than one loop",
            {"reason": "loop_ambiguous", "loop": slug},
        )
    path, title, status, category, preset, etag = rows[0]
    fields = {
        key: json.loads(value)
        for key, value in ctx.index.conn.execute(
            "SELECT key, value_json FROM fields WHERE path = ? AND key IN ('recipe', 'step')",
            (path,),
        ).fetchall()
    }
    step = fields.get("step")
    if step is None:
        step = 0
    elif isinstance(step, bool) or not isinstance(step, int) or step < 0:
        raise WriteRefused(
            "INVALID_STATE",
            f"loop {slug!r} carries an invalid step {step!r}",
            {"reason": "loop_step_invalid", "loop": slug},
        )
    recipe = fields.get("recipe")
    return LoopRow(
        slug=slug,
        path=path,
        title=title,
        status=status,
        category=category,
        preset=preset,
        recipe=recipe if isinstance(recipe, str) and recipe else None,
        step=step,
        etag=etag,
    )


def recipe_for(ctx: Context, name: str | None) -> Recipe | None:
    """The compiled recipe ``name``, or None when the pack no longer declares it."""
    operating = getattr(ctx.model, "operating", None)
    recipes = getattr(operating, "recipes", None) or {}
    return recipes.get(name) if isinstance(name, str) else None


def require_recipe(ctx: Context, name: Any) -> Recipe:
    """The recipe a loop must name, refused when absent or unknown."""
    if not isinstance(name, str) or not name.strip():
        raise WriteRefused(
            "VALIDATION_FAILED",
            "a loop needs a recipe from the pack catalog",
            {"reason": "loop_recipe_required"},
        )
    recipe = recipe_for(ctx, name)
    if recipe is None:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"no recipe is named {name!r} in this pack",
            {"reason": "loop_recipe_unknown", "recipe": name},
        )
    return recipe


def check_recipe_field(ctx: Context, fields: dict[str, Any]) -> None:
    """Validate the recipe a generic ``add`` or ``loop new`` supplies."""
    require_recipe(ctx, fields.get("recipe"))


def check_recipe_change(ctx: Context, doc: Any, values: dict[str, Any]) -> None:
    """A loop may change its recipe only while it has not started."""
    if "recipe" not in values:
        return
    category = category_of(ctx.pack, doc.status or "")
    if category != "not_started":
        raise WriteRefused(
            "INVALID_STATE",
            "a loop's recipe cannot change after it has started",
            {"reason": "loop_recipe_locked", "path": doc.path},
        )
    require_recipe(ctx, values.get("recipe"))


def members(ctx: Context, loop: str) -> list[dict[str, Any]]:
    """Every task that runs in ``loop``, in slug order."""
    rows = ctx.index.conn.execute(
        "SELECT d.slug, d.path, d.status, d.category, d.preset FROM docs d "
        "JOIN relations r ON r.src_path = d.path AND r.rel = 'runs_in' "
        "WHERE r.dst = ? AND d.primitive = 'item' AND d.broken = 0 "
        "ORDER BY d.slug",
        (loop,),
    ).fetchall()
    return [
        {
            "slug": slug,
            "path": path,
            "status": status,
            "category": category,
            "preset": preset,
        }
        for slug, path, status, category, preset in rows
    ]


def check_membership(
    ctx: Context, task: str, loop: str, *, remove: bool
) -> None:
    """Membership is draft-only and a task runs in one unfinished loop."""
    row = loop_row(ctx, loop)
    if row.category != "not_started":
        raise WriteRefused(
            "INVALID_STATE",
            f"loop {loop!r} has started; its membership is frozen",
            {"reason": "loop_membership_frozen", "loop": loop},
        )
    if remove:
        return
    running = ctx.index.conn.execute(
        "SELECT l.slug, l.category FROM relations r "
        "JOIN docs l ON l.slug = r.dst AND l.primitive = 'loop' AND l.broken = 0 "
        "WHERE r.src = ? AND r.rel = 'runs_in' ORDER BY l.slug",
        (task,),
    ).fetchall()
    others = [
        slug for slug, category in running if slug != loop and category not in FINISHED_CATEGORIES
    ]
    if others:
        raise WriteRefused(
            "CONFLICT",
            f"task {task!r} already runs in loop {others[0]!r}; a task runs in one "
            "loop at a time",
            {
                "reason": "task_in_another_loop",
                "task": task,
                "loops": [*others, loop],
            },
        )


def transition_target(
    ctx: Context, row: LoopRow, category: str
) -> str | None:
    """The status this loop's workflow reaches for ``category``, if one exists."""
    workflow = ctx.pack.workflow_for(row.preset)
    return next(
        (
            status
            for status in workflow.transitions.get(row.status or "", ())
            if category_of(ctx.pack, status) == category
        ),
        None,
    )


def check_loop_move(
    ctx: Context, doc: Any, target: str, *, starting: bool = False
) -> None:
    """The loop lifecycle rules a generic move must still respect."""
    if doc.primitive != "loop":
        return
    row = loop_row(ctx, doc.slug)
    current = category_of(ctx.pack, row.status or "")
    following = category_of(ctx.pack, target)
    if following == "active" and current == "not_started" and not starting:
        raise WriteRefused(
            "INVALID_STATE",
            f"start loop {row.slug!r} with 'rail loop start'",
            {"reason": "loop_start_required", "loop": row.slug},
        )
    if following == "dropped" and current == "active":
        raise WriteRefused(
            "INVALID_STATE",
            f"block loop {row.slug!r} before dropping it",
            {"reason": "loop_block_required", "loop": row.slug},
        )
    if following == "done":
        problems = completion_problems(ctx, row)
        if problems:
            raise WriteRefused(
                "BUSINESS_RULE_VIOLATED",
                f"loop {row.slug!r} still has unmet steps",
                {
                    "reason": "loop_steps_unmet",
                    "loop": row.slug,
                    "missing": problems,
                    "command": f"rail loop show {row.slug}",
                },
            )


def current_step(ctx: Context, row: LoopRow) -> RecipeStep | None:
    """The step the loop is on, or None when it is not live between steps."""
    recipe = recipe_for(ctx, row.recipe)
    if recipe is None or row.step < 1 or row.step > len(recipe.steps):
        return None
    return recipe.steps[row.step - 1]


def check_create_start(
    ctx: Context,
    slug: str,
    preset: str,
    target: str,
    runs_in: list[str] | tuple[str, ...] = (),
) -> None:
    """A create that lands in an active status must already run in one live loop."""
    if not _gates(ctx, preset):
        return
    if category_of(ctx.pack, target) != "active":
        return
    loops = [loop_row(ctx, name) for name in runs_in]
    _require_one_live(slug, loops)


def check_task_start(
    ctx: Context, slug: str, preset: str, target: str, current: str | None
) -> None:
    """A leaf's first move into an active status needs exactly one live loop."""
    if not _gates(ctx, preset):
        return
    if category_of(ctx.pack, target) != "active":
        return
    if current is not None and current != "not_started":
        return
    _require_one_live(slug, task_loops(ctx, slug))


def check_task_done(ctx: Context, slug: str, preset: str, target: str) -> None:
    """A task reaches a done status only when every step of its loops is met."""
    if not _gates(ctx, preset):
        return
    if category_of(ctx.pack, target) != "done":
        return
    problems = []
    for row in task_loops(ctx, slug):
        if row.category in FINISHED_CATEGORIES:
            continue
        missing = completion_problems(ctx, row)
        if missing:
            problems.append({"loop": row.slug, "missing": missing})
    if problems:
        raise WriteRefused(
            "BUSINESS_RULE_VIOLATED",
            f"task {slug!r} still has unmet loop steps",
            {
                "reason": "loop_steps_unmet",
                "task": slug,
                "loops": problems,
                "command": f"rail loop show {problems[0]['loop']}",
            },
        )


def check_step_evidence(ctx: Context, task: str, kind: str) -> None:
    """A task records candidate/result/review only at its live loop's step."""
    if ctx.pack.version < 3:
        return
    preset = _item_preset(ctx, task)
    if not _gates(ctx, preset):
        return
    loops = task_loops(ctx, task)
    live = [row for row in loops if row.category == "active"]
    if len(live) > 1:
        names = [row.slug for row in loops]
        raise WriteRefused(
            "CONFLICT",
            f"task {task!r} runs in more than one live loop: " + ", ".join(names),
            {"reason": "task_in_another_loop", "task": task, "loops": names},
        )
    if not live:
        blocked = [row for row in loops if row.category == "blocked"]
        if blocked:
            step = current_step(ctx, blocked[0])
            raise WriteRefused(
                "INVALID_STATE",
                f"loop {blocked[0].slug!r} is blocked; resume it before recording "
                f"{kind} evidence",
                {
                    "reason": "loop_blocked",
                    "task": task,
                    "loop": blocked[0].slug,
                    "step": None
                    if step is None
                    else {"index": blocked[0].step, "kind": step.kind},
                    "command": f"rail change move {blocked[0].slug} <active status> --expect <etag>",
                },
            )
        if loops:
            raise WriteRefused(
                "INVALID_STATE",
                f"loop {loops[0].slug!r} is not live; start it before recording "
                f"{kind} evidence",
                {
                    "reason": "loop_not_live",
                    "task": task,
                    "loops": [row.slug for row in loops],
                    "command": f"rail loop start {loops[0].slug}",
                },
            )
        raise WriteRefused(
            "INVALID_STATE",
            f"task {task!r} cannot record {kind} evidence outside a live loop",
            {
                "reason": "loop_required",
                "task": task,
                "command": f"rail loop add <loop> {task}",
            },
        )
    row = live[0]
    recipe = require_recipe(ctx, row.recipe)
    if row.step < 1:
        raise WriteRefused(
            "INVALID_STATE",
            f"loop {row.slug!r} has not started; start it with 'rail loop start'",
            {"reason": "loop_not_started", "task": task, "loop": row.slug},
        )
    if row.step > len(recipe.steps):
        raise WriteRefused(
            "BUSINESS_RULE_VIOLATED",
            f"every step of loop {row.slug!r} is complete; run 'rail loop done'",
            {"reason": "loop_steps_complete", "task": task, "loop": row.slug},
        )
    step = recipe.steps[row.step - 1]
    if step.kind != kind:
        raise WriteRefused(
            "BUSINESS_RULE_VIOLATED",
            f"loop {row.slug!r} is on step {row.step} ({step.kind}); "
            f"it cannot record {kind} evidence yet",
            {
                "reason": "loop_step_mismatch",
                "task": task,
                "loop": row.slug,
                "step": {"index": row.step, "kind": step.kind},
                "recording": kind,
                "command": f"rail loop show {row.slug}",
            },
        )


def check_submit_brief(ctx: Context, task: str) -> None:
    """A work step records no evidence until the master or human writes the brief."""
    if ctx.pack.version < 3:
        return
    preset = _item_preset(ctx, task)
    if not _gates(ctx, preset):
        return
    live = [row for row in task_loops(ctx, task) if row.category == "active"]
    if len(live) != 1:
        return
    step = current_step(ctx, live[0])
    if step is None or step.kind != "work":
        return
    found = ctx.index.conn.execute(
        "SELECT 1 FROM docs d JOIN relations r ON r.src_path = d.path AND r.rel = 'about' "
        "WHERE r.dst = ? AND d.preset = 'bot-brief' AND d.primitive = 'note' "
        "AND d.broken = 0 LIMIT 1",
        (task,),
    ).fetchone()
    if found is None:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"task {task!r} has no brief; the master or human writes it first",
            {
                "reason": "brief_required",
                "task": task,
                "loop": live[0].slug,
                "command": f"rail task brief {task}",
            },
        )


def _gates(ctx: Context, preset: str | None) -> bool:
    """The start and step gates cover every executable leaf of a version 3 pack."""
    if ctx.pack.version < 3:
        return False
    declared = ctx.pack.presets.get(preset or "")
    return (
        declared is not None
        and declared.primitive == "item"
        and declared.container is not True
    )


def _item_preset(ctx: Context, slug: str) -> str | None:
    row = ctx.index.conn.execute(
        "SELECT preset FROM docs WHERE slug = ? AND primitive = 'item' "
        "AND broken = 0 ORDER BY path LIMIT 1",
        (slug,),
    ).fetchone()
    return None if row is None else row[0]


def task_loops(ctx: Context, task: str) -> list[LoopRow]:
    names = ctx.index.conn.execute(
        "SELECT l.slug FROM relations r "
        "JOIN docs l ON l.slug = r.dst AND l.primitive = 'loop' AND l.broken = 0 "
        "WHERE r.src = ? AND r.rel = 'runs_in' ORDER BY l.slug",
        (task,),
    ).fetchall()
    return [loop_row(ctx, name) for (name,) in names if name != task]


def live_loops(ctx: Context) -> list[LoopRow]:
    """Every loop in the active category, in slug order."""
    names = ctx.index.conn.execute(
        f"SELECT l.slug FROM docs l WHERE {query.LIVE_LOOP} ORDER BY l.slug"
    ).fetchall()
    return [loop_row(ctx, name) for (name,) in names]


_OVERLAPS_SHOWN = 5
_OVERLAP_PATHS = 5


def overlaps_for(
    ctx: Context, item: str, files: Sequence[str], *, limit: int = _OVERLAPS_SHOWN
) -> list[dict[str, Any]]:
    """Other live loops that changed any of ``files``, as the caller may see them.

    The item's own live loop is left out: work inside one loop is already
    sequenced by its steps.
    """
    own = next((row.slug for row in task_loops(ctx, item) if row.category == "active"), None)
    found = query.overlaps(ctx.index, files, exclude_loop=own, limit=limit * 4)
    rows = [row for row in found if _loop_visible(ctx, loop_row(ctx, row["loop"]))]
    from context_rail.context.attached import readable

    return [
        {
            "loop": row["loop"],
            "items": [slug for slug in row["items"] if readable(ctx, slug)][:_OVERLAP_PATHS],
            "files": row["files"][:_OVERLAP_PATHS],
        }
        for row in rows[:limit]
    ]


def overlapping_pairs(ctx: Context, *, limit: int = _OVERLAPS_SHOWN) -> list[dict[str, Any]]:
    """Pairs of live loops changing the same files, both visible to the caller."""
    pairs = query.loop_overlaps(ctx.index, limit=limit * 4)
    return [
        pair
        for pair in pairs
        if all(_loop_visible(ctx, loop_row(ctx, name)) for name in pair["loops"])
    ][:limit]


def _loop_owner(ctx: Context, loop: str) -> str | None:
    row = ctx.index.conn.execute(
        "SELECT dst FROM relations WHERE src = ? AND rel = 'owned_by' "
        "ORDER BY rowid LIMIT 1",
        (loop,),
    ).fetchone()
    return None if row is None else row[0]


def _readable(ctx: Context, person: dict[str, Any]) -> bool:
    if ctx.reach is None:
        return True
    return ctx.reach.can_read(
        person["slug"], path=person["path"], preset=person["preset"]
    )


def _loop_visible(ctx: Context, row: LoopRow) -> bool:
    """A bot sees a loop it owns or has a task in; every reader sees the rest."""
    if ctx.reach is None:
        return True
    if _loop_owner(ctx, row.slug) == ctx.identity.name:
        return True
    return any(_readable(ctx, person) for person in members(ctx, row.slug))


def visible_loops(ctx: Context) -> list[LoopRow]:
    """The live loops the caller may read, reach-filtered like every other row."""
    return [row for row in live_loops(ctx) if _loop_visible(ctx, row)]


def finished_loops(ctx: Context) -> list[LoopRow]:
    """The finished loops the caller may read, newest first."""
    names = ctx.index.conn.execute(
        "SELECT slug FROM docs WHERE primitive = 'loop' "
        "AND category IN (?, ?) AND broken = 0 "
        "ORDER BY updated DESC, slug",
        FINISHED_CATEGORIES,
    ).fetchall()
    rows = [loop_row(ctx, name) for (name,) in names]
    return [row for row in rows if _loop_visible(ctx, row)]


def finished_lanes(ctx: Context) -> list[dict[str, Any]]:
    """Every readable finished loop as a lane, newest first."""
    return [lane(ctx, row) for row in finished_loops(ctx)]


def lane(ctx: Context, row: LoopRow) -> dict[str, Any]:
    """One loop as a lane: recipe, current step, owner, tasks and rollup."""
    from context_rail.context import recipes

    recipe = recipe_for(ctx, row.recipe)
    people = members(ctx, row.slug)
    shown: list[dict[str, Any]] = []
    omitted = 0
    for person in people:
        if not _readable(ctx, person):
            omitted += 1
            continue
        shown.append(person)
    titles = recipes.item_titles(ctx.index)
    state = _state(row.category)
    step: dict[str, Any] | None = None
    complete = False
    steps_met = 0
    evidence_by_step: dict[int, dict[str, Any]] = {}
    steps_detail: list[dict[str, Any]] = []
    if recipe is not None:
        for index in range(1, len(recipe.steps) + 1):
            evidence = step_state(ctx, row, recipe, index, shown)
            evidence_by_step[index] = evidence
            declared = recipe.steps[index - 1]
            steps_detail.append(
                {
                    "index": index,
                    "kind": declared.kind,
                    "preset": declared.preset,
                    "name": declared.name,
                    "met": evidence["met"],
                    "missing": evidence["missing"],
                    "files": evidence["files"],
                }
            )
            if evidence["met"]:
                steps_met += 1
        if 1 <= row.step <= len(recipe.steps):
            declared = recipe.steps[row.step - 1]
            evidence = evidence_by_step[row.step]
            step = {
                "index": row.step,
                "total": len(recipe.steps),
                "kind": declared.kind,
                "preset": declared.preset,
                "select": declared.select,
                "name": declared.name,
                "after_work": row.step - 1 > recipe.work_index,
                "gate": declared.gate,
                "met": evidence["met"],
                "missing": evidence["missing"],
                "tasks": evidence["tasks"],
            }
        elif row.step > len(recipe.steps):
            complete = True
    if row.category == "done" and (
        recipe is None or steps_met == len(recipe.steps)
    ):
        complete = True
    per_task = {
        task["slug"]: task
        for task in (step.get("tasks", []) if step is not None else [])
    }
    loop_summary = reference_context.reference_summary(ctx, row.slug)
    task_references = reference_context.effective_references_map(
        ctx, {person["slug"] for person in shown}
    )
    tasks = []
    for person in shown:
        evidence = per_task.get(person["slug"])
        ref_states = task_references.get(person["slug"], [])
        tasks.append(
            {
                "slug": person["slug"],
                "title": titles.get(person["slug"], person["slug"]),
                "status": person["status"],
                "state": _state(person["category"]),
                "blocked": person["category"] == "blocked",
                "evidence": None if evidence is None else evidence["met"],
                "missing": [] if evidence is None else evidence["missing"],
                "references": [
                    {
                        "slug": state.slug,
                        "preset": state.preset,
                        "status": state.status,
                        "origin": state.origin,
                        "readable": state.readable,
                    }
                    for state in ref_states
                ],
            }
        )
    return {
        "slug": row.slug,
        "title": row.title or row.slug,
        "etag": row.etag,
        "status": row.status,
        "state": state,
        "blocked": state == "blocked",
        "recipe": row.recipe,
        "recipe_known": recipe is not None,
        "steps": None if recipe is None else len(recipe.steps),
        "steps_detail": steps_detail,
        "step": step,
        "complete": complete,
        "assignee": _loop_owner(ctx, row.slug),
        "steps_met": steps_met,
        "steps_total": 0 if recipe is None else len(recipe.steps),
        "blocked_tasks": sum(1 for person in shown if person["category"] == "blocked"),
        "tasks": tasks,
        "references": loop_summary["references"],
        "staleness": loop_summary["staleness"],
        "omitted_outside_reach": omitted,
        "next": _next_command(row, state, step, complete),
    }


def map_loops(
    ctx: Context,
) -> tuple[dict[str, tuple[str, ...]], dict[str, dict[str, Any]]]:
    """Every visible live loop lane, and which lanes each task belongs to."""
    lanes: dict[str, dict[str, Any]] = {}
    task_map: dict[str, list[str]] = {}
    for row in visible_loops(ctx):
        data = lane(ctx, row)
        lanes[row.slug] = data
        for task in data["tasks"]:
            task_map.setdefault(task["slug"], []).append(row.slug)
    return {slug: tuple(names) for slug, names in task_map.items()}, lanes


def finished_map_loops(
    ctx: Context,
) -> tuple[dict[str, tuple[str, ...]], dict[str, dict[str, Any]]]:
    """Every visible done loop lane summary, and which tasks it holds."""
    from context_rail.context import recipes

    titles = recipes.item_titles(ctx.index)
    lanes: dict[str, dict[str, Any]] = {}
    task_map: dict[str, list[str]] = {}
    for row in finished_loops(ctx):
        if row.category != "done":
            continue
        recipe = recipe_for(ctx, row.recipe)
        total = 0 if recipe is None else len(recipe.steps)
        tasks = [
            {
                "slug": person["slug"],
                "title": titles.get(person["slug"], person["slug"]),
                "status": person["status"],
                "state": _state(person["category"]),
                "blocked": person["category"] == "blocked",
                "evidence": None,
                "missing": [],
            }
            for person in members(ctx, row.slug)
            if _readable(ctx, person)
        ]
        lanes[row.slug] = {
            "slug": row.slug,
            "title": row.title or row.slug,
            "etag": row.etag,
            "status": row.status,
            "state": _state(row.category),
            "recipe": row.recipe,
            "steps_met": total if row.category == "done" else 0,
            "steps_total": total,
            "complete": row.category == "done",
            "tasks": tasks,
        }
        for task in tasks:
            task_map.setdefault(task["slug"], []).append(row.slug)
    return {slug: tuple(names) for slug, names in task_map.items()}, lanes


def task_step(ctx: Context, task: str) -> dict[str, Any] | None:
    """The live loop, recipe and current step a task acts at, if one exists."""
    live = [row for row in task_loops(ctx, task) if row.category == "active"]
    if len(live) != 1:
        return None
    row = live[0]
    recipe = recipe_for(ctx, row.recipe)
    detail: dict[str, Any] = {
        "loop": row.slug,
        "recipe": row.recipe,
        "state": _state(row.category),
        "step": None,
        "complete": False,
    }
    if recipe is None:
        return detail
    if 1 <= row.step <= len(recipe.steps):
        declared = recipe.steps[row.step - 1]
        evidence = step_state(ctx, row, recipe, row.step, members(ctx, row.slug))
        detail["step"] = {
            "index": row.step,
            "total": len(recipe.steps),
            "kind": declared.kind,
            "name": declared.name,
            "met": evidence["met"],
        }
    elif row.step > len(recipe.steps):
        detail["complete"] = True
    return detail


def read_loops(
    ctx: Context, *, loop: str | None = None, max_chars: int = LOOPS_CHARS
) -> dict[str, Any]:
    """The loop-first read: every live loop as one bounded lane."""
    chars = _bounded(max_chars, LOOPS_CHARS_BOUNDS, "max_chars")
    if loop is not None:
        row = loop_row(ctx, loop)
        if not _loop_visible(ctx, row):
            raise WriteRefused(
                "PERMISSION_DENIED",
                f"loop {loop!r} is outside the bot's read reach",
                {"reason": "out_of_reach", "loop": loop},
            )
        lanes = [lane(ctx, row)]
    else:
        lanes = [lane(ctx, row) for row in visible_loops(ctx)]
    header = [
        "# Loops",
        f"{len(lanes)} live loop(s). One lane per loop: recipe, current step, "
        "owner and its tasks.",
    ]
    blocks = ["\n".join(header)]
    shown: list[dict[str, Any]] = []
    omitted_loops = 0
    for index, item in enumerate(lanes):
        block = "\n".join(_lane_lines(item))
        candidate = "\n\n".join([*blocks, block])
        if len(candidate) > chars:
            omitted_loops = len(lanes) - index
            break
        blocks.append(block)
        shown.append(item)
    text = "\n\n".join(blocks)
    if omitted_loops:
        text += f"\n... {omitted_loops} more loop(s): narrow with read loops <loop>"
    if len(text) > chars:
        text = _clip(text, chars)
    omitted_tasks = sum(item["omitted_outside_reach"] for item in lanes)
    return {
        "lanes": shown,
        "total": len(lanes),
        "omitted": {"loops": omitted_loops, "tasks": omitted_tasks},
        "omitted_outside_reach": omitted_tasks,
        "text": text,
        "estimated_tokens": _tokens(text),
    }


def _lane_lines(item: dict[str, Any]) -> list[str]:
    step = item["step"]
    if item["complete"]:
        where = "complete"
    elif step is not None:
        where = f"step {step['index']}/{step['total']} {step['kind']}"
    elif item["state"] == "draft":
        where = "not started"
    elif item["state"] == "blocked":
        where = "blocked"
    else:
        where = "no current step"
    owner = item["assignee"] or "none"
    lines = [
        f"## {item['slug']} \"{item['title']}\"",
        f"Recipe: {item['recipe'] or 'unknown'} | {where} | "
        f"{item['steps_met']}/{item['steps_total']} steps met | "
        f"{item['blocked_tasks']} blocked | owner: {owner}",
    ]
    for task in item["tasks"]:
        evidence = (
            "-"
            if task["evidence"] is None
            else ("met" if task["evidence"] else "missing")
        )
        blocked = " blocked" if task["blocked"] else ""
        lines.append(
            f"- {task['slug']} \"{task['title']}\" ({task['status']}, "
            f"{task['state']}{blocked}) | evidence: {evidence}"
        )
    if item["omitted_outside_reach"]:
        lines.append(
            f"... {item['omitted_outside_reach']} task(s) outside reach"
        )
    if step is not None and not step["met"] and step["missing"]:
        lines.append("Missing: " + "; ".join(step["missing"][:5]))
    return lines


def _bounded(value: Any, bounds: tuple[int, int], name: str) -> int:
    low, high = bounds
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"{name} must be an integer from {low} to {high}",
            {name: value},
        )
    return value


def _tokens(text: str) -> int:
    return (len(text) + 3) // 4


def _clip(text: str, chars: int) -> str:
    if len(text) <= chars:
        return text
    note = "... trimmed: raise --max-chars or read loops <loop>"
    lines = text.split("\n")
    while lines and len("\n".join(lines)) + len(note) + 1 > chars:
        lines.pop()
    return "\n".join([*lines, note])[:chars]



def _require_one_live(slug: str, loops: list[LoopRow]) -> None:
    live = [row for row in loops if row.category == "active"]
    if len(live) == 1:
        return
    if len(live) > 1:
        names = [row.slug for row in loops]
        raise WriteRefused(
            "CONFLICT",
            f"task {slug!r} runs in more than one live loop: " + ", ".join(names),
            {"reason": "task_in_another_loop", "task": slug, "loops": names},
        )
    if loops:
        row = loops[0]
        state = "blocked" if row.category == "blocked" else "not live"
        command = (
            f"rail change move {row.slug} <active status> --expect <etag>"
            if row.category == "blocked"
            else f"rail loop start {row.slug}"
        )
        detail = (
            f"its loop {row.slug!r} is {state}"
            if len(loops) == 1
            else "its loops are " + state
        )
        commands = [command]
    else:
        detail = "it runs in no loop"
        commands = [f"rail loop add <loop> {slug}", "rail loop start <loop>"]
    raise WriteRefused(
        "INVALID_STATE",
        f"task {slug!r} cannot start without exactly one live loop: {detail}",
        {
            "reason": "loop_required",
            "task": slug,
            "loops": [row.slug for row in loops],
            "commands": commands,
        },
    )



def step_state(
    ctx: Context, row: LoopRow, recipe: Recipe, index: int, people: list[dict[str, Any]]
) -> dict[str, Any]:
    """Every task's evidence for step ``index`` (1-based), and whether all met."""
    step = recipe.steps[index - 1]
    tasks: list[dict[str, Any]] = []
    if step.kind in _TASK_STEP_KINDS:
        for person in people:
            met, missing = _task_evidence(ctx, row, step, person)
            tasks.append({"slug": person["slug"], "met": met, "missing": missing})
        missing = [item for task in tasks for item in task["missing"]]
        return {
            "index": index,
            "kind": step.kind,
            "met": all(task["met"] for task in tasks) and bool(tasks),
            "missing": missing,
            "tasks": tasks,
            "files": _step_files(ctx, row, step, index, people),
        }
    met, missing = _shared_evidence(ctx, row, step, index)
    return {
        "index": index,
        "kind": step.kind,
        "met": met,
        "missing": [] if met else missing,
        "tasks": [],
        "files": _step_files(ctx, row, step, index, people),
    }


def completion_problems(ctx: Context, row: LoopRow) -> list[dict[str, Any]]:
    """Every recipe step that is still unmet, each with its missing evidence."""
    recipe = require_recipe(ctx, row.recipe)
    people = members(ctx, row.slug)
    problems: list[dict[str, Any]] = []
    for index in range(1, len(recipe.steps) + 1):
        state = step_state(ctx, row, recipe, index, people)
        if state["met"]:
            continue
        problems.append(
            {
                "step": index,
                "kind": state["kind"],
                "missing": state["missing"],
                "tasks": state["tasks"],
            }
        )
    return problems


def advance_problem(
    ctx: Context, row: LoopRow, recipe: Recipe
) -> dict[str, Any] | None:
    """The state of the current step when it blocks an advance, else None."""
    if row.step < 1:
        return {
            "reason": "loop_not_started",
            "message": f"loop {row.slug!r} has not started",
        }
    if row.step > len(recipe.steps):
        return {
            "reason": "loop_steps_complete",
            "message": f"every step of loop {row.slug!r} is complete; run 'rail loop done'",
        }
    state = step_state(ctx, row, recipe, row.step, members(ctx, row.slug))
    return None if state["met"] else state


def show(ctx: Context, slug: str, *, limit: int = 20) -> dict[str, Any]:
    """The bounded loop read: state, current step and each task's evidence."""
    row = loop_row(ctx, slug)
    recipe = recipe_for(ctx, row.recipe)
    people = members(ctx, slug)
    shown: list[dict[str, Any]] = []
    omitted = 0
    for person in people:
        if ctx.reach is not None and not ctx.reach.can_read(
            person["slug"], path=person["path"], preset=person["preset"]
        ):
            omitted += 1
            continue
        shown.append(person)
    shown = shown[:limit]
    omitted += max(len(people) - limit, 0)
    state = _state(row.category)
    step: dict[str, Any] | None = None
    steps_detail: list[dict[str, Any]] = []
    complete = False
    if recipe is not None:
        for index in range(1, len(recipe.steps) + 1):
            declared = recipe.steps[index - 1]
            evidence = step_state(ctx, row, recipe, index, shown)
            steps_detail.append(
                {
                    "index": index,
                    "kind": declared.kind,
                    "preset": declared.preset,
                    "name": declared.name,
                    "met": evidence["met"],
                    "missing": evidence["missing"],
                    "files": evidence["files"],
                }
            )
            if index == row.step:
                step = {
                    "index": row.step,
                    "total": len(recipe.steps),
                    "kind": declared.kind,
                    "preset": declared.preset,
                    "select": declared.select,
                    "name": declared.name,
                    "after_work": row.step - 1 > recipe.work_index,
                    "gate": declared.gate,
                    "met": evidence["met"],
                    "missing": evidence["missing"],
                    "tasks": evidence["tasks"],
                }
        if row.step > len(recipe.steps):
            complete = True
    owner = ctx.index.conn.execute(
        "SELECT dst FROM relations WHERE src = ? AND rel = 'owned_by' ORDER BY rowid LIMIT 1",
        (slug,),
    ).fetchone()
    tasks = []
    per_task = step["tasks"] if step is not None and step["tasks"] else []
    by_task = {task["slug"]: task for task in per_task}
    loop_summary = reference_context.reference_summary(ctx, row.slug)
    task_references = reference_context.effective_references_map(
        ctx, {person["slug"] for person in shown}
    )
    for person in shown:
        evidence = by_task.get(person["slug"])
        ref_states = task_references.get(person["slug"], [])
        tasks.append(
            {
                "slug": person["slug"],
                "status": person["status"],
                "state": _state(person["category"]),
                "evidence": None if evidence is None else evidence["met"],
                "missing": [] if evidence is None else evidence["missing"],
                "references": [
                    {
                        "slug": state.slug,
                        "preset": state.preset,
                        "status": state.status,
                        "origin": state.origin,
                        "readable": state.readable,
                    }
                    for state in ref_states
                ],
            }
        )
    return {
        "slug": row.slug,
        "title": row.title or row.slug,
        "etag": row.etag,
        "status": row.status,
        "state": state,
        "blocked": state == "blocked",
        "recipe": row.recipe,
        "recipe_known": recipe is not None,
        "steps": None if recipe is None else len(recipe.steps),
        "steps_detail": steps_detail,
        "step": step,
        "complete": complete,
        "assignee": None if owner is None else owner[0],
        "tasks": tasks,
        "references": loop_summary["references"],
        "staleness": loop_summary["staleness"],
        "omitted_outside_reach": omitted,
        "next": _next_command(row, state, step, complete),
    }


def _state(category: str | None) -> str:
    if category == "active":
        return "live"
    if category == "not_started":
        return "draft"
    return category or "unknown"


def _next_command(
    row: LoopRow, state: str, step: dict[str, Any] | None, complete: bool
) -> str:
    if state == "draft":
        return f"rail loop start {row.slug}"
    if state == "blocked":
        return "rail change move " + row.slug + " <active status> --expect <etag>"
    if state == "live":
        if complete:
            return f"rail loop done {row.slug}"
        if step is not None and step["met"]:
            return f"rail loop advance {row.slug}"
        return f"rail loop show {row.slug}"
    return f"rail read show {row.slug}"


def selection_for(ctx: Context, loop: str, index: int) -> dict[str, Any] | None:
    """The check selection record pinned for one loop step, if one exists."""
    rows = ctx.index.conn.execute(
        "SELECT fd.value_json FROM docs d "
        "JOIN relations r ON r.src_path = d.path AND r.rel = 'about' "
        "JOIN fields fk ON fk.path = d.path AND fk.key = 'kind' "
        "JOIN fields fd ON fd.path = d.path AND fd.key = 'data' "
        "WHERE r.dst = ? AND d.primitive = 'record' AND d.broken = 0 "
        "AND fk.value_json = ? ORDER BY d.updated DESC, d.path DESC",
        (loop, json.dumps(CHECK_SELECTION_KIND)),
    ).fetchall()
    for (value,) in rows:
        try:
            data = json.loads(value)
        except (TypeError, ValueError):
            continue
        if isinstance(data, dict) and data.get("step") == index:
            return data
    return None


def selection_payload(
    ctx: Context, row: LoopRow, step: RecipeStep, index: int
) -> dict[str, Any]:
    """The checks one ``test_plan`` step selects, from its fixed rule."""
    from context_rail.model.codegraph import effective_code_graph

    if step.select == "named":
        missing = [slug for slug in step.checks if not _check_exists(ctx, slug)]
        if missing:
            raise WriteRefused(
                "VALIDATION_FAILED",
                "the test plan names check(s) this pack does not declare: "
                + ", ".join(missing),
                {"reason": "check_unknown", "loop": row.slug, "checks": missing},
            )
        return {
            "loop": row.slug,
            "step": index,
            "select": step.select,
            "checks": list(step.checks),
            "paths": [],
        }
    if step.select == "all":
        checks = [
            slug
            for (slug,) in ctx.index.conn.execute(
                "SELECT DISTINCT c.slug FROM checks c JOIN docs d ON d.path = c.path "
                "WHERE d.broken = 0 ORDER BY c.slug"
            )
        ]
        return {
            "loop": row.slug,
            "step": index,
            "select": step.select,
            "checks": checks,
            "paths": [],
        }
    if step.select == "code_touch":
        if effective_code_graph(
            ctx.manifest.code_graph, ctx.pack.policy.get("code_graph")
        ) == "none":
            raise WriteRefused(
                "INVALID_STATE",
                "a code_touch test plan needs the code graph; enable it first",
                {
                    "reason": "code_graph_disabled",
                    "loop": row.slug,
                    "command": "rail ops codegraph setup",
                },
            )
        paths = _touched_paths(ctx, row.slug)
        return {
            "loop": row.slug,
            "step": index,
            "select": step.select,
            "checks": _checks_for_paths(ctx, paths),
            "paths": paths,
        }
    raise WriteRefused(
        "VALIDATION_FAILED",
        f"unknown test plan selection {step.select!r}",
        {"reason": "selection_unknown", "loop": row.slug, "select": step.select},
    )


def _touched_paths(ctx: Context, loop: str) -> list[str]:
    """Every file the loop's tasks touched, from their recorded candidates."""
    rows = ctx.index.conn.execute(
        "SELECT DISTINCT ct.path FROM code_touch ct "
        "JOIN relations r ON r.src = ct.item AND r.rel = 'runs_in' "
        "JOIN docs d ON d.slug = ct.item AND d.primitive = 'item' AND d.broken = 0 "
        "WHERE r.dst = ? ORDER BY ct.path",
        (loop,),
    ).fetchall()
    paths = [path for (path,) in rows]
    return _graph_affected(ctx, paths)


def _graph_affected(ctx: Context, paths: list[str]) -> list[str]:
    """Add test files the code graph says reach the touched paths."""
    from context_rail.model.codegraph import resolve, tests_reaching
    from context_rail.store.codegraph import freshness, open_graph

    commit = freshness(ctx.store).get("graph")
    if commit is None or not paths:
        return paths
    graph = open_graph(ctx.store, str(commit))
    if graph is None:
        return paths
    extra: set[str] = set()
    with graph:
        ids: list[str] = []
        for path in paths:
            ids.extend(resolve(graph, path))
        for node_id in tests_reaching(graph, ids, limit=200):
            node = graph.node(node_id)
            if node is not None:
                extra.add(node.file)
    return sorted(set(paths) | extra)


def _checks_for_paths(ctx: Context, paths: list[str]) -> list[str]:
    """Checks whose declared input globs cover at least one affected path."""
    from context_rail.model.fields import glob_regex

    selected: list[str] = []
    rows = ctx.index.conn.execute(
        "SELECT DISTINCT c.slug, c.inputs_json FROM checks c "
        "JOIN docs d ON d.path = c.path WHERE d.broken = 0 ORDER BY c.slug"
    ).fetchall()
    for slug, value in rows:
        try:
            inputs = json.loads(value)
        except (TypeError, ValueError):
            continue
        if not isinstance(inputs, list):
            continue
        for pattern in inputs:
            if not isinstance(pattern, str) or not pattern:
                continue
            try:
                matcher = glob_regex(pattern.replace("\\", "/"))
            except re.error:
                continue
            if any(matcher.match(path) for path in paths):
                selected.append(slug)
                break
    return selected


def _check_exists(ctx: Context, slug: str) -> bool:
    row = ctx.index.conn.execute(
        "SELECT 1 FROM docs WHERE slug = ? AND preset = 'check' AND broken = 0 LIMIT 1",
        (slug,),
    ).fetchone()
    return row is not None


def _file(
    *, title: str, preset: str, state: str, slug: str | None = None, task: str | None = None
) -> dict[str, Any]:
    return {
        "slug": slug,
        "title": title,
        "preset": preset,
        "state": state,
        "task": task,
    }


def _brief_files(ctx: Context, task: str, title: str) -> list[dict[str, Any]]:
    rows = ctx.index.conn.execute(
        "SELECT d.slug, d.title FROM docs d "
        "JOIN relations r ON r.src_path = d.path AND r.rel = 'about' "
        "WHERE r.dst = ? AND d.preset = 'bot-brief' AND d.primitive = 'note' "
        "AND d.broken = 0 ORDER BY d.updated DESC, d.slug",
        (task,),
    ).fetchall()
    if not rows:
        return [
            _file(
                title=f"{title} brief",
                preset="bot-brief",
                state="missing",
                task=task,
            )
        ]
    return [
        _file(
            slug=slug,
            title=doc_title or slug,
            preset="bot-brief",
            state="ready",
            task=task,
        )
        for slug, doc_title in rows
    ]


def _work_files(ctx: Context, task: str, title: str) -> list[dict[str, Any]]:
    files = _brief_files(ctx, task, title)
    selection = select_result(ctx, task)
    record = selection.record
    candidate = query.latest_candidate(ctx.index, task)
    if candidate is not None:
        files.append(
            _file(
                slug=str(candidate["record_id"]),
                title="Candidate " + str(candidate["commit"])[:7],
                preset="candidate",
                state="recorded",
                task=task,
            )
        )
    elif (
        record is None
        or not selection.current
        or not selection.completed
        or record.get("candidate_commit")
    ):
        files.append(
            _file(
                title=f"Candidate: {title}",
                preset="candidate",
                state="missing",
                task=task,
            )
        )
    if record is None:
        files.append(
            _file(
                title=f"Result: {title}",
                preset="result",
                state="missing",
                task=task,
            )
        )
    else:
        files.append(
            _file(
                slug=str(record["record_id"]),
                title=f"Result: {title}",
                preset="result",
                state="current" if selection.current and selection.completed else "stale",
                task=task,
            )
        )
    return files


def _review_files(ctx: Context, task: str, title: str) -> list[dict[str, Any]]:
    selection = select_result(ctx, task)
    record = selection.record
    if record is None:
        return [
            _file(
                title=f"Review: {title}",
                preset="review",
                state="missing",
                task=task,
            )
        ]
    review = query.review_for_result(ctx.index, task, str(record["record_id"]))
    if review is None:
        return [
            _file(
                title=f"Review: {title}",
                preset="review",
                state="missing",
                task=task,
            )
        ]
    verdict = str(review.get("verdict") or "")
    return [
        _file(
            slug=str(review["record_id"]),
            title=f"Review: {title}",
            preset="review",
            state="approved" if verdict == "approve" else verdict or "recorded",
            task=task,
        )
    ]


def _consent_file(
    ctx: Context, row: LoopRow, step: RecipeStep
) -> list[dict[str, Any]]:
    label = step.name or "human"
    rows = ctx.index.conn.execute(
        "SELECT record_id, data_json FROM consents WHERE item = ? "
        "ORDER BY at DESC, record_id DESC",
        (row.slug,),
    ).fetchall()
    for record_id, value in rows:
        try:
            data = json.loads(value)
        except (TypeError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        if data.get("loop") != row.slug or data.get("step") != (step.name or ""):
            continue
        return [
            _file(
                slug=str(record_id),
                title=f"Consent: {label}",
                preset="consent",
                state="recorded",
            )
        ]
    return [_file(title=f"Consent: {label}", preset="consent", state="missing")]


def _step_files(
    ctx: Context,
    row: LoopRow,
    step: RecipeStep,
    index: int,
    people: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """The documents one recipe step names, as links for the map frame."""
    from context_rail.context import recipes

    if step.kind == "plan":
        rows = ctx.index.conn.execute(
            "SELECT d.slug, d.title FROM docs d "
            "JOIN relations r ON r.src_path = d.path AND r.rel = 'about' "
            "WHERE r.dst = ? AND d.preset = ? AND d.primitive = 'note' "
            "AND d.broken = 0 ORDER BY d.updated DESC, d.slug",
            (row.slug, step.preset),
        ).fetchall()
        if not rows:
            return [
                _file(
                    title=f"Plan note ({step.preset})",
                    preset=step.preset,
                    state="missing",
                )
            ]
        return [
            _file(
                slug=slug,
                title=doc_title or slug,
                preset=step.preset,
                state="ready",
            )
            for slug, doc_title in rows
        ]
    if step.kind == "human":
        return _consent_file(ctx, row, step)
    if step.kind not in ("work", "review"):
        return []
    titles = recipes.item_titles(ctx.index)
    files: list[dict[str, Any]] = []
    for person in people:
        task = person["slug"]
        title = titles.get(task, task)
        if step.kind == "work":
            files.extend(_work_files(ctx, task, title))
        else:
            files.extend(_review_files(ctx, task, title))
    return files


def _consent_for_step(
    ctx: Context, row: LoopRow, step: RecipeStep, index: int
) -> tuple[bool, list[str]]:
    """A consent for this human step; after work it must name the current results."""
    recipe = require_recipe(ctx, row.recipe)
    after_work = index - 1 > recipe.work_index
    current, missing = _current_results(ctx, row) if after_work else ({}, [])
    if after_work and missing:
        return False, missing
    rows = ctx.index.conn.execute(
        "SELECT data_json FROM consents WHERE item = ? ORDER BY at DESC, record_id DESC",
        (row.slug,),
    ).fetchall()
    for (value,) in rows:
        try:
            data = json.loads(value)
        except (TypeError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        if data.get("loop") != row.slug or data.get("step") != (step.name or ""):
            continue
        if not after_work:
            return True, []
        if _approved_matches(data.get("results"), current):
            return True, []
        return False, [
            f"the consent for step {step.name!r} does not name the current result(s)"
        ]
    if after_work:
        return False, [
            f"no consent names the current result(s) for loop {row.slug!r} "
            f"step {step.name!r}"
        ]
    return False, [f"no consent names loop {row.slug!r} step {step.name!r}"]


def _current_results(
    ctx: Context, row: LoopRow
) -> tuple[dict[str, tuple[str, str]], list[str]]:
    """Each task's current completed result id and body hash, or the tasks missing one."""
    current: dict[str, tuple[str, str]] = {}
    missing: list[str] = []
    for person in members(ctx, row.slug):
        selection = select_result(ctx, person["slug"])
        record = selection.record
        if record is None or not selection.current or not selection.completed:
            missing.append(
                f"{person['slug']}: no current completed result to approve"
            )
            continue
        current[person["slug"]] = (
            str(record.get("record_id")),
            str(record.get("body_hash")),
        )
    if not current and not missing:
        missing.append(f"loop {row.slug!r} has no tasks to approve")
    return current, missing


def _approved_matches(
    approved: Any, current: dict[str, tuple[str, str]]
) -> bool:
    """Whether a consent's results are exactly the tasks' current results."""
    if not isinstance(approved, list):
        return False
    seen: dict[str, tuple[str, str]] = {}
    for entry in approved:
        if not isinstance(entry, dict):
            return False
        task = entry.get("task")
        record = entry.get("record")
        digest = entry.get("digest")
        if not (
            isinstance(task, str)
            and isinstance(record, str)
            and isinstance(digest, str)
        ):
            return False
        seen[task] = (record, digest)
    return seen == current


def _task_evidence(
    ctx: Context, row: LoopRow, step: RecipeStep, person: dict[str, Any]
) -> tuple[bool, list[str]]:
    task = person["slug"]
    if step.kind == "work":
        return _work_evidence(ctx, task)
    if step.kind == "review":
        return _review_evidence(ctx, task)
    if step.kind == "gate":
        return _gate_evidence(ctx, step, task)
    return False, [f"unknown step kind {step.kind!r}"]


def _work_evidence(ctx: Context, task: str) -> tuple[bool, list[str]]:
    missing: list[str] = []
    brief = ctx.index.conn.execute(
        "SELECT 1 FROM docs d JOIN relations r ON r.src_path = d.path AND r.rel = 'about' "
        "WHERE r.dst = ? AND d.preset = 'bot-brief' AND d.primitive = 'note' "
        "AND d.broken = 0 LIMIT 1",
        (task,),
    ).fetchone()
    if brief is None:
        missing.append(f"{task}: no task brief")
    selection = select_result(ctx, task)
    if selection.record is None or not selection.current or not selection.completed:
        missing.append(f"{task}: no current completed result")
    else:
        bound = selection.record.get("candidate_commit")
        if bound and query.candidate_for_commit(ctx.index, task, str(bound)) is None:
            missing.append(f"{task}: no candidate")
    return not missing, missing


def _review_evidence(ctx: Context, task: str) -> tuple[bool, list[str]]:
    selection = select_result(ctx, task)
    if selection.record is None or not selection.current or not selection.completed:
        return False, [f"{task}: no current result to review"]
    review = query.review_for_result(ctx.index, task, selection.record["record_id"])
    if review is None:
        return False, [f"{task}: no review of its current result"]
    if review.get("verdict") != "approve":
        return False, [f"{task}: its current review is not an approval"]
    return True, []


def _gate_evidence(
    ctx: Context, step: RecipeStep, task: str
) -> tuple[bool, list[str]]:
    from context_rail.gateway.handlers.proofs import completion_facts
    from context_rail.kernel import gates

    if ctx.policy is None:
        return False, [f"{task}: no charter declares gate {step.gate!r}"]
    row = ctx.index.conn.execute(
        "SELECT workflow FROM docs WHERE slug = ? AND primitive = 'item' "
        "AND broken = 0 LIMIT 1",
        (task,),
    ).fetchone()
    workflow_name = (row[0] or "default") if row is not None else "default"
    workflow = ctx.pack.workflows.get(workflow_name)
    target = task
    if workflow is not None:
        target = next(
            (
                status
                for status, rule in workflow.quality.items()
                if rule.gate == step.gate
            ),
            task,
        )
    facts = completion_facts(
        ctx, task, target, workflow_name=workflow_name, assessment=False
    )
    decision = gates.evaluate_gate(
        ctx.policy,
        step.gate or "",
        task,
        facts.checks,
        facts.review,
        ctx.identity.human,
        facts.candidate,
        result_required=facts.result_required,
        result=facts.result,
        requirements=facts.requirements,
        references=facts.references,
    )
    if decision.allowed and not facts.missing:
        return True, []
    reasons = list(decision.reasons)
    if facts.missing:
        reasons.append("required check(s) are not declared: " + ", ".join(facts.missing))
    return False, [f"{task}: gate {step.gate!r} not satisfied: " + "; ".join(reasons)]


def _shared_evidence(
    ctx: Context, row: LoopRow, step: RecipeStep, index: int
) -> tuple[bool, list[str]]:
    if step.kind == "plan":
        found = ctx.index.conn.execute(
            "SELECT 1 FROM docs d JOIN relations r ON r.src_path = d.path AND r.rel = 'about' "
            "WHERE r.dst = ? AND d.preset = ? AND d.primitive = 'note' "
            "AND d.broken = 0 LIMIT 1",
            (row.slug, step.preset),
        ).fetchone()
        if found is None:
            return False, [f"no plan note of preset {step.preset!r} about the loop"]
        return True, []
    if step.kind == "test_plan":
        return _selection_evidence(ctx, row, step, index)
    if step.kind == "human":
        return _consent_for_step(ctx, row, step, index)
    return False, [f"unknown step kind {step.kind!r}"]


def _selection_evidence(
    ctx: Context, row: LoopRow, step: RecipeStep, index: int
) -> tuple[bool, list[str]]:
    data = selection_for(ctx, row.slug, index)
    if data is None:
        return False, [f"no check selection record for step {index}"]
    if data.get("select") != step.select:
        return False, [
            f"the step {index} selection was made with {data.get('select')!r}, "
            f"not {step.select!r}"
        ]
    if step.select == "named":
        chosen = data.get("checks")
        if not isinstance(chosen, list) or not set(step.checks) <= set(chosen):
            return False, ["the check selection does not name the step's checks"]
    return True, []
