"""Read-only task claim eligibility from the compiled operating model.

The task session is the claim. This module answers, without writing, whether a
bot may claim one task now: it sits in the bot's reach, is not terminal, has no
live task session, is not owned by another bot, and the bot's role can act on
its current status under the compiled workflow or action policy.
"""

from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from context_rail.context import operating
from context_rail.context.reach import ReachError, resolve_reach
from context_rail.model.errors import ModelError
from context_rail.model.primitives import FINISHED_CATEGORIES
from context_rail.store.sessions import iter_sessions
from context_rail.store.write import WriteRefused

if TYPE_CHECKING:
    from context_rail.gateway.gateway import Context
    from context_rail.model.pack import Workflow
    from context_rail.model.roles import Role

__all__ = [
    "Claim",
    "TaskRow",
    "check_claim",
    "eligible_unclaimed",
    "resolve_target",
    "task_row",
]


@dataclass(frozen=True)
class TaskRow:
    """The indexed task fields claim eligibility and today need."""

    slug: str
    path: str
    preset: str | None
    title: str
    status: str | None
    category: str | None


@dataclass(frozen=True)
class Claim:
    """The read-time answer for one eligible bot and task."""

    bot: str
    role: Role
    reach: Any
    task: TaskRow
    assigned_to: str


def task_row(ctx: Context, task: str) -> TaskRow:
    """The indexed item called ``task``, or NOT_FOUND/task_unknown."""
    row = ctx.index.conn.execute(
        "SELECT path, preset, title, status, category FROM docs "
        "WHERE slug = ? AND primitive = 'item' AND broken = 0 "
        "ORDER BY path LIMIT 1",
        (task,),
    ).fetchone()
    if row is None:
        raise WriteRefused(
            "NOT_FOUND",
            f"no task is named {task!r}",
            {"reason": "task_unknown", "task": task},
        )
    path, preset, title, status, category = row
    return TaskRow(
        slug=task,
        path=path,
        preset=preset,
        title=title or task,
        status=status,
        category=category,
    )


def resolve_target(ctx: Context, target: Any) -> tuple[Role, Any]:
    """The target bot's declared role and reach, refusing when either is gone."""
    role = ctx.pack.operating.roles.get(target.role)
    if role is None:
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"bot {target.seat!r} holds role {target.role!r}, which the pack no longer declares",
            {"reason": "seat_role_unknown", "seat": target.seat, "role": target.role},
        )
    try:
        reach = resolve_reach(ctx.index, ctx.pack, role, target)
    except ReachError as exc:
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"bot {target.seat!r} has no reach: {exc}",
            {"reason": "reach_unresolved", "seat": target.seat},
        ) from exc
    return role, reach


def check_claim(
    ctx: Context,
    target: Any,
    task: str,
    *,
    role: Role | None = None,
    reach: Any = None,
    row: TaskRow | None = None,
) -> Claim:
    """Return the eligibility facts, or refuse the claim with its reason."""
    if role is None or reach is None:
        resolved_role, resolved_reach = resolve_target(ctx, target)
        role = resolved_role if role is None else role
        reach = resolved_reach if reach is None else reach
    found = task_row(ctx, task) if row is None else row
    if not reach.can_read(task, path=found.path, preset=found.preset):
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"task {task!r} is outside bot {target.seat!r}'s reach",
            {"reason": "task_out_of_reach", "task": task, "bot": target.seat},
        )
    if found.category in FINISHED_CATEGORIES:
        raise WriteRefused(
            "INVALID_STATE",
            f"task {task!r} is terminal in status {found.status!r}",
            {
                "reason": "task_terminal",
                "task": task,
                "status": found.status,
                "category": found.category,
            },
        )
    holder = _live_holder(ctx, task)
    if holder is not None:
        raise WriteRefused(
            "CONFLICT",
            f"task {task!r} already has a live session held by bot {holder!r}; "
            "close that session before opening the task again",
            {"reason": "task_claimed", "task": task, "seat": holder},
        )
    owners = _owners(ctx, task)
    if target.seat in owners:
        assigned_to = "this_bot"
    elif owners:
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"task {task!r} is assigned to another bot {owners[0]!r}",
            {"reason": "task_assigned_other", "task": task, "owner": owners[0]},
        )
    else:
        assigned_to = "unassigned"
    if not _actionable(ctx, target, role, found):
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"role {role.name!r} cannot act on task {task!r} in status {found.status!r}",
            {
                "reason": "task_not_actionable",
                "task": task,
                "bot": target.seat,
                "role": role.name,
                "status": found.status,
            },
        )
    return Claim(
        bot=target.seat,
        role=role,
        reach=reach,
        task=found,
        assigned_to=assigned_to,
    )


def eligible_unclaimed(
    ctx: Context, target: Any, rows: Iterable[Any]
) -> list[str]:
    """The leaf rows in ``rows`` this bot may self-claim now."""
    role, reach = resolve_target(ctx, target)
    found: list[str] = []
    for row in rows:
        if row.container:
            continue
        try:
            check_claim(ctx, target, row.slug, role=role, reach=reach)
        except WriteRefused:
            continue
        found.append(row.slug)
    return found


def _live_holder(ctx: Context, task: str) -> str | None:
    now = time.time()
    for _, session in iter_sessions(ctx.store):
        if session.task != task:
            continue
        if session.expires is not None and now >= session.expires:
            continue
        return session.seat
    return None


def _owners(ctx: Context, task: str) -> list[str]:
    rows = ctx.index.conn.execute(
        "SELECT dst FROM relations WHERE src = ? AND rel = 'owned_by' ORDER BY rowid",
        (task,),
    ).fetchall()
    return list(dict.fromkeys(row[0] for row in rows))


def _actionable(
    ctx: Context, target: Any, role: Role, row: TaskRow
) -> bool:
    model = getattr(ctx, "model", None)
    spec = None if model is None else getattr(model, "operating", None)
    if spec is None:
        return False
    require = spec.queue.require
    try:
        workflow = _workflow(ctx, row)
    except (ModelError, ValueError):
        return False
    if require == "transition":
        # The workflow declares a way forward; a worker role without ``move``
        # may still claim and record work at this status.
        return bool(workflow.transitions.get(row.status or "", ()))
    if require == "action":
        actions = operating.applicable_actions(
            ctx, model, row, target.seat, role=role
        )
        return bool(actions)
    return False


def _workflow(ctx: Context, row: TaskRow) -> Workflow:
    if not row.preset:
        raise ValueError("a task row needs a preset")
    return ctx.pack.workflow_for(row.preset)
