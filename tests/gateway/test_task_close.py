"""Bundled verify and close: one call records evidence and runs its next step."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from helpers import (
    DEFAULT_PRODUCER_SECTIONS,
    init_result_store,
    records_of,
    result_body,
    write_review_notes_for_test,
)

from context_rail.core.result import is_ok
from context_rail.gateway.gateway import invoke


def _add(store: Path, preset: str, title: str, rel: str | None = None) -> str:
    args: dict[str, Any] = {"preset": preset, "title": title}
    if rel is not None:
        args["rel"] = [rel]
    added = invoke("add", args, store=store, actor="cto")
    assert is_ok(added), added
    return str(added["value"]["slug"])


def _etag(store: Path, slug: str) -> str:
    shown = invoke("show", {"slug": slug}, store=store)
    assert is_ok(shown), shown
    return str(shown["value"]["doc"]["etag"])


def _move(store: Path, slug: str, status: str, *, actor: str = "cto") -> dict[str, Any]:
    return invoke(
        "move",
        {"slug": slug, "status": status, "expect": _etag(store, slug)},
        store=store,
        actor=actor,
    )


def _declare_result_check(store: Path, tmp_path: Path, slug: str, target: str) -> None:
    spec = tmp_path / f"{slug}.json"
    spec.write_text(
        json.dumps({"schema": 1, "mode": "result", "acceptance": False}),
        encoding="utf-8",
        newline="\n",
    )
    declared = invoke(
        "check",
        {"slug": slug, "target": target, "spec_file": str(spec), "expect": "absent"},
        store=store,
        actor="cto",
    )
    assert is_ok(declared), declared


def _result_file(tmp_path: Path) -> Path:
    body = tmp_path / "result.md"
    body.write_text(
        result_body(DEFAULT_PRODUCER_SECTIONS), encoding="utf-8", newline="\n"
    )
    return body


def _started_task(store: Path, tmp_path: Path) -> str:
    phase = _add(store, "phase", "Phase")
    task = _add(store, "task", "Task", rel=f"part_of={phase}")
    assert is_ok(_move(store, task, "doing"))
    _declare_result_check(store, tmp_path, f"{task}-check", task)
    return task


def test_result_with_verify_runs_declared_checks_in_the_same_call(
    tmp_path: Path,
) -> None:
    store = init_result_store(tmp_path / "proj")
    task = _started_task(store, tmp_path)

    recorded = invoke(
        "result",
        {
            "item": task,
            "body_file": str(_result_file(tmp_path)),
            "verify": True,
        },
        store=store,
        actor="implementer",
    )

    assert is_ok(recorded), recorded
    checks = recorded["value"]["checks"]
    assert checks["passed"] is True, checks
    assert [row["check"] for row in checks["verdicts"]] == [f"{task}-check"]
    [verdict] = records_of(store, "check.verdict")
    assert verdict["data"]["passed"] is True


def test_review_with_close_moves_done_once(
    tmp_path: Path,
) -> None:
    store = init_result_store(tmp_path / "proj")
    task = _started_task(store, tmp_path)
    recorded = invoke(
        "result",
        {"item": task, "body_file": str(_result_file(tmp_path))},
        store=store,
        actor="implementer",
    )
    assert is_ok(recorded), recorded
    verified = invoke("verify", {"target": task}, store=store, actor="implementer")
    assert is_ok(verified), verified

    notes = write_review_notes_for_test(store, task, tmp_path)
    closed = invoke(
        "review",
        {
            "item": task,
            "verdict": "approve",
            "notes_file": str(notes),
            "close": True,
            "key": "close-1",
        },
        store=store,
        actor="human",
    )
    assert is_ok(closed), closed
    assert closed["value"]["moved"] is True
    assert closed["value"]["status"] == "done"
    shown = invoke("show", {"slug": task}, store=store)
    assert shown["value"]["doc"]["status"] == "done"

    again = invoke(
        "review",
        {
            "item": task,
            "verdict": "approve",
            "notes_file": str(notes),
            "close": True,
            "key": "close-1",
        },
        store=store,
        actor="human",
    )
    assert is_ok(again), again
    assert again["value"]["moved"] is False
    assert again["value"]["already_closed"] is True
