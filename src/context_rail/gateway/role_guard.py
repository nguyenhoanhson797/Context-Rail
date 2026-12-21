"""Role-mode authorization: a bot acts through its role and its reach.

A store whose pack declares roles decides every write from the bot's role and
what the bot can reach, never from a name. The read views scope themselves with
the same reach. The guard fails closed: a write tool with no rule is refused
rather than allowed, so a new command cannot quietly become a bot capability.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Mapping

import yaml

from context_rail.context.reach import ReachError, resolve_reach
from context_rail.core.result import fail
from context_rail.core.util import load_yaml
from context_rail.gateway.attestation import ATTESTED_TOOLS
from context_rail.gateway.delegation import DELEGATED_TOOLS
from context_rail.gateway.human_gate import is_root_cto, warn_human_only
from context_rail.gateway.tools import TOOLS
from context_rail.kernel.lifecycle import category_of, done_target
from context_rail.model.roles import master_role, role_tools
from context_rail.store import query
from context_rail.store.index import Index
from context_rail.store.placement import PlacementError, scope_of
from context_rail.store.write import WriteRefused

if TYPE_CHECKING:
    from context_rail.context.reach import ReachSet
    from context_rail.gateway.gateway import Context
    from context_rail.gateway.tools import Tool

__all__ = [
    "OPS_HUMAN_ONLY",
    "DocumentScope",
    "Targets",
    "authorize_role",
    "check_assignment",
    "document_scope",
    "reach_hint",
    "scoped_document",
    "targets_for",
    "tools_for",
    "tools_for_target",
]

OPS_HUMAN_ONLY = frozenset(
    {
        "init",
        "migrate",
        "upgrade",
        "rollback",
        "adapters sync",
        "sync",
        "sync driver",
        "measure fix",
        "codegraph setup",
        "codegraph refresh",
        "codegraph adopt",
        "pack create",
        "pack use",
        "apply",
        "reject",
        "bot enable",
        "bot disable",
    }
)

SESSION_COMMAND = "rail bot open <bot> --print-env"
_BOT_COMMANDS = frozenset(
    {"bot list", "bot packet", "bot open", "bot close", "bot grant", "bot revoke", "bot render"}
)
_WRITE_TABLE = frozenset(
    {
        "add",
        "update",
        "rename",
        "relocate",
        "move",
        "link",
        "verify",
        "result",
        "candidate",
        "review",
        "report",
        "triage",
        "execution record",
        "check",
        "do",
        "bot journal add",
        "bot handoff",
    }
)
_ITEM_TOOLS = {
    "result": "result",
    "candidate": "candidate",
    "review": "review",
    "verify": "verify",
    "report": "report",
    "execution record": "execution",
    "check": "check",
}


@dataclass(frozen=True)
class DocumentScope:
    """The workspace a bot- or task-scoped document belongs to."""

    kind: str
    bot: str | None = None
    task: str | None = None


@dataclass(frozen=True)
class Targets:
    """The documents one call would touch, derived from its parameters."""

    writes: tuple[str, ...] = ()
    reads: tuple[str, ...] = ()
    preset: str | None = None
    parent: str | None = None
    status: str | None = None
    relation: str | None = None
    scope: DocumentScope | None = None


def document_scope(
    manifest: Any, preset: str | None, *, bot: Any = None, about: Any = ()
) -> DocumentScope | None:
    """Which scoped workspace a document's own data selects, if any.

    This asks the placement resolver itself, so the guard and the writer never
    disagree about which workspace a document belongs to.
    """
    if not preset:
        return None
    targets = (
        (about,)
        if isinstance(about, str)
        else tuple(
            target for target in about if isinstance(target, str) and target.strip()
        )
    )
    try:
        kind = scope_of(manifest, preset, bot=bot, about=targets)
    except PlacementError as error:
        raise WriteRefused(
            error.write_code, error.message, {"reason": error.code, **error.details}
        ) from None
    if kind is None:
        return None
    if kind == "bot":
        return DocumentScope("bot", bot=bot.strip() if isinstance(bot, str) else None)
    return DocumentScope("task", task=targets[0])


def scoped_document(
    context: Context, *, path: str, preset: str | None
) -> DocumentScope | None:
    """The indexed document's scope, or None when its scope cannot resolve."""
    try:
        return _indexed_scope(context, path, preset)
    except WriteRefused:
        return None


def _indexed_scope(
    context: Context, path: str, preset: str | None
) -> DocumentScope | None:
    if not preset or (
        preset not in context.manifest.bot_placement
        and preset not in context.manifest.task_placement
    ):
        return None
    row = context.index.conn.execute(
        "SELECT value_json FROM fields WHERE path = ? AND key = 'bot'", (path,)
    ).fetchone()
    bot = None if row is None else _json_value(row[0])
    return document_scope(
        context.manifest, preset, bot=bot, about=_about_targets(context.index, path)
    )


def _about_targets(index: Index, path: str) -> tuple[str, ...]:
    return tuple(
        found[0]
        for found in index.conn.execute(
            "SELECT dst FROM relations WHERE src_path = ? AND rel = 'about' "
            "ORDER BY rowid",
            (path,),
        )
    )


def _json_value(raw: str) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return None


