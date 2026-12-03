"""Pack roles: what a seat may reach, do and see, built from fixed blocks.

A role is a name the pack chooses mapped to fixed keys (anchor, reach, can,
sees, workspace, independent_of, human, skills). Every reference is checked
against the pack here, so a role that cannot work never reaches a command: an
unknown key, preset, status, relation, action or role is refused, never guessed.
The engine reads these blocks and never branches on a role name.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from context_rail.model.fields import (
    boolean,
    integer,
    mapping,
    no_unknown,
    refuse,
    require,
    string,
    string_list,
)
from context_rail.model.patterns import Pattern, parse_pattern
from context_rail.model.primitives import BOT_PRESETS, RELATIONS

if TYPE_CHECKING:
    from context_rail.model.cto import Profile
    from context_rail.model.pack import Pack, Workflow

__all__ = [
    "ANCHOR_KINDS",
    "CAN_KEYS",
    "CAN_TOOLS",
    "CODE_KEYS",
    "GRANT_MODES",
    "MAX_NAME_LENGTH",
    "REACH_KEYS",
    "READ_TERMS",
    "ROLE_KEYS",
    "SEES_KEYS",
    "SEES_PARTS",
    "STEP_KINDS",
    "WORKSPACES",
    "WRITE_TERMS",
    "Anchor",
    "Can",
    "ReachTerm",
    "Role",
    "Sees",
    "check_profile_narrows",
    "grant_modes",
    "has_workspace",
    "is_name",
    "master_role",
    "parse_roles",
    "role_as_dict",
    "role_tools",
    "workflow_statuses",
]

ROLE_KEYS = (
    "anchor",
    "reach",
    "can",
    "sees",
    "workspace",
    "independent_of",
    "human",
    "skills",
)
REACH_KEYS = ("read", "write", "code")
CODE_KEYS = ("read", "write")
#: The ``can`` keys that map to one canonical write tool. ``grant`` has no tool.
CAN_TOOLS: dict[str, str] = {
    "add": "add",
    "update": "update",
    "move": "move",
    "link": "link",
    "rename": "rename",
    "relocate": "relocate",
    "check": "check",
    "verify": "verify",
    "result": "result",
    "candidate": "candidate",
    "review": "review",
    "report": "report",
    "triage": "triage",
    "execution": "execution record",
    "actions": "do",
}
CAN_KEYS = (*CAN_TOOLS, "grant")
SEES_KEYS = ("up", "down", "relations", "parts", "budget")
SEES_PARTS = (
    "title",
    "status",
    "next",
    "body",
    "acceptance",
    "blockers",
    "waits",
    "candidates",
    "results",
    "records",
    "evidence",
    "diff",
    "code_area",
)
WORKSPACES = ("none", "read", "write")
#: The grant modes each workspace ceiling allows; ``none`` is the default mode.
GRANT_MODES: dict[str, tuple[str, ...]] = {
    "none": ("none",),
    "read": ("none", "external", "hosted"),
    "write": ("none", "external", "hosted"),
}
STEP_KINDS = ("produce", "review", "grant")
ANCHOR_KINDS = ("project", "level", "item")
READ_TERMS = ("project", "anchor", "up", "related", "preset", "path")
WRITE_TERMS = ("project", "anchor", "preset", "path")

#: Primitives a ``can`` key may name; every other key names item presets only.
_WRITABLE = {
    "add": ("item", "note", "record", "loop"),
    "update": ("item", "note"),
    "rename": ("item", "note"),
}
_FLAGS = ("relocate",)
_NAME = re.compile(r"^[a-z][a-z0-9-]*$")
_SKILL = re.compile(r"^[a-z0-9][a-z0-9-]*$")
MAX_NAME_LENGTH = 40
_MAX_LEVELS = 16
_BUDGET_KEYS = ("chars", "docs")
_DEFAULT_PARTS = ("title", "status", "body")
_DEFAULT_CHARS = 8000
_DEFAULT_DOCS = 40


@dataclass(frozen=True)
class Anchor:
    """Where a seat of the role sits: the project, one container or one item."""

    kind: str
    presets: tuple[str, ...]


@dataclass(frozen=True)
class ReachTerm:
    """One store-reach term; ``value`` depends on ``kind``."""

    kind: str
    value: Any


@dataclass(frozen=True)
class Can:
    """The write abilities a role holds, keyed by ``CAN_KEYS``."""

    methods: dict[str, Any]


@dataclass(frozen=True)
class Sees:
    """The context recipe for a seat brief. ``down`` None means all levels."""

    up: int
    down: int | None
    relations: tuple[str, ...]
    parts: tuple[str, ...]
    chars: int
    docs: int


@dataclass(frozen=True)
class Role:
    """One validated role, exactly as the pack declared it."""

    name: str
    anchor: Anchor
    read: tuple[ReachTerm, ...]
    write: tuple[ReachTerm, ...]
    code_read: tuple[Pattern, ...]
    code_write: tuple[Pattern, ...]
    can: Can
    sees: Sees
    workspace: str
    independent_of: tuple[str, ...]
    human: bool
    skills: tuple[str, ...]


def parse_roles(raw: Any, pack: Pack) -> dict[str, Role]:
    """Parse and validate one ``roles`` block against its own pack."""
    data = mapping(raw, "operating.roles")
    names = tuple(data)
    for name in names:
        if not is_name(name):
            refuse(
                f"operating.roles has an invalid role name {name!r}; "
                f"use a lowercase slug of at most {MAX_NAME_LENGTH} characters"
            )
    roles = {name: _role(name, data[name], pack, names) for name in names}
    _check_bot_presets(pack, roles)
    _check_master(roles)
    _check_loop_rules(pack, roles)
    return roles


def master_role(roles: Mapping[str, Role]) -> Role | None:
    """The derived master: the project-anchored bot role that holds ``grant``.

    Derived, never stored, so the pack's semantic digest does not move.
    """
    for role in roles.values():
        if (
            not role.human
            and role.anchor.kind == "project"
            and "grant" in role.can.methods
        ):
            return role
    return None


def grant_modes(role: Role) -> tuple[str, ...]:
    """The grant modes a role's workspace ceiling allows."""
    return GRANT_MODES[role.workspace]


