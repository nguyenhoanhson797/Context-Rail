"""Shared workspace helpers: derived folders, task context and rendered targets.

Every path comes from the store's placement rules; the read helpers never write
a file, and the render helper keeps the existing digest, hand-edit and force
rules by delegating to the adapter renderer.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from context_rail.core.util import now_iso
from context_rail.gateway.handlers import adapters as adapters_handler
from context_rail.gateway.handlers.common import read_doc, read_row_refusal
from context_rail.model.roles import master_role
from context_rail.store import adapters as adapter_files
from context_rail.store.placement import (
    PlacementContext,
    PlacementError,
    PlacementRequest,
    expected_path,
)
from context_rail.store.write import WriteRefused

if TYPE_CHECKING:
    from context_rail.gateway.gateway import Context

__all__ = [
    "TASK_CONTEXT_CHARS",
    "bot_folder_rel",
    "is_master_role",
    "managed_target",
    "render_targets",
    "root_workspace",
    "task_context_payload",
    "task_context_rel",
    "task_context_view",
    "task_folder_rel",
    "whole_target",
]

#: The bound of the context text a read tool returns, in characters.
TASK_CONTEXT_CHARS = 4000
#: The brief's share of the task context payload.
_CONTEXT_BRIEF_CHARS = 4000
_CONTEXT_POINTERS = 10


def root_workspace(store: Path) -> Path:
    """The project root a master/CTO workspace lives in."""
    return adapter_files.project_root(Path(store))


def bot_folder_rel(ctx: Context, bot: str) -> str:
    """The store-relative folder the bot profile's placement derives."""
    try:
        profile = expected_path(
            PlacementContext(
                manifest=ctx.manifest,
                pack=ctx.pack,
                index=ctx.index,
            ),
            PlacementRequest(
                primitive="actor",
                preset="bot-profile",
                slug=bot,
                fields={"bot": bot},
                created=now_iso(),
            ),
            allow_existing=True,
        )
    except PlacementError as error:
        raise WriteRefused(error.write_code, error.message, error.details) from None
    folder = PurePosixPath(profile).parent
    if str(folder) in ("", "."):
        raise WriteRefused(
            "VALIDATION_FAILED",
            "the pack does not place a bot profile in a bot folder",
            {"reason": "bot_workspace_missing", "preset": "bot-profile"},
        )
    return folder.as_posix()


def task_folder_rel(ctx: Context, task: str) -> str | None:
    """The store-relative folder the task brief's placement derives, if any."""
    template = ctx.manifest.task_placement.get("bot-brief")
    if template is None:
        return None
    try:
        brief = expected_path(
            PlacementContext(
                manifest=ctx.manifest,
                pack=ctx.pack,
                index=ctx.index,
            ),
            PlacementRequest(
                primitive="note",
                preset="bot-brief",
                slug=f"{task}-brief",
                created=now_iso(),
                relations={"about": [task]},
                item=task,
            ),
            allow_existing=True,
        )
    except PlacementError as error:
        raise WriteRefused(error.write_code, error.message, error.details) from None
    folder = PurePosixPath(brief).parent
    return None if str(folder) in ("", ".") else folder.as_posix()


def task_context_rel(ctx: Context, task: str) -> str | None:
    """The store-relative path of a task's rendered context file, if placed."""
    folder = task_folder_rel(ctx, task)
    return None if folder is None else f"{folder}/CONTEXT.md"


def is_master_role(ctx: Context, role: str) -> bool:
    """Whether ``role`` is the pack's derived master role."""
    master = master_role(ctx.pack.operating.roles)
    return master is not None and master.name == role


