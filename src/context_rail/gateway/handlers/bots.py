"""Bot commands: which bots hold which roles, and granting a new one.

The seat vocabulary is engine-internal; every word a caller reads says bot.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from context_rail.context import claim, recipes
from context_rail.context.reach import ReachError, resolve_reach
from context_rail.context.role_brief import effective_skill_pins
from context_rail.core.locate import MARKER_NAME
from context_rail.core.util import now_iso
from context_rail.gateway.gateway import Context
from context_rail.gateway.handlers import adapters as adapters_handler
from context_rail.gateway.handlers import docs as docs_handler
from context_rail.gateway.handlers.common import (
    compose_doc,
    prepare_document_fields,
    profile_document,
    read_doc,
    read_refusal,
    read_row_refusal,
    skill_pin_for_effective,
    template_body,
    validate_actor_write,
)
from context_rail.gateway.handlers.views import show as show_document
from context_rail.gateway.handlers.workspace import (
    bot_folder_rel,
    is_master_role,
    render_targets,
    root_workspace,
    task_folder_rel,
)
from context_rail.gateway.human_gate import is_root_cto, warn_human_only
from context_rail.gateway.role_guard import scoped_document, tools_for_target
from context_rail.gateway.tools import listed_names, reserved_bot_names
from context_rail.kernel.seats import fold
from context_rail.model.cto import PROFILE_SCHEMA
from context_rail.model.errors import ModelError
from context_rail.model.roles import (
    check_profile_narrows,
    grant_modes,
    has_workspace,
    is_name,
    master_role,
    Role,
)
from context_rail.model.seats import GRANT_KINDS, HUMAN, SEAT_GRANTED, SEAT_KINDS, SEAT_REVOKED
from context_rail.store import adapters as adapter_files
from context_rail.store import query
from context_rail.store.location import local_dir
from context_rail.store.lock import store_lock
from context_rail.store.placement import (
    PlacementContext,
    PlacementError,
    PlacementRequest,
    expected_path,
)
from context_rail.store.sessions import (
    SESSIONS_DIR,
    close_all_sessions,
    close_sessions,
    drop_expired_sessions,
    iter_sessions,
    open_session,
    session_by_id,
)
from context_rail.store.write import ABSENT, Op, WriteRefused, commit, replay

_PROJECT = "project"
_SKILL_PRESET = "skill"
_MAX_TTL_HOURS = 168
_DEFAULT_TTL_HOURS = 12
_QUEUE_HEAD = 5
_ITEM_HEAD = 20
_BRIEF_SUMMARY = 800
_PACKET_POINTERS = 10

__all__ = [
    "bot_close",
    "bot_grant",
    "bot_handoff",
    "bot_journal_add",
    "bot_journal_show",
    "bot_list",
    "bot_open",
    "bot_packet",
    "bot_render",
    "bot_revoke",
    "bot_show",
    "bot_whoami",
]


def bot_list(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """The live bots; ``all`` lists every grant and marks which one is live."""
    if not ctx.role_mode:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "this pack declares no roles; bot commands need a pack with roles",
            {"reason": "no_roles", "command": "rail pack use <pack>"},
        )
    events = query.seat_events(ctx.index)
    live = fold(events)
    rows: list[dict[str, Any]] = []
    if args.get("all"):
        for event in events:
            if event.kind not in GRANT_KINDS:
                continue
            current = live.get(event.seat)
            is_live = current is not None and (
                current.role,
                current.anchor,
                current.profile,
                current.granted_by,
                current.granted_at,
            ) == (event.role, event.anchor, event.profile, event.by, event.at)
            rows.append(
                _row(
                    event.seat,
                    event.role,
                    event.anchor,
                    event.profile,
                    event.by,
                    is_live,
                )
            )
    else:
        for seat in sorted(
            live.values(), key=lambda item: (item.granted_at, item.seat)
        ):
            rows.append(
                _row(
                    seat.seat,
                    seat.role,
                    seat.anchor,
                    seat.profile,
                    seat.granted_by,
                    True,
                )
            )
    return {"seats": rows, "role_mode": True}


def bot_grant(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Grant a bot a role on an anchor the granter can write.

    Re-checks the live names and the granter's liveness inside the store lock so
    two grants of one name cannot both win.
    """
    if not ctx.role_mode:
        raise WriteRefused(
            "INVALID_STATE",
            "this pack declares no roles; grant bots only in a store with roles",
            {"reason": "no_roles", "command": "rail pack use <pack>"},
        )
    identity = ctx.identity
    seat = _text(args.get("bot"), "bot")
    role_name = _text(args.get("role"), "role")
    anchor = _text(args.get("anchor") or _PROJECT, "anchor")
    profile_name = _named(args.get("profile"))
    role = ctx.pack.operating.roles.get(role_name)
    if role is None:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"unknown role {role_name!r}",
            {
                "reason": "role_unknown",
                "role": role_name,
                "roles": sorted(ctx.pack.operating.roles),
            },
        )
    if "bot-profile" not in ctx.pack.presets:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "this pack declares no bot-profile preset; a bot-adopting pack "
            "declares the four bot-document presets and their placements",
            {"reason": "bot_presets_missing", "preset": "bot-profile"},
        )
    mode = _grant_mode(args.get("workspace"), role)
    _check_granter(ctx, role_name)
    _check_name(seat)
    _check_anchor(ctx, role, anchor)
    if identity.kind != "human" and role.human:
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"role {role_name!r} is a human-only role and may only be held by "
            "a verified human",
            {"reason": "human_role_requires_human", "role": role_name},
        )
    if not _inside_write_reach(ctx, anchor):
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"{anchor!r} is outside the granter's write reach",
            {"reason": "anchor_out_of_reach", "anchor": anchor},
        )
    if profile_name is not None:
        _rel, _etag, profile = profile_document(ctx, profile_name)
        reason = check_profile_narrows(role, profile)
        if reason is not None:
            raise WriteRefused(
                "VALIDATION_FAILED",
                reason,
                {"reason": "profile_widens_role", "profile": profile_name},
            )
    missing = _missing_skills(ctx, role)
    if missing:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "role skill note(s) missing: " + ", ".join(missing),
            {"reason": "role_skill_missing", "skills": missing},
        )
    record = {
        "kind": SEAT_GRANTED,
        "about": [] if anchor == _PROJECT else [anchor],
        "data": {
            "schema": 1,
            "seat": seat,
            "role": role_name,
            "anchor": anchor,
            "profile": profile_name,
            "granted_by": identity.name,
            "workspace": mode,
            **({"attestation": ctx.attestation} if ctx.attestation is not None else {}),
        },
    }
    with store_lock(ctx.store):
        ctx.index.sync()
        if replay(ctx.store, args.get("key")) is not None:
            replayed: dict[str, Any] = {
                "seat": seat,
                "role": role_name,
                "anchor": anchor,
                "profile": profile_name,
                "granted_by": identity.name,
                "workspace": mode,
                "live": True,
                "replayed": True,
            }
            if ctx.attestation is not None:
                replayed["attestation"] = ctx.attestation
            return replayed
        live = query.live_seats(ctx.index)
        if seat in live:
            raise WriteRefused(
                "CONFLICT",
                f"bot {seat!r} is already live",
                {"reason": "seat_name_taken", "seat": seat},
            )
        if identity.kind == "seat" and identity.name not in live:
            raise WriteRefused(
                "PERMISSION_DENIED",
                f"bot {identity.name!r} is no longer live",
                {"reason": "granter_not_live", "seat": identity.name},
            )
        _check_master_order(ctx, identity, live)
        actor_rel, op = _seed_profile(ctx, seat, role, mode)
        commit(
            ctx.store,
            ctx.manifest,
            [] if op is None else [op],
            record,
            actor=identity.name,
            key=args.get("key"),
            index=ctx.index,
            reserved_kinds=frozenset(SEAT_KINDS),
        )
    value: dict[str, Any] = {
        "seat": seat,
        "role": role_name,
        "anchor": anchor,
        "profile": profile_name,
        "profile_actor": actor_rel,
        "granted_by": identity.name,
        "workspace": mode,
        "live": True,
    }
    if ctx.attestation is not None:
        value["attestation"] = ctx.attestation
    return value


