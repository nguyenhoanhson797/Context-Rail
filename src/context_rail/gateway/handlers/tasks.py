"""The bot's daily read and the task facade over the generic verbs."""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
from typing import Any

from context_rail.context import claim, loops as loop_context
from context_rail.context import operating, recipes, surface
from context_rail.core.util import now_iso
from context_rail.gateway.gateway import Context
from context_rail.gateway.handlers import (
    candidates,
    checks as checks_handler,
    docs as docs_handler,
    results,
    reviews,
)
from context_rail.gateway.handlers.common import (
    checkout,
    read_doc,
    read_row_refusal,
    template_body,
)
from context_rail.gateway.handlers.workspace import task_context_view
from context_rail.gateway.human_gate import is_root_cto
from context_rail.gateway.role_guard import check_assignment
from context_rail.kernel import structure
from context_rail.kernel.lifecycle import category_of
from context_rail.model.candidate import CANDIDATE_KIND
from context_rail.model.primitives import FINISHED_CATEGORIES
from context_rail.model.roles import master_role, role_tools
from context_rail.runner import git
from context_rail.store import query
from context_rail.store.doc import etag
from context_rail.store.lock import store_lock
from context_rail.store.placement import (
    PlacementContext,
    PlacementError,
    PlacementRequest,
    expected_path,
)
from context_rail.store.write import WriteRefused, replay
from context_rail.store.write import commit as commit_records

__all__ = [
    "task",
    "task_assign",
    "task_block",
    "task_brief",
    "task_handoff",
    "task_note",
    "task_review",
    "task_start",
    "task_submit",
    "today",
]

_TASK_HEAD = 10
_TASK_CAP = 50
_DOCS_HEAD = 20


