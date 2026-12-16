"""The public docs and skills teach the daily start, record and pending loop."""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

TAUGHT = (
    "README.md",
    "docs/how-it-works.md",
    "skills/context-rail/SKILL.md",
    "skills/context-rail-loop/SKILL.md",
)


@pytest.mark.parametrize("rel", TAUGHT)
def test_the_daily_loop_is_taught_where_agents_and_people_read(rel: str) -> None:
    text = (ROOT / rel).read_text(encoding="utf-8")

    assert "rail start" in text, rel
    assert "rail pending" in text, rel


def test_surfaces_and_hooks_are_documented() -> None:
    how = (ROOT / "docs/how-it-works.md").read_text(encoding="utf-8")

    assert "--surface" in how
    assert "--audience" in how
    assert "--hooks" in how
    assert "rail task submit" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_derived_context_on_code_is_taught() -> None:
    how = (ROOT / "docs/how-it-works.md").read_text(encoding="utf-8")

    for phrase in ("Context on this code", "Context this change crosses", "Code touched"):
        assert phrase in how, phrase
    for rel in ("skills/context-rail/SKILL.md", "skills/context-rail-loop/SKILL.md"):
        assert "Context on this code" in (ROOT / rel).read_text(encoding="utf-8"), rel


@pytest.mark.parametrize(
    "rel",
    (
        "docs/how-it-works.md",
        "skills/context-rail/SKILL.md",
        "skills/context-rail-ops/SKILL.md",
    ),
)
def test_anchoring_a_rule_to_code_and_checking_it_in_ci_is_taught(rel: str) -> None:
    text = (ROOT / rel).read_text(encoding="utf-8")

    assert "anchor_unresolved" in text, rel
    if rel != "skills/context-rail-ops/SKILL.md":
        assert "--anchor" in text, rel


@pytest.mark.parametrize(
    "rel",
    (
        "docs/how-it-works.md",
        "skills/context-rail/SKILL.md",
        "skills/context-rail-loop/SKILL.md",
    ),
)
def test_the_project_vocabulary_and_scope_drift_are_taught(rel: str) -> None:
    text = (ROOT / rel).read_text(encoding="utf-8")

    for phrase in ("alias propose", "alias accept", "outside_area"):
        assert phrase in text, (rel, phrase)
