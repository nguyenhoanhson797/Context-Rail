"""Shared workspace helpers: derived folders, task context and rendered targets.

Every path comes from the store's placement rules; the read helpers never write
a file, and the render helper keeps the existing digest, hand-edit and force
rules by delegating to the adapter renderer.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from context_rail.context.role_brief import (
    effective_skill_pins,
    profile_rules,
    role_guide_for,
)
from context_rail.core.util import now_iso
from context_rail.gateway.handlers import adapters as adapters_handler
from context_rail.gateway.handlers.common import read_doc, read_row_refusal
from context_rail.model.errors import ModelError
from context_rail.model.roles import master_role, Role
from context_rail.store import adapters as adapter_files
from context_rail.store.location import PathEscape, confine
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
    "BOT_AGENTS_LINES",
    "BOT_AGENTS_CHARS",
    "TASK_CONTEXT_CHARS",
    "bot_agents_payload",
    "bot_folder_rel",
    "effective_skill_paths",
    "is_master_role",
    "managed_target",
    "render_targets",
    "renderable_skills",
    "root_workspace",
    "task_context_payload",
    "task_context_rel",
    "task_context_view",
    "task_folder_rel",
    "whole_target",
]

#: The bound of the context text a read tool returns, in characters.
TASK_CONTEXT_CHARS = 4000
#: The fixed budget of a bot's managed AGENTS.md payload.
BOT_AGENTS_LINES = 40
BOT_AGENTS_CHARS = 2500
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


def effective_skill_paths(
    ctx: Context, role_name: str, profile_name: str | None
) -> list[str]:
    """Store paths of the effective skills, refusing a missing profile or role note."""
    paths: list[str] = []
    missing_role: list[str] = []
    for source in effective_skill_pins(ctx, role_name, profile_name):
        if source.declared is not None:
            try:
                exists = confine(ctx.store, source.declared).is_file()
            except PathEscape:
                exists = False
            if not exists:
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    f"the profile names a missing skill {source.declared!r}",
                    {
                        "reason": "profile_skill_missing",
                        "skill": source.declared,
                    },
                )
            paths.append(source.declared)
            continue
        slug = source.slug or source.name
        row = ctx.index.conn.execute(
            "SELECT path FROM docs WHERE slug = ? AND preset = 'skill' "
            "AND broken = 0 ORDER BY path LIMIT 1",
            (slug,),
        ).fetchone()
        if row is None:
            missing_role.append(slug)
            continue
        paths.append(row[0])
    if missing_role:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "role skill note(s) missing: " + ", ".join(missing_role),
            {"reason": "role_skill_missing", "skills": missing_role},
        )
    return paths


def renderable_skills(
    ctx: Context, target: Any
) -> list[tuple[str, str, str, str]]:
    """Effective skills as portable SKILL.md renderings.

    Each entry is ``(name, text, digest, description)``; profile pins come
    before role skills and every missing skill is refused.
    """
    found: list[tuple[str, str, str, str]] = []
    for source in effective_skill_pins(ctx, target.role, target.profile):
        if source.declared is not None:
            rel = source.declared
            try:
                path = confine(ctx.store, rel)
            except PathEscape:
                path = None
            if path is None or not path.is_file():
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    f"the profile names a missing skill {rel!r}",
                    {"reason": "profile_skill_missing", "skill": rel},
                )
            data = path.read_bytes()
            doc = read_doc(ctx.store, rel)[1]
            name = source.name
        else:
            slug = source.slug or source.name
            row = ctx.index.conn.execute(
                "SELECT path FROM docs WHERE slug = ? AND preset = 'skill' "
                "AND broken = 0 ORDER BY path LIMIT 1",
                (slug,),
            ).fetchone()
            if row is None:
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    f"the role names a missing skill note {slug!r}",
                    {"reason": "role_skill_missing", "skill": slug},
                )
            try:
                data, doc = read_doc(ctx.store, row[0])
            except LookupError:
                raise WriteRefused(
                    "NOT_FOUND",
                    f"the skill note {slug!r} vanished from the store",
                    {"reason": "role_skill_missing", "skill": slug},
                ) from None
            name = doc.fields.get("name")
            if not isinstance(name, str) or not name.strip():
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    f"skill {slug!r} declares no name",
                    {"reason": "skill_name_missing", "skill": slug},
                )
        try:
            text, digest = adapter_files.render_skill(name, data.decode("utf-8"))
        except (UnicodeDecodeError, ModelError) as error:
            message = error.message if isinstance(error, ModelError) else "it is not UTF-8"
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"skill {source.name!r} cannot be rendered: {message}",
                {"reason": "skill_render_invalid", "skill": source.name},
            ) from None
        description = doc.fields.get("description")
        found.append(
            (name, text, digest, description if isinstance(description, str) else "")
        )
    return found


def bot_agents_payload(
    ctx: Context,
    target: Any,
    role: Role,
    skill_entries: Sequence[tuple[str, str, str, str]],
) -> str:
    """The fixed managed AGENTS.md payload of a hosted bot workspace."""
    store_path = str(Path(ctx.store).resolve())
    before = [
        "# Context Rail bot workspace",
        "",
        f"You are bot `{target.seat}` with role `{role.name}` on `{target.anchor}`.",
        f"Your workspace root is this folder; the store is at `{store_path}`.",
        "The root CTO/master works at the project root, not in a bot folder.",
        "",
        "## Start",
        "- Run `rail start` for your bound task, state and next command.",
        "- Run `rail task` (or `rail task <item>`) for task context and the next command; do not guess task paths.",
        "",
        "## Task boundary",
        "- A Context Rail task is a store Item with a workflow, evidence and gates.",
        "- Harness checklists and todos are drafts, not Context Rail tasks; write a store task only for an existing Item.",
        "",
        "## Write protocol",
        "- `rail task start`, then `rail task submit --body-file <file>` and `rail task review --notes-file <file>`.",
        "- `rail task block --reason <text>`, `rail task note`, `rail pending`.",
        "- Never edit the store by hand or parse `rail.yaml`, `pack.yaml` or the charter; stay within your allowed scope.",
        "",
        "## Coordination",
        "- Durable requests go to the CTO/master with `rail task handoff` or `rail task block`.",
        "- Use harness native messaging for live coordination; never grant/revoke bots or change the pack.",
        "",
        "## Profile",
    ]
    after = ["", "## Skills"]
    # Leave room for a closing marker when a reader counts the whole block.
    max_lines = BOT_AGENTS_LINES - 1
    max_chars = BOT_AGENTS_CHARS - 40

    def compose(profile_lines: list[str], skill_lines: list[str]) -> str:
        lines = [*before, *profile_lines, *after, *skill_lines]
        return "\n".join(lines) + "\n"

    all_skills = [
        (
            f"- `skills/{name}/SKILL.md`"
            + (f" — {_clip(description, 120)}" if description else "")
        )
        for name, _text, _digest, description in skill_entries
    ]
    max_skills = max_lines - len(before) - len(after) - 1
    keep = max_skills
    while True:
        if keep >= len(all_skills):
            lines = list(all_skills)
        elif keep > 0:
            lines = [
                *all_skills[:keep],
                f"- … and {len(all_skills) - keep} more under `skills/`",
            ]
        else:
            lines = []
        probe = compose(["- none"], lines or ["- none"])
        if keep <= 0 or (
            len(probe.splitlines()) <= max_lines and len(probe) <= max_chars
        ):
            skill_lines = lines or ["- none"]
            break
        keep -= 1
    fixed_lines = len(before) + len(after) + len(skill_lines)
    profile_lines_max = max(max_lines - fixed_lines, 1)
    base = compose([], skill_lines)
    profile_limit = max(max_chars - len(base), 1)
    guide = role_guide_for(ctx, role.name, target.profile)
    profile = profile_rules(guide, profile_limit, max_lines=profile_lines_max)
    profile_lines = profile.splitlines() if profile else ["- none"]
    if len(profile_lines) > profile_lines_max:
        profile_lines = profile_lines[:profile_lines_max]
    text = compose(profile_lines, skill_lines)
    if len(text) > max_chars:
        profile_lines = profile_lines[:1]
        text = compose(profile_lines, skill_lines)
    return text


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