def _seed_profile(
    ctx: Context, seat: str, role: Role, mode: str
) -> tuple[str | None, Op | None]:
    """The bot's profile actor document, seeded from the preset's template.

    The master role works at the project root and has no bot folder or profile
    actor. Every other bot's profile is placed in every grant mode: its
    ``skills`` list carries the role's declared skill notes only when the grant
    has a workspace; a ``none`` grant is identity only. An existing profile is
    the bot's identity and is never overwritten by a later grant.
    """
    if is_master_role(ctx, role.name):
        return None, None
    preset = ctx.pack.presets.get("bot-profile")
    if preset is None:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "this pack declares no bot-profile preset",
            {"reason": "bot_presets_missing", "preset": "bot-profile"},
        )
    fields = prepare_document_fields(preset, _profile_fields(ctx, role, mode, seat))
    fields.setdefault("version", 1)
    body = template_body(ctx.store, ctx.pack, preset, seat)
    validate_actor_write(ctx, "bot-profile", fields, body)
    stamp = now_iso()
    try:
        rel = expected_path(
            PlacementContext(
                manifest=ctx.manifest,
                pack=ctx.pack,
                index=ctx.index,
            ),
            PlacementRequest(
                primitive="actor",
                preset="bot-profile",
                slug=seat,
                created=stamp,
                fields=fields,
            ),
            allow_existing=True,
        )
    except PlacementError as error:
        raise WriteRefused(error.write_code, error.message, error.details) from None
    if (ctx.store / rel).exists():
        return rel, None
    front: dict[str, Any] = {
        "primitive": "actor",
        "preset": "bot-profile",
        "title": seat,
        "tags": list(preset.tags),
        "created": stamp,
        "updated": stamp,
        **fields,
    }
    return rel, Op(rel, compose_doc(front, body), ABSENT)


def _profile_fields(
    ctx: Context, role: Role, mode: str, seat: str
) -> dict[str, Any]:
    return {
        "bot": seat,
        "schema": PROFILE_SCHEMA,
        "version": 1,
        "budget": {"max_chars": role.sees.chars, "max_docs": role.sees.docs},
        "skills": _profile_skills(ctx, role) if mode != "none" else [],
        "budgets": dict.fromkeys(("attempts", "seconds", "tokens", "credits")),
    }


def _profile_skills(ctx: Context, role: Role) -> list[str]:
    paths: list[str] = []
    for slug in role.skills:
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
        paths.append(row[0])
    return paths


