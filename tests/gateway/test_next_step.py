"""Every agent response that acts on an item names the next command and why."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from context_rail.core.result import is_ok
from context_rail.gateway.gateway import invoke
from context_rail.gateway.tools import TOOLS
from helpers import as_human, result_body, write_review_notes_for_test
from test_pending import SECTIONS, _as, _bound_worker, _branch_commit

LOOKUPS = {"start", "pending", "show", "find", "why", "map", "next"}


def test_every_agent_tool_that_acts_on_an_item_answers_with_a_step() -> None:
    silent = {
        tool.name
        for tool in TOOLS
        if tool.audience == "agent" and tool.step_item is None
    }

    assert silent == LOOKUPS


def test_a_bound_worker_gets_a_step_on_every_item_response(
    role_store: SimpleNamespace,
) -> None:
    store = _bound_worker(role_store)
    o1 = role_store.o1
    calls = [
        ("start", {}),
        ("pending", {}),
        ("task", {}),
        ("brief", {"item": o1}),
        ("task note", {"title": "Progress", "text": "halfway"}),
    ]

    for tool, args in calls:
        answered = _as(store, "impl-a", tool, args, o1)
        assert is_ok(answered), (tool, answered)
        assert "next_step" in answered["value"], tool
    for tool, args in (("task start", {}),):
        answered = _as(store, "lead-1", tool, args, o1)
        assert is_ok(answered), (tool, answered)
        assert "next_step" in answered["value"], tool


def test_the_steps_follow_the_workflow_from_work_to_review_to_move(
    role_store: SimpleNamespace, tmp_path: Path
) -> None:
    store = _bound_worker(role_store)
    o1 = role_store.o1
    with as_human():
        granted = invoke(
            "bot grant",
            {"bot": "rev-a", "role": "reviewer", "anchor": o1, "workspace": "external"},
            store=store,
        )
    assert is_ok(granted), granted
    commit = _branch_commit(store)

    working = _as(store, "impl-a", "task", {}, o1)
    assert working["value"]["next_step"]["command"].startswith(f"rail task submit {o1}")

    body = tmp_path / "result.md"
    body.write_text(result_body(SECTIONS), encoding="utf-8", newline="\n")
    submitted = _as(
        store, "impl-a", "task submit", {"commit": commit, "body_file": str(body), "model": "model-a"},
        o1,
    )
    assert is_ok(submitted), submitted
    assert submitted["value"]["next_step"]["command"].startswith(f"rail task review {o1}")

    notes = write_review_notes_for_test(store, o1, tmp_path)
    reviewed = _as(
        store,
        "rev-a",
        "task review",
        {"commit": commit, "verdict": "approve", "notes_file": str(notes), "model": "model-b"},
        o1,
    )
    assert is_ok(reviewed), reviewed
    assert reviewed["value"]["next_step"]["command"].startswith(f"rail change move {o1} ")
