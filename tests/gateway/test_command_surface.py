"""The grouped command surface: aliases, defaults and the visible help."""

from __future__ import annotations

from pathlib import Path

import pytest

from context_rail.core.result import is_ok
from context_rail.core.tool_names import ALIASES, canonical_tool
from context_rail.gateway.gateway import invoke
from context_rail.gateway.tools import SURFACE_TOOLS, TOOLS
from helpers import run_cli, run_git


def test_aliases_resolve_to_canonical_tools() -> None:
    assert canonical_tool("read status") == "status"
    assert canonical_tool("change repath") == "relocate"
    assert canonical_tool("check run") == "verify"
    assert canonical_tool("loop candidate") == "candidate"
    assert canonical_tool("gate") == "ci"
    assert canonical_tool("overview") == "cto brief"
    assert canonical_tool("ops measure usage") == "measure usage"
    assert canonical_tool("status") == "status"


RENAMED_COMMANDS = (
    ("seat list", "bot list"),
    ("seat grant", "bot grant"),
    ("seat revoke", "bot revoke"),
    ("seat open", "bot open"),
    ("seat close", "bot close"),
    ("seat show", "bot show"),
    ("agent enable", "bot enable"),
    ("agent disable", "bot disable"),
    ("agent show", "bot show"),
    ("loop brief", "work brief"),
    ("loop result", "work result"),
    ("loop candidate", "work candidate"),
    ("loop review", "work review"),
    ("loop report", "work report"),
    ("loop triage", "work triage"),
    ("loop execution", "work execution"),
)


@pytest.mark.parametrize(("legacy", "current"), RENAMED_COMMANDS)
def test_a_renamed_command_and_its_legacy_spelling_agree(
    legacy: str, current: str
) -> None:
    from context_rail.cli import _expand_legacy

    assert canonical_tool(legacy) == canonical_tool(current)
    assert _expand_legacy(legacy.split()) == current.split()


def test_the_loop_group_keeps_one_meaning() -> None:
    """The new `loop` group is the lifecycle; old `loop` verbs still name work."""
    from context_rail.core.tool_names import GROUP_SUMMARIES, VISIBLE_ALIASES

    assert "loop" in GROUP_SUMMARIES
    assert not [alias for alias in VISIBLE_ALIASES if alias.startswith("loop ")]
    assert "work" in GROUP_SUMMARIES
    assert canonical_tool("loop brief") == "brief"
    assert canonical_tool("loop result") == "result"
    assert canonical_tool("loop new") == "loop new"


def test_the_old_group_heads_reach_their_groups() -> None:
    """A bare old group head still parses, and a named subcommand wins."""
    from context_rail.cli import _expand_legacy
    from context_rail.core.tool_names import LEGACY_GROUPS

    assert LEGACY_GROUPS == {"seat": "bot", "agent": "bot"}
    for old, current in LEGACY_GROUPS.items():
        assert _expand_legacy([old]) == [current]
        assert _expand_legacy([old, "--help"]) == [current, "--help"]
    assert _expand_legacy(["loop", "result", "i"]) == ["work", "result", "i"]
    assert _expand_legacy(["loop", "new", "batch", "--recipe", "simple"]) == [
        "loop",
        "new",
        "batch",
        "--recipe",
        "simple",
    ]


def test_every_alias_points_at_a_real_tool() -> None:
    canonical = {tool.name for tool in TOOLS}
    assert set(ALIASES.values()) <= canonical


def test_surface_hides_the_flat_names_but_keeps_them_visible_to_the_parser() -> None:
    names = {tool.name for tool in SURFACE_TOOLS}
    assert {
        "read status",
        "change repath",
        "check run",
        "work candidate",
        "gate",
        "ops doctor",
        "ops pack list",
        "serve mcp",
        "sync driver",
    } <= names
    assert "status" not in names
    visible = {tool.name for tool in SURFACE_TOOLS if not tool.hidden}
    assert "read status" in visible
    assert "status" not in visible
    assert "sync driver" not in visible
    assert "init" in visible and "approve" in visible
    assert "consent" in visible
    assert "bot grant" in names and "bot grant" in visible
    assert "seat grant" not in names and "loop brief" not in names


