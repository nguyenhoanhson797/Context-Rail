"""The loop lifecycle: create, start, advance, close and membership.

These are loop-centric spellings over the generic add/link/move/update verbs;
every document write still goes through the docs handler and one commit.
"""

from __future__ import annotations

from typing import Any

from context_rail.context import loops
from context_rail.gateway.gateway import Context
from context_rail.gateway.handlers import docs as docs_handler
from context_rail.gateway.handlers.common import read_doc
from context_rail.model.operating import Recipe
from context_rail.store.doc import etag
from context_rail.store.write import WriteRefused, replay
from context_rail.store.write import commit as commit_records

__all__ = [
    "loop_add",
    "loop_advance",
    "loop_done",
    "loop_drop",
    "loop_new",
    "loop_remove",
    "loop_show",
    "loop_start",
]


def loop_new(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Create a draft loop from one of the pack's loop presets."""
    preset_name = _text(args.get("preset"), "preset")
    preset = ctx.pack.presets.get(preset_name)
    if preset is None:
        raise WriteRefused(
            "NOT_FOUND",
            f"no preset is named {preset_name!r}",
            {"reason": "preset_unknown", "preset": preset_name},
        )
    if preset.primitive != "loop":
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"preset {preset_name!r} is not a loop preset",
            {"reason": "not_a_loop_preset", "preset": preset_name},
        )
    recipe = _text(args.get("recipe"), "recipe")
    loops.require_recipe(ctx, recipe)
    title = _optional(args.get("title")) or preset_name
    values = list(args.get("set") or ())
    values.append(f"recipe={recipe}")
    added = docs_handler.add(
        ctx,
        {
            "preset": preset_name,
            "title": title,
            "rel": [],
            "tag": list(args.get("tag") or ()),
            "set": values,
            "body_file": None,
            "body_text": None,
            "confirm": None,
            "key": args.get("key"),
        },
        actor,
    )
    return {**added, "loop": added["slug"], "recipe": recipe, "state": "draft"}


