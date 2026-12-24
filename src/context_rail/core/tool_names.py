"""The grouped command surface: pure names, no imports and no I/O.

Canonical tool names stay in :mod:`context_rail.gateway.tools` for stored
profiles, MCP clients and recorded history. This module names the smaller
surface the CLI and UI present, plus compatibility aliases for the flat names.
"""

from __future__ import annotations

from typing import Iterable

__all__ = [
    "ALIASES",
    "ALIAS_DEFAULTS",
    "ALIAS_SUMMARIES",
    "COMPAT_ALIASES",
    "GROUP_SUMMARIES",
    "LEGACY_GROUPS",
    "LEGACY_TO_SURFACE",
    "REMOVED_COMMANDS",
    "REMOVED_FLAGS",
    "VISIBLE_ALIASES",
    "VISIBLE_PATHS",
    "alias_defaults",
    "canonical_methods",
    "canonical_tool",
    "removed_message",
]

#: The visible daily surface. Each alias points at one canonical tool.
VISIBLE_ALIASES: dict[str, str] = {
    "overview": "cto brief",
    "read status": "status",
    "read map": "map",
    "read loops": "loops",
    "read digest": "digest",
    "read find": "find",
    "read show": "show",
    "read ledger": "ledger",
    "change add": "add",
    "change update": "update",
    "change move": "move",
    "change link": "link",
    "change rename": "rename",
    "change repath": "relocate",
    "change propose": "propose",
    "check declare": "check",
    "check run": "verify",
    "work brief": "brief",
    "work result": "result",
    "work candidate": "candidate",
    "work review": "review",
    "work report": "report",
    "work triage": "triage",
    "work execution": "execution record",
    "gate": "ci",
    "ops doctor": "doctor",
    "ops repair": "doctor repair",
    "ops reindex": "reindex",
    "ops codegraph setup": "codegraph setup",
    "ops codegraph refresh": "codegraph refresh",
    "ops codegraph status": "codegraph status",
    "ops codegraph adopt": "codegraph adopt",
    "ops migrate": "migrate",
    "ops upgrade": "upgrade",
    "ops delegate": "delegate",
    "ops rollback": "rollback",
    "ops pack list": "pack list",
    "ops pack show": "pack show",
    "ops pack validate": "pack validate",
    "ops pack create": "pack create",
    "ops pack use": "pack use",
    "ops proposals": "proposals",
    "ops apply": "apply",
    "ops reject": "reject",
    "ops sync": "sync",
    "ops sync install": "sync",
    "ops adapters render": "adapters sync",
    "ops measure versions": "measure versions",
    "ops measure fix": "measure fix",
    "ops measure usage": "measure usage",
    "ops measure calls": "measure calls",
    "serve mcp": "mcp serve",
    "serve ui": "ui serve",
}

#: Accepted spellings kept out of help for continuity with the flat surface.
COMPAT_ALIASES: dict[str, str] = {
    "inbox": "cto brief",
    "read brief": "cto brief",
    "repath": "relocate",
    "sync install": "sync",
    "adapters render": "adapters sync",
    "ops gate": "ci",
    "ops sync driver": "sync driver",
    "ops adapters sync": "adapters sync",
    # The seat surface and the old agent-verb group, kept for one release.
    "seat list": "bot list",
    "seat grant": "bot grant",
    "seat revoke": "bot revoke",
    "seat open": "bot open",
    "seat close": "bot close",
    "seat show": "bot show",
    "agent enable": "bot enable",
    "agent disable": "bot disable",
    "agent show": "bot show",
    "loop brief": "brief",
    "loop result": "result",
    "loop candidate": "candidate",
    "loop review": "review",
    "loop report": "report",
    "loop triage": "triage",
    "loop execution": "execution record",
}

ALIASES: dict[str, str] = {**VISIBLE_ALIASES, **COMPAT_ALIASES}