def bot_revoke(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Revoke a live bot; every bot it granted stops living in the fold.

    Only the human or an ancestor in the target's grant lineage may revoke, and
    no bot may revoke itself. The check runs again inside the store lock.
    """
    if not ctx.role_mode:
        raise WriteRefused(
            "INVALID_STATE",
            "this pack declares no roles; revoke bots only in a store with roles",
            {"reason": "no_roles", "command": "rail pack use <pack>"},
        )
    identity = ctx.identity
    seat = _text(args.get("bot"), "bot")
    with store_lock(ctx.store):
        ctx.index.sync()
        live = query.live_seats(ctx.index)
        target = live.get(seat)
        if target is None:
            raise WriteRefused(
                "NOT_FOUND",
                f"no live bot {seat!r}",
                {"reason": "seat_unknown", "seat": seat, "live": sorted(live)},
            )
        _check_revoker(identity, seat, live)
        record = {
            "kind": SEAT_REVOKED,
            "about": [] if target.anchor == _PROJECT else [target.anchor],
            "data": {
                "schema": 1,
                "seat": seat,
                "revoked_by": identity.name,
            },
        }
        commit(
            ctx.store,
            ctx.manifest,
            [],
            record,
            actor=identity.name,
            key=args.get("key"),
            index=ctx.index,
            reserved_kinds=frozenset(SEAT_KINDS),
        )
    closed = close_sessions(ctx.store, seat=seat)
    return {"seat": seat, "revoked_by": identity.name, "live": False, "closed": closed}


def _check_revoker(
    identity: Any, seat: str, live: dict[str, Any]
) -> None:
    if identity.kind == "human":
        return
    if identity.kind != "seat" or identity.name == seat:
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"bot {identity.name!r} may not revoke {seat!r}",
            {"reason": "revoke_denied", "seat": seat},
        )
    if _is_ancestor(identity.name, seat, live):
        return
    raise WriteRefused(
        "PERMISSION_DENIED",
        f"bot {identity.name!r} may not revoke {seat!r}",
        {"reason": "revoke_denied", "seat": seat},
    )


def bot_open(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Open a session for a live bot the caller may act through.

    The token is present only with ``print_env``; a tool puts it in
    ``RAIL_SESSION`` for the process that should act as the bot.
    """
    if not ctx.role_mode:
        raise WriteRefused(
            "INVALID_STATE",
            "this pack declares no roles; open sessions only in a store with roles",
            {"reason": "no_roles", "command": "rail pack use <pack>"},
        )
    identity = ctx.identity
    drop_expired_sessions(ctx.store)
    seat = _text(args.get("bot"), "bot")
    task = _named(args.get("task"))
    pointer = _named(args.get("workspace_path"))
    hours = _ttl_hours(args.get("ttl_hours"))
    live = query.live_seats(ctx.index)
    target = live.get(seat)
    if target is None:
        raise WriteRefused(
            "NOT_FOUND",
            f"no live bot {seat!r}",
            {"reason": "seat_unknown", "seat": seat, "live": sorted(live)},
        )
    _check_opener(ctx, identity, seat, target, live)
    _check_pointer(target, task, pointer)
    master = is_master_role(ctx, target.role)
    if task is None:
        token, session = open_session(
            ctx.store,
            seat,
            role=target.role,
            anchor=target.anchor,
            profile=target.profile,
            granted_by=target.granted_by,
            pointer=pointer,
            ttl_s=hours * 3600,
        )
    else:
        with store_lock(ctx.store):
            drop_expired_sessions(ctx.store)
            _check_task_open(ctx, target, task)
            if target.workspace != "none" and not master:
                _ensure_task_dir(ctx, task)
            token, session = open_session(
                ctx.store,
                seat,
                role=target.role,
                anchor=target.anchor,
                profile=target.profile,
                granted_by=target.granted_by,
                task=task,
                pointer=pointer,
                ttl_s=hours * 3600,
            )
    rendered: dict[str, Any] | None = None
    if task is not None and target.workspace == "hosted" and not master:
        role = _role_for(ctx, target)
        try:
            rendered = _render_hosted(
                ctx, target, role, [task], force=False, key=None
            )
        except Exception:
            close_sessions(ctx.store, session_id=session.id)
            raise
    expires = (
        None
        if session.expires is None
        else datetime.fromtimestamp(session.expires, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    )
    value: dict[str, Any] = {
        "seat": seat,
        "task": task,
        "expires": expires,
        "workspace_root": _workspace_root(ctx, target, task, pointer),
    }
    if rendered is not None:
        value["rendered"] = rendered
    if args.get("print_env"):
        value["token"] = token
        value["marker"] = {
            "schema": 1,
            "store": str(ctx.store.resolve()),
            "session": token,
        }
        value["note"] = (
            "write the marker as .rail-workspace.json in the workspace root and "
            "put the token in RAIL_SESSION for the process that should act as "
            "the bot; never paste it into a conversation"
        )
    return value


def bot_render(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """(Re)render a hosted bot's skill copies and every open task workspace."""
    if not ctx.role_mode:
        raise WriteRefused(
            "INVALID_STATE",
            "this pack declares no roles; render bot workspaces only in a store with roles",
            {"reason": "no_roles", "command": "rail pack use <pack>"},
        )
    identity = ctx.identity
    seat = _text(args.get("bot"), "bot")
    live = query.live_seats(ctx.index)
    target = live.get(seat)
    if target is None:
        raise WriteRefused(
            "NOT_FOUND",
            f"no live bot {seat!r}",
            {"reason": "seat_unknown", "seat": seat, "live": sorted(live)},
        )
    _check_renderer(ctx, identity, seat)
    if is_master_role(ctx, target.role):
        raise WriteRefused(
            "VALIDATION_FAILED",
            "the root CTO/master works at the project root; refresh root "
            "AGENTS.md and .agents/skills with `rail ops adapters sync`",
            {
                "reason": "root_workspace_not_rendered",
                "seat": seat,
                "hint": "rail ops adapters sync",
            },
        )
    force = args.get("force") is True
    if force and identity.kind != "human" and ctx.attestation is None:
        if is_root_cto(ctx):
            warn_human_only(ctx, "bot render", reason="force_human_only")
        else:
            raise WriteRefused(
                "PERMISSION_DENIED",
                "only the human may force a rendered rewrite",
                {"reason": "force_human_only", "seat": seat},
            )
    if target.workspace != "hosted":
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"bot {seat!r} has workspace {target.workspace!r}; only a hosted bot "
            "renders a workspace",
            {
                "reason": "bot_render_unavailable",
                "seat": seat,
                "workspace": target.workspace,
            },
        )
    role = _role_for(ctx, target)
    tasks = [entry["task"] for entry in _task_sessions(ctx.store, seat)]
    rendered = _render_hosted(ctx, target, role, tasks, force=force, key=args.get("key"))
    value = {"seat": seat, "workspace": "hosted", **rendered}
    if ctx.attestation is not None:
        value["attestation"] = ctx.attestation
    return value


def _check_renderer(ctx: Context, identity: Any, seat: str) -> None:
    """A hosted bot renders itself; the master and the human render any bot."""
    if identity.kind == "human" or ctx.attestation is not None or identity.name == seat:
        return
    master = master_role(ctx.pack.operating.roles)
    if (
        identity.kind == "seat"
        and identity.role is not None
        and master is not None
        and identity.role.name == master.name
    ):
        return
    raise WriteRefused(
        "PERMISSION_DENIED",
        f"bot {identity.name!r} may not render {seat!r}",
        {"reason": "render_denied", "seat": seat},
    )


def bot_close(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Close a bot's sessions, or every known bot's sessions with ``all``."""
    if not ctx.role_mode:
        raise WriteRefused(
            "INVALID_STATE",
            "this pack declares no roles; close sessions only in a store with roles",
            {"reason": "no_roles", "command": "rail pack use <pack>"},
        )
    identity = ctx.identity
    attested = ctx.attestation is not None
    if args.get("all") is True:
        if identity.kind != "human" and not attested:
            if is_root_cto(ctx):
                warn_human_only(ctx, "bot close", reason="human_channel_required")
            else:
                raise WriteRefused(
                    "PERMISSION_DENIED",
                    "only the human may close every session",
                    {"reason": "close_denied"},
                )
        value: dict[str, Any] = {"all": True, "closed": close_all_sessions(ctx.store)}
        if attested:
            value["attestation"] = ctx.attestation
        return value
    seat = _named(args.get("bot"))
    if seat is None:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "bot close needs a bot or --all",
            {"reason": "seat_required"},
        )
    task = _named(args.get("task"))
    live = query.live_seats(ctx.index)
    if seat not in live:
        raise WriteRefused(
            "NOT_FOUND",
            f"no live bot {seat!r}",
            {"reason": "seat_unknown", "seat": seat, "live": sorted(live)},
        )
    if identity.kind != "human" and not attested and identity.name != seat:
        if identity.kind != "seat" or not _is_ancestor(identity.name, seat, live):
            raise WriteRefused(
                "PERMISSION_DENIED",
                f"bot {identity.name!r} may not close {seat!r}",
                {"reason": "close_denied", "seat": seat},
            )
    if task is not None:
        _check_task_closer(ctx, identity, seat)
        closed = close_sessions(ctx.store, seat=seat, task=task)
        if closed == 0:
            raise WriteRefused(
                "NOT_FOUND",
                f"no live task session for bot {seat!r} on task {task!r}",
                {"reason": "task_session_missing", "seat": seat, "task": task},
            )
        return {"seat": seat, "task": task, "closed": closed}
    return {"seat": seat, "closed": close_sessions(ctx.store, seat=seat)}


def _check_task_closer(ctx: Context, identity: Any, seat: str) -> None:
    """A task session closes for its own bot, a master or the human."""
    if identity.kind == "human" or ctx.attestation is not None or identity.name == seat:
        return
    master = master_role(ctx.pack.operating.roles)
    if (
        identity.kind == "seat"
        and identity.role is not None
        and master is not None
        and identity.role.name == master.name
    ):
        return
    raise WriteRefused(
        "PERMISSION_DENIED",
        f"bot {identity.name!r} may not close task sessions of {seat!r}",
        {"reason": "close_denied", "seat": seat},
    )


def bot_whoami(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """The resolved identity a harness may print: bot, task, mode and pointer."""
    identity = ctx.identity
    seat = identity.seat
    if seat is None or identity.kind != "seat":
        return {
            "kind": identity.kind,
            "name": identity.name,
            "store": str(ctx.store.resolve()),
        }
    session = (
        session_by_id(ctx.store, identity.session)
        if identity.session is not None
        else None
    )
    return {
        "kind": "seat",
        "bot": seat.seat,
        "role": seat.role,
        "anchor": seat.anchor,
        "task": identity.task,
        "workspace": seat.workspace,
        "pointer": None if session is None else session.pointer,
        "store": str(ctx.store.resolve()),
        "expires": None if session is None else _iso(session.expires),
    }


def bot_journal_add(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Write one cross-task journal note into the caller bot's own folder."""
    _check_journal_writer(ctx)
    if "bot-memory" not in ctx.pack.presets:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "this pack declares no bot-memory preset",
            {"reason": "bot_presets_missing", "preset": "bot-memory"},
        )
    title = _text(args.get("title"), "title")
    text = _named(args.get("text"))
    return docs_handler.add(
        ctx,
        {
            "preset": "bot-memory",
            "title": title,
            "rel": [],
            "set": [f"bot={ctx.identity.name}"],
            "body_file": None,
            "body_text": text,
            "tag": [],
            "key": args.get("key"),
            "confirm": None,
        },
        actor,
    )


def bot_journal_show(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """One journal entry, or the caller bot's journal list."""
    owner = _journal_owner(ctx)
    slug = _named(args.get("slug"))
    if slug is not None:
        row = ctx.index.conn.execute(
            "SELECT path, preset FROM docs WHERE slug = ? AND preset = 'bot-memory' "
            "ORDER BY path LIMIT 1",
            (slug,),
        ).fetchone()
        if row is None:
            raise WriteRefused(
                "NOT_FOUND",
                f"no journal entry {slug!r} for bot {owner!r}",
                {"reason": "journal_unknown", "slug": slug, "bot": owner},
            )
        scope = scoped_document(ctx, path=row[0], preset=row[1])
        if (
            scope is None
            or scope.kind != "bot"
            or scope.bot != owner
            or row[1] != "bot-memory"
        ):
            raise WriteRefused(
                "NOT_FOUND",
                f"no journal entry {slug!r} for bot {owner!r}",
                {"reason": "journal_unknown", "slug": slug, "bot": owner},
            )
        return show_document(
            ctx,
            {"slug": slug, "path": row[0], "body_chars": args.get("body_chars") or 4000},
            actor,
        )
    limit = args.get("limit")
    if limit is None:
        limit = _ITEM_HEAD
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise WriteRefused(
            "VALIDATION_FAILED", "limit must be a positive whole number", {"param": "limit"}
        )
    limit = min(limit, _ITEM_HEAD)
    rows = ctx.index.conn.execute(
        "SELECT d.slug, d.title, d.updated, d.path, d.preset FROM docs d "
        "JOIN fields f ON f.path = d.path AND f.key = 'bot' "
        "WHERE d.preset = 'bot-memory' AND f.value_json = ? "
        "AND NOT EXISTS (SELECT 1 FROM relations r "
        "WHERE r.src_path = d.path AND r.rel = 'about') "
        "ORDER BY d.updated DESC, d.slug LIMIT ?",
        (json.dumps(owner), limit),
    ).fetchall()
    items = [
        {"slug": slug, "title": title or slug, "updated": updated}
        for slug, title, updated, path, preset in rows
        if read_row_refusal(ctx, slug, path=path, preset=preset) is None
    ]
    return {"bot": owner, "items": items, "total": len(items)}


def _check_journal_writer(ctx: Context) -> None:
    identity = ctx.identity
    if identity.kind != "seat" or identity.seat is None:
        raise WriteRefused(
            "PERMISSION_DENIED",
            "a journal belongs to one bot; run this from that bot's session",
            {"reason": "journal_bot_only"},
        )


def _journal_owner(ctx: Context) -> str:
    identity = ctx.identity
    seat = identity.view_as or identity.seat
    if seat is None:
        raise WriteRefused(
            "PERMISSION_DENIED",
            "a journal belongs to one bot; run this from that bot's session",
            {"reason": "journal_bot_only"},
        )
    return seat.seat


def bot_handoff(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """The master or human writes one durable handoff into a bot's inbox."""
    identity = ctx.identity
    if identity.kind != "human":
        master = master_role(ctx.pack.operating.roles)
        if (
            identity.kind != "seat"
            or identity.role is None
            or master is None
            or identity.role.name != master.name
        ):
            raise WriteRefused(
                "PERMISSION_DENIED",
                "only the master or the human writes into a bot inbox",
                {"reason": "handoff_denied"},
            )
    bot = _text(args.get("bot"), "bot")
    target = query.live_seats(ctx.index).get(bot)
    if target is None:
        raise WriteRefused(
            "NOT_FOUND",
            f"no live bot {bot!r}",
            {"reason": "seat_unknown", "seat": bot},
        )
    if target.workspace not in ("external", "hosted"):
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"bot {bot!r} has no inbox; a bot handoff needs an external or "
            "hosted grant",
            {"reason": "write_out_of_reach", "bot": bot, "preset": "bot-handoff"},
        )
    text = _text(args.get("text"), "text")
    reply = _named(args.get("reply"))
    relations: list[str] = []
    if reply is not None:
        _check_open_handoff(ctx, bot, reply)
        relations.append(f"resolves={reply}")
    title = text.strip().splitlines()[0].strip()[:80] or f"handoff to {bot}"
    if "bot-handoff" not in ctx.pack.presets:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "this pack declares no bot-handoff preset",
            {"reason": "bot_presets_missing", "preset": "bot-handoff"},
        )
    return docs_handler.add(
        ctx,
        {
            "preset": "bot-handoff",
            "title": title,
            "rel": relations,
            "set": [f"bot={bot}"],
            "body_file": None,
            "body_text": text,
            "tag": [],
            "key": args.get("key"),
            "confirm": None,
        },
        actor,
    )


def _check_open_handoff(ctx: Context, bot: str, reply: str) -> None:
    row = ctx.index.conn.execute(
        "SELECT path, preset FROM docs WHERE slug = ? ORDER BY path LIMIT 1",
        (reply,),
    ).fetchone()
    if row is None or row[1] != "bot-handoff":
        raise WriteRefused(
            "NOT_FOUND",
            f"no open handoff {reply!r} in bot {bot!r}'s inbox",
            {"reason": "reply_unknown", "slug": reply, "bot": bot},
        )
    scope = scoped_document(ctx, path=row[0], preset=row[1])
    if scope is None or scope.kind != "bot" or scope.bot != bot:
        raise WriteRefused(
            "NOT_FOUND",
            f"no open handoff {reply!r} in bot {bot!r}'s inbox",
            {"reason": "reply_unknown", "slug": reply, "bot": bot},
        )
    resolved = ctx.index.conn.execute(
        "SELECT 1 FROM relations WHERE dst = ? AND rel = 'resolves' LIMIT 1",
        (reply,),
    ).fetchone()
    if resolved is not None:
        raise WriteRefused(
            "CONFLICT",
            f"handoff {reply!r} is already answered",
            {"reason": "handoff_already_resolved", "slug": reply, "bot": bot},
        )


def _check_opener(
    ctx: Context, identity: Any, seat: str, target: Any, live: dict[str, Any]
) -> None:
    if identity.kind == "human":
        return
    if identity.kind != "seat":
        raise WriteRefused(
            "PERMISSION_DENIED",
            "only the human or a live bot may open a session; the project "
            "owner opens it in a terminal or in the local UI with "
            "`rail bot open <bot> --print-env`, or binds the store once with "
            "`rail bot enable <bot> --role <role> --anchor <anchor>`",
            {"reason": "open_denied"},
        )
    role = ctx.pack.operating.roles.get(target.role)
    if role is not None and role.human:
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"bot {seat!r} holds a human-only role",
            {"reason": "human_role_requires_human", "seat": seat},
        )
    if identity.name == seat or not _is_ancestor(identity.name, seat, live):
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"bot {identity.name!r} may not open {seat!r}",
            {"reason": "open_denied", "seat": seat},
        )