def has_workspace(roles: Mapping[str, Role]) -> bool:
    """Whether any role places a bot or task workspace."""
    return any(role.workspace in ("read", "write") for role in roles.values())


def _check_bot_presets(pack: Pack, roles: dict[str, Role]) -> None:
    """A bot-adopting pack must declare the presets its bot roles place."""
    if not any(name in pack.presets for name in BOT_PRESETS):
        return
    for name, role in roles.items():
        if role.human:
            continue
        required = ("bot-profile",) if role.workspace == "none" else tuple(BOT_PRESETS)
        for preset in required:
            if preset not in pack.presets:
                refuse(
                    f"role {name!r} has workspace {role.workspace!r} but the pack "
                    f"does not declare preset {preset!r}"
                )


def _check_master(roles: dict[str, Role]) -> None:
    """Grant belongs to the master: one project-anchored bot role at most."""
    holders = {
        name: role
        for name, role in roles.items()
        if not role.human and "grant" in role.can.methods
    }
    for name, role in holders.items():
        if role.anchor.kind != "project":
            refuse(
                f"role {name!r} holds grant but is anchored at {role.anchor.kind}; "
                "only the project-anchored master may grant"
            )
    if len(holders) > 1:
        refuse(
            "two roles hold grant ("
            + ", ".join(sorted(holders))
            + "); a pack has exactly one master"
        )
    if not holders and has_workspace(roles):
        refuse(
            "a pack with a read or write workspace role needs one project-anchored "
            "role holding grant (the master)"
        )


def _check_loop_rules(pack: Pack, roles: dict[str, Role]) -> None:
    """Only the master adds or moves loops, and task assigners can link runs_in."""
    loops = {
        name for name, preset in pack.presets.items() if preset.primitive == "loop"
    }
    if not loops:
        return
    master = master_role(roles)
    for name, role in roles.items():
        held = [
            f"can.{key}"
            for key in ("add", "move")
            if _loop_holdings(role, key, loops)
        ]
        if held and (master is None or name != master.name):
            refuse(
                f"role {name!r} holds {', '.join(held)} for a loop preset; "
                "only the master may add or move loops"
            )
    for name, role in roles.items():
        if not _assigns_tasks(pack, role):
            continue
        if "runs_in" not in role.can.methods.get("link", ()):
            refuse(
                f"role {name!r} assigns tasks but does not declare runs_in in can.link"
            )


def _loop_holdings(role: Role, key: str, loops: set[str]) -> tuple[str, ...]:
    declared = role.can.methods.get(key, ())
    return tuple(sorted(set(declared) & loops))


def _assigns_tasks(pack: Pack, role: Role) -> bool:
    """Whether the role may add or move an executable item preset."""
    names: set[str] = set(role.can.methods.get("add", ()))
    names.update(role.can.methods.get("move", {}))
    for name in names:
        preset = pack.presets.get(name)
        if preset is None or preset.primitive != "item":
            continue
        if preset.container is not True:
            return True
    return False


