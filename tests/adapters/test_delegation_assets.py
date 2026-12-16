"""Delegation assets: generated, human-first, digest-owned and never spawning."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from context_rail.core.result import is_ok
from context_rail.gateway.gateway import invoke
from context_rail.store import adapters
from helpers import as_human, latest_record, refusal

PHRASE = "FORCE ADAPTERS adapters"
DELEGATION_PATHS = (
    adapters.CLAUDE_DELEGATION_REL,
    adapters.CURSOR_DELEGATION_REL,
    adapters.GEMINI_DELEGATION_REL,
)
COMMANDS = ("rail bot packet", "rail start", "rail task submit", "rail pending")


def _human_sync(
    store: Path,
    harness: list[str] | None,
    *,
    delegation: bool = True,
    confirm: str | None = PHRASE,
    force: bool = False,
) -> dict[str, Any]:
    args: dict[str, Any] = {}
    if harness is not None:
        args["harness"] = harness
    if delegation:
        args["delegation"] = True
    if force:
        args["force"] = True
    if confirm is not None:
        args["confirm"] = confirm
    with as_human():
        return invoke("adapters sync", args, store=store, actor=None)


def test_concrete_targets_render_managed_delegation_assets(approved_store: Path) -> None:
    root = approved_store.parent
    result = _human_sync(approved_store, ["claude", "cursor", "gemini"])

    assert is_ok(result), result
    record = latest_record(approved_store, "adapters.synced")
    digests = record["data"]["payload_digests"]
    headers = {
        adapters.CLAUDE_DELEGATION_REL: "name: context-rail-delegate",
        adapters.CURSOR_DELEGATION_REL: "description: Delegate one Context Rail",
        adapters.GEMINI_DELEGATION_REL: "name: context-rail-delegate",
    }
    for rel, header in headers.items():
        assert rel in result["value"]["written"], rel
        path = root / rel
        assert path.is_file(), rel
        text = path.read_text(encoding="utf-8")
        assert text.startswith("---\n")
        assert adapters.START_MARK in text and adapters.END_MARK in text
        before = text.split(adapters.START_MARK, 1)[0]
        assert header in before
        managed = adapters.read_managed(text)
        assert managed is not None
        payload, digest = managed
        assert digest == digests[rel]
        assert adapters.payload_digest(payload) == digest
        for command in COMMANDS:
            assert command in payload, (rel, command)


def test_a_second_delegation_render_is_idempotent(approved_store: Path) -> None:
    root = approved_store.parent
    first = _human_sync(approved_store, ["claude", "cursor"])
    assert is_ok(first), first
    before = {
        rel: (root / rel).read_bytes()
        for rel in (adapters.CLAUDE_DELEGATION_REL, adapters.CURSOR_DELEGATION_REL)
    }

    second = _human_sync(approved_store, ["claude", "cursor"])

    assert is_ok(second), second
    assert adapters.CLAUDE_DELEGATION_REL in second["value"]["unchanged"]
    assert adapters.CURSOR_DELEGATION_REL in second["value"]["unchanged"]
    after = {rel: (root / rel).read_bytes() for rel in before}
    assert after == before


def test_a_hand_edited_delegation_asset_refuses_until_forced(
    approved_store: Path,
) -> None:
    root = approved_store.parent
    first = _human_sync(approved_store, ["claude"])
    assert is_ok(first), first
    path = root / adapters.CLAUDE_DELEGATION_REL
    original = path.read_text(encoding="utf-8")
    path.write_text(
        original.replace(
            adapters.END_MARK, "hand edited line\n" + adapters.END_MARK
        ),
        encoding="utf-8",
        newline="\n",
    )
    edited = path.read_text(encoding="utf-8")

    refused = _human_sync(approved_store, ["claude"])

    assert refusal(refused) == ("CONFLICT", None)
    assert adapters.CLAUDE_DELEGATION_REL in refused["error"]["details"]["refused"]
    assert path.read_text(encoding="utf-8") == edited

    forced = _human_sync(approved_store, ["claude"], force=True)

    assert is_ok(forced), forced
    rewritten = path.read_text(encoding="utf-8")
    assert "hand edited line" not in rewritten
    assert adapters.END_MARK in rewritten


def test_a_target_without_the_delegation_capability_is_refused_before_writing(
    approved_store: Path,
) -> None:
    root = approved_store.parent

    def outside_store() -> dict[str, bytes]:
        return {
            path.relative_to(root).as_posix(): path.read_bytes()
            for path in root.rglob("*")
            if path.is_file() and not path.is_relative_to(approved_store)
        }

    before = outside_store()
    for harness in (["agents"], ["claude", "agents"], None):
        refused = _human_sync(approved_store, harness)

        assert refusal(refused) == ("VALIDATION_FAILED", "capability_unsupported")
        details = refused["error"]["details"]
        assert details["target"] == "agents"
        assert details["capability"] == "delegation"
        assert details["capabilities"] == ["instructions", "skills"]
        assert outside_store() == before
        for rel in DELEGATION_PATHS:
            assert not (root / rel).exists(), rel


def test_a_non_human_first_delegation_render_is_refused(
    approved_store: Path,
) -> None:
    root = approved_store.parent

    refused = invoke(
        "adapters sync",
        {"harness": ["claude"], "delegation": True},
        store=approved_store,
        actor="cto",
    )

    assert refusal(refused)[0] == "PERMISSION_DENIED"
    assert not (root / "CLAUDE.md").exists()
    for rel in DELEGATION_PATHS:
        assert not (root / rel).exists(), rel

    missing = _human_sync(approved_store, ["claude"], confirm=None)
    wrong = _human_sync(approved_store, ["claude"], confirm="force adapters adapters")
    for bad in (missing, wrong):
        assert bad["error"]["code"] == "VALIDATION_FAILED", bad
        assert bad["error"]["details"]["confirm"] == PHRASE
    for rel in DELEGATION_PATHS:
        assert not (root / rel).exists(), rel


def test_rendering_delegation_assets_runs_no_process(
    approved_store: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("a process must never be started")

    monkeypatch.setattr(subprocess, "Popen", boom)
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(os, "system", boom)

    result = _human_sync(approved_store, ["claude", "cursor"])

    assert is_ok(result), result
    assert (approved_store.parent / adapters.CLAUDE_DELEGATION_REL).is_file()
    assert (approved_store.parent / adapters.CURSOR_DELEGATION_REL).is_file()


def test_a_later_sync_without_delegation_retires_the_recorded_assets(
    approved_store: Path,
) -> None:
    root = approved_store.parent
    first = _human_sync(approved_store, ["claude", "cursor"])
    assert is_ok(first), first
    for rel in (adapters.CLAUDE_DELEGATION_REL, adapters.CURSOR_DELEGATION_REL):
        assert (root / rel).is_file(), rel

    retired = invoke(
        "adapters sync",
        {"harness": ["claude", "cursor"]},
        store=approved_store,
        actor="cto",
    )

    assert is_ok(retired), retired
    assert set(retired["value"]["removed"]) == {
        adapters.CLAUDE_DELEGATION_REL,
        adapters.CURSOR_DELEGATION_REL,
    }
    for rel in (adapters.CLAUDE_DELEGATION_REL, adapters.CURSOR_DELEGATION_REL):
        assert not (root / rel).exists(), rel
    record = latest_record(approved_store, "adapters.synced")
    digests = record["data"]["payload_digests"]
    assert adapters.CLAUDE_DELEGATION_REL not in digests
    assert adapters.CURSOR_DELEGATION_REL not in digests


def test_an_attested_delegation_render_keeps_the_claim_on_the_record(
    approved_store: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("RAIL_ACTOR", raising=False)
    monkeypatch.delenv("RAIL_SESSION", raising=False)
    root = approved_store.parent
    args = {
        "harness": ["claude"],
        "delegation": True,
        "approved_by": "Ada",
        "user_approval": "Yes, render the delegation asset.",
    }

    missing = invoke("adapters sync", args, store=approved_store)

    assert missing["error"]["code"] == "VALIDATION_FAILED", missing
    assert missing["error"]["details"]["confirm"] == PHRASE
    assert not (root / adapters.CLAUDE_DELEGATION_REL).exists()

    rendered = invoke(
        "adapters sync", {**args, "confirm": PHRASE}, store=approved_store
    )

    assert is_ok(rendered), rendered
    evidence = rendered["value"]["attestation"]
    assert evidence["approved_by"] == "Ada"
    assert evidence["verified"] is False
    record = latest_record(approved_store, "adapters.synced")
    assert record["data"]["attestation"] == evidence
    assert (root / adapters.CLAUDE_DELEGATION_REL).is_file()