def targets_for(
    tool_name: str, params: Mapping[str, Any], context: Context
) -> Targets:
    """The targets this tool's parameters name, resolved where the index can."""
    targets = _base_targets(tool_name, params, context.index)
    scope = _targets_scope(targets, tool_name, params, context)
    return targets if scope is None else replace(targets, scope=scope)


def _targets_scope(
    targets: Targets,
    tool_name: str,
    params: Mapping[str, Any],
    context: Context,
) -> DocumentScope | None:
    if not targets.preset:
        return None
    if tool_name == "add":
        fields = _set_values(params.get("set"))
        about = _relation_targets(params.get("rel"), "about")
        return document_scope(
            context.manifest,
            targets.preset,
            bot=fields.get("bot"),
            about=about,
        )
    slug = targets.writes[0] if targets.writes else None
    row = _doc(context.index, slug)
    if row is None:
        return None
    if tool_name == "update":
        requested = _set_values(params.get("set"))
        if "bot" in requested:
            return document_scope(
                context.manifest,
                targets.preset,
                bot=requested.get("bot"),
                about=_about_targets(context.index, row[0]),
            )
    return _indexed_scope(context, row[0], targets.preset)


def _set_values(values: Any) -> dict[str, Any]:
    if isinstance(values, str):
        values = (values,)
    if not isinstance(values, (list, tuple)):
        return {}
    fields: dict[str, Any] = {}
    for raw in values:
        if not isinstance(raw, str):
            continue
        key, separator, text = raw.partition("=")
        if not separator or not key.strip():
            continue
        try:
            fields[key.strip()] = load_yaml(text)
        except yaml.YAMLError:
            continue
    return fields


def _base_targets(
    tool_name: str, params: Mapping[str, Any], index: Index
) -> Targets:
    if tool_name == "add":
        preset = _text(params.get("preset"))
        parents = _relation_targets(params.get("rel"), "part_of")
        return Targets(
            writes=parents,
            preset=preset,
            parent=parents[0] if parents else None,
            relation="part_of" if parents else None,
        )
    if tool_name in ("update", "move"):
        slug = _text(params.get("slug"))
        return Targets(
            writes=(slug,) if slug else (),
            preset=_preset(index, slug),
            status=_text(params.get("status")) if tool_name == "move" else None,
        )
    if tool_name == "rename":
        slug = _text(params.get("old"))
        writes = (slug,) if slug else ()
        return Targets(
            writes=writes + _rewritten_slugs(index, params),
            preset=_preset(index, slug),
        )
    if tool_name == "link":
        src = _text(params.get("src"))
        dst = _text(params.get("dst"))
        return Targets(
            writes=(src,) if src else (),
            reads=(dst,) if dst else (),
            relation=_text(params.get("rel")),
        )
    if tool_name == "check":
        slug = _text(params.get("slug"))
        target = _text(params.get("target")) or slug
        writes = [target] if target else []
        if slug and slug != target and _doc(index, slug) is not None:
            writes.append(slug)
        return Targets(
            writes=tuple(writes),
            preset=_preset(index, target),
        )
    if tool_name in _ITEM_TOOLS:
        slug = _item_slug(tool_name, params)
        return Targets(
            writes=(slug,) if slug else (),
            preset=_preset(index, slug),
        )
    if tool_name == "do":
        item = _text(params.get("item"))
        return Targets(
            writes=(item,) if item else (),
            preset=_preset(index, item),
            relation=_text(params.get("action")),
        )
    if tool_name == "triage":
        row = index.conn.execute(
            "SELECT target FROM reports WHERE record_id = ?",
            (_text(params.get("report")),),
        ).fetchone()
        slug = _text(row[0]) if row else None
        return Targets(
            writes=(slug,) if slug else (),
            preset=_preset(index, slug),
        )
    return Targets()


def _rewritten_slugs(index: Index, params: Mapping[str, Any]) -> tuple[str, ...]:
    """The slugs of the other documents a rename rewrites.

    A slug the index does not hold contributes nothing: a replayed rename names
    an ``old`` that no longer exists, and the handler owns that answer.
    """
    from context_rail.gateway.handlers.reshape import rewrite_targets

    old, new = _text(params.get("old")), _text(params.get("new"))
    if old is None or new is None or old == new:
        return ()
    if _doc(index, old) is None:
        return ()
    paths = rewrite_targets(index.store, index, old, new)
    found: list[str] = []
    for path in paths:
        row = index.conn.execute(
            "SELECT slug FROM docs WHERE path = ?", (path,)
        ).fetchone()
        if row is not None and row[0] not in found:
            found.append(row[0])
    return tuple(found)


def tools_for(context: Context) -> frozenset[str]:
    """The tools this caller may use, from its identity and never its name.

    A legacy store and the human keep the whole table. A bot gets every read
    tool plus the write tools its role holds; an anonymous caller gets only the
    read tools.
    """
    return _tools_for(context, context.identity)


def tools_for_target(context: Context, target: Any) -> frozenset[str]:
    """The tools a live target bot may use, with no change to the caller."""
    from context_rail.gateway.identity import Identity

    role = context.pack.operating.roles.get(target.role)
    if role is None:
        return frozenset()
    identity = Identity(
        kind="seat",
        name=target.seat,
        seat=target,
        role=role,
        lead=role.anchor.kind == "project",
    )
    return _tools_for(context, identity)


