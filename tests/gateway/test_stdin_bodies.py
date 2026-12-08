"""A body, notes or report file of ``-`` reads standard input; a bound task is the default item."""

from __future__ import annotations

import io
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from context_rail.core.result import is_ok
from context_rail.gateway.execution import serving_connection
from context_rail.model.results import RESULT_BODY_MAX_BYTES
from helpers import records_of, refusal, result_body
from test_pending import SECTIONS, _as, _bound_worker, _branch_commit


def _pipe(monkeypatch: pytest.MonkeyPatch, data: bytes) -> None:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data), encoding="utf-8"))


def test_a_result_body_piped_on_stdin_is_recorded(
    role_store: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _bound_worker(role_store)
    commit = _branch_commit(store)
    _pipe(monkeypatch, result_body(SECTIONS).encode("utf-8"))

    submitted = _as(
        store,
        "impl-a",
        "task submit",
        {"commit": commit, "body_file": "-", "model": "model-a"},
        role_store.o1,
    )

    assert is_ok(submitted), submitted
    [result] = records_of(store, "result.recorded")
    assert result["data"]["candidate_commit"] == commit


def test_stdin_over_the_body_limit_is_refused_and_writes_nothing(
    role_store: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _bound_worker(role_store)
    commit = _branch_commit(store)
    _pipe(monkeypatch, b"x" * (RESULT_BODY_MAX_BYTES + 1))

    refused = _as(
        store, "impl-a", "task submit", {"commit": commit, "body_file": "-"}, role_store.o1
    )

    assert refusal(refused) == ("VALIDATION_FAILED", "stdin_too_large")
    assert records_of(store, "result.recorded") == []


def test_stdin_is_refused_while_serving_mcp(
    role_store: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _bound_worker(role_store)
    commit = _branch_commit(store)
    _pipe(monkeypatch, result_body(SECTIONS).encode("utf-8"))

    with serving_connection():
        refused = _as(
            store, "impl-a", "task submit", {"commit": commit, "body_file": "-"}, role_store.o1
        )

    assert refusal(refused) == ("VALIDATION_FAILED", "stdin_unavailable")


def test_a_bound_session_names_no_item_on_brief_and_an_unbound_one_is_refused(
    role_store: SimpleNamespace,
) -> None:
    store = _bound_worker(role_store)

    bound = _as(store, "impl-a", "brief", {}, role_store.o1)
    assert is_ok(bound), bound
    assert bound["value"]["item"] == role_store.o1

    unbound = _as(store, "lead-1", "brief", {}, None)
    assert not is_ok(unbound)
    assert "item" in unbound["error"]["message"]
