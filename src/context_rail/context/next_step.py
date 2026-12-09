"""The one next command an agent should run on an item, and why.

Read from the compiled workflow, the item's loop step, its result and the gate
on its next state; never from a pack, preset or gate name.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from context_rail.gateway.gateway import Context

__all__ = ["next_step"]

_BODY = "--body-file <file>"
#: Which next state reads as forward progress: finishing first, then further
#: work, and leaving or abandoning the task last.
_FORWARD = ("done", "active", "not_started", "blocked", "dropped")
_NOTES = "--verdict approve|reject --notes-file <file>"


def next_step(ctx: Context, item: str, after: str | None = None) -> dict[str, str] | None:
    """``{command, why}`` for ``item``, or None when it is finished or unknown.

    Reads ``ctx.index`` as it stands; a caller that wrote first syncs it.
    """
    from context_rail.context import loops, recipes, surface
    from context_rail.context.results import result_context
    from context_rail.kernel import structure
    from context_rail.kernel.lifecycle import category_of
    from context_rail.model.primitives import FINISHED_CATEGORIES
    from context_rail.store import query

    item = _owner(ctx, item)
    rows = recipes.item_rows(ctx.index, ctx.pack, reach=ctx.reach)
    row = next((row for row in rows if row.slug == item), None)
    if row is None or row.category in FINISHED_CATEGORIES:
        return None
    held = structure.blocked(rows).get(item)
    if held is not None:
        if after == "task block":
            return _step("rail pending", "the task is blocked; record anything unfinished before stopping")
        return _step(f"rail task {item}", "the task is held; read what holds it")
    if ctx.pack.version >= 3:
        detail = loops.task_step(ctx, item)
        step = None if detail is None else detail.get("step")
        if step is not None:
            if step["met"]:
                return _step(
                    f"rail loop advance {detail['loop']}",
                    "the loop's current step is met; its owner advances it",
                )
            if step["kind"] == "review":
                return _step(f"rail task review {item} {_NOTES}", "the loop's current step is a review")
            if step["kind"] == "human":
                return _step(f"rail read show {item}", "the loop's current step waits for the human")
            if step["kind"] == "gate":
                return _step(f"rail check run {item}", "the loop's current step is a gate")
    if row.category != "active":
        workflow = ctx.pack.workflow_for(row.preset or "")
        if any(
            category_of(ctx.pack, status) == "active"
            for status in workflow.transitions.get(row.status or "", ())
        ):
            return _step(f"rail task start {item}", "the task is ready; start it before working")
        target = _forward(ctx, surface.card(ctx, item)["next"])
        if target is None:
            return _step(f"rail read show {item}", "the workflow has no next state from here")
        return _step(_move(item, target), "the workflow's next move")
    results = result_context(ctx, item, include_body=False)
    if not results["current"]:
        return _step(
            f"rail task submit {item} --commit HEAD {_BODY}",
            "the task is active and has no current result; record it once the work is committed",
        )
    target = _forward(ctx, surface.card(ctx, item)["next"])
    if target is None:
        return _step(f"rail read show {item}", "the workflow has no next state from here")
    proof = surface.proof_for(ctx, item, target)
    wanted = set(proof["checks"])
    unproven = [
        state["slug"]
        for state in query.check_states(ctx.index, item)
        if state["slug"] in wanted and not state["passed"]
    ]
    if unproven:
        return _step(f"rail check run {item}", f"the gate on {target} needs its checks proven")
    if proof["review"] and results.get("review") is None:
        return _step(f"rail task review {item} {_NOTES}", f"the gate on {target} needs a review")
    if proof["human"]:
        return _step(_move(item, target), f"the gate on {target} needs the human's sign-off")
    return _step(_move(item, target), f"the result is recorded; the workflow's next state is {target}")


def _forward(ctx: Context, states: list[str]) -> str | None:
    from context_rail.kernel.lifecycle import category_of

    def rank(state: str) -> int:
        category = category_of(ctx.pack, state)
        return _FORWARD.index(category) if category in _FORWARD else len(_FORWARD)

    return min(states, key=rank) if states else None


def _move(item: str, target: str) -> str:
    return f"rail change move {item} {target} --expect <etag>"


def _owner(ctx: Context, slug: str) -> str:
    """A check names the item it verifies; any other slug is its own item."""
    from context_rail.store import query

    check = query.check_state(ctx.index, slug)
    if check is not None and isinstance(check.get("item"), str):
        return check["item"]
    return slug


def _step(command: str, why: str) -> dict[str, str]:
    return {"command": command, "why": why}