def bot_packet(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """One live bot's bounded launch packet for one task; reads only."""
    if not ctx.role_mode:
        raise WriteRefused(
            "INVALID_STATE",
            "this pack declares no roles; bot packets need a pack with roles",
            {"reason": "no_roles", "command": "rail pack use <pack>"},
        )
    unknown = sorted(set(args) - {"bot", "task"})
    if unknown:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "unknown packet argument(s): " + ", ".join(unknown),
            {"reason": "unknown_argument", "arguments": unknown},
        )
    bot = _text(args.get("bot"), "bot")
    task = _text(args.get("task"), "task")
    live = query.live_seats(ctx.index)
    target = live.get(bot)
    if target is None:
        raise WriteRefused(
            "NOT_FOUND",
            f"no live bot {bot!r}",
            {"reason": "seat_unknown", "seat": bot, "live": sorted(live)},
        )
    _check_card_view(ctx, ctx.identity, target)
    allowed = claim.check_claim(ctx, target, task)
    folder = task_folder_rel(ctx, task)
    cwd: str | None = None
    if is_master_role(ctx, target.role):
        cwd = str(root_workspace(ctx.store))
    elif target.workspace == "hosted":
        if folder is not None:
            cwd = str((ctx.store / folder).resolve())
        if cwd is None:
            cwd = _latest_external_pointer(ctx, target.seat, task)
    elif target.workspace == "external":
        cwd = _latest_external_pointer(ctx, target.seat, task)
    marker = {
        "name": MARKER_NAME,
        "path": None if cwd is None else str(Path(cwd) / MARKER_NAME),
    }
    tools = sorted(tools_for_target(ctx, target) & listed_names("agent"))
    from context_rail.gateway.handlers import tasks as tasks_handler

    brief = tasks_handler._task_docs(ctx, task, "bot-brief", 1)
    memory = tasks_handler._task_docs(ctx, task, "bot-memory", _PACKET_POINTERS)
    handoffs = tasks_handler._task_docs(
        ctx, task, "bot-handoff", _PACKET_POINTERS, open_only=True
    )
    skills = [
        skill_pin_for_effective(ctx, source)
        for source in effective_skill_pins(ctx, target.role, target.profile)
    ]
    return {
        "schema": 1,
        "bot": target.seat,
        "role": target.role,
        "anchor": target.anchor,
        "task": task,
        "eligible": {
            "reachable": True,
            "terminal": False,
            "claimed": False,
            "assigned_to": allowed.assigned_to,
            "actionable": True,
        },
        "workspace": {
            "mode": target.workspace,
            "harness_owned": target.workspace in ("external", "hosted"),
            "cwd": cwd,
            "marker": marker,
        },
        "surface": "agent",
        "tools": tools,
        "skills": skills,
        "brief": brief[0]["path"] if brief else None,
        "memory": [doc["path"] for doc in memory],
        "handoffs": [doc["path"] for doc in handoffs],
        "open": f"rail bot open {target.seat} --task {task} --print-env",
        "completion": [
            "rail task submit",
            "rail pending",
            f"rail bot close {target.seat} --task {task}",
        ],
    }