def _tools_for(context: Context, identity: Any) -> frozenset[str]:
    names = frozenset(tool.name for tool in TOOLS)
    if not context.role_mode or identity.kind in ("legacy", "human"):
        return names
    if identity.kind == "seat" and identity.role is not None:
        master = master_role(context.pack.operating.roles)
        if master is not None and identity.role.name == master.name:
            return names
    reads = frozenset(tool.name for tool in TOOLS if tool.permission == "read")
    if identity.kind == "attested":
        return reads | frozenset(ATTESTED_TOOLS)
    if identity.kind == "seat" and identity.role is not None:
        tools = reads | role_tools(identity.role)
        scoped = {"bot whoami"}
        if identity.seat is not None and identity.seat.workspace in (
            "external",
            "hosted",
        ):
            scoped.add("bot journal show")
            if identity.role.workspace == "write":
                scoped.add("bot journal add")
        master = master_role(context.pack.operating.roles)
        if master is not None and master.name == identity.role.name:
            scoped.add("bot handoff")
            scoped.add("bot render")
        if identity.seat is not None and identity.seat.workspace == "hosted":
            scoped.add("bot render")
        allowed = role_tools(identity.role)
        if "move" in allowed:
            scoped |= {"task start", "task block"}
        if "result" in allowed:
            scoped.add("task submit")
        if "review" in allowed:
            scoped.add("task review")
        if identity.seat is not None and identity.seat.workspace in (
            "external",
            "hosted",
        ) and identity.role.workspace == "write":
            scoped |= {"task note", "task handoff"}
        if master is not None and master.name == identity.role.name:
            scoped |= {"task brief", "task assign", "task handoff"}
            scoped |= {
                "loop new",
                "loop start",
                "loop advance",
                "loop done",
                "loop drop",
                "loop add",
                "loop remove",
            }
        tools |= scoped
        if identity.lead:
            tools |= {"approve"}
            tools |= _delegated_tool_names(context, identity)
        return tools
    return reads


def _human_operation(tool_name: str, *, seat: bool = False) -> str:
    """The human path for an operational tool, including delegation when it applies."""
    text = (
        f"{tool_name!r} is a human operation, not a bot's; the human runs it "
        "in a terminal or in the local UI"
        if seat
        else f"{tool_name!r} is a human operation; the project owner runs it "
        "in a terminal or in the local UI"
    )
    if tool_name in DELEGATED_TOOLS:
        text += ", or an approved charter delegates it to the live lead"
    if tool_name in ATTESTED_TOOLS:
        text += (
            ", or the agent passes the owner's chat approval with "
            "--approved-by and --user-approval"
        )
    return text


def _delegated_tool_names(
    context: Context, identity: Any = None
) -> frozenset[str]:
    """The operational tools this lead may see under the current charter."""
    who = context.identity if identity is None else identity
    if context.approval["state"] != "approved":
        return frozenset()
    policy = context.policy
    delegation = None if policy is None else policy.delegation
    if delegation is None:
        return frozenset(DELEGATED_TOOLS)
    if who.name != delegation.to:
        return frozenset()
    return frozenset(
        name for name, action in DELEGATED_TOOLS.items() if delegation.allows(action)
    )


def authorize_role(
    tool: Tool, params: dict[str, Any], context: Context
) -> dict[str, Any] | None:
    """The refusal a bot call earns, or ``None`` when its role and reach allow it."""
    identity = context.identity
    if identity.kind == "anonymous":
        if tool.permission == "read":
            return None
        if tool.name in OPS_HUMAN_ONLY:
            return fail(
                "SESSION_REQUIRED",
                _human_operation(tool.name),
                {"reason": "session_required", "tool": tool.name},
            )
        return fail(
            "SESSION_REQUIRED",
            f"{tool.name!r} needs a bot session; the project owner can bind "
            "this store to a local bot once with 'rail bot enable <bot> "
            "--role <role> --anchor <anchor>', or open one session with "
            "'rail bot open <bot> --print-env' and set RAIL_SESSION in the "
            "environment that should act as the bot",
            {
                "reason": "session_required",
                "tool": tool.name,
                "command": SESSION_COMMAND,
                "agent_command": "rail bot enable <bot> --role <role> --anchor <anchor>",
            },
        )
    if identity.view_as is not None and tool.permission != "read":
        return fail(
            "PERMISSION_DENIED",
            "a bot lens is read-only",
            {"reason": "lens_read_only", "seat": identity.view_as.seat},
        )
    if identity.kind == "human":
        return None
    if identity.kind != "seat" or identity.role is None or identity.seat is None:
        return fail(
            "PERMISSION_DENIED",
            "this call needs a live bot",
            {"reason": "method_not_in_role"},
        )
    if tool.name in _BOT_COMMANDS:
        return None
    if tool.name in OPS_HUMAN_ONLY:
        if is_root_cto(context):
            warn_human_only(context, tool.name, reason="ops_human_only")
            return None
        return fail(
            "PERMISSION_DENIED",
            _human_operation(tool.name, seat=True),
            {"reason": "ops_human_only", "tool": tool.name},
        )
    if is_root_cto(context) and tool.name == "add":
        preset = context.pack.presets.get(str(params.get("preset") or ""))
        if preset is not None and preset.primitive == "policy":
            warn_human_only(context, tool.name, reason="policy_is_human_only")
            return None
    if tool.permission == "read":
        return None
    role = identity.role
    reach = context.reach
    if tool.name in ("bot journal add", "bot handoff"):
        return _check_bot_tool_write(context, role, reach, tool.name, params)
    if tool.name.startswith("task "):
        return _check_task_tool(context, role, reach, tool.name, params)
    if tool.name.startswith("loop "):
        return _check_loop_tool(context, role, reach, tool.name, params)
    if tool.name.startswith("alias "):
        return _check_alias_tool(context, role, reach, tool.name, params)
    if tool.name == "propose":
        return _check_propose(context, reach, params)
    if tool.name not in _WRITE_TABLE:
        return _refuse(
            "tool_not_for_seats",
            f"{tool.name!r} has no bot rule; it is refused rather than guessed",
            reach_hint(context.reach, identity.name),
        )
    targets: Targets | None = None
    if tool.name in ("add", "update"):
        targets = targets_for(tool.name, params, context)
        if targets.scope is not None:
            if reach is None:
                return _refuse("method_not_in_role", "the bot has no reach", None)
            return _check_scope_write(context, role, reach, targets)
    allowed = role_tools(role)
    if tool.name == "do":
        if targets is None:
            targets = targets_for(tool.name, params, context)
        return _check_action(context, role, reach, targets)
    if tool.name not in allowed:
        return _refuse(
            "method_not_in_role",
            f"role {role.name!r} may not call {tool.name!r}",
            reach_hint(reach, identity.name),
            tools=sorted(allowed),
        )
    if reach is None:
        return _refuse("method_not_in_role", "the bot has no reach", None)
    if targets is None:
        targets = targets_for(tool.name, params, context)
    if tool.name == "relocate":
        if not reach.write_all:
            return _refuse(
                "tool_not_for_seats",
                "relocating the store needs project write reach",
                reach_hint(reach, identity.name),
            )
        return None
    if tool.name == "link":
        return _check_link(context, role, reach, params)
    if tool.name == "add":
        return _check_add(context, role, reach, targets)
    if tool.name in _ITEM_TOOLS:
        bundled = _bundled_refusal(context, role, reach, tool.name, params)
        if bundled is not None:
            return bundled
        return _check_item(context, tool.name, role, reach, targets)
    return _check_document(context, tool.name, role, reach, targets, identity.name)