def is_name(value: str) -> bool:
    """Whether ``value`` is a valid role or seat name: a short lowercase slug."""
    return bool(_NAME.fullmatch(value)) and len(value) <= MAX_NAME_LENGTH


def workflow_statuses(workflow: Workflow) -> tuple[str, ...]:
    """Every status a workflow can be in, in the order the pack declares them."""
    seen = dict.fromkeys(workflow.transitions)
    for targets in workflow.transitions.values():
        seen.update(dict.fromkeys(targets))
    return tuple(seen)


def role_tools(role: Role) -> frozenset[str]:
    """The canonical write tools a role may call; ``grant`` is not a tool."""
    return frozenset(CAN_TOOLS[key] for key in role.can.methods if key in CAN_TOOLS)


def check_profile_narrows(role: Role, profile: Profile) -> str | None:
    """Why a role-mode profile is wider than its role, or None when it narrows.

    A profile may drop methods the role holds, never add one.
    """
    from context_rail.core.tool_names import canonical_methods

    write_methods = canonical_methods(profile.allowed_methods) & frozenset(
        CAN_TOOLS.values()
    )
    outside = sorted(write_methods - role_tools(role))
    if outside:
        return "the profile allows methods outside the role: " + ", ".join(outside)
    return None


def role_as_dict(role: Role) -> dict[str, Any]:
    """The role in the spelling a pack declares it, so ``parse_roles`` accepts it."""
    return {
        "anchor": _anchor_as_dict(role.anchor),
        "reach": {
            "read": [_term_as_dict(term) for term in role.read],
            "write": [_term_as_dict(term) for term in role.write],
            "code": {
                "read": [pattern.raw for pattern in role.code_read],
                "write": [pattern.raw for pattern in role.code_write],
            },
        },
        "can": {key: _can_as_value(value) for key, value in role.can.methods.items()},
        "sees": {
            "up": role.sees.up,
            "down": "all" if role.sees.down is None else role.sees.down,
            "relations": list(role.sees.relations),
            "parts": list(role.sees.parts),
            "budget": {"chars": role.sees.chars, "docs": role.sees.docs},
        },
        "workspace": role.workspace,
        "independent_of": list(role.independent_of),
        "human": role.human,
        "skills": list(role.skills),
    }


def _anchor_as_dict(anchor: Anchor) -> Any:
    if anchor.kind == "project":
        return "project"
    if anchor.kind == "level":
        return {"level": anchor.presets[0]}
    return {"item": list(anchor.presets)}


def _term_as_dict(term: ReachTerm) -> Any:
    if term.kind in ("project", "anchor"):
        return term.kind
    if term.kind == "up":
        return {"up": term.value}
    if term.kind == "path":
        return {"path": term.value.raw}
    return {term.kind: list(term.value)}


def _can_as_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {name: list(statuses) for name, statuses in value.items()}
    if isinstance(value, tuple):
        return list(value)
    return value


def _role(name: str, raw: Any, pack: Pack, names: tuple[str, ...]) -> Role:
    where = f"operating.roles.{name}"
    body = mapping(raw, where)
    no_unknown(body, ROLE_KEYS, where)
    require(body, ("anchor", "reach"), where)
    anchor = _anchor(body["anchor"], pack, f"{where}.anchor")
    read, write, code_read, code_write = _reach(
        body["reach"], pack, anchor, f"{where}.reach"
    )
    return Role(
        name=name,
        anchor=anchor,
        read=read,
        write=write,
        code_read=code_read,
        code_write=code_write,
        can=_can(body.get("can", {}), pack, names, f"{where}.can"),
        sees=_sees(body.get("sees", {}), f"{where}.sees"),
        workspace=_choice(
            body.get("workspace", "none"), WORKSPACES, f"{where}.workspace"
        ),
        independent_of=_choices(
            body.get("independent_of", []), STEP_KINDS, f"{where}.independent_of"
        ),
        human=boolean(body.get("human", False), f"{where}.human"),
        skills=_skills(body.get("skills", []), f"{where}.skills"),
    )