#: The visible leaf paths, used to leave an already-grouped command untouched.
VISIBLE_PATHS: frozenset[str] = frozenset(VISIBLE_ALIASES) | {
    "init",
    "import",
    "approve",
    "consent",
    "check list",
    "sync driver",
    "types",
    "next",
    "model",
    "explain",
    "why",
    "serve daemon",
    "bot list",
    "bot grant",
    "bot revoke",
    "bot open",
    "bot close",
    "bot show",
    "bot packet",
    "bot enable",
    "bot disable",
    "loop new",
    "loop start",
    "loop advance",
    "loop done",
    "loop drop",
    "loop add",
    "loop remove",
    "loop show",
}

#: Flat names accepted for continuity and where they move in the grouped surface.
LEGACY_TO_SURFACE: dict[str, str] = {
    "status": "read status",
    "map": "read map",
    "loops": "read loops",
    "digest": "read digest",
    "find": "read find",
    "show": "read show",
    "ledger": "read ledger",
    "cto brief": "overview",
    "add": "change add",
    "update": "change update",
    "move": "change move",
    "link": "change link",
    "rename": "change rename",
    "relocate": "change repath",
    "check": "check declare",
    "verify": "check run",
    "brief": "work brief",
    "result": "work result",
    "candidate": "work candidate",
    "review": "work review",
    "report": "work report",
    "triage": "work triage",
    "execution record": "work execution",
    "ci": "gate",
    "doctor": "ops doctor",
    "reindex": "ops reindex",
    "codegraph setup": "ops codegraph setup",
    "codegraph refresh": "ops codegraph refresh",
    "codegraph status": "ops codegraph status",
    "codegraph adopt": "ops codegraph adopt",
    "migrate": "ops migrate",
    "upgrade": "ops upgrade",
    "delegate": "ops delegate",
    "rollback": "ops rollback",
    "pack list": "ops pack list",
    "pack show": "ops pack show",
    "pack validate": "ops pack validate",
    "pack create": "ops pack create",
    "pack use": "ops pack use",
    "measure versions": "ops measure versions",
    "measure fix": "ops measure fix",
    "measure usage": "ops measure usage",
    "measure calls": "ops measure calls",
    "sync": "ops sync",
    "sync install": "ops sync install",
    "sync driver": "sync driver",
    "adapters sync": "ops adapters render",
    "mcp serve": "serve mcp",
    "ui serve": "serve ui",
    "inbox": "overview",
    "read brief": "overview",
    "repath": "change repath",
    "adapters render": "ops adapters render",
    "ops gate": "gate",
    "ops sync driver": "sync driver",
    "ops adapters sync": "ops adapters render",
    "seat list": "bot list",
    "seat grant": "bot grant",
    "seat revoke": "bot revoke",
    "seat open": "bot open",
    "seat close": "bot close",
    "seat show": "bot show",
    "agent enable": "bot enable",
    "agent disable": "bot disable",
    "agent show": "bot show",
    "loop brief": "work brief",
    "loop result": "work result",
    "loop candidate": "work candidate",
    "loop review": "work review",
    "loop report": "work report",
    "loop triage": "work triage",
    "loop execution": "work execution",
}

#: Old group heads kept for one release; each names the group that replaced it.
LEGACY_GROUPS: dict[str, str] = {
    "seat": "bot",
    "agent": "bot",
}

_LAUNCHER_REPLACEMENT = (
    "the rail no longer launches agents: run the work in your own tool, read the "
    "context with `rail work brief <item>`, then record the commit with "
    "`rail work candidate <item> --commit <sha>`"
)

