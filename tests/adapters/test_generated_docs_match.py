"""Generated adapter files follow the live tool, surface and adapter registry.

An agent trusts the managed block and the mirrored harness files. A command
that no longer exists, names a tool outside the surface it is written for, or a
generated file that drifts from the registry is worse than a stale page: the
agent runs it, reads a tombstone, and reports work it never did.
"""

from __future__ import annotations

import re
from pathlib import Path

from command_names import command_tool, rail_commands
from context_rail.core.util import load_yaml
from context_rail.gateway.gateway import invoke
from context_rail.gateway.tools import AUDIENCES, SURFACES, TOOLS, listed_names
from context_rail.store import adapters
from helpers import as_human

ROOT = Path(__file__).resolve().parents[2]

#: Words the deleted launcher used. None may appear as instruction in a
#: generated file, in any casing.
_LAUNCHER_WORDS = (
    "loop dispatch",
    "loop merge",
    "loop tick",
    "droid exec",
    "run record",
    "worktree",
)

_HARNESS_WORDS = re.compile(r"\b(claude|gemini|droid|codex)\b", re.IGNORECASE)
_CURSOR_TARGET = re.compile(r"\bCursor\b|\.cursor[/\\]rules")
_HARNESS_FILES = re.compile(r"\.claude\b|CLAUDE\.md|GEMINI\.md", re.IGNORECASE)
_NATIVE_SUBAGENT = re.compile(r"\b(spawn_agent|delegate_task)\b")
_BY_NAME = {tool.name: tool for tool in TOOLS}


def _payload(
    store: Path, harness: list[str], *, delegation: bool = False
) -> list[tuple[str, str]]:
    """Every generated file's text, keyed by its adapter-relative path."""
    args: dict[str, object] = {"harness": harness}
    if delegation:
        args["delegation"] = True
        args["confirm"] = "FORCE ADAPTERS adapters"
        with as_human():
            result = invoke("adapters sync", args, store=store, actor=None)
    else:
        result = invoke("adapters sync", args, store=store, actor="cto")
    assert result["ok"] is True, result
    root = store.parent
    return [
        (rel, (root / rel).read_text(encoding="utf-8"))
        for rel in result["value"]["written"]
    ]


_DELEGATION_PATHS = frozenset(
    {
        adapters.CLAUDE_DELEGATION_REL,
        adapters.CURSOR_DELEGATION_REL,
        adapters.GEMINI_DELEGATION_REL,
    }
)


def _allowed_surfaces(rel: str) -> set[str]:
    """The tool surfaces a generated artifact may name for its caller."""
    if rel in _DELEGATION_PATHS:
        return {"agent", "lead"}
    if rel.startswith(".claude/agents/"):
        return {"agent", "lead"}
    if rel == adapters.CLAUDE_SETTINGS_REL:
        return {"agent"}
    if rel.endswith("SKILL.md"):
        return {"agent"}
    return {"agent"}


def _artifact_issues(files: dict[str, str]) -> list[tuple[str, str, str]]:
    """Every generated command that is dead or outside its caller's surface."""
    issues: list[tuple[str, str, str]] = []
    for rel, body in files.items():
        allowed = _allowed_surfaces(rel)
        for raw in rail_commands(body):
            canonical = command_tool(raw)
            if canonical is None:
                issues.append((rel, raw, "unknown"))
                continue
            surface = _BY_NAME[canonical].surface
            if surface not in allowed:
                issues.append((rel, raw, f"surface {surface} outside {sorted(allowed)}"))
    return issues


def test_every_generated_command_reaches_tool_and_caller_surface(
    approved_store: Path,
) -> None:
    files = dict(_payload(approved_store, ["agents", "claude", "cursor", "gemini"]))
    files.update(
        _payload(approved_store, ["claude", "cursor", "gemini"], delegation=True)
    )
    assert files
    assert _DELEGATION_PATHS <= set(files)
    seen = sum(len(rail_commands(body)) for body in files.values())
    assert seen > 20, f"only {seen} commands found; the payload lost its commands"
    assert _artifact_issues(files) == []
    skill_files = dict(_payload(approved_store, ["agents"]))
    assert all(rel not in skill_files for rel in files if rel.endswith("SKILL.md"))


def test_a_generated_artifact_outside_its_surface_is_reported() -> None:
    files = {
        "CLAUDE.md": "Run `rail ops migrate` and `rail change move t1 done`.\n",
        ".agents/skills/bad/SKILL.md": "Run `rail no-such-tool`.\n",
    }

    issues = _artifact_issues(files)

    assert any("ops migrate" in raw and "outside" in why for _rel, raw, why in issues)
    assert any("change move" in raw and "outside" in why for _rel, raw, why in issues)
    assert any("no-such-tool" in raw and why == "unknown" for _rel, raw, why in issues)


def test_generated_files_name_no_launcher_command(approved_store: Path) -> None:
    files = _payload(approved_store, ["agents", "claude", "cursor", "gemini"])
    files += _payload(approved_store, ["claude", "cursor", "gemini"], delegation=True)
    for rel, body in files:
        lowered = body.lower()
        for word in _LAUNCHER_WORDS:
            assert word not in lowered, (rel, word)


