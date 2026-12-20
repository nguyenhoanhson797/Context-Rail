"""The chat-attestation lane: an agent relaying the human's exact words may run
the operational tools a human otherwise runs on a terminal, and nobody else may.

Each test drives the real gateway entry point with no terminal channel and no
session, so the attestation is the only thing carrying the call.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from helpers import refusal

from context_rail.core.locate import AGENT_TOKEN, local_dir
from context_rail.core.result import is_ok
from context_rail.gateway.gateway import invoke
from context_rail.store.doc import etag

_WORDS = "Yes, do it."


@pytest.fixture(autouse=True)
def _no_caller_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RAIL_ACTOR", raising=False)
    monkeypatch.delenv("RAIL_SESSION", raising=False)


def _attested(**args: Any) -> dict[str, Any]:
    return {**args, "approved_by": "Ada", "user_approval": _WORDS}


def test_an_attested_agent_enables_and_disables_the_local_bot(
    role_store: SimpleNamespace,
) -> None:
    enabled = invoke(
        "bot enable",
        _attested(bot="local-agent", role="lead", anchor="project"),
        store=role_store.store,
    )

    assert is_ok(enabled), enabled
    assert enabled["value"]["attestation"]["approved_by"] == "Ada"
    assert enabled["value"]["attestation"]["verified"] is False
    assert (local_dir(role_store.store) / AGENT_TOKEN).is_file()

    disabled = invoke("bot disable", _attested(), store=role_store.store)

    assert is_ok(disabled), disabled
    assert disabled["value"]["enabled"] is False
    assert not (local_dir(role_store.store) / AGENT_TOKEN).exists()


def test_an_unattested_anonymous_caller_cannot_enable_a_bot(
    role_store: SimpleNamespace,
) -> None:
    refused = invoke(
        "bot enable",
        {"bot": "local-agent", "role": "lead", "anchor": "project"},
        store=role_store.store,
    )

    assert refused["ok"] is False
    assert refused["error"]["code"] == "SESSION_REQUIRED"


def test_an_attested_agent_makes_the_first_grant(role_store: SimpleNamespace) -> None:
    granted = invoke(
        "bot grant",
        _attested(bot="second-lead", role="lead", anchor="project"),
        store=role_store.store,
    )

    assert is_ok(granted), granted
    assert granted["value"]["granted_by"] == "agent"
    assert granted["value"]["attestation"]["text"] == _WORDS

    refused = invoke(
        "bot grant",
        {"bot": "third-lead", "role": "lead", "anchor": "project"},
        store=role_store.store,
    )
    assert refusal(refused) == ("SESSION_REQUIRED", "session_required")


def test_an_attested_agent_sets_the_charter_delegation(
    role_store: SimpleNamespace,
) -> None:
    charter = role_store.store / "charter.md"
    result = invoke(
        "delegate",
        _attested(
            to=role_store.lead,
            confirm=f"DELEGATE {role_store.lead}",
            expect=etag(charter.read_bytes()),
        ),
        store=role_store.store,
    )

    assert is_ok(result), result
    assert result["value"]["delegation"]["to"] == role_store.lead
    assert result["value"]["attestation"]["approved_by"] == "Ada"


def test_an_attested_agent_creates_a_pack_draft(role_store: SimpleNamespace) -> None:
    created = invoke(
        "pack create",
        _attested(name="attested-draft"),
        store=role_store.store,
    )

    assert is_ok(created), created
    assert created["value"]["name"] == "attested-draft"
    assert created["value"]["attestation"]["verified"] is False


def test_an_attested_force_render_still_needs_the_typed_phrase(
    role_store: SimpleNamespace,
) -> None:
    refused = invoke(
        "adapters sync", _attested(force=True), store=role_store.store
    )
    # The attestation carries the call past the human gate to the confirm
    # check, which is the refusal a missing typed phrase earns.
    assert refused["ok"] is False
    assert refused["error"]["code"] == "VALIDATION_FAILED"
    assert refused["error"]["details"]["confirm"] == "FORCE ADAPTERS adapters"


def test_an_attested_agent_initialises_from_an_answers_file(
    tmp_path: Path, answers: Path
) -> None:
    result = invoke(
        "init",
        {
            "dir": str(tmp_path / "attested-init"),
            "answers_file": str(answers),
            "pack": "scrum",
            "confirm": "APPROVE charter",
            "confirmer": "Ada",
            "approved_by": "Ada",
            "user_approval": "Yes, create the store.",
        },
    )

    assert is_ok(result), result
    assert result["value"]["approval"] == "approved"
    assert result["value"]["attestation"]["approved_by"] == "Ada"
    assert result["value"]["attestation"]["verified"] is False


def test_an_attested_agent_migrates_a_legacy_store(
    legacy_v2_store: Path, tmp_path: Path
) -> None:
    target_dir = tmp_path / "target"
    result = invoke(
        "migrate",
        _attested(source=str(legacy_v2_store), dir=str(target_dir), key="MIGRATE-ATTESTED"),
    )

    assert is_ok(result), result
    assert result["value"]["attestation"]["approved_by"] == "Ada"
    assert (target_dir / "context-rail" / "rail.yaml").is_file()