def _check_bot_tool_write(
    context: Context,
    role: Any,
    reach: ReachSet | None,
    tool_name: str,
    params: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Authorize the journal and handoff sugar as the scoped add it is."""
    preset = "bot-memory" if tool_name == "bot journal add" else "bot-handoff"
    if tool_name == "bot journal add":
        bot = context.identity.name
    else:
        bot = _text(params.get("bot"))
    synthetic = {
        "preset": preset,
        "set": [f"bot={bot}"] if bot is not None else [],
        "rel": (),
    }
    targets = targets_for("add", synthetic, context)
    if targets.scope is None:
        return _refuse(
            "bot_presets_missing",
            f"this pack does not place {preset!r} in a bot workspace",
            None,
            preset=preset,
        )
    if reach is None:
        return _refuse("method_not_in_role", "the bot has no reach", None)
    return _check_scope_write(context, role, reach, targets)


def _check_task_tool(
    context: Context,
    role: Any,
    reach: ReachSet | None,
    tool_name: str,
    params: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Authorize one task-facade write by the task's reach and the role's verbs."""
    task = _text(params.get("item")) or context.identity.task
    if task is None:
        return _refuse(
            "task_required",
            "a task command needs an item or a task-bound session",
            None,
            command="rail task <item>",
        )
    rows = context.index.conn.execute(
        "SELECT path, preset, primitive, status FROM docs WHERE slug = ? AND broken = 0",
        (task,),
    ).fetchall()
    if len(rows) != 1 or rows[0][2] != "item":
        return fail(
            "NOT_FOUND",
            f"no task is named {task!r}",
            {"reason": "task_unknown", "task": task},
        )
    path, preset, _primitive, status = rows[0]
    master = master_role(context.pack.operating.roles)
    is_master = master is not None and role.name == master.name
    if tool_name in ("task brief", "task assign"):
        if not is_master:
            return _refuse(
                "master_required",
                "only the master or the human may do this task operation",
                None,
            )
        if tool_name == "task assign":
            return None
        return _task_scope_write(context, role, reach, "bot-brief", task)
    if tool_name in ("task note", "task handoff"):
        preset_name = "bot-memory" if tool_name == "task note" else "bot-handoff"
        return _task_scope_write(context, role, reach, preset_name, task)
    if reach is None or not reach.can_write(task, path=path, preset=preset):
        return _refuse(
            "write_out_of_reach",
            f"task {task!r} is outside bot {context.identity.name!r}'s write reach",
            reach_hint(reach, context.identity.name),
            task=task,
        )
    allowed = role_tools(role)
    required = {
        "task start": "move",
        "task block": "move",
        "task submit": "result",
        "task review": "review",
    }[tool_name]
    if required not in allowed:
        return _refuse(
            "method_not_in_role",
            f"role {role.name!r} may not call {tool_name!r}",
            reach_hint(reach, context.identity.name),
            tools=sorted(allowed),
        )
    if tool_name in ("task start", "task block"):
        target = _facade_status(context, preset, status or "", tool_name)
        moves = role.can.methods.get("move")
        permitted = moves.get(preset) if isinstance(moves, dict) else None
        if target is not None and not _allows(permitted, target):
            return _refuse(
                "status_not_in_can_move",
                f"role {role.name!r} may not move {preset!r} to {target!r}",
                reach_hint(reach, context.identity.name),
            )
    else:
        key = "result" if tool_name == "task submit" else "review"
        if not _allows(role.can.methods.get(key), preset):
            return _refuse(
                f"preset_not_in_can_{key}",
                f"role {role.name!r} may not {key} {preset!r}",
                reach_hint(reach, context.identity.name),
            )
    return _bundled_refusal(context, role, reach, tool_name, params)


def _check_loop_tool(
    context: Context,
    role: Any,
    reach: ReachSet | None,
    tool_name: str,
    params: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Authorize one loop lifecycle call as the master's generic write."""
    master = master_role(context.pack.operating.roles)
    if master is None or role.name != master.name:
        return _refuse(
            "master_required",
            "only the master or the human may run the loop lifecycle",
            None,
            tool=tool_name,
        )
    if context.identity.task is not None:
        return _refuse(
            "task_session_read_only",
            "a task-bound session may only act at the loop's current step",
            None,
            tool=tool_name,
        )
    if reach is None:
        return _refuse("method_not_in_role", "the bot has no reach", None)
    if tool_name == "loop new":
        targets = targets_for(
            "add", {"preset": _text(params.get("preset")), "rel": ()}, context
        )
        return _check_add(context, role, reach, targets)
    if tool_name in ("loop add", "loop remove"):
        return _check_link(
            context,
            role,
            reach,
            {
                "src": _text(params.get("task")),
                "rel": "runs_in",
                "dst": _text(params.get("loop")),
            },
        )
    slug = _text(params.get("loop"))
    rows = context.index.conn.execute(
        "SELECT path, preset, status FROM docs WHERE slug = ? AND primitive = 'loop' "
        "AND broken = 0 ORDER BY path",
        (slug,),
    ).fetchall()
    if len(rows) != 1:
        return None
    path, preset, status = rows[0]
    if not reach.can_write(slug or "", path=path, preset=preset):
        return _refuse(
            "write_out_of_reach",
            f"{slug!r} is outside the bot's write reach",
            reach_hint(reach, context.identity.name),
        )
    moves = role.can.methods.get("move")
    permitted = moves.get(preset) if isinstance(moves, dict) else None
    if tool_name == "loop advance":
        if not permitted:
            return _refuse(
                "status_not_in_can_move",
                f"role {role.name!r} may not move {preset!r}",
                reach_hint(reach, context.identity.name),
            )
        return None
    wanted = {
        "loop start": "active",
        "loop done": "done",
        "loop drop": "dropped",
    }[tool_name]
    workflow = context.pack.workflow_for(preset)
    target = next(
        (
            candidate
            for candidate in workflow.transitions.get(status or "", ())
            if category_of(context.pack, candidate) == wanted
        ),
        None,
    )
    if target is None or not _allows(permitted, target):
        return _refuse(
            "status_not_in_can_move",
            f"role {role.name!r} may not move {preset!r} to {target or wanted!r}",
            reach_hint(reach, context.identity.name),
        )
    return None


def _check_propose(
    context: Context, reach: ReachSet | None, params: Mapping[str, Any]
) -> dict[str, Any] | None:
    """A proposal needs read reach on every target; an unknown slug passes.

    The handler answers NOT_FOUND for an unknown slug, and a proposal never
    edits its target, so read reach is the whole bar.
    """
    if reach is None:
        return _refuse("method_not_in_role", "the bot has no reach", None)
    entries = params.get("changes")
    entries = entries if isinstance(entries, (list, tuple)) else [entries]
    for entry in entries:
        slug = str(entry or "").partition("=")[0].strip()
        if not slug:
            continue
        if _doc(context.index, slug) is None or _reads(context, reach, slug):
            continue
        return _refuse(
            "read_out_of_reach",
            f"{slug!r} is outside the bot's read reach",
            reach_hint(reach, context.identity.name),
        )
    return None


def _check_alias_tool(
    context: Context,
    role: Any,
    reach: ReachSet | None,
    tool_name: str,
    params: Mapping[str, Any],
) -> dict[str, Any] | None:
    """A proposal needs read reach on its target; a decision needs write reach on it.

    An unknown slug or proposal passes, so the handler answers NOT_FOUND.
    """
    if reach is None:
        return _refuse("method_not_in_role", "the bot has no reach", None)
    seat = context.identity.name
    if tool_name == "alias propose":
        slug = _text(params.get("slug"))
        if _doc(context.index, slug) is None or _reads(context, reach, slug or ""):
            return None
        return _refuse(
            "read_out_of_reach",
            f"{slug!r} is outside the bot's read reach",
            reach_hint(reach, seat),
        )
    if context.identity.task is not None:
        return _refuse(
            "task_session_read_only",
            "a task-bound session may propose an alias, never decide one",
            None,
            tool=tool_name,
        )
    from context_rail.store import query

    proposal = query.alias_proposal(context.index, _text(params.get("record")) or "")
    slug = None if proposal is None else proposal["target"]
    row = _doc(context.index, slug if isinstance(slug, str) else None)
    if row is None:
        return None
    if not reach.can_write(slug, path=row[0], preset=row[1]):
        return _refuse(
            "write_out_of_reach",
            f"{slug!r} is outside the bot's write reach",
            reach_hint(reach, seat),
        )
    if not _allows(role.can.methods.get("update"), row[1]):
        return _refuse(
            "preset_not_in_can_update",
            f"role {role.name!r} may not update {row[1]!r}, so it cannot decide an alias for it",
            reach_hint(reach, seat),
        )
    return None


def _facade_status(
    context: Context, preset: str, status: str, tool_name: str
) -> str | None:
    """The status ``task start`` or ``task block`` would move to, if any."""
    workflow = context.pack.workflow_for(preset)
    wanted = "active" if tool_name == "task start" else "blocked"
    for target in workflow.transitions.get(status, ()):
        if category_of(context.pack, target) == wanted:
            return target
    return None


def _task_scope_write(
    context: Context,
    role: Any,
    reach: ReachSet | None,
    preset_name: str,
    task: str,
) -> dict[str, Any] | None:
    """Authorize one task-scoped document through the shared scope rule."""
    if reach is None:
        return _refuse("method_not_in_role", "the bot has no reach", None)
    targets = targets_for(
        "add", {"preset": preset_name, "rel": [f"about={task}"]}, context
    )
    if targets.scope is None or targets.scope.kind != "task":
        return _refuse(
            "task_workspace_missing",
            f"this pack does not place {preset_name!r} in a task workspace",
            None,
            preset=preset_name,
        )
    return _check_scope_write(context, role, reach, targets)


def _check_link(
    context: Context, role: Any, reach: ReachSet, params: Mapping[str, Any]
) -> dict[str, Any] | None:
    relation = _text(params.get("rel"))
    if not _allows(role.can.methods.get("link"), relation):
        return _refuse(
            "relation_not_in_can_link",
            f"role {role.name!r} may not link {relation!r}",
            reach_hint(reach, context.identity.name),
        )
    src = _text(params.get("src"))
    dst = _text(params.get("dst"))
    if src is None or not _writes(context, reach, src):
        return _refuse(
            "write_out_of_reach",
            f"{src or 'the source'!r} is outside the bot's write reach",
            reach_hint(reach, context.identity.name),
        )
    if relation == "part_of":
        if dst is None or not _writes(context, reach, dst):
            return _refuse(
                "write_out_of_reach",
                f"the parent {dst or '?'!r} is outside the bot's write reach",
                reach_hint(reach, context.identity.name),
            )
        parents = _current_targets(context.index, src, "part_of")
        previous = parents if params.get("replace") is True else parents[:1]
        for parent in previous:
            if parent != dst and not _writes(context, reach, parent):
                return _refuse(
                    "write_out_of_reach",
                    f"the previous parent {parent!r} is outside the bot's write reach",
                    reach_hint(reach, context.identity.name),
                )
        return None
    dropped = (
        _current_targets(context.index, src, relation)
        if params.get("replace") is True and relation is not None
        else []
    )
    for target in [dst, *dropped]:
        if target is None or not _reads(context, reach, target):
            return _refuse(
                "read_out_of_reach",
                f"{target or 'the destination'!r} is outside the bot's read reach",
                reach_hint(reach, context.identity.name),
            )
    return None


def _check_scope_write(
    context: Context, role: Any, reach: ReachSet, targets: Targets
) -> dict[str, Any] | None:
    """The workspace rule for one bot- or task-scoped document."""
    scope = targets.scope
    if scope is None:
        return None
    master = master_role(context.pack.operating.roles)
    is_master = master is not None and role.name == master.name
    if scope.kind == "bot":
        return _check_bot_document(context, role, reach, targets, scope, is_master)
    return _check_task_document(context, role, reach, targets, scope, is_master)


def _check_bot_document(
    context: Context,
    role: Any,
    reach: ReachSet,
    targets: Targets,
    scope: DocumentScope,
    is_master: bool,
) -> dict[str, Any] | None:
    bot = scope.bot
    preset = targets.preset
    identity = context.identity
    if bot is None:
        return _refuse(
            "write_out_of_reach",
            "the bot workspace document names no bot",
            None,
            preset=preset,
        )
    mode = identity.seat.workspace if identity.seat is not None else "none"
    if identity.name == bot:
        if preset == "bot-profile":
            return None
        if role.workspace != "write" or mode not in ("external", "hosted"):
            return _refuse(
                "write_out_of_reach",
                f"bot {bot!r} has workspace {role.workspace!r} and grant mode "
                f"{mode!r}; it may not write {preset!r}",
                reach_hint(reach, identity.name),
                bot=bot,
                preset=preset,
                workspace=role.workspace,
                mode=mode,
            )
        return None
    if is_master and preset == "bot-handoff":
        target = query.live_seats(context.index).get(bot)
        if target is not None and target.workspace in ("external", "hosted"):
            return None
        return _refuse(
            "write_out_of_reach",
            f"bot {bot!r} has no inbox; a bot handoff needs an external or "
            "hosted grant",
            reach_hint(reach, identity.name),
            bot=bot,
            preset=preset,
        )
    return _refuse(
        "write_out_of_reach",
        f"bot {bot!r}'s {preset} is outside bot {identity.name!r}'s write reach",
        reach_hint(reach, identity.name),
        bot=bot,
        preset=preset,
    )


def _check_task_document(
    context: Context,
    role: Any,
    reach: ReachSet,
    targets: Targets,
    scope: DocumentScope,
    is_master: bool,
) -> dict[str, Any] | None:
    task = scope.task
    preset = targets.preset
    identity = context.identity
    if task is None:
        return _refuse(
            "write_out_of_reach",
            "the task workspace document names no task",
            None,
            preset=preset,
        )
    if is_master:
        if preset in ("bot-brief", "bot-handoff"):
            return None
        return _refuse(
            "write_out_of_reach",
            f"the master may write a brief or a handoff for task {task!r}, "
            f"never {preset!r}",
            reach_hint(reach, identity.name),
            task=task,
            preset=preset,
        )
    if preset == "bot-brief":
        return _refuse(
            "write_out_of_reach",
            f"only the master or the human writes the brief for task {task!r}",
            reach_hint(reach, identity.name),
            task=task,
            preset=preset,
        )
    row = _doc(context.index, task)
    if row is None or not reach.can_write(task, path=row[0], preset=row[1]):
        return _refuse(
            "write_out_of_reach",
            f"task {task!r} is outside bot {identity.name!r}'s write reach",
            reach_hint(reach, identity.name),
            task=task,
            preset=preset,
        )
    mode = identity.seat.workspace if identity.seat is not None else "none"
    if role.workspace != "write" or mode not in ("external", "hosted"):
        return _refuse(
            "write_out_of_reach",
            f"bot {identity.name!r} has workspace {role.workspace!r} and grant "
            f"mode {mode!r}; it writes no task documents",
            reach_hint(reach, identity.name),
            task=task,
            preset=preset,
            workspace=role.workspace,
            mode=mode,
        )
    return None


def check_assignment(context: Context, item: str, bot: str | None) -> None:
    """Refuse an ``owned_by`` link to a live bot whose reach cannot write the item."""
    if bot is None:
        return
    target = query.live_seats(context.index).get(bot)
    if target is None:
        return
    role = context.pack.operating.roles.get(target.role)
    row = _doc(context.index, item)
    if role is None or row is None:
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"bot {bot!r} cannot be assigned {item!r}",
            {"reason": "assignment_out_of_reach", "bot": bot, "item": item},
        )
    try:
        reach = resolve_reach(context.index, context.pack, role, target)
    except ReachError as error:
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"bot {bot!r} has no reach: {error}",
            {"reason": "assignment_out_of_reach", "bot": bot, "item": item},
        ) from error
    if not reach.can_write(item, path=row[0], preset=row[1]):
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"bot {bot!r} cannot write {item!r}, so it cannot be assigned to it",
            {
                "reason": "assignment_out_of_reach",
                "bot": bot,
                "item": item,
                "reach_hint": reach_hint(reach, bot),
            },
        )


