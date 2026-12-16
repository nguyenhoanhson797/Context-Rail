"""The generated AGENTS.md is a short first contact that starts with ``rail start``."""

from __future__ import annotations

from pathlib import Path

from context_rail.gateway.gateway import invoke

MAX_LINES = 40
MAX_CHARS = 2500


def _block(store: Path) -> str:
    result = invoke("adapters sync", {}, store=store, actor="cto")
    assert result["ok"] is True, result
    return (store.parent / "AGENTS.md").read_text(encoding="utf-8")


def test_the_generated_agents_block_starts_with_the_session_loop(skill_store: Path) -> None:
    text = _block(skill_store)

    for phrase in (
        "rail start",
        "rail work brief",
        "rail read show",
        "rail why",
        "rail next",
        "next_step",
        "rail pending",
        "rail task submit",
        "rail task review",
        "rail check run",
        "Never parse",
        "the `command` the refusal names",
        "human signature you did not receive",
    ):
        assert phrase in text, phrase
    for outside in (
        "rail change move",
        "rail types",
        "rail ops ",
        "rail serve ",
        "rail bot enable",
    ):
        assert outside not in text, outside


def test_the_agents_block_stays_short(skill_store: Path) -> None:
    text = _block(skill_store)
    block = text[text.index("# Context Rail") :]

    assert len(block.splitlines()) <= MAX_LINES
    assert len(block) <= MAX_CHARS


def test_the_agents_block_has_no_stale_agent_command(skill_store: Path) -> None:
    assert "rail agent" not in _block(skill_store)