def today(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """The bot-scope delta: assigned tasks, queue order and open inbox pointers."""
    identity = ctx.identity
    if not ctx.role_mode or identity.kind != "seat" or identity.seat is None:
        raise WriteRefused(
            "PERMISSION_DENIED",
            "today is a bot read; open a bot session with "
            "`rail bot open <bot> --print-env`",
            {"reason": "session_required", "command": "rail bot open <bot> --print-env"},
        )
    limit = _limit(args.get("limit"), _TASK_HEAD, _TASK_CAP)
    rows = {row.slug: row for row in _item_rows(ctx)}
    held = structure.blocked(list(rows.values()))
    assigned = _assigned(ctx, identity.name)
    if identity.task is not None:
        assigned = [identity.task]
        claimable = list(assigned)
    else:
        unclaimed = claim.eligible_unclaimed(ctx, identity.seat, rows.values())
        claimable = list(dict.fromkeys([*assigned, *unclaimed]))
    rank = _queue_rank(ctx)
    ordered = sorted(
        (
            slug
            for slug in claimable
            if slug in rows and rows[slug].category not in FINISHED_CATEGORIES
        ),
        key=lambda slug: (0, rank[slug]) if slug in rank else (1, slug),
    )
    titles = recipes.item_titles(ctx.index)
    tasks = [
        _today_entry(
            ctx,
            rows[slug],
            held.get(slug),
            identity.name,
            titles.get(slug, slug),
        )
        for slug in ordered[:limit]
    ]
    handoffs, handoff_total = _open_inbox(ctx, identity.name, identity.task, limit)
    return {
        "tasks": tasks,
        "handoffs": handoffs,
        "omitted": {
            "tasks": max(len(ordered) - limit, 0),
            "handoffs": max(handoff_total - limit, 0),
        },
    }


def task(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """One task's delta: state, evidence, next command, context and pointers."""
    slug = _task_slug(ctx, args)
    row = _task_row(ctx, slug)
    refused = read_row_refusal(ctx, slug, path=row["path"], preset=row["preset"])
    if refused is not None:
        raise refused
    limit = _limit(args.get("limit"), _DOCS_HEAD, _DOCS_HEAD)
    held = structure.blocked(_item_rows(ctx))
    reason = held.get(slug)
    if reason is not None:
        reason = operating.held_reason(ctx, reason)
    card = _card(ctx, slug)
    evidence = card.get("proof") or {}
    brief = _task_docs(ctx, slug, "bot-brief", 1)
    return {
        "slug": slug,
        "title": row["title"] or slug,
        "status": row["status"],
        "state": _state(row["category"], held.get(slug)),
        "blocked": reason,
        "next": list(card.get("next") or ()),
        "evidence": evidence,
        "command": _next_command(ctx, slug, card.get("next") or ()),
        "brief": brief[0]["path"] if brief else None,
        "memory": [doc["path"] for doc in _task_docs(ctx, slug, "bot-memory", limit)],
        "handoffs": [
            _pointer(doc)
            for doc in _task_docs(ctx, slug, "bot-handoff", limit, open_only=True)
        ],
        "context": task_context_view(ctx, slug),
    }


def task_start(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Perform the first active-category move for the task."""
    slug = _task_slug(ctx, args)
    row = _task_row(ctx, slug)
    ctx.index.sync()
    data, doc = read_doc(ctx.store, row["path"])
    workflow = ctx.pack.workflow_for(doc.preset or "")
    current = category_of(ctx.pack, doc.status or "")
    if current == "active":
        return {
            "slug": slug,
            "status": doc.status,
            "from": doc.status,
            "to": None,
            "moved": False,
        }
    target = next(
        (
            status
            for status in workflow.transitions.get(doc.status or "", ())
            if category_of(ctx.pack, status) == "active"
        ),
        None,
    )
    if target is None:
        raise WriteRefused(
            "INVALID_STATE",
            f"task {slug!r} has no active move from {doc.status!r}",
            {"reason": "no_active_move", "slug": slug, "status": doc.status},
        )
    moved = docs_handler.move(
        ctx,
        {
            "slug": slug,
            "status": target,
            "expect": etag(data),
            "resolution": None,
            "confirm": None,
            "key": args.get("key"),
        },
        actor,
    )
    return {**moved, "moved": True, "from": doc.status, "to": target}


def task_block(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Move the task to its blocked status when it has one, and write a handoff."""
    slug = _task_slug(ctx, args)
    reason = _text(args.get("reason"), "reason")
    row = _task_row(ctx, slug)
    ctx.index.sync()
    data, doc = read_doc(ctx.store, row["path"])
    workflow = ctx.pack.workflow_for(doc.preset or "")
    target = next(
        (
            status
            for status in workflow.transitions.get(doc.status or "", ())
            if category_of(ctx.pack, status) == "blocked"
        ),
        None,
    )
    moved = None
    if target is not None:
        moved = docs_handler.move(
            ctx,
            {
                "slug": slug,
                "status": target,
                "expect": etag(data),
                "resolution": reason,
                "confirm": None,
                "key": args.get("key"),
            },
            actor,
        )
    handoff = None
    if _may_write_task_doc(ctx):
        handoff = docs_handler.add(
            ctx,
            {
                "preset": "bot-handoff",
                "title": f"Blocked: {slug}",
                "rel": [f"about={slug}"],
                "set": [],
                "body_file": None,
                "body_text": reason,
                "tag": [],
                "confirm": None,
                "key": _suffix_key(args.get("key"), "handoff"),
            },
            actor,
        )
    return {
        "slug": slug,
        "status": moved["status"] if moved is not None else doc.status,
        "moved": moved is not None,
        "handoff": handoff,
    }


def task_note(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Write one work-memory note about the task."""
    slug = _task_slug(ctx, args)
    _require_task_placement(ctx, "bot-memory")
    title = _text(args.get("title"), "title")
    text = _text(args.get("text"), "text")
    return docs_handler.add(
        ctx,
        {
            "preset": "bot-memory",
            "title": title,
            "rel": [f"about={slug}"],
            "set": [],
            "body_file": None,
            "body_text": text,
            "tag": [],
            "confirm": None,
            "key": args.get("key"),
        },
        actor,
    )


def task_brief(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Write or refresh the task brief for the master or the human."""
    _require_master(ctx)
    slug = _task_slug(ctx, args)
    _task_row(ctx, slug)
    _require_task_placement(ctx, "bot-brief")
    body = _body_argument(ctx, args, slug)
    existing = _task_docs(ctx, slug, "bot-brief", 1)
    if existing:
        doc = existing[0]
        ctx.index.sync()
        data, _ = read_doc(ctx.store, doc["path"])
        changed = docs_handler.update(
            ctx,
            {
                "slug": doc["slug"],
                "expect": etag(data),
                "set": [],
                "tag": [],
                "body_file": args.get("body_file"),
                "body_text": body,
                "confirm": None,
                "key": args.get("key"),
            },
            actor,
        )
        return {**changed, "brief": doc["slug"]}
    added = docs_handler.add(
        ctx,
        {
            "preset": "bot-brief",
            "title": f"{slug} brief",
            "rel": [f"about={slug}"],
            "set": [],
            "body_file": args.get("body_file"),
            "body_text": body,
            "tag": [],
            "confirm": None,
            "key": args.get("key"),
        },
        actor,
    )
    return {**added, "brief": added["slug"]}


def task_handoff(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Write a durable task handoff; ``reply`` closes the one it answers."""
    slug = _task_slug(ctx, args)
    _task_row(ctx, slug)
    _require_task_placement(ctx, "bot-handoff")
    text = _text(args.get("text"), "text")
    reply = _named(args.get("reply"))
    relations = [f"about={slug}"]
    if reply is not None:
        _check_task_reply(ctx, slug, reply)
        relations.append(f"resolves={reply}")
    title = text.strip().splitlines()[0].strip()[:80] or f"handoff on {slug}"
    return docs_handler.add(
        ctx,
        {
            "preset": "bot-handoff",
            "title": title,
            "rel": relations,
            "set": [],
            "body_file": None,
            "body_text": text,
            "tag": [],
            "confirm": None,
            "key": args.get("key"),
        },
        actor,
    )


def task_assign(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Assign the task to a live bot with the existing ``owned_by`` relation."""
    _require_master(ctx)
    slug = _task_slug(ctx, args)
    bot = _text(args.get("bot"), "bot")
    row = _task_row(ctx, slug)
    ctx.index.sync()
    if bot not in query.live_seats(ctx.index):
        raise WriteRefused(
            "NOT_FOUND",
            f"no live bot is named {bot!r}",
            {"reason": "seat_unknown", "seat": bot},
        )
    check_assignment(ctx, slug, bot)
    data, _ = read_doc(ctx.store, row["path"])
    linked = docs_handler.link(
        ctx,
        {
            "src": slug,
            "rel": "owned_by",
            "dst": bot,
            "expect": etag(data),
            "remove": False,
            "replace": False,
            "reason": None,
            "confirm": None,
            "key": args.get("key"),
        },
        actor,
    )
    return {**linked, "assigned_to": bot}


def task_submit(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Record the task's result, and its candidate too when one is missing."""
    slug = _task_slug(ctx, args)
    _task_row(ctx, slug)
    key = args.get("key")
    with store_lock(ctx.store):
        ctx.index.sync()
        saved = replay(ctx.store, key)
        if saved is not None:
            value = _replayed_submit(ctx, slug, saved)
        else:
            value = _submit_fresh(ctx, args, actor, slug, key)
    if not args.get("verify"):
        return value
    return {
        **value,
        "checks": checks_handler.verify_item(
            ctx,
            slug,
            worktree=args.get("worktree"),
            key=None if key is None else f"{key}:verify",
            actor=actor,
        ),
    }


def _submit_fresh(
    ctx: Context,
    args: dict[str, Any],
    actor: str,
    slug: str,
    key: str | None,
) -> dict[str, Any]:
    loop_context.check_submit_brief(ctx, slug)
    candidate_commit = None
    extra: list[dict[str, Any]] = []
    commit = args.get("commit")
    if commit is None:
        latest = query.latest_candidate(ctx.index, slug)
        if latest is not None:
            commit = latest["commit"]
    existing = _existing_candidate(ctx, slug, commit)
    if commit is not None and existing is None:
        _require_candidate(ctx)
        payload, _budgets, recorded = candidates._payload(
            ctx, {**args, "item": slug, "commit": commit}, actor
        )
        if recorded is not None:
            existing = _candidate_for_commit(ctx, slug, recorded.get("commit"))
        else:
            assert payload is not None
            candidate_commit = payload["commit"]
            extra.append(
                {"kind": CANDIDATE_KIND, "about": [slug], "data": payload}
            )
    result_args = {
        **args,
        "item": slug,
        "commit": None if candidate_commit is not None else commit,
    }
    request, _ = results._prepare(
        ctx, result_args, actor, resolved_candidate=candidate_commit
    )
    committed = commit_records(
        ctx.store,
        ctx.manifest,
        [],
        request,
        actor=actor,
        key=key,
        index=ctx.index,
        extra_records=extra,
    )
    stored = query.result_by_record(ctx.index, committed["record"])
    if stored is None:
        raise WriteRefused(
            "INTEGRATION_FAILURE",
            "the result was written but is not in the index yet",
            {"record": committed["record"]},
        )
    candidate_row = (
        existing
        if existing is not None
        else _candidate_for_commit(ctx, slug, candidate_commit)
    )
    return {
        "result": results._receipt(stored, replayed=False),
        "candidate": None
        if candidate_row is None
        else candidates._value(ctx, candidate_row, replayed=False),
        "replayed": False,
    }


def task_review(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Record the reviewer's verdict through the existing review machinery."""
    slug = _task_slug(ctx, args)
    _task_row(ctx, slug)
    return reviews.record_review(ctx, {**args, "item": slug}, actor)


def _replayed_submit(
    ctx: Context, slug: str, saved: dict[str, Any]
) -> dict[str, Any]:
    stored = query.result_by_record(ctx.index, saved.get("record") or "")
    if stored is None:
        return {"result": saved, "candidate": None, "replayed": True}
    payload = stored.get("data") or {}
    candidate_row = _candidate_for_commit(ctx, slug, payload.get("candidate_commit"))
    return {
        "result": results._receipt(stored, replayed=True),
        "candidate": None
        if candidate_row is None
        else candidates._value(ctx, candidate_row, replayed=True),
        "replayed": True,
    }


def _existing_candidate(
    ctx: Context, slug: str, commit: Any
) -> dict[str, Any] | None:
    if not isinstance(commit, str) or not commit.strip():
        return None
    root, _git_dir = checkout(ctx, action="recording a candidate")
    sha = git.resolve_commit(root, commit.strip())
    if sha is None:
        return None
    return _candidate_for_commit(ctx, slug, sha)


def _candidate_for_commit(
    ctx: Context, slug: str, commit: Any
) -> dict[str, Any] | None:
    if not isinstance(commit, str) or not commit:
        return None
    return query.candidate_for_commit(ctx.index, slug, commit)


def _require_candidate(ctx: Context) -> None:
    identity = ctx.identity
    if identity.human or is_root_cto(ctx):
        return
    if identity.role is None or "candidate" not in role_tools(identity.role):
        raise WriteRefused(
            "PERMISSION_DENIED",
            "this bot may not record a candidate",
            {"reason": "method_not_in_role", "tool": "candidate"},
        )


def _today_entry(
    ctx: Context,
    row: structure.ItemRow,
    held: str | None,
    bot: str,
    title: str,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "slug": row.slug,
        "title": title,
        "status": row.status,
        "state": _state(row.category, held),
        "spawn": f"rail bot open {bot} --task {row.slug} --print-env",
        "stale": _stale(ctx, row.slug),
    }
    if ctx.pack.version >= 3:
        detail = loop_context.task_step(ctx, row.slug)
        entry["loop"] = None if detail is None else detail["loop"]
        entry["recipe"] = None if detail is None else detail["recipe"]
        entry["step"] = None if detail is None else detail["step"]
    return entry


def _state(category: str | None, held: str | None) -> str:
    if category in FINISHED_CATEGORIES:
        return category or "done"
    if category == "blocked" or held == "status":
        return "blocked"
    if held is not None:
        return "blocked" if held == "cycle" else "waiting"
    if category == "not_started":
        return "new"
    return "ready"


def _item_rows(ctx: Context) -> list[structure.ItemRow]:
    return recipes.item_rows(ctx.index, ctx.pack, reach=ctx.reach)


def _assigned(ctx: Context, bot: str) -> list[str]:
    rows = ctx.index.conn.execute(
        "SELECT src FROM relations WHERE dst = ? AND rel = 'owned_by' ORDER BY rowid",
        (bot,),
    ).fetchall()
    return list(dict.fromkeys(row[0] for row in rows))


def _queue_rank(ctx: Context) -> dict[str, int]:
    if getattr(ctx.model, "operating", None) is None:
        return {}
    try:
        view = operating.resolve_queue(ctx, ctx.model, ctx.actor)
    except operating.OperatingError as error:
        raise WriteRefused(error.code, error.message, error.details) from None
    return {item.slug: position for position, item in enumerate(view.items)}


def _open_inbox(
    ctx: Context, bot: str, current_task: str | None, limit: int
) -> tuple[list[dict[str, Any]], int]:
    query_text = (
        "SELECT d.slug, d.title, d.path FROM docs d "
        "JOIN fields f ON f.path = d.path AND f.key = 'bot' "
        "WHERE d.preset = 'bot-handoff' AND d.broken = 0 "
        "AND f.value_json = ? "
        "AND NOT EXISTS (SELECT 1 FROM relations r "
        "WHERE r.rel = 'resolves' AND r.dst = d.slug)"
    )
    params: list[Any] = [json.dumps(bot)]
    if current_task is not None:
        query_text += (
            " AND NOT EXISTS (SELECT 1 FROM relations a "
            "WHERE a.src_path = d.path AND a.rel = 'about' AND a.dst = ?)"
        )
        params.append(current_task)
    query_text += " ORDER BY d.updated DESC, d.slug"
    rows = ctx.index.conn.execute(query_text, params).fetchall()
    found = [
        {"slug": slug, "title": title or slug, "path": path}
        for slug, title, path in rows
        if read_row_refusal(ctx, slug, path=path, preset="bot-handoff") is None
    ]
    return found[:limit], len(found)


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


def _pointer(doc: dict[str, Any]) -> dict[str, Any]:
    return {"slug": doc["slug"], "title": doc["title"], "path": doc["path"]}


def _check_task_reply(ctx: Context, task: str, reply: str) -> None:
    row = ctx.index.conn.execute(
        "SELECT d.path, d.preset FROM docs d WHERE d.slug = ? ORDER BY d.path LIMIT 1",
        (reply,),
    ).fetchone()
    if row is None or row[1] != "bot-handoff":
        raise WriteRefused(
            "NOT_FOUND",
            f"no open task handoff {reply!r} on {task!r}",
            {"reason": "reply_unknown", "slug": reply, "task": task},
        )
    about = ctx.index.conn.execute(
        "SELECT 1 FROM relations WHERE src_path = ? AND rel = 'about' AND dst = ?",
        (row[0], task),
    ).fetchone()
    if about is None:
        raise WriteRefused(
            "NOT_FOUND",
            f"no open task handoff {reply!r} on {task!r}",
            {"reason": "reply_unknown", "slug": reply, "task": task},
        )
    resolved = ctx.index.conn.execute(
        "SELECT 1 FROM relations WHERE rel = 'resolves' AND dst = ?", (reply,)
    ).fetchone()
    if resolved is not None:
        raise WriteRefused(
            "CONFLICT",
            f"handoff {reply!r} is already answered",
            {"reason": "handoff_already_resolved", "slug": reply, "task": task},
        )


def _stale(ctx: Context, task: str) -> bool:
    """Whether the task folder predates the model that would render it."""
    if ctx.identity.seat is None or ctx.identity.seat.workspace == "none":
        return False
    template = ctx.manifest.task_placement.get("bot-brief")
    if template is None:
        return False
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
    except PlacementError:
        return False
    folder = ctx.store / PurePosixPath(brief).parent
    if not folder.is_dir():
        return False
    newest = _newest_mtime(folder)
    if newest is None:
        return False
    model = max(
        (
            path.stat().st_mtime
            for path in (
                ctx.store / "rail.yaml",
                ctx.store / "packs" / ctx.pack.name / "pack.yaml",
            )
            if path.is_file()
        ),
        default=None,
    )
    return model is not None and newest < model


def _newest_mtime(folder: Path) -> float | None:
    times = [path.stat().st_mtime for path in folder.rglob("*") if path.is_file()]
    return max(times, default=None)


def _task_slug(ctx: Context, args: dict[str, Any]) -> str:
    raw = args.get("item")
    if not isinstance(raw, str) or not raw.strip():
        raw = ctx.identity.task
    if not isinstance(raw, str) or not raw.strip():
        raise WriteRefused(
            "VALIDATION_FAILED",
            "a task command needs an item or a task-bound session",
            {"reason": "task_required", "command": "rail task <item>"},
        )
    return raw.strip()


def _task_row(ctx: Context, slug: str) -> dict[str, Any]:
    rows = ctx.index.conn.execute(
        "SELECT path, preset, title, status, category FROM docs "
        "WHERE slug = ? AND primitive = 'item' AND broken = 0 ORDER BY path",
        (slug,),
    ).fetchall()
    if not rows:
        raise WriteRefused(
            "NOT_FOUND", f"no task is named {slug!r}", {"reason": "task_unknown", "task": slug}
        )
    if len(rows) > 1:
        raise WriteRefused(
            "CONFLICT",
            f"the slug {slug!r} matches more than one task",
            {"reason": "task_ambiguous", "task": slug},
        )
    path, preset, title, status, category = rows[0]
    return {
        "slug": slug,
        "path": path,
        "preset": preset,
        "title": title,
        "status": status,
        "category": category,
    }


def _card(ctx: Context, slug: str) -> dict[str, Any]:
    try:
        return surface.card(ctx, slug)
    except surface.SurfaceError as error:
        raise WriteRefused(error.code, error.message, error.details) from None


def _next_command(ctx: Context, slug: str, next_states: Any) -> str:
    states = list(next_states)
    if not states:
        return f"rail read show {slug}"
    if category_of(ctx.pack, states[0]) == "active":
        return f"rail task start {slug}"
    return f"rail change move {slug} {states[0]} --expect <etag>"


def _body_argument(ctx: Context, args: dict[str, Any], slug: str) -> str | None:
    if args.get("body_file") is not None:
        return None
    text = args.get("text")
    if isinstance(text, str) and text.strip():
        return text.replace("\r\n", "\n")
    preset = ctx.pack.presets.get("bot-brief")
    if preset is None:
        return f"# {slug} brief\n"
    try:
        return template_body(ctx.store, ctx.pack, preset, slug)
    except WriteRefused:
        return f"# {slug} brief\n"


def _may_write_task_doc(ctx: Context) -> bool:
    if ctx.manifest.task_placement.get("bot-handoff") is None:
        return False
    identity = ctx.identity
    if identity.human or is_root_cto(ctx):
        return True
    if identity.kind != "seat" or identity.role is None or identity.seat is None:
        return False
    master = master_role(ctx.pack.operating.roles)
    if master is not None and identity.role.name == master.name:
        return True
    return identity.role.workspace == "write" and identity.seat.workspace in (
        "external",
        "hosted",
    )


def _require_task_placement(ctx: Context, preset: str) -> None:
    if ctx.manifest.task_placement.get(preset) is None:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"this pack does not place {preset!r} in a task workspace",
            {"reason": "task_workspace_missing", "preset": preset},
        )


def _require_master(ctx: Context) -> None:
    identity = ctx.identity
    if identity.human or is_root_cto(ctx):
        return
    master = master_role(ctx.pack.operating.roles)
    if (
        identity.kind != "seat"
        or identity.role is None
        or master is None
        or identity.role.name != master.name
    ):
        raise WriteRefused(
            "PERMISSION_DENIED",
            "only the master or the human may do this task operation",
            {"reason": "master_required"},
        )


def _suffix_key(key: Any, suffix: str) -> str | None:
    return None if key is None else f"{key}:{suffix}"


def _limit(value: Any, default: int, cap: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise WriteRefused(
            "VALIDATION_FAILED", "limit must be a positive whole number", {"param": "limit"}
        )
    return min(value, cap)


def _text(value: Any, key: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise WriteRefused(
            "VALIDATION_FAILED", f"{key} must be non-empty text", {"reason": f"{key}_invalid"}
        )
    return value.strip()


def _named(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None