def _workspace_root(
    ctx: Context, target: Any, task: str | None, pointer: str | None
) -> str | None:
    """The root the bot works in: project root for master, bot folder for hosted."""
    if is_master_role(ctx, target.role):
        return str(root_workspace(ctx.store))
    if target.workspace == "hosted":
        return str((ctx.store / bot_folder_rel(ctx, target.seat)).resolve())
    if target.workspace == "external":
        if pointer:
            return pointer
        if task is not None:
            return _latest_external_pointer(ctx, target.seat, task)
    return None


def _latest_external_pointer(ctx: Context, bot: str, task: str) -> str | None:
    """The newest recorded workspace pointer for this bot and task, if any."""
    found = [
        (session.created, session.id, session.pointer)
        for _, session in iter_sessions(ctx.store)
        if session.seat == bot
        and session.task == task
        and isinstance(session.pointer, str)
        and session.pointer.strip()
    ]
    return max(found)[2] if found else None


def _check_task_open(ctx: Context, target: Any, task: str) -> None:
    """Refuse a task outside the bot's reach, terminal, held or not actionable."""
    claim.check_claim(ctx, target, task)


def _check_pointer(target: Any, task: str | None, pointer: str | None) -> None:
    """Refuse a pointer a grant mode cannot carry or a session cannot bind."""
    if pointer is None:
        return
    if target.workspace == "none":
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"bot {target.seat!r} has grant mode 'none'; it carries no workspace pointer",
            {"reason": "workspace_pointer_unavailable", "seat": target.seat},
        )
    if task is None:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "a workspace pointer names one task's working directory; pass --task",
            {"reason": "workspace_pointer_needs_task", "seat": target.seat},
        )


