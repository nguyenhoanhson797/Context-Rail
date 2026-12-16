"""Every tool names the surface it belongs to, and every alias reaches one."""

from __future__ import annotations

from context_rail.core.tool_names import ALIASES, canonical_tool
from context_rail.gateway.tools import AUDIENCES, SURFACES, TOOLS


def test_every_tool_names_a_known_surface() -> None:
    unknown = {tool.name: tool.surface for tool in TOOLS if tool.surface not in SURFACES}

    assert unknown == {}
    assert AUDIENCES == SURFACES
    assert all(tool.summary.strip() for tool in TOOLS)


def test_every_alias_resolves_to_a_tagged_tool() -> None:
    by_name = {tool.name: tool for tool in TOOLS}

    untagged = sorted(
        alias
        for alias in ALIASES
        if by_name.get(canonical_tool(alias)) is None
        or by_name[canonical_tool(alias)].surface not in SURFACES
    )

    assert untagged == []