def _check_action(
    context: Context, role: Any, reach: ReachSet, targets: Targets
) -> dict[str, Any] | None:
    if not _allows(role.can.methods.get("actions"), targets.relation):
        return _refuse(
            "action_not_in_can_actions",
            f"role {role.name!r} may not run action {targets.relation!r}",
            reach_hint(reach, context.identity.name),
        )
    slug = targets.writes[0] if targets.writes else None
    if slug is None:
        if reach.write_all:
            return None
        return _refuse(
            "write_out_of_reach",
            "an action without an item needs project write reach",
            reach_hint(reach, context.identity.name),
        )
    if not _writes(context, reach, slug):
        return _refuse(
            "write_out_of_reach",
            f"{slug!r} is outside the bot's write reach",
            reach_hint(reach, context.identity.name),
        )
    return None


def _bundled_refusal(
    context: Context,
    role: Any,
    reach: ReachSet | None,
    tool_name: str,
    params: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Refusal when a bundled ``--verify``/``--close`` outruns the role.

    The wrapped verb keeps its own rule: ``--verify`` needs ``can.verify``
    for the item's preset, ``--close`` needs the done target in ``can.move``.
    An unknown item is left for the handler to answer NOT_FOUND.
    """
    if params.get("verify") and tool_name in ("result", "task submit"):
        item = _text(params.get("item")) or context.identity.task
        targets = targets_for("verify", {"target": item}, context)
        return _check_item(context, "verify", role, reach, targets)  # type: ignore[arg-type]
    if params.get("close") and tool_name in ("review", "task review"):
        item = _text(params.get("item")) or context.identity.task
        row = _doc(context.index, item)
        if row is None:
            return None
        status_row = context.index.conn.execute(
            "SELECT status FROM docs WHERE slug = ? AND primitive = 'item' "
            "AND broken = 0 ORDER BY path LIMIT 1",
            (item,),
        ).fetchone()
        status = status_row[0] if status_row is not None else None
        workflow = context.pack.workflow_for(row[1] or "")
        target = done_target(context.pack, workflow, status or "")
        if target is None:
            return _refuse(
                "status_not_in_can_move",
                f"role {role.name!r} may not move {row[1]!r} to 'done'",
                reach_hint(reach, context.identity.name),
                preset=row[1],
                status="done",
            )
        targets = targets_for("move", {"slug": item, "status": target}, context)
        return _check_document(context, "move", role, reach, targets, context.identity.name)  # type: ignore[arg-type]
    return None


def _check_item(
    context: Context,
    tool_name: str,
    role: Any,
    reach: ReachSet,
    targets: Targets,
) -> dict[str, Any] | None:
    slugs = targets.writes
    if not slugs:
        return _refuse(
            "write_out_of_reach",
            "the item is outside the bot's write reach",
            reach_hint(reach, context.identity.name),
        )
    for slug in slugs:
        if not _writes(context, reach, slug):
            return _refuse(
                "write_out_of_reach",
                f"{slug!r} is outside the bot's write reach",
                reach_hint(reach, context.identity.name),
            )
    key = _ITEM_TOOLS[tool_name]
    if not _allows(role.can.methods.get(key), targets.preset):
        return _refuse(
            f"preset_not_in_can_{key}",
            f"role {role.name!r} may not {key} {targets.preset!r}",
            reach_hint(reach, context.identity.name),
        )
    return None


def _check_add(
    context: Context, role: Any, reach: ReachSet, targets: Targets
) -> dict[str, Any] | None:
    preset = targets.preset
    if not preset or not _allows(role.can.methods.get("add"), preset):
        return _refuse(
            "preset_not_in_can_add",
            f"role {role.name!r} may not add {preset!r}",
            reach_hint(reach, context.identity.name),
        )
    if targets.parent is not None:
        for parent in targets.writes:
            if not _writes(context, reach, parent):
                return _refuse(
                    "add_outside_reach",
                    f"the parent {parent!r} is outside the bot's write reach",
                    reach_hint(reach, context.identity.name),
                    parent=parent,
                )
        return None
    if reach.write_all or preset in reach.write_presets:
        return None
    return _refuse(
        "add_without_parent",
        "adding outside a parent needs project write reach or a declared write preset",
        reach_hint(reach, context.identity.name),
        preset=preset,
    )


def _check_document(
    context: Context,
    tool_name: str,
    role: Any,
    reach: ReachSet,
    targets: Targets,
    seat: str,
) -> dict[str, Any] | None:
    slug = targets.writes[0] if targets.writes else None
    if slug is None or not _writes(context, reach, slug):
        return _refuse(
            "write_out_of_reach",
            f"{slug or 'the document'!r} is outside the bot's write reach",
            reach_hint(reach, seat),
        )
    for extra in targets.writes[1:]:
        if not _writes(context, reach, extra):
            return _refuse(
                "write_out_of_reach",
                f"{extra!r} is also rewritten and is outside the bot's write reach",
                reach_hint(reach, seat),
            )
    if tool_name == "move":
        status = targets.status
        moves = role.can.methods.get("move")
        permitted = moves.get(targets.preset) if isinstance(moves, dict) else None
        if status is None or not _allows(permitted, status):
            return _refuse(
                "status_not_in_can_move",
                f"role {role.name!r} may not move {targets.preset!r} to {status!r}",
                reach_hint(reach, seat),
            )
        return None
    if not _allows(role.can.methods.get(tool_name), targets.preset):
        return _refuse(
            f"preset_not_in_can_{tool_name}",
            f"role {role.name!r} may not {tool_name} {targets.preset!r}",
            reach_hint(reach, seat),
        )
    return None


def _writes(context: Context, reach: ReachSet, slug: str) -> bool:
    row = _doc(context.index, slug)
    if row is None:
        return False
    return reach.can_write(slug, path=row[0], preset=row[1])


def _reads(context: Context, reach: ReachSet, slug: str) -> bool:
    row = _doc(context.index, slug)
    if row is None:
        return False
    return reach.can_read(slug, path=row[0], preset=row[1])


def _item_slug(tool_name: str, params: Mapping[str, Any]) -> str | None:
    if tool_name in ("verify", "check"):
        return _text(params.get("target")) or _text(params.get("slug"))
    return _text(params.get("item"))


def _current_targets(index: Index, slug: str, relation: str) -> list[str]:
    return [
        row[0]
        for row in index.conn.execute(
            "SELECT dst FROM relations WHERE src = ? AND rel = ? ORDER BY rowid",
            (slug, relation),
        )
    ]


def _doc(index: Index, slug: str | None) -> tuple[str, str] | None:
    if not slug:
        return None
    row = index.conn.execute(
        "SELECT path, preset FROM docs WHERE slug = ?", (slug,)
    ).fetchone()
    return None if row is None else (row[0], row[1])


def _preset(index: Index, slug: str | None) -> str | None:
    row = _doc(index, slug)
    return None if row is None else row[1]


def _relation_targets(entries: Any, relation: str) -> tuple[str, ...]:
    if isinstance(entries, str):
        entries = (entries,)
    if not isinstance(entries, (list, tuple)):
        return ()
    found: list[str] = []
    for entry in entries:
        if isinstance(entry, str):
            name, _, slug = entry.partition("=")
            if name == relation and slug:
                found.append(slug)
    return tuple(found)


def _allows(value: Any, name: Any) -> bool:
    if value is True:
        return True
    if isinstance(value, (list, tuple)):
        return name in value
    return False


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def reach_hint(reach: ReachSet, seat: str) -> str:
    if reach.write_all:
        return f"bot {seat!r} may write the whole project"
    written = ", ".join(sorted(reach.write_slugs)[:8]) or "nothing"
    return f"bot {seat!r} may write: {written}"


def _refuse(
    reason: str,
    message: str,
    reach_hint: str | None,
    **details: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"reason": reason, **details}
    if reach_hint:
        payload["reach_hint"] = reach_hint
    return fail("PERMISSION_DENIED", message, payload)