def _ensure_task_dir(ctx: Context, task: str) -> None:
    """Create ``tasks/<task>/`` for an external or hosted task session.

    The folder is created by a directory only; every file in it still arrives
    through ``store.write.commit``. ``none`` sessions never call this.
    """
    folder = task_folder_rel(ctx, task)
    if folder is not None:
        (ctx.store / folder).mkdir(parents=True, exist_ok=True)


def _role_for(ctx: Context, target: Any) -> Role:
    role = ctx.pack.operating.roles.get(target.role)
    if role is None:
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"bot {target.seat!r} holds role {target.role!r}, which the pack no longer declares",
            {"reason": "seat_role_unknown", "seat": target.seat, "role": target.role},
        )
    return role


def _render_hosted(
    ctx: Context,
    target: Any,
    role: Role,
    tasks: list[str],
    *,
    force: bool,
    key: str | None,
) -> dict[str, Any]:
    """Render one hosted bot's skill copies and task ``AGENTS.md`` files."""
    skills = _renderable_skills(ctx, role)
    bot_folder = bot_folder_rel(ctx, target.seat)
    targets = [
        adapters_handler.BotTarget(
            rel=f"{bot_folder}/skills/{name}/SKILL.md",
            payload=text,
            digest=digest,
            managed=False,
        )
        for name, text, digest, _description in skills
    ]
    for task in tasks:
        folder = task_folder_rel(ctx, task)
        if folder is None:
            raise WriteRefused(
                "VALIDATION_FAILED",
                "this pack does not place a task brief in a task workspace",
                {"reason": "task_workspace_missing", "preset": "bot-brief"},
            )
        payload = _agents_payload(ctx, target, role, task, skills)
        targets.append(
            adapters_handler.BotTarget(rel=f"{folder}/AGENTS.md", payload=payload, digest="")
        )
    rendered = render_targets(ctx, targets, force=force, key=key)
    rendered["tasks"] = list(tasks)
    return rendered


def _renderable_skills(ctx: Context, role: Role) -> list[tuple[str, str, str, str]]:
    """The role's skills as ``(name, rendered text, digest, description)``."""
    found: list[tuple[str, str, str, str]] = []
    for slug in role.skills:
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
                f"skill {slug!r} cannot be rendered: {message}",
                {"reason": "skill_render_invalid", "skill": slug},
            ) from None
        description = doc.fields.get("description")
        found.append(
            (name, text, digest, description if isinstance(description, str) else "")
        )
    return found


def _agents_payload(
    ctx: Context,
    target: Any,
    role: Role,
    task: str,
    skills: list[tuple[str, str, str, str]],
) -> str:
    """The hosted task's managed instruction payload."""
    title = _task_title(ctx, task)
    brief = _brief_summary(ctx, task)
    lines = [
        "# Context Rail hosted workspace",
        "",
        f"You are acting as: `{target.seat}` (`{role.name}` on `{target.anchor}`) on `{task}`.",
        "",
        f"`{task}` — {title}",
        "",
        "## Task brief",
        brief
        or "No brief yet; the master or the human writes it with `rail task brief`.",
        "",
        "## Write protocol",
        "- `rail task` prints this task's state, evidence and exact next command.",
        "- Start with `rail task start`; block with `rail task block --reason <text>`.",
        "- Submit with `rail task submit --commit <sha> --body <file>`.",
        "- Review with `rail task review --commit <sha> --verdict approve|reject --notes <file>`.",
        "- Keep notes with `rail task note <title> --text <text>`; hand off with `rail task handoff`.",
        "- Never parse `pack.yaml`, `rail.yaml` or the charter, and write no file outside this task folder.",
        "",
        "## Skills",
    ]
    if skills:
        lines.extend(
            f"- `{name}`: {description or 'no description'} — "
            f"`{bot_folder_rel(ctx, target.seat)}/skills/{name}/SKILL.md`"
            for name, _text, _digest, description in skills
        )
    else:
        lines.append("- none")
    return "\n".join(lines) + "\n"


def _task_title(ctx: Context, task: str) -> str:
    row = ctx.index.conn.execute(
        "SELECT title FROM docs WHERE slug = ? ORDER BY path LIMIT 1", (task,)
    ).fetchone()
    return (row[0] if row is not None and row[0] else None) or task


def _brief_summary(ctx: Context, task: str) -> str | None:
    """The task brief's body, collapsed and bounded for the managed block."""
    folder = task_folder_rel(ctx, task)
    if folder is None:
        return None
    try:
        _data, doc = read_doc(ctx.store, f"{folder}/brief.md")
    except LookupError:
        return None
    body = doc.body.strip()
    if not body:
        return None
    lines = [
        line
        for line in body.splitlines()
        if line.strip() not in (adapter_files.START_MARK, adapter_files.END_MARK)
    ]
    text = " ".join(" ".join(lines).split())
    if len(text) > _BRIEF_SUMMARY:
        text = text[: _BRIEF_SUMMARY - 1].rstrip() + "…"
    return text