def test_the_managed_block_names_only_agent_surface_steps(
    approved_store: Path,
) -> None:
    files = dict(_payload(approved_store, ["claude"]))
    body = files["CLAUDE.md"]
    for step in (
        "rail start",
        "rail work brief",
        "rail read show",
        "rail why",
        "rail next",
        "rail task submit",
        "rail task review",
        "rail check run",
        "rail pending",
    ):
        assert step in body, step
    assert "The rail does not run agents" in body
    for outside in (
        "rail change move",
        "rail types",
        "rail ops ",
        "rail serve ",
        "rail bot enable",
    ):
        assert outside not in body, outside


def test_every_tool_names_a_surface_summary_and_registered_targets(
    approved_store: Path,
) -> None:
    assert SURFACES == AUDIENCES
    assert {tool.name: tool.surface for tool in TOOLS if tool.surface not in SURFACES} == {}
    assert all(tool.summary.strip() for tool in TOOLS)
    assert len(listed_names("agent")) <= 16
    assert adapters.CAPABILITIES == ("instructions", "skills", "delegation", "hooks")
    for target in adapters.TARGETS:
        assert target.name in adapters.HARNESSES
        assert set(target.capabilities) <= set(adapters.CAPABILITIES)
    assert set(adapters.HARNESSES) == {"agents", "claude", "cursor", "gemini"}


def test_rendering_twice_is_byte_identical(approved_store: Path, skill_store: Path) -> None:
    for store, harness, delegated in (
        (
            approved_store,
            ["agents", "claude", "cursor", "gemini"],
            ["claude", "cursor", "gemini"],
        ),
        (skill_store, ["agents"], None),
    ):
        first = _payload(store, harness)
        if delegated is not None:
            first += _payload(store, delegated, delegation=True)
        root = store.parent
        first_bytes = {rel: (root / rel).read_bytes() for rel, _body in first}
        for rel in first_bytes:
            (root / rel).unlink()
        second = dict(_payload(store, harness))
        if delegated is not None:
            second.update(_payload(store, delegated, delegation=True))
        assert {rel: (root / rel).read_bytes() for rel in first_bytes} == first_bytes
        assert {rel: body for rel, body in first} == second


def test_skill_command_block_agrees_with_the_registry(skill_store: Path) -> None:
    source = skill_store / "workspace/skills/test-first.md"
    text = source.read_text(encoding="utf-8")
    lines = text.splitlines()
    lines.insert(2, "allowed_tools: [Read, Bash(git:*)]")
    source_body = (
        text.rstrip("\n").split("\n---\n", 1)[-1]
        + "\n\nRun `rail start`, record with `rail task submit`, then `rail pending`.\n"
    )
    source.write_text(
        "\n".join(lines[: lines.index("---", 1) + 1])
        + "\n"
        + source_body,
        encoding="utf-8",
        newline="\n",
    )
    files = dict(_payload(skill_store, ["agents"]))
    skill = files[".agents/skills/test-first/SKILL.md"]
    front = load_yaml(front_part(skill))
    assert front["allowed-tools"] == ["Read", "Bash(git:*)"]
    assert _artifact_issues({".agents/skills/test-first/SKILL.md": skill}) == []
    for step in ("rail start", "rail task submit", "rail pending"):
        assert step in skill


def test_a_skill_note_with_a_dead_or_operator_command_is_reported(
    skill_store: Path, tmp_path: Path
) -> None:
    body = tmp_path / "bad-skill.md"
    body.write_text(
        "Run `rail ops migrate` and `rail no-such-tool`.\n", encoding="utf-8", newline="\n"
    )
    added = invoke(
        "add",
        {
            "preset": "skill",
            "title": "bad-skill",
            "set": ["description=Names commands outside its surface"],
            "body_file": str(body),
        },
        store=skill_store,
        actor="cto",
    )
    assert added["ok"] is True, added
    files = dict(_payload(skill_store, ["agents"]))
    bad = ".agents/skills/bad-skill/SKILL.md"
    assert bad in files
    issues = _artifact_issues({bad: files[bad]})
    assert any("ops migrate" in raw and "outside" in why for _rel, raw, why in issues)
    assert any("no-such-tool" in raw and why == "unknown" for _rel, raw, why in issues)


def front_part(text: str) -> str:
    """The leading YAML frontmatter block of a generated skill file."""
    parts = text.split("---\n")
    return parts[1]


def _harness_name_issues(text: str) -> list[str]:
    issues: list[str] = []
    for pattern in (
        _HARNESS_WORDS,
        _CURSOR_TARGET,
        _HARNESS_FILES,
        _NATIVE_SUBAGENT,
    ):
        issues.extend(match.group(0) for match in pattern.finditer(text))
    return issues


def test_no_harness_name_appears_in_engine_code_outside_adapters() -> None:
    allowed = ROOT / "src/context_rail/store/adapters.py"
    found: list[tuple[str, str]] = []
    for path in sorted((ROOT / "src/context_rail").rglob("*.py")):
        if path == allowed:
            continue
        for issue in _harness_name_issues(path.read_text(encoding="utf-8")):
            found.append((path.relative_to(ROOT).as_posix(), issue))
    assert found == []


def test_the_harness_scanner_reports_forbidden_literals() -> None:
    sample = "name = 'claude'\npath = '.cursor/rules/x'\ntool = 'spawn_agent'\n"
    assert _harness_name_issues(sample)
    assert _harness_name_issues("cursor = 0\nfor cursor in rows:\n") == []