#: Launcher commands that were removed, each with the text that replaces it.
REMOVED_COMMANDS: dict[str, str] = {
    name: _LAUNCHER_REPLACEMENT
    for name in (
        "dispatch",
        "loop dispatch",
        "merge",
        "loop merge",
        "cto tick",
        "loop tick",
    )
}
#: The old write flags on the read-only doctor; repair is its own tool now.
_REPAIR_MOVED = "repairing the store is a write, so it has its own tool: run `rail ops repair`"
REMOVED_FLAGS: dict[str, str] = {
    "doctor --repair": _REPAIR_MOVED,
    "doctor --fix": _REPAIR_MOVED,
    "ops doctor --repair": _REPAIR_MOVED,
    "ops doctor --fix": _REPAIR_MOVED,
}

for _alias, _target in LEGACY_TO_SURFACE.items():
    if _target not in VISIBLE_PATHS:
        raise ValueError(f"legacy command {_alias!r} points outside the surface {_target!r}")
del _alias, _target

#: Flags an alias supplies when the caller does not name them.
ALIAS_DEFAULTS: dict[str, dict[str, object]] = {
    "sync install": {"install": True},
    "ops sync install": {"install": True},
}

#: One sentence for a group head that has no single canonical tool.
GROUP_SUMMARIES: dict[str, str] = {
    "read": "Inspect the map, the picture, items, activity and candidates.",
    "change": "Add, update, link, move, propose, rename and repath documents.",
    "check": "List, declare or run Checks.",
    "work": "Record results, candidates and reports, and triage work.",
    "ops": "Maintain the store, packs, sync, adapters, code graph and measurements.",
    "pack": "Inspect, validate, create and switch packs.",
    "sync": "Integrate clone changes or install git drivers.",
    "adapters": "Render the managed agent files and skills.",
    "measure": "Compare versions, roll up recorded effort and check whether a fix recurred.",
    "serve": "Open an MCP or HTTP transport.",
    "bot": "See which bots hold which roles, and manage them.",
    "loop": "Create, start, advance, close or drop a loop, and change its tasks.",
}
for _old, _group in LEGACY_GROUPS.items():
    if _group not in GROUP_SUMMARIES:
        raise ValueError(f"legacy group {_old!r} points outside the surface {_group!r}")
del _old, _group

#: Aliases whose surface wording differs from their canonical tool.
ALIAS_SUMMARIES: dict[str, str] = {
    "overview": "The daily starting page: approval, executable work, waits and quality.",
    "read map": "The project map: where we are, the whole tree, one branch, a search or what moved.",
    "read loops": "Every live loop as one lane: recipe, current step, owner and its tasks.",
    "gate": "Gate the store: doctor issues, approval and done gates; never runs Checks.",
    "change repath": "Move every document to the path its placement renders now.",
    "ops adapters render": "Render the managed instruction blocks and one skill file per skill Note.",
    "ops delegate": "Name one lead and the operational actions the charter lets it run.",
    "ops sync install": "Install the git merge drivers for store-only clones.",
}
for _alias in ALIAS_SUMMARIES:
    if _alias not in VISIBLE_ALIASES:
        raise ValueError(f"summary {_alias!r} does not name a visible alias")
del _alias

for _alias, _canonical in ALIASES.items():
    if _canonical in ALIASES:
        raise ValueError(f"alias {_alias!r} points at another alias {_canonical!r}")
    if not _canonical.strip() or _alias == _canonical:
        raise ValueError(f"alias {_alias!r} does not name a distinct canonical tool")
del _alias, _canonical


def removed_message(name: str) -> str:
    """What a call to the removed command or flag ``name`` is told."""
    replacement = REMOVED_FLAGS.get(name) or REMOVED_COMMANDS[name]
    return f"`rail {name}` was removed: {replacement}"


def canonical_tool(name: str) -> str:
    """The canonical tool a surface name resolves to."""
    return ALIASES.get(name, name)


def alias_defaults(name: str) -> dict[str, object]:
    """Arguments an alias supplies unless the caller overrides them."""
    return dict(ALIAS_DEFAULTS.get(name, {}))


def canonical_methods(names: Iterable[str]) -> frozenset[str]:
    """Canonicalise a profile's allowed methods for comparison."""
    return frozenset(canonical_tool(name) for name in names)
