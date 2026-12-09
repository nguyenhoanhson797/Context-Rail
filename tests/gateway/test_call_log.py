"""The local call log: one content-free line per tool call, never in the store."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from context_rail.core.locate import local_dir
from context_rail.core.result import is_ok
from context_rail.gateway import call_log
from context_rail.gateway.gateway import invoke
from helpers import init_store

SECRET_TITLE = "Quarterly secret roadmap"


def _lines(store: Path) -> list[dict]:
    path = local_dir(store) / call_log.LOG_NAME
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_a_call_logs_one_line_without_parameters_or_content(tmp_path: Path) -> None:
    store = init_store(tmp_path)

    added = invoke("add", {"preset": "task", "title": SECRET_TITLE}, store=store, actor="cto")

    assert is_ok(added)
    entry = _lines(store)[-1]
    assert entry["tool"] == "add"
    assert entry["ok"] is True
    assert entry["code"] is None
    assert entry["chars"] > 0
    assert SECRET_TITLE not in json.dumps(entry)
    assert not (store / call_log.LOG_NAME).exists()


def test_a_refusal_logs_its_code_and_the_tool_it_names(tmp_path: Path) -> None:
    store = init_store(tmp_path)

    refused = invoke("show", {"slug": "no-such-item"}, store=store, actor="cto")

    assert not is_ok(refused)
    entry = _lines(store)[-1]
    assert entry["tool"] == "show"
    assert entry["ok"] is False
    assert entry["code"] == refused["error"]["code"]


def test_the_log_rotates_and_keeps_two_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = init_store(tmp_path)
    monkeypatch.setattr(call_log, "MAX_BYTES", 400)

    for _ in range(12):
        invoke("types", {}, store=store, actor="cto")

    local = local_dir(store)
    assert (local / call_log.LOG_NAME).stat().st_size <= 400
    assert (local / call_log.ROTATED_NAME).exists()
    assert sorted(path.name for path in local.glob("calls*.jsonl")) == [
        call_log.ROTATED_NAME,
        call_log.LOG_NAME,
    ]


def test_the_opt_out_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = init_store(tmp_path)
    monkeypatch.setenv(call_log.DISABLE_ENV, "0")

    invoke("types", {}, store=store, actor="cto")

    assert _lines(store) == []


def test_an_unwritable_log_never_changes_the_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = init_store(tmp_path)
    expected = invoke("types", {}, store=store, actor="cto")

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise PermissionError("read-only disk")

    monkeypatch.setattr(call_log, "_write", refuse)
    result = invoke("types", {}, store=store, actor="cto")

    assert result == expected


@pytest.mark.parametrize(
    ("command", "tool"),
    [
        ("rail bot open <bot> --print-env", "bot open"),
        ("rail task <item>", "task"),
        ("rail read show some-slug", "show"),
        ("rail ops reindex", "reindex"),
        ("git status", None),
        (None, None),
    ],
)
def test_a_named_command_maps_to_its_canonical_tool(command: object, tool: str | None) -> None:
    assert call_log.suggested_tool(command) == tool


def test_a_session_call_logs_only_a_short_hash_of_the_session(tmp_path: Path) -> None:
    from context_rail.gateway.execution import caller_identity

    store = init_store(tmp_path)
    token = "rail-session-token-not-for-the-log"

    with caller_identity(None, None, session=token):
        invoke("types", {}, store=store)

    entry = _lines(store)[-1]
    assert len(entry["session"]) == 12
    assert token not in json.dumps(entry)