def _anchor(raw: Any, pack: Pack, where: str) -> Anchor:
    if raw == "project":
        return Anchor("project", ())
    if not isinstance(raw, dict):
        refuse(
            f"{where} must be 'project', {{level: <preset>}} or {{item: [<presets>]}}"
        )
    if len(raw) != 1:
        refuse(f"{where} must have exactly one of level, item")
    ((kind, value),) = raw.items()
    if kind == "level":
        name = string(value, f"{where}.level")
        preset = _preset(pack, name, f"{where}.level")
        if preset.primitive != "item" or preset.container is not True:
            refuse(f"{where}.level preset {name!r} is not a container")
        return Anchor("level", (name,))
    if kind == "item":
        names = string_list(value, f"{where}.item")
        for name in names:
            preset = _preset(pack, name, f"{where}.item")
            if preset.primitive != "item":
                refuse(f"{where}.item preset {name!r} is not an item preset")
            if preset.container is True:
                refuse(f"{where}.item preset {name!r} is a container; use level")
        return Anchor("item", names)
    refuse(f"{where} has unknown anchor kind {kind!r}")


def _reach(
    raw: Any, pack: Pack, anchor: Anchor, where: str
) -> tuple[
    tuple[ReachTerm, ...],
    tuple[ReachTerm, ...],
    tuple[Pattern, ...],
    tuple[Pattern, ...],
]:
    body = mapping(raw, where)
    no_unknown(body, REACH_KEYS, where)
    require(body, ("read",), where)
    code = mapping(body.get("code", {}), f"{where}.code")
    no_unknown(code, CODE_KEYS, f"{where}.code")
    return (
        _terms(body["read"], READ_TERMS, pack, anchor, f"{where}.read"),
        _terms(body.get("write", []), WRITE_TERMS, pack, anchor, f"{where}.write"),
        _patterns(code.get("read", []), pack, anchor, f"{where}.code.read"),
        _patterns(code.get("write", []), pack, anchor, f"{where}.code.write"),
    )


def _terms(
    raw: Any, allowed: tuple[str, ...], pack: Pack, anchor: Anchor, where: str
) -> tuple[ReachTerm, ...]:
    if not isinstance(raw, list):
        refuse(f"{where} must be a list of reach terms")
    terms: list[ReachTerm] = []
    for position, entry in enumerate(raw):
        spot = f"{where}[{position}]"
        if isinstance(entry, str) and entry in ("project", "anchor"):
            terms.append(ReachTerm(entry, None))
            continue
        if not isinstance(entry, dict):
            refuse(f"{spot} is an unknown reach term: {entry!r}")
        if len(entry) != 1:
            refuse(f"{spot} must have exactly one key")
        ((kind, value),) = entry.items()
        if kind not in READ_TERMS:
            refuse(f"{spot} is an unknown reach term: {kind!r}")
        if kind in ("project", "anchor"):
            refuse(f"{spot} term {kind!r} takes no value; write it as a bare string")
        if kind not in allowed:
            refuse(f"{spot} term {kind!r} is read-only")
        terms.append(
            ReachTerm(kind, _term_value(kind, value, pack, anchor, f"{spot}.{kind}"))
        )
    return tuple(terms)


def _term_value(kind: str, value: Any, pack: Pack, anchor: Anchor, where: str) -> Any:
    if kind == "up":
        return integer(value, where, positive=True, maximum=_MAX_LEVELS)
    if kind == "related":
        return _relations(value, where)
    if kind == "preset":
        names = string_list(value, where)
        for name in names:
            _preset(pack, name, where)
        return names
    return parse_pattern(
        value, where, presets=pack.presets, anchor_presets=anchor.presets
    )


def _patterns(raw: Any, pack: Pack, anchor: Anchor, where: str) -> tuple[Pattern, ...]:
    if not isinstance(raw, list):
        refuse(f"{where} must be a list of path patterns")
    return tuple(
        parse_pattern(
            entry,
            f"{where}[{position}]",
            presets=pack.presets,
            anchor_presets=anchor.presets,
        )
        for position, entry in enumerate(raw)
    )


def _can(raw: Any, pack: Pack, roles: tuple[str, ...], where: str) -> Can:
    body = mapping(raw, where)
    no_unknown(body, CAN_KEYS, where)
    methods: dict[str, Any] = {}
    for key, value in body.items():
        spot = f"{where}.{key}"
        if key == "move":
            methods[key] = _move(value, pack, spot)
        elif key == "link":
            methods[key] = _relations(value, spot)
        elif key == "actions":
            methods[key] = _actions(value, pack, spot)
        elif key == "grant":
            methods[key] = _grants(value, roles, spot)
        elif key in _FLAGS:
            if boolean(value, spot):
                methods[key] = True
        else:
            methods[key] = _presets(value, pack, _WRITABLE.get(key, ("item",)), spot)
    return Can(methods)