def task_context_payload(ctx: Context, task: str) -> str:
    """The bounded Markdown snapshot of one task's context; reads only, never writes."""
    title = _task_title(ctx, task)
    brief_docs = _task_docs(ctx, task, "bot-brief", 1)
    brief_rel = brief_docs[0]["path"] if brief_docs else None
    brief = _brief_text(ctx, brief_rel)
    memory = _task_docs(ctx, task, "bot-memory", _CONTEXT_POINTERS)
    handoffs = _task_docs(
        ctx, task, "bot-handoff", _CONTEXT_POINTERS, open_only=True
    )
    lines = [
        f"# Task {task}",
        "",
        f"{task} — {title}",
        "",
        "## Brief",
        brief
        or "No brief yet; the master or the human writes it with `rail task brief`.",
        "",
        "## Documents",
    ]
    lines.append(f"- brief: `{brief_rel}`" if brief_rel else "- brief: none yet")
    _add_pointers(lines, "memory", memory)
    _add_pointers(lines, "open handoffs", handoffs)
    lines.extend(
        [
            "",
            "## Snapshot",
            f"This file is a snapshot of task {task}; run `rail task {task}` for the "
            "live state, evidence and exact next command.",
        ]
    )
    return "\n".join(lines) + "\n"


def task_context_view(
    ctx: Context, task: str, *, limit: int | None = None
) -> dict[str, Any]:
    """The task context a read tool returns: path, bounded text, truncated flag."""
    cap = TASK_CONTEXT_CHARS if limit is None else max(limit, 0)
    payload = task_context_payload(ctx, task)
    truncated = len(payload) > cap
    return {
        "path": task_context_rel(ctx, task),
        "text": _clip(payload, cap) if truncated else payload,
        "truncated": truncated,
    }


def managed_target(
    rel: str, payload: str, digest: str = ""
) -> adapters_handler.BotTarget:
    """A managed-block target inside the store."""
    return adapters_handler.BotTarget(rel=rel, payload=payload, digest=digest)


def whole_target(rel: str, payload: str, digest: str) -> adapters_handler.BotTarget:
    """A whole-file target inside the store."""
    return adapters_handler.BotTarget(
        rel=rel, payload=payload, digest=digest, managed=False
    )


def render_targets(
    ctx: Context,
    targets: Sequence[adapters_handler.BotTarget],
    *,
    force: bool,
    key: str | None = None,
) -> dict[str, Any]:
    """Reconcile workspace targets with the existing adapter render rules."""
    return adapters_handler.render_store_targets(
        ctx, targets, actor=ctx.identity.name, force=force, key=key
    )


def _task_title(ctx: Context, task: str) -> str:
    row = ctx.index.conn.execute(
        "SELECT title FROM docs WHERE slug = ? ORDER BY path LIMIT 1", (task,)
    ).fetchone()
    return (row[0] if row is not None and row[0] else None) or task


def _task_docs(
    ctx: Context,
    task: str,
    preset: str,
    limit: int,
    *,
    open_only: bool = False,
) -> list[dict[str, Any]]:
    statement = (
        "SELECT d.slug, d.title, d.path, d.updated FROM docs d "
        "JOIN relations r ON r.src_path = d.path AND r.rel = 'about' AND r.dst = ? "
        "WHERE d.preset = ? AND d.broken = 0"
    )
    if open_only:
        statement += (
            " AND NOT EXISTS (SELECT 1 FROM relations x "
            "WHERE x.rel = 'resolves' AND x.dst = d.slug)"
        )
    statement += " ORDER BY d.updated DESC, d.path LIMIT ?"
    rows = ctx.index.conn.execute(statement, (task, preset, limit)).fetchall()
    return [
        {"slug": slug, "title": title or slug, "path": path, "updated": updated}
        for slug, title, path, updated in rows
        if read_row_refusal(ctx, slug, path=path, preset=preset) is None
    ]


def _brief_text(ctx: Context, rel: str | None) -> str | None:
    if rel is None:
        return None
    try:
        _data, doc = read_doc(ctx.store, rel)
    except LookupError:
        return None
    lines = [
        line
        for line in doc.body.splitlines()
        if line.strip()
        not in (adapter_files.START_MARK, adapter_files.END_MARK)
    ]
    text = "\n".join(lines).strip()
    if not text:
        return None
    return _clip(text, _CONTEXT_BRIEF_CHARS)


def _add_pointers(
    lines: list[str], label: str, docs: list[dict[str, Any]]
) -> None:
    if not docs:
        lines.append(f"- {label}: none")
        return
    lines.append(f"- {label}:")
    lines.extend(f"  - `{doc['path']}` — {doc['title']}" for doc in docs)


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    if limit <= 0:
        return ""
    return text[: limit - 1].rstrip() + "…"
