"""The map overlays, the loop-first read and the today delta."""

from __future__ import annotations

import math
from pathlib import Path

from helpers import (
    as_human,
    init_loop_role_store,
    init_loop_store,
    loop_begin,
    loop_brief,
    loop_ok,
    loop_plan_note,
    loop_repository,
    loop_submit,
    open_test_session,
    refusal,
)

from context_rail.gateway.execution import caller_identity
from context_rail.gateway.gateway import invoke


def _at_work_step(store: Path) -> tuple[str, str]:
    loop, task = loop_begin(store)
    loop_plan_note(store, loop)
    loop_ok(store, "loop advance", {"loop": loop}, actor="cto")
    return loop, task


def _lane(payload: dict, slug: str) -> dict:
    return next(lane for lane in payload["loops"] if lane["slug"] == slug)


def test_the_map_marks_each_task_with_its_live_loop(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    loop, task = _at_work_step(store)

    mapped = loop_ok(store, "read map", {}, actor="cto")

    node = next(item for item in mapped["nodes"] if item["slug"] == task)
    assert node["loops"] == [loop]
    lane = _lane(mapped, loop)
    assert lane["steps_met"] == 1
    assert lane["steps_total"] == 3
    assert lane["step"]["index"] == 2
    assert lane["step"]["kind"] == "work"
    assert f"loop {loop} · step 2/3 · unassigned" in mapped["text"]
    assert f"{lane['steps_met']}/{lane['steps_total']} steps met" in mapped["text"]
    assert "## Loops" in mapped["text"]


def test_a_done_loop_stays_on_its_task(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    loop, task = loop_begin(store, "work-only")
    loop_ok(store, "task start", {"item": task}, actor="cto")
    loop_brief(store, task)
    _root, commit = loop_repository(store)
    loop_submit(store, task, tmp_path, commit)
    loop_ok(store, "loop advance", {"loop": loop}, actor="cto")
    loop_ok(store, "loop done", {"loop": loop}, actor="cto")

    mapped = loop_ok(store, "read map", {}, actor="cto")

    node = next(item for item in mapped["nodes"] if item["slug"] == task)
    assert node["loops"] == []
    assert node["loops_done"] == [loop]
    assert loop not in [lane["slug"] for lane in mapped["loops"]]
    lane = next(item for item in mapped["done_loops"] if item["slug"] == loop)
    assert lane["state"] == "done"
    assert lane["complete"] is True

    from context_rail.ui.api import read_document

    with as_human():
        ui = read_document(store, "loops")
    assert loop in [item["slug"] for item in ui["lanes"]]


def test_read_loops_returns_one_bounded_lane(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    loop, task = _at_work_step(store)

    payload = loop_ok(store, "read loops", {"loop": loop}, actor="cto")

    assert payload["total"] == 1
    [lane] = payload["lanes"]
    assert lane["slug"] == loop
    assert lane["recipe"] == "simple"
    assert lane["step"]["kind"] == "work"
    assert [item["slug"] for item in lane["tasks"]] == [task]
    assert lane["tasks"][0]["evidence"] is False
    assert [step["kind"] for step in lane["steps_detail"]] == ["plan", "work", "review"]
    assert lane["steps_detail"][0]["files"][0]["preset"] == "plan-note"
    assert lane["steps_detail"][0]["files"][0]["slug"]
    work_files = lane["steps_detail"][1]["files"]
    assert {file["preset"] for file in work_files} == {
        "bot-brief",
        "candidate",
        "result",
    }
    assert {file["state"] for file in work_files} == {"missing"}
    assert f"Recipe: simple | step 2/3 work" in payload["text"]
    assert payload["estimated_tokens"] == math.ceil(len(payload["text"]) / 4)

    clipped = loop_ok(store, "read loops", {"max_chars": 200}, actor="cto")
    assert len(clipped["text"]) <= 200
    assert clipped["estimated_tokens"] == math.ceil(len(clipped["text"]) / 4)


def test_read_loops_refuses_an_unknown_loop_and_a_bad_budget(
    tmp_path: Path,
) -> None:
    store = init_loop_store(tmp_path)

    unknown = invoke("read loops", {"loop": "ghost"}, store=store, actor="cto")

    assert refusal(unknown) == ("NOT_FOUND", "loop_unknown")

    budget = invoke("read loops", {"max_chars": 10}, store=store, actor="cto")

    assert refusal(budget) == ("VALIDATION_FAILED", None)
    assert budget["error"]["details"]["max_chars"] == 10

    depth = invoke("read map", {"depth": 99}, store=store, actor="cto")

    assert refusal(depth) == ("VALIDATION_FAILED", None)
    assert depth["error"]["details"]["depth"] == 99


def test_read_loops_reports_tasks_outside_a_bots_reach(tmp_path: Path) -> None:
    store = init_loop_role_store(tmp_path)
    with as_human():
        loop = invoke(
            "loop new",
            {"preset": "batch", "title": "Batch one", "recipe": "simple"},
            store=store,
        )["value"]["loop"]
        first = invoke(
            "add", {"preset": "task", "title": "First task"}, store=store
        )["value"]["slug"]
        second = invoke(
            "add", {"preset": "task", "title": "Second task"}, store=store
        )["value"]["slug"]
        assert invoke(
            "bot grant",
            {"bot": "impl-a", "role": "implementer", "anchor": first},
            store=store,
        )["ok"]
        assert invoke(
            "task assign", {"item": first, "bot": "impl-a"}, store=store
        )["ok"]
        for task in (first, second):
            assert invoke(
                "loop add", {"loop": loop, "task": task}, store=store
            )["ok"]
        assert invoke("loop start", {"loop": loop}, store=store)["ok"]

    token = open_test_session(store, "impl-a")
    with caller_identity(None, None, session=token):
        payload = invoke("read loops", {}, store=store)

    assert payload["ok"] is True, payload
    [lane] = payload["value"]["lanes"]
    assert [item["slug"] for item in lane["tasks"]] == [first]
    assert lane["omitted_outside_reach"] == 1
    assert payload["value"]["omitted_outside_reach"] == 1
    assert second not in payload["value"]["text"]


def test_today_adds_the_live_loop_step_and_state(tmp_path: Path) -> None:
    store = init_loop_role_store(tmp_path)
    with as_human():
        task = invoke(
            "add", {"preset": "task", "title": "Task one"}, store=store
        )["value"]["slug"]
        assert invoke(
            "bot grant",
            {"bot": "impl-a", "role": "implementer", "anchor": task},
            store=store,
        )["ok"]
        assert invoke(
            "task assign", {"item": task, "bot": "impl-a"}, store=store
        )["ok"]
        loop = invoke(
            "loop new",
            {"preset": "batch", "title": "Batch one", "recipe": "work-only"},
            store=store,
        )["value"]["loop"]
        assert invoke(
            "loop add", {"loop": loop, "task": task}, store=store
        )["ok"]
        assert invoke("loop start", {"loop": loop}, store=store)["ok"]

    token = open_test_session(store, "impl-a")
    with caller_identity(None, None, session=token):
        today = invoke("today", {}, store=store)

    assert today["ok"] is True, today
    [entry] = today["value"]["tasks"]
    assert entry["loop"] == loop
    assert entry["recipe"] == "work-only"
    assert entry["step"] == {
        "index": 1,
        "total": 1,
        "kind": "work",
        "name": None,
        "met": False,
    }
    assert entry["state"] == "new"
    assert entry["stale"] is False
    assert "brief" not in entry and "memory" not in entry
