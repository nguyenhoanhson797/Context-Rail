"""Public docs teach the bot workspace workflow and the work rename."""

from __future__ import annotations

from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_MAIN = (
    "README.md",
    "docs/how-it-works.md",
    "docs/agent-onboarding/README.md",
    "docs/agent-onboarding/references/commands.md",
    "skills/context-rail/SKILL.md",
    "skills/context-rail/references/commands.md",
)


def _read(rel: str) -> str:
    return (_ROOT / rel).read_text(encoding="utf-8")


def _flat(rel: str) -> str:
    return " ".join(_read(rel).split())


def test_the_main_docs_teach_the_bot_commands() -> None:
    combined = "\n".join(_read(rel) for rel in _MAIN)
    for phrase in (
        "rail bot grant",
        "rail bot open",
        "rail bot whoami",
        "rail today",
        "rail task",
    ):
        assert phrase in combined, phrase
    for rel in _MAIN:
        assert "rail bot" in _read(rel), rel
    for rel in (
        "docs/agent-onboarding/AGENTS.template.md",
        "skills/context-rail-loop/SKILL.md",
    ):
        assert "rail bot" in _read(rel), rel


def test_the_workspace_modes_and_the_daily_flow() -> None:
    for rel in (
        "docs/how-it-works.md",
        "docs/agent-onboarding/references/commands.md",
        "skills/context-rail/SKILL.md",
    ):
        flat = _flat(rel)
        for phrase in (
            "none",
            "external",
            "hosted",
            "rail task start",
            "rail task submit",
            "task_claimed",
            "AGENTS.md",
        ):
            assert phrase in flat, (rel, phrase)
        assert (
            "defaults to `none`" in flat
            or "`none` is the default" in flat
            or "`none` (the default)" in flat
        ), rel
    assert "does not need `today`" in _flat("docs/how-it-works.md")
    assert "does not need" in _flat("skills/context-rail/SKILL.md")


def test_handoffs_markers_and_the_native_boundary() -> None:
    for rel in (
        "docs/how-it-works.md",
        "docs/agent-onboarding/references/commands.md",
        "skills/context-rail/SKILL.md",
    ):
        flat = _flat(rel)
        for phrase in (".rail-workspace.json", "--reply", "workspace", "sub-agents"):
            assert phrase in flat, (rel, phrase)
    flat = _flat("docs/how-it-works.md")
    assert "open until" in flat
    assert "native messaging" in flat
    assert "workspace-path" in flat
    skill = _flat("skills/context-rail/SKILL.md")
    assert "whoami" in skill and "diagnostic" in skill


def test_the_work_rename_keeps_the_old_loop_alias() -> None:
    for rel in (
        "README.md",
        "docs/how-it-works.md",
        "skills/context-rail-loop/SKILL.md",
    ):
        text = _read(rel)
        assert "rail work brief" in text, rel
        assert "rail loop brief" in text or "`loop brief`" in text, rel
    for rel in (
        "docs/agent-onboarding/references/commands.md",
        "skills/context-rail/references/commands.md",
    ):
        text = _read(rel)
        assert "rail work brief" in text, rel
        assert "loop" in text and "still resolve" in text, rel


def test_agents_md_names_the_bot_presets_and_the_no_branch_rule() -> None:
    text = _read("AGENTS.md")

    for preset in ("bot-profile", "bot-brief", "bot-handoff", "bot-memory"):
        assert preset in text, preset
    assert "fixed engine vocabulary" in text
    assert "pack-defined preset" in text
    assert "rail work brief|candidate|result|review|report" in text


def test_reserved_bot_names_are_documented() -> None:
    for rel in (
        "skills/context-rail/SKILL.md",
        "skills/context-rail/references/commands.md",
    ):
        flat = _flat(rel)
        assert "reserved-word rule" in flat, rel
        assert "`bot` and `seat` are reserved" in flat, rel


def test_the_docs_describe_the_cto_root_and_bot_workspaces() -> None:
    combined = "\n".join(_flat(rel) for rel in _MAIN)
    for phrase in (
        "bots/<bot>/AGENTS.md",
        "tasks/<task>/CONTEXT.md",
        "bots/<bot>/",
        "project root",
        "RAIL_SESSION",
        "schema 2",
        "human_only",
        "warnings",
        "native delegation",
        "bot:",
        "task:",
        "--body-file",
        "--notes-file",
    ):
        assert phrase in combined, phrase
    assert "tasks/<task>/AGENTS.md" not in combined
    for rel in (
        "docs/how-it-works.md",
        "docs/agent-onboarding/references/commands.md",
        "skills/context-rail/SKILL.md",
    ):
        flat = _flat(rel)
        assert "CONTEXT.md" in flat, rel
        assert "tasks/<task>/AGENTS.md" not in flat, rel
    for rel in (
        "docs/agent-onboarding/README.md",
        "docs/how-it-works.md",
        "skills/context-rail/SKILL.md",
    ):
        flat = _flat(rel)
        assert "human_only" in flat or "human-only" in flat, rel
        assert "verified: false" in flat, rel