def test_bot_list_is_a_visible_surface_leaf() -> None:
    from context_rail.core.tool_names import GROUP_SUMMARIES, VISIBLE_PATHS
    from context_rail.gateway.tools import VISIBLE_PATHS as TOOL_PATHS

    canonical = {tool.name: tool for tool in TOOLS}
    surface = {tool.name: tool for tool in SURFACE_TOOLS}

    assert canonical["bot list"].permission == "read"
    assert canonical["bot list"].daemon is False
    assert "bot list" in VISIBLE_PATHS and "bot list" in TOOL_PATHS
    assert surface["bot list"].hidden is False
    assert "bot" in GROUP_SUMMARIES and "seat" not in GROUP_SUMMARIES


def test_legacy_commands_expand_to_the_grouped_surface() -> None:
    from context_rail.cli import _expand_legacy

    assert _expand_legacy(["status"]) == ["read", "status"]
    assert _expand_legacy(["--store", "s", "candidate", "i"]) == [
        "--store",
        "s",
        "work",
        "candidate",
        "i",
    ]
    assert _expand_legacy(["sync", "--install"]) == ["ops", "sync", "install"]
    assert _expand_legacy(["check", "run", "x"]) == ["check", "run", "x"]
    assert _expand_legacy(["check", "smoke"]) == ["check", "declare", "smoke"]
    assert _expand_legacy(["sync", "driver", "doc", "b", "o", "t", "p"]) == [
        "sync",
        "driver",
        "doc",
        "b",
        "o",
        "t",
        "p",
    ]
    assert _expand_legacy(["ops", "sync", "driver", "doc", "b", "o", "t", "p"]) == [
        "sync",
        "driver",
        "doc",
        "b",
        "o",
        "t",
        "p",
    ]
    assert _expand_legacy(["ops", "adapters", "sync"]) == [
        "ops",
        "adapters",
        "render",
    ]


def test_the_no_daemon_flag_does_not_hide_a_legacy_command() -> None:
    from context_rail.cli import _expand_legacy

    assert _expand_legacy(["--no-daemon", "status"]) == ["--no-daemon", "read", "status"]
    assert _expand_legacy(["--store", "s", "--no-daemon", "show", "x"]) == [
        "--store",
        "s",
        "--no-daemon",
        "read",
        "show",
        "x",
    ]


@pytest.mark.parametrize(
    ("alias", "canonical", "args"),
    [
        ("read status", "status", {}),
        ("overview", "cto brief", {}),
        ("gate", "ci", {}),
        ("change repath", "relocate", {"dry_run": True}),
        ("ops adapters render", "adapters sync", {"dry_run": True}),
        ("ops measure usage", "measure usage", {"group_by": "item"}),
        ("check run", "verify", {"target": "missing"}),
    ],
)
def test_gateway_runs_grouped_aliases(
    store_factory, alias: str, canonical: str, args: dict
) -> None:
    store = store_factory(docs=3)
    via_alias = invoke(alias, args, store=store, actor="cto")
    via_canonical = invoke(canonical, args, store=store, actor="cto")
    assert via_alias == via_canonical


def test_ops_sync_install_supplies_the_install_default(tmp_path: Path) -> None:
    roots = [tmp_path / "alias", tmp_path / "canonical"]
    stores: list[Path] = []
    for root in roots:
        root.mkdir()
        run_git(root, "init", "-b", "main")
        initialized = invoke("init", {"dir": str(root), "scaffold": True}, actor="human")
        assert is_ok(initialized), initialized
        stores.append(Path(initialized["value"]["store"]))

    aliased = invoke("ops sync install", {}, store=stores[0], actor="cto")
    direct = invoke("sync", {"install": True}, store=stores[1], actor="cto")

    assert is_ok(aliased), aliased
    assert is_ok(direct), direct
    assert (stores[0] / ".gitattributes").is_file()
    assert (stores[1] / ".gitattributes").is_file()


