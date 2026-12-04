"""Public docs teach execute loops, the step gates and the amended vocabulary."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _flat(rel: str) -> str:
    return " ".join((ROOT / rel).read_text(encoding="utf-8").split())


def test_agents_md_states_the_amended_engine_rules() -> None:
    text = _flat("AGENTS.md")

    for phrase in (
        "seven primitives",
        "nine relations",
        "`runs_in`",
        "A pack v3 also names a recipe catalog",
        "a loop is the only interpreter boundary",
        "A live loop gates execution",
        "canvas",
    ):
        assert phrase in text, phrase


def test_the_public_docs_drop_the_old_vocabulary_counts() -> None:
    files = (
        "README.md",
        "docs/how-it-works.md",
        "docs/building-blocks.md",
        "docs/context-rail-v3-guide.html",
        "docs/context-rail-v3-engine-graph.html",
        "docs/agent-onboarding/references/capabilities.md",
        "skills/context-rail/SKILL.md",
    )
    for rel in files:
        flat = _flat(rel)
        for stale in ("six primitives", "eight relations", "6 primitives", "8 relations"):
            assert stale not in flat, (rel, stale)


def test_how_it_works_teaches_execute_loops() -> None:
    flat = _flat("docs/how-it-works.md")

    for phrase in (
        "Execute loops (pack v3)",
        "rail loop new",
        "rail loop start",
        "rail loop advance",
        "rail read loops",
        "loop_required",
        "step gate",
        "canvas",
        "rail today",
        "rail task",
        "master or the human",
    ):
        assert phrase in flat, phrase


def test_skill_command_references_teach_the_loop_surface() -> None:
    files = (
        "skills/context-rail/SKILL.md",
        "skills/context-rail/references/commands.md",
        "skills/context-rail-loop/SKILL.md",
        "docs/agent-onboarding/references/commands.md",
    )
    for rel in files:
        flat = _flat(rel)
        for phrase in (
            "rail read loops",
            "rail loop new",
            "rail loop start",
            "rail loop advance",
            "rail loop done",
            "master or the human",
        ):
            assert phrase in flat, (rel, phrase)


def test_loop_skill_teaches_the_start_and_step_gates() -> None:
    flat = _flat("skills/context-rail-loop/SKILL.md")

    for phrase in (
        "Start gate",
        "Step gate",
        "loop_required",
        "brief_required",
        "rail task",
        "rail today",
        "canvas",
    ):
        assert phrase in flat, phrase


def test_pack_authoring_skill_teaches_recipes_and_canvas() -> None:
    flat = _flat("skills/context-rail-pack-authoring/SKILL.md")

    for phrase in (
        "Loops and recipes (pack version 3)",
        "recipes:",
        "primitive: loop",
        "test_plan",
        "runs_in",
        "canvas",
    ):
        assert phrase in flat, phrase


def test_generated_skills_teach_the_loop_lifecycle() -> None:
    lead = _flat("src/context_rail/skills/rail-coordinate/SKILL.md")

    for phrase in (
        "rail loop new",
        "rail loop start",
        "rail loop advance",
        "rail loop done",
        "loop_required",
        "rail read loops",
        "rail consent",
    ):
        assert phrase in lead, phrase

    header = (
        (ROOT / "skills/context-rail-loop/SKILL.md")
        .read_text(encoding="utf-8")
        .split("\n---", 1)[0]
    )
    assert "modeled loop" in header


def test_public_docs_keep_native_orchestration_native() -> None:
    for rel in (
        "docs/agent-onboarding/references/capabilities.md",
        "docs/agent-onboarding/references/commands.md",
        "skills/context-rail-loop/SKILL.md",
    ):
        flat = _flat(rel)
        assert "sub-agents" in flat, rel
        assert "live messages" in flat, rel
        assert "durable" in flat, rel
