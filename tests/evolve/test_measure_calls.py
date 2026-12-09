"""measure calls: how agents use the rail, from the local call log."""

from __future__ import annotations

import json
from pathlib import Path

from context_rail.core.locate import local_dir
from context_rail.core.result import is_ok
from context_rail.gateway import call_log
from context_rail.gateway.gateway import invoke
from context_rail.kernel.measurement import summarize_calls
from helpers import init_store


def _entry(tool: str, session: str | None, *, ok: bool = True, suggested: str | None = None) -> dict:
    return {
        "at": "2026-12-08T10:00:00Z",
        "tool": tool,
        "transport": "mcp",
        "ok": ok,
        "code": None if ok else "NOT_FOUND",
        "suggested": suggested,
        "chars": 100,
        "session": session,
    }


def test_recovery_counts_a_refusal_followed_by_its_named_command() -> None:
    summary = summarize_calls(
        [
            _entry("result", "a", ok=False, suggested="candidate"),
            _entry("candidate", "a"),
            _entry("result", "b", ok=False, suggested="candidate"),
            _entry("show", "b"),
        ],
        known=("candidate", "result", "show"),
    )

    assert (summary.recovery.numerator, summary.recovery.denominator) == (1, 2)


def test_starts_first_counts_each_sessions_first_call() -> None:
    summary = summarize_calls(
        [_entry("start", "a"), _entry("show", "a"), _entry("show", "b"), _entry("start", "b")],
        known=("start", "show"),
    )

    assert (summary.starts_first.numerator, summary.starts_first.denominator) == (1, 2)
    assert summary.sessions == 2


def test_unused_lists_known_tools_never_called() -> None:
    summary = summarize_calls([_entry("show", "a")], known=("show", "why", "map"))

    assert summary.unused == ("map", "why")


def test_the_tool_reads_the_log_and_skips_a_malformed_line(tmp_path: Path) -> None:
    store = init_store(tmp_path)
    assert is_ok(invoke("types", {}, store=store, actor="cto"))
    log = local_dir(store) / call_log.LOG_NAME
    with open(log, "a", encoding="utf-8") as handle:
        handle.write("{not json\n")
        handle.write(json.dumps(["not", "an", "object"]) + "\n")

    result = invoke("measure calls", {}, store=store, actor="cto")

    assert is_ok(result), result
    value = result["value"]
    assert value["skipped"] == 2
    assert {"tool": "types", "calls": 1, "refused": 0} in value["tools"]


def test_a_bad_window_is_refused(tmp_path: Path) -> None:
    store = init_store(tmp_path)

    result = invoke("measure calls", {"since": "yesterday"}, store=store, actor="cto")

    assert not is_ok(result)
    assert result["error"]["code"] == "VALIDATION_FAILED"
