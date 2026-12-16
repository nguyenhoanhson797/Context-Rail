"""The agent and lead listings stay small enough to read on every session."""

from __future__ import annotations

import json

from context_rail.gateway.mcp_schema import input_schema
from context_rail.gateway.tools import TOOLS, listed_names

AGENT_TOOLS = 16
AGENT_CHARS = 10_000
LEAD_EXTRA_CHARS = 12_000


def _chars(names: frozenset[str]) -> int:
    by_name = {tool.name: tool for tool in TOOLS}
    return sum(
        len(name)
        + len(by_name[name].summary)
        + len(json.dumps(input_schema(by_name[name]), separators=(",", ":")))
        for name in names
    )


def _tokens(chars: int) -> int:
    return (chars + 3) // 4


def test_the_agent_listing_fits_its_budget() -> None:
    agent = listed_names("agent")

    assert len(agent) <= AGENT_TOOLS, sorted(agent)
    assert _chars(agent) <= AGENT_CHARS
    assert _tokens(_chars(agent)) <= 2_500


def test_the_lead_listing_adds_within_its_budget() -> None:
    extra = listed_names("lead") - listed_names("agent")

    assert _chars(extra) <= LEAD_EXTRA_CHARS
    assert _tokens(_chars(extra)) <= 3_000