def _presets(
    raw: Any, pack: Pack, primitives: tuple[str, ...], where: str
) -> tuple[str, ...]:
    names = string_list(raw, where, allow_empty=True)
    for name in names:
        preset = _preset(pack, name, where)
        if preset.primitive in primitives:
            continue
        if primitives == ("item",):
            refuse(f"{where} preset {name!r} is not an item preset")
        refuse(
            f"{where} preset {name!r} ({preset.primitive}) cannot be written by a role"
        )
    return names


def _move(raw: Any, pack: Pack, where: str) -> dict[str, tuple[str, ...]]:
    body = mapping(raw, where)
    moves: dict[str, tuple[str, ...]] = {}
    for name, statuses in body.items():
        spot = f"{where}.{name}"
        preset = _preset(pack, name, spot)
        if preset.primitive not in ("item", "loop"):
            refuse(f"{spot} preset {name!r} is not an item or loop preset")
        wanted = string_list(statuses, spot, allow_empty=True)
        workflow = pack.workflow_for(name)
        reachable = workflow_statuses(workflow)
        for status in wanted:
            if status not in pack.statuses:
                refuse(f"{spot} names unknown status {status!r}")
            if status not in reachable:
                refuse(
                    f"{spot} status {status!r} is not part of the {workflow.name!r} workflow"
                )
        moves[name] = wanted
    return moves


def _relations(raw: Any, where: str) -> tuple[str, ...]:
    names = string_list(raw, where, allow_empty=True)
    for name in names:
        if name not in RELATIONS:
            refuse(f"{where} names unknown relation {name!r}")
    return names


def _actions(raw: Any, pack: Pack, where: str) -> tuple[str, ...]:
    names = string_list(raw, where, allow_empty=True)
    for name in names:
        if name not in pack.actions:
            refuse(f"{where} names unknown action {name!r}")
    return names


def _grants(raw: Any, roles: tuple[str, ...], where: str) -> tuple[str, ...]:
    names = string_list(raw, where, allow_empty=True)
    for name in names:
        if name not in roles:
            refuse(f"{where} names unknown role {name!r}")
    return names


def _sees(raw: Any, where: str) -> Sees:
    body = mapping(raw, where)
    no_unknown(body, SEES_KEYS, where)
    budget = mapping(body.get("budget", {}), f"{where}.budget")
    no_unknown(budget, _BUDGET_KEYS, f"{where}.budget")
    parts = string_list(
        body.get("parts", list(_DEFAULT_PARTS)), f"{where}.parts", allow_empty=True
    )
    for part in parts:
        if part not in SEES_PARTS:
            refuse(f"{where}.parts names unknown part {part!r}")
    return Sees(
        up=integer(body.get("up", 0), f"{where}.up", minimum=0, maximum=_MAX_LEVELS),
        down=_down(body.get("down", 0), f"{where}.down"),
        relations=_relations(body.get("relations", []), f"{where}.relations"),
        parts=parts,
        chars=integer(
            budget.get("chars", _DEFAULT_CHARS),
            f"{where}.budget.chars",
            minimum=500,
            maximum=64000,
        ),
        docs=integer(
            budget.get("docs", _DEFAULT_DOCS),
            f"{where}.budget.docs",
            minimum=1,
            maximum=200,
        ),
    )


def _down(raw: Any, where: str) -> int | None:
    if isinstance(raw, str):
        if raw != "all":
            refuse(f"{where} must be a number of levels or 'all', not {raw!r}")
        return None
    return integer(raw, where, minimum=0, maximum=_MAX_LEVELS)


def _choice(raw: Any, allowed: tuple[str, ...], where: str) -> str:
    value = string(raw, where)
    if value not in allowed:
        refuse(f"{where} must be one of {', '.join(allowed)}, not {value!r}")
    return value


def _choices(raw: Any, allowed: tuple[str, ...], where: str) -> tuple[str, ...]:
    return tuple(
        _choice(value, allowed, where)
        for value in string_list(raw, where, allow_empty=True)
    )


def _skills(raw: Any, where: str) -> tuple[str, ...]:
    skills = string_list(raw, where, allow_empty=True)
    for skill in skills:
        if not _SKILL.fullmatch(skill):
            refuse(f"{where} has an invalid skill slug {skill!r}")
    return skills


def _preset(pack: Pack, name: str, where: str) -> Any:
    preset = pack.presets.get(name)
    if preset is None:
        refuse(f"{where} names unknown preset {name!r}")
    return preset
