"""Session hooks are opt-in, human-installed and owned by the digest rail recorded."""

from __future__ import annotations

import json
from pathlib import Path

from context_rail.core.result import is_ok
from context_rail.gateway.gateway import invoke
from helpers import as_human

PHRASE = "FORCE ADAPTERS adapters"
HOOKS = ".claude/settings.json"


def _install(store: Path) -> dict:
    with as_human():
        return invoke(
            "adapters sync",
            {"harness": ["claude"], "hooks": True, "confirm": PHRASE},
            store=store,
            actor=None,
        )


def _settings(store: Path) -> Path:
    return store.parent / HOOKS


def test_the_first_hooks_render_writes_the_session_commands(approved_store: Path) -> None:
    result = _install(approved_store)

    assert is_ok(result), result
    document = json.loads(_settings(approved_store).read_text(encoding="utf-8"))
    commands = {
        event: group["hooks"][0]["command"]
        for event, [group] in document["hooks"].items()
    }
    assert commands == {
        "SessionStart": "rail start --format hook",
        "Stop": "rail pending --format hook",
    }


def test_a_later_render_keeps_the_hooks_and_is_idempotent(approved_store: Path) -> None:
    assert is_ok(_install(approved_store))
    before = _settings(approved_store).read_bytes()

    later = invoke("adapters sync", {"harness": ["claude"]}, store=approved_store, actor="cto")

    assert is_ok(later), later
    assert HOOKS in later["value"]["unchanged"]
    assert _settings(approved_store).read_bytes() == before


def test_an_agents_first_hooks_render_is_refused_as_human_only(approved_store: Path) -> None:
    refused = invoke(
        "adapters sync",
        {"harness": ["claude"], "hooks": True},
        store=approved_store,
        actor="cto",
    )

    assert not is_ok(refused)
    assert refused["error"]["code"] == "PERMISSION_DENIED"
    assert not _settings(approved_store).exists()


def test_a_settings_file_rail_did_not_write_is_never_overwritten(approved_store: Path) -> None:
    mine = '{"permissions": {"allow": ["Bash(git status)"]}}\n'
    _settings(approved_store).parent.mkdir(parents=True, exist_ok=True)
    _settings(approved_store).write_text(mine, encoding="utf-8", newline="\n")

    refused = _install(approved_store)

    assert not is_ok(refused)
    assert refused["error"]["code"] == "CONFLICT"
    assert HOOKS in refused["error"]["details"]["refused"]
    assert _settings(approved_store).read_text(encoding="utf-8") == mine


def test_a_hand_edited_hooks_file_is_refused_on_the_next_render(approved_store: Path) -> None:
    assert is_ok(_install(approved_store))
    _settings(approved_store).write_text('{"hooks": {}}\n', encoding="utf-8", newline="\n")

    refused = invoke("adapters sync", {"harness": ["claude"]}, store=approved_store, actor="cto")

    assert not is_ok(refused)
    assert refused["error"]["code"] == "CONFLICT"