def _grant_mode(value: Any, role: Role) -> str:
    mode = "none" if value is None else value
    allowed = grant_modes(role)
    if mode not in allowed:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"workspace {mode!r} is outside role {role.name!r}'s "
            f"{role.workspace!r} ceiling",
            {
                "reason": "workspace_not_in_ceiling",
                "workspace": mode,
                "allowed": list(allowed),
            },
        )
    return mode


def _check_master_order(ctx: Context, identity: Any, live: dict[str, Any]) -> None:
    """Refuse a bot grant before a live master when the pack has a workspace."""
    if identity.kind == "human" or ctx.attestation is not None:
        return
    roles = ctx.pack.operating.roles
    if not has_workspace(roles):
        return
    master = master_role(roles)
    if (
        master is None
        or identity.kind != "seat"
        or identity.role is None
        or identity.role.name != master.name
    ):
        raise WriteRefused(
            "PERMISSION_DENIED",
            "only the root CTO (master) grants bots in a pack with a workspace",
            {"reason": "master_required", "master": None if master is None else master.name},
        )
    if not any(seat.role == master.name for seat in live.values()):
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"no live root CTO (master) bot exists yet; the human grants role "
            f"{master.name!r} first",
            {"reason": "master_required", "master": master.name},
        )


def _is_ancestor(granter: str, seat: str, live: dict[str, Any]) -> bool:
    """Whether ``granter`` appears above ``seat`` in the live grant lineage."""
    seen: set[str] = set()
    parent = live[seat].granted_by
    while parent != HUMAN and parent not in seen:
        if parent == granter:
            return True
        seen.add(parent)
        holder = live.get(parent)
        if holder is None:
            return False
        parent = holder.granted_by
    return False


def _ttl_hours(value: Any) -> int:
    hours = _DEFAULT_TTL_HOURS if value is None else value
    if not isinstance(hours, int) or isinstance(hours, bool) or hours < 1:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "ttl_hours must be a positive whole number",
            {"reason": "ttl_invalid"},
        )
    if hours > _MAX_TTL_HOURS:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"ttl_hours must be at most {_MAX_TTL_HOURS}",
            {"reason": "ttl_too_long", "max": _MAX_TTL_HOURS},
        )
    return hours


def _check_granter(ctx: Context, role_name: str) -> None:
    identity = ctx.identity
    if identity.kind == "human" or ctx.attestation is not None:
        return
    if identity.kind != "seat" or identity.role is None:
        raise WriteRefused(
            "PERMISSION_DENIED",
            "only the human or a live root CTO/bot may grant a bot",
            {"reason": "grant_denied"},
        )
    permitted = identity.role.can.methods.get("grant") or ()
    if role_name not in permitted:
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"bot {identity.name!r} may not grant role {role_name!r}",
            {"reason": "grant_denied", "role": role_name, "can_grant": list(permitted)},
        )


def _check_name(seat: str) -> None:
    if not is_name(seat):
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"{seat!r} is not a valid bot name; use a lowercase slug",
            {"reason": "seat_name_invalid", "seat": seat},
        )
    if seat in reserved_bot_names():
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"{seat!r} collides with a command or reserved name",
            {"reason": "seat_name_reserved", "seat": seat},
        )


def _check_anchor(ctx: Context, role: Role, anchor: str) -> None:
    if role.anchor.kind == _PROJECT:
        matches = anchor == _PROJECT
    else:
        row = _anchor_doc(ctx, anchor)
        matches = row is not None and row[1] in role.anchor.presets
    if not matches:
        wanted = (
            _PROJECT if role.anchor.kind == _PROJECT else ", ".join(role.anchor.presets)
        )
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"anchor {anchor!r} does not match role anchor kind {role.anchor.kind!r} "
            f"({wanted})",
            {"reason": "anchor_kind_mismatch", "anchor": anchor, "role": role.name},
        )


def _inside_write_reach(ctx: Context, anchor: str) -> bool:
    identity = ctx.identity
    if identity.kind == "human" or ctx.attestation is not None:
        return True
    if identity.role is None or identity.seat is None:
        return False
    try:
        reach = resolve_reach(ctx.index, ctx.pack, identity.role, identity.seat)
    except ReachError as exc:
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"the granter's reach cannot be resolved: {exc}",
            {"reason": "anchor_out_of_reach", "anchor": anchor},
        ) from exc
    if anchor == _PROJECT:
        return reach.write_all
    row = _anchor_doc(ctx, anchor)
    if row is None:
        return False
    return reach.can_write(anchor, path=row[0], preset=row[1])


def _missing_skills(ctx: Context, role: Role) -> list[str]:
    missing: list[str] = []
    for skill in role.skills:
        row = ctx.index.conn.execute(
            "SELECT preset FROM docs WHERE slug = ?", (skill,)
        ).fetchone()
        if row is None or row[0] != _SKILL_PRESET:
            missing.append(skill)
    return missing


def _anchor_doc(ctx: Context, anchor: str) -> tuple[str, str] | None:
    row = ctx.index.conn.execute(
        "SELECT path, preset FROM docs WHERE slug = ?", (anchor,)
    ).fetchone()
    return None if row is None else (row[0], row[1])