def loop_add(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Add a task to a draft loop."""
    return _membership(ctx, args, actor, remove=False)


def loop_remove(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Remove a task from a draft loop."""
    return _membership(ctx, args, actor, remove=True)


def loop_start(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Move a non-empty draft loop live and make its first step current."""
    slug = _text(args.get("loop"), "loop")
    key = args.get("key")
    saved = replay(ctx.store, key)
    if saved is not None:
        return {**loops.show(ctx, slug), "started": True, "replayed": True}
    row = loops.loop_row(ctx, slug)
    if row.category == "active":
        return {**loops.show(ctx, slug), "started": False, "replayed": False}
    if row.category in ("done", "dropped"):
        raise WriteRefused(
            "INVALID_STATE",
            f"loop {slug!r} is already closed",
            {"reason": "loop_closed", "loop": slug},
        )
    if not loops.members(ctx, slug):
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"loop {slug!r} has no tasks; add one before starting it",
            {"reason": "loop_empty", "loop": slug},
        )
    recipe = loops.require_recipe(ctx, row.recipe)
    if not recipe.steps:
        raise WriteRefused(
            "INVALID_STATE",
            f"loop {slug!r} has an empty recipe",
            {"reason": "loop_recipe_empty", "loop": slug},
        )
    target = loops.transition_target(ctx, row, "active")
    if target is None:
        raise WriteRefused(
            "INVALID_STATE",
            f"loop {slug!r} has no active status to start in",
            {"reason": "loop_no_active_move", "loop": slug},
        )
    _record_test_plan(ctx, row, recipe, 1, actor)
    data, _doc = read_doc(ctx.store, row.path)
    moved = docs_handler.move(
        ctx,
        {
            "slug": slug,
            "status": target,
            "expect": etag(data),
            "resolution": None,
            "confirm": None,
            "key": key,
        },
        actor,
        engine_fields={"step": 1},
    )
    return {
        **loops.show(ctx, slug),
        "started": True,
        "replayed": False,
        "moved": moved,
    }


def loop_advance(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Advance to the next step when every task carries the current one."""
    slug = _text(args.get("loop"), "loop")
    key = args.get("key")
    saved = replay(ctx.store, key)
    if saved is not None:
        return {**loops.show(ctx, slug), "advanced": True, "replayed": True}
    row = loops.loop_row(ctx, slug)
    if row.category != "active":
        raise WriteRefused(
            "INVALID_STATE",
            f"loop {slug!r} is not live; start or resume it before advancing",
            {"reason": "loop_not_live", "loop": slug, "state": row.category},
        )
    recipe = loops.require_recipe(ctx, row.recipe)
    if 1 <= row.step <= len(recipe.steps):
        current = recipe.steps[row.step - 1]
        if current.kind == "test_plan":
            _record_test_plan(ctx, row, recipe, row.step, actor)
    problem = loops.advance_problem(ctx, row, recipe)
    if problem is not None:
        raise WriteRefused(
            "BUSINESS_RULE_VIOLATED",
            f"step {row.step} of loop {slug!r} is not complete",
            {
                "reason": problem.get("reason", "loop_step_unmet"),
                "loop": slug,
                "step": row.step,
                "missing": problem.get("missing", []),
                "tasks": problem.get("tasks", []),
                "command": f"rail loop show {slug}",
            },
        )
    if row.step > len(recipe.steps):
        raise WriteRefused(
            "INVALID_STATE",
            f"every step of loop {slug!r} is complete; run 'rail loop done'",
            {"reason": "loop_steps_complete", "loop": slug},
        )
    following = row.step + 1
    if following <= len(recipe.steps) and recipe.steps[following - 1].kind == "test_plan":
        _record_test_plan(ctx, row, recipe, following, actor)
    data, _doc = read_doc(ctx.store, row.path)
    updated = docs_handler.update(
        ctx,
        {
            "slug": slug,
            "expect": etag(data),
            "set": [],
            "tag": [],
            "body_file": None,
            "body_text": None,
            "confirm": None,
            "key": key,
        },
        actor,
        engine_fields={"step": row.step + 1},
    )
    return {
        **loops.show(ctx, slug),
        "advanced": True,
        "replayed": False,
        "from": row.step,
        "to": row.step + 1,
        "updated": updated,
    }


def loop_done(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Close a live loop once every recipe step is met."""
    slug = _text(args.get("loop"), "loop")
    key = args.get("key")
    saved = replay(ctx.store, key)
    if saved is not None:
        return {**loops.show(ctx, slug), "closed": True, "replayed": True}
    row = loops.loop_row(ctx, slug)
    if row.category != "active":
        raise WriteRefused(
            "INVALID_STATE",
            f"loop {slug!r} is not live; only a live loop can be done",
            {"reason": "loop_not_live", "loop": slug, "state": row.category},
        )
    problems = loops.completion_problems(ctx, row)
    if problems:
        raise WriteRefused(
            "BUSINESS_RULE_VIOLATED",
            f"loop {slug!r} still has unmet steps",
            {
                "reason": "loop_steps_unmet",
                "loop": slug,
                "missing": problems,
                "command": f"rail loop show {slug}",
            },
        )
    target = loops.transition_target(ctx, row, "done")
    if target is None:
        raise WriteRefused(
            "INVALID_STATE",
            f"loop {slug!r} has no done status",
            {"reason": "loop_no_done_move", "loop": slug},
        )
    data, _doc = read_doc(ctx.store, row.path)
    moved = docs_handler.move(
        ctx,
        {
            "slug": slug,
            "status": target,
            "expect": etag(data),
            "resolution": None,
            "confirm": None,
            "key": key,
        },
        actor,
    )
    return {**loops.show(ctx, slug), "closed": True, "replayed": False, "moved": moved}


def loop_drop(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Drop a draft or blocked loop and free its tasks."""
    slug = _text(args.get("loop"), "loop")
    key = args.get("key")
    saved = replay(ctx.store, key)
    if saved is not None:
        return {**loops.show(ctx, slug), "dropped": True, "replayed": True}
    row = loops.loop_row(ctx, slug)
    if row.category == "active":
        raise WriteRefused(
            "INVALID_STATE",
            f"loop {slug!r} is live; block it with 'rail change move' before dropping it",
            {"reason": "loop_block_required", "loop": slug},
        )
    if row.category in ("done", "dropped"):
        raise WriteRefused(
            "INVALID_STATE",
            f"loop {slug!r} is already closed",
            {"reason": "loop_closed", "loop": slug},
        )
    target = loops.transition_target(ctx, row, "dropped")
    if target is None:
        raise WriteRefused(
            "INVALID_STATE",
            f"loop {slug!r} has no dropped status",
            {"reason": "loop_no_drop_move", "loop": slug},
        )
    data, _doc = read_doc(ctx.store, row.path)
    moved = docs_handler.move(
        ctx,
        {
            "slug": slug,
            "status": target,
            "expect": etag(data),
            "resolution": None,
            "confirm": None,
            "key": key,
        },
        actor,
    )
    return {**loops.show(ctx, slug), "dropped": True, "replayed": False, "moved": moved}


def loop_show(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """The loop's state, current step and each task's evidence state."""
    slug = _text(args.get("loop"), "loop")
    limit = args.get("limit")
    if limit is None:
        limit = 20
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise WriteRefused(
            "VALIDATION_FAILED", "limit must be a positive whole number", {"param": "limit"}
        )
    return loops.show(ctx, slug, limit=min(limit, 100))


def _record_test_plan(
    ctx: Context, row: loops.LoopRow, recipe: Recipe, index: int, actor: str
) -> None:
    """Pin the test plan a ``test_plan`` step selects, once per step."""
    if index < 1 or index > len(recipe.steps):
        return
    step = recipe.steps[index - 1]
    if step.kind != "test_plan":
        return
    if loops.selection_for(ctx, row.slug, index) is not None:
        return
    data = loops.selection_payload(ctx, row, step, index)
    commit_records(
        ctx.store,
        ctx.manifest,
        [],
        {
            "preset": "event",
            "kind": loops.CHECK_SELECTION_KIND,
            "about": [row.slug],
            "data": data,
        },
        actor=actor,
        index=ctx.index,
    )


def _membership(
    ctx: Context, args: dict[str, Any], actor: str, *, remove: bool
) -> dict[str, Any]:
    loop = _text(args.get("loop"), "loop")
    task = _text(args.get("task"), "task")
    saved = replay(ctx.store, args.get("key"))
    if saved is not None:
        return {**loops.show(ctx, loop), "task": task, "added": not remove, "replayed": True}
    loops.check_membership(ctx, task, loop, remove=remove)
    rows = ctx.index.conn.execute(
        "SELECT path FROM docs WHERE slug = ? AND primitive = 'item' AND broken = 0 "
        "ORDER BY path",
        (task,),
    ).fetchall()
    if not rows:
        raise WriteRefused(
            "NOT_FOUND",
            f"no task is named {task!r}",
            {"reason": "task_unknown", "task": task},
        )
    if len(rows) > 1:
        raise WriteRefused(
            "CONFLICT",
            f"the slug {task!r} matches more than one task",
            {"reason": "task_ambiguous", "task": task},
        )
    data, _doc = read_doc(ctx.store, rows[0][0])
    linked = docs_handler.link(
        ctx,
        {
            "src": task,
            "rel": "runs_in",
            "dst": loop,
            "expect": etag(data),
            "remove": remove,
            "replace": False,
            "reason": None,
            "confirm": None,
            "key": args.get("key"),
        },
        actor,
    )
    return {
        **linked,
        "loop": loop,
        "task": task,
        "added": not remove,
        "replayed": False,
    }


def _text(value: Any, key: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise WriteRefused(
            "VALIDATION_FAILED", f"{key} must be non-empty text", {"reason": f"{key}_invalid"}
        )
    return value.strip()


def _optional(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None