def test_cli_help_shows_the_grouped_surface(tmp_path: Path) -> None:
    proc = run_cli(tmp_path, "--help")

    assert proc.returncode == 0
    text = proc.stdout
    for name in (
        "init",
        "approve",
        "overview",
        "read",
        "change",
        "check",
        "work",
        "gate",
        "ops",
        "serve",
        "bot",
        "loop",
    ):
        assert f"\n    {name}" in text, name
    for hidden in (
        "status",
        "digest",
        "find",
        "show",
        "ledger",
        "add",
        "update",
        "move",
        "link",
        "rename",
        "relocate",
        "verify",
        "report",
        "triage",
        "ci",
        "doctor",
        "reindex",
        "migrate",
        "rollback",
        "pack",
        "sync",
        "adapters",
        "measure",
        "mcp",
        "ui",
    ):
        assert f"\n    {hidden} " not in text, hidden


HUMAN = {"RAIL_ACTOR": "human"}


def test_cli_grouped_aliases_run_and_old_names_still_work(tmp_path: Path) -> None:
    run_git(tmp_path, "init", "-b", "main")
    initialized = run_cli(tmp_path, "--actor", "human", "init", "--dir", str(tmp_path))
    assert initialized.returncode == 0, initialized.stdout

    assert run_cli(tmp_path, "read", "status", env=HUMAN).returncode == 0
    assert run_cli(tmp_path, "overview", env=HUMAN).returncode == 0
    assert run_cli(tmp_path, "read", "find", "--limit", "1", env=HUMAN).returncode == 0
    assert run_cli(tmp_path, "change", "add", "task", "Alias task", env=HUMAN).returncode == 0
    assert run_cli(tmp_path, "ops", "adapters", "render", "--dry-run", env=HUMAN).returncode == 0
    assert run_cli(tmp_path, "change", "repath", "--dry-run", env=HUMAN).returncode == 0
    assert run_cli(tmp_path, "ops", "sync", "install", env=HUMAN).returncode == 0
    assert run_cli(tmp_path, "serve", "ui", "--help", env=HUMAN).returncode == 0

    assert run_cli(tmp_path, "status", env=HUMAN).returncode == 0
    assert run_cli(tmp_path, "relocate", "--dry-run", env=HUMAN).returncode == 0
    assert run_cli(tmp_path, "ci", env=HUMAN).returncode in (0, 1)
    assert run_cli(tmp_path, "verify", "--help", env=HUMAN).returncode == 0


def test_doctor_has_no_writing_parameters() -> None:
    tool = next(t for t in TOOLS if t.name == "doctor")
    names = {param.name for param in tool.params}
    assert "repair" not in names and "fix" not in names


def test_doctor_repair_is_a_write_tool() -> None:
    tool = next(t for t in TOOLS if t.name == "doctor repair")
    assert tool.permission == "write"
    assert canonical_tool("ops repair") == "doctor repair"


def test_loop_result_alias_and_schema_flags() -> None:
    assert canonical_tool("loop result") == "result"
    assert canonical_tool("work result") == "result"
    tool = next(t for t in TOOLS if t.name == "result")
    assert tool.permission == "write"
    assert tool.daemon is False
    names = {param.name for param in tool.params}
    assert names == {
        "item",
        "body_file",
        "commit",
        "outcome",
        "set",
        "model",
        "harness",
        "verify",
        "worktree",
        "key",
    }
    assert "path" not in names and "title" not in names
    body_param = next(p for p in tool.params if p.name == "body_file")
    assert body_param.path is True
    commit_param = next(p for p in tool.params if p.name == "commit")
    assert "prefix" in commit_param.help.lower() and "head" not in commit_param.help.lower()
    surface = {t.name: t for t in SURFACE_TOOLS}
    assert "work result" in surface and surface["work result"].hidden is False
    assert "loop result" not in surface


def test_loop_review_alias_and_optional_commit_flags() -> None:
    assert canonical_tool("loop review") == "review"
    tool = next(t for t in TOOLS if t.name == "review")
    assert tool.permission == "write"
    assert tool.daemon is False
    assert tool.handler == "context_rail.gateway.handlers.reviews:record_review"
    params = {param.name: param for param in tool.params}
    assert set(params) == {
        "item",
        "commit",
        "result",
        "verdict",
        "notes_file",
        "set",
        "model",
        "harness",
        "close",
        "key",
    }
    assert params["commit"].required is False
    assert params["result"].required is False
    assert params["notes_file"].path is True
    assert params["set"].repeat is True