def _text(value: Any, key: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise WriteRefused(
            "VALIDATION_FAILED", f"{key} must be non-empty text", {"reason": f"{key}_invalid"}
        )
    return value.strip()


def _named(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def bot_show(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """One bot's role, reach, skills, budget, workspace, session and queue head.

    A bot sees itself; a bot whose read reach covers another bot's anchor
    sees that card; the human (terminal or channel) may view any live bot.
    A caller with no bot identity and no named bot gets the local-credential
    diagnostic instead. The card never writes.
    """
    requested = _named(args.get("bot"))
    if not ctx.role_mode:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"unknown command {requested or 'bot'!r}; this pack declares no roles, "
            "so bot lenses are unavailable",
            {"reason": "no_roles", "command": "rail pack use <pack>"},
        )
    identity = ctx.identity
    live = query.live_seats(ctx.index)
    if requested is None:
        if identity.seat is None:
            from context_rail.gateway.handlers.agent import show as local_credential

            return local_credential(ctx, args, actor)
        target = identity.seat
    else:
        target = live.get(requested)
        if target is None:
            raise WriteRefused(
                "NOT_FOUND",
                f"no live bot is named {requested!r}",
                {
                    "reason": "seat_unknown",
                    "seat": requested,
                    "candidates": sorted(live),
                },
            )
        _check_card_view(ctx, identity, target)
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
            str(exc),
            {"reason": "reach_unresolved", "seat": target.seat},
        ) from exc
    pins: list[dict[str, Any]] = []
    problems: list[str] = []
    for source in effective_skill_pins(ctx, target.role, target.profile):
        try:
            pins.append(skill_pin_for_effective(ctx, source))
        except WriteRefused as exc:
            problems.append(exc.message)
    session = (
        _session_expiry(ctx.store, identity.session)
        if identity.session is not None and identity.name == target.seat
        else None
    )
    caller_reach = ctx.reach
    caller_readable = (
        None
        if caller_reach is None
        else {
            row.slug
            for row in recipes.item_rows(ctx.index, ctx.pack, reach=caller_reach)
        }
    )
    head = [
        row.slug
        for row in recipes.item_rows(ctx.index, ctx.pack, reach=reach)
        if row.category in ("not_started", "active")
        and not _is_container(ctx, row.preset)
        and (caller_readable is None or row.slug in caller_readable)
    ][:_QUEUE_HEAD]
    return {
        "seat": target.seat,
        "role": target.role,
        "anchor": _anchor_card(ctx, target.anchor),
        "reach": {
            "documents": len(reach.read_slugs),
            "read_presets": sorted(reach.read_presets),
            "read_prefixes": list(reach.read_prefixes),
            "write_prefixes": list(reach.write_prefixes),
            "code_read": list(reach.code_read),
            "code_write": list(reach.code_write),
        },
        "can": dict(role.can.methods),
        "skills": pins,
        "budget": {"chars": role.sees.chars, "docs": role.sees.docs},
        "workspace": role.workspace,
        "mode": target.workspace,
        "workspace_root": _workspace_root(ctx, target, None, None),
        "session": session,
        **({"queue_head": head} if _card_anchor_readable(ctx, target) else {}),
        **(
            {
                "items": _assigned_items(ctx, target),
                "tasks": _task_sessions(ctx.store, target.seat),
            }
            if _card_anchor_readable(ctx, target)
            else {}
        ),
        "problems": problems,
    }


def _assigned_items(ctx: Context, target: Any) -> list[dict[str, Any]]:
    """The items linked ``owned_by`` this bot, bounded and read-filtered."""
    rows = ctx.index.conn.execute(
        "SELECT src FROM relations WHERE dst = ? AND rel = 'owned_by' ORDER BY rowid",
        (target.seat,),
    ).fetchall()
    found: list[dict[str, Any]] = []
    for (slug,) in rows:
        row = ctx.index.conn.execute(
            "SELECT path, preset, title, status FROM docs WHERE slug = ? ORDER BY path LIMIT 1",
            (slug,),
        ).fetchone()
        if row is None:
            continue
        if read_row_refusal(ctx, slug, path=row[0], preset=row[1]) is not None:
            continue
        found.append(
            {"slug": slug, "title": row[2] or slug, "status": row[3], "preset": row[1]}
        )
        if len(found) >= _ITEM_HEAD:
            break
    return found


def _task_sessions(store: Any, seat: str) -> list[dict[str, Any]]:
    """The bot's live task sessions, with the pointer each one recorded."""
    now = time.time()
    found: list[dict[str, Any]] = []
    for _, session in iter_sessions(store):
        if session.seat != seat or session.task is None:
            continue
        if session.expires is not None and now >= session.expires:
            continue
        found.append(
            {
                "task": session.task,
                "pointer": session.pointer,
                "expires": _iso(session.expires),
            }
        )
    return sorted(found, key=lambda item: item["task"])[:_ITEM_HEAD]


def _iso(expires: float | None) -> str | None:
    if expires is None:
        return None
    return datetime.fromtimestamp(expires, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _card_anchor_readable(ctx: Context, target: Any) -> bool:
    """Whether the caller holds read reach on the seat card's anchor."""
    if target.anchor == _PROJECT:
        return ctx.reach is None or ctx.reach.read_all
    if ctx.reach is None:
        return True
    row = ctx.index.conn.execute(
        "SELECT path FROM docs WHERE slug = ? LIMIT 1", (target.anchor,)
    ).fetchone()
    if row is None:
        return False
    return read_refusal(ctx, target.anchor, path=row[0]) is None


def _check_card_view(ctx: Context, identity: Any, target: Any) -> None:
    """Refuse a card whose anchor the caller may not read, except for its own bot."""
    if identity.kind == "human":
        return
    if identity.name == target.seat:
        return
    if _card_anchor_readable(ctx, target):
        return
    raise WriteRefused(
        "PERMISSION_DENIED",
        f"bot {target.seat!r} is outside the caller's read reach",
        {"reason": "out_of_reach", "seat": target.seat, "anchor": target.anchor},
    )


def _is_container(ctx: Context, preset: str | None) -> bool:
    declared = ctx.pack.presets.get(preset or "")
    return declared is not None and declared.container


def _anchor_card(ctx: Context, anchor: str) -> dict[str, Any]:
    if anchor == _PROJECT:
        return {"slug": _PROJECT, "title": _PROJECT, "status": None}
    row = ctx.index.conn.execute(
        "SELECT title, status FROM docs WHERE slug = ? LIMIT 1", (anchor,)
    ).fetchone()
    return {
        "slug": anchor,
        "title": (row[0] if row is not None and row[0] else anchor),
        "status": None if row is None else row[1],
    }


def _session_expiry(store: Any, session_id: str | None) -> dict[str, Any] | None:
    if not isinstance(session_id, str) or not session_id:
        return None
    path = local_dir(store) / SESSIONS_DIR / f"{session_id}.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    expires = payload.get("expires") if isinstance(payload, dict) else None
    if isinstance(expires, bool) or not isinstance(expires, (int, float)):
        return None
    return {
        "expires": datetime.fromtimestamp(expires, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    }


def _row(
    seat: str,
    role: str | None,
    anchor: str | None,
    profile: str | None,
    granted_by: str,
    live: bool,
) -> dict[str, Any]:
    return {
        "seat": seat,
        "role": role,
        "anchor": anchor,
        "profile": profile,
        "granted_by": granted_by,
        "live": live,
    }
