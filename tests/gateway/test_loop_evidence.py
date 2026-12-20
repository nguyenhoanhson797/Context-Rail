"""Step evidence: test plans, human consent, gates and the task brief."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from helpers import (
    as_human,
    init_loop_store,
    loop_begin,
    loop_body,
    loop_brief,
    loop_new,
    loop_ok,
    loop_pack_document,
    loop_plan_note,
    loop_repository,
    loop_review,
    loop_submit,
    loop_task,
    records_of,
    refusal,
)

from context_rail.gateway.gateway import invoke


def _store(
    tmp_path: Path,
    recipes: dict[str, list[dict[str, Any]]],
    *,
    policy: dict[str, Any] | None = None,
) -> Path:
    document = loop_pack_document(recipes=recipes)
    if policy:
        document["policy"].update(policy)
    return init_loop_store(tmp_path, document)


def _check(
    store: Path,
    tmp_path: Path,
    slug: str,
    inputs: tuple[str, ...] = ("src/**/*.py",),
) -> None:
    spec = tmp_path / f"{slug}.json"
    spec.write_text(
        json.dumps(
            {
                "schema": 1,
                "mode": "exists",
                "acceptance": False,
                "exists": ["README.md"],
                "inputs": list(inputs),
            }
        ),
        encoding="utf-8",
    )
    target = loop_task(store, f"{slug} target")
    loop_ok(
        store,
        "check",
        {
            "slug": slug,
            "target": target,
            "spec_file": str(spec),
            "expect": "absent",
        },
        actor="cto",
    )


def test_a_named_test_plan_is_pinned_when_its_step_begins(tmp_path: Path) -> None:
    store = _store(
        tmp_path,
        {
            "strict": [
                {"kind": "test_plan", "select": "named", "checks": ["lint", "test"]},
                {"kind": "work"},
            ]
        },
    )
    _check(store, tmp_path, "lint")
    _check(store, tmp_path, "test")

    loop, _task = loop_begin(store, "strict")
    shown = loop_ok(store, "loop show", {"loop": loop}, actor="cto")

    assert shown["step"]["kind"] == "test_plan"
    assert shown["step"]["met"] is True
    [selection] = records_of(store, "check.selection")
    assert selection["data"]["step"] == 1
    assert selection["data"]["select"] == "named"
    assert selection["data"]["checks"] == ["lint", "test"]

    advanced = loop_ok(store, "loop advance", {"loop": loop}, actor="cto")
    assert advanced["step"]["kind"] == "work"


def test_a_test_plan_stays_met_after_the_loop_advances_past_it(tmp_path: Path) -> None:
    store = _store(
        tmp_path,
        {
            "strict": [
                {"kind": "test_plan", "select": "all"},
                {"kind": "work"},
            ]
        },
    )
    _check(store, tmp_path, "lint")
    loop = loop_new(store, recipe="strict")
    task = loop_task(store)
    loop_ok(store, "loop add", {"loop": loop, "task": task}, actor="cto")
    loop_ok(store, "loop start", {"loop": loop}, actor="cto")
    loop_ok(store, "loop advance", {"loop": loop}, actor="cto")
    loop_ok(store, "task start", {"item": task}, actor="cto")
    loop_brief(store, task)
    _root, commit = loop_repository(store)
    loop_submit(store, task, tmp_path, commit)
    loop_ok(store, "loop advance", {"loop": loop}, actor="cto")

    shown = loop_ok(store, "loop show", {"loop": loop}, actor="cto")
    assert shown["steps_detail"][0]["met"] is True
    loop_ok(store, "loop done", {"loop": loop}, actor="cto")


def test_a_named_test_plan_with_an_unknown_check_is_refused(tmp_path: Path) -> None:
    store = _store(
        tmp_path,
        {
            "bad": [
                {"kind": "test_plan", "select": "named", "checks": ["missing"]},
                {"kind": "work"},
            ]
        },
    )
    loop = loop_new(store, recipe="bad")
    task = loop_task(store)
    loop_ok(store, "loop add", {"loop": loop, "task": task}, actor="cto")

    refused = invoke("loop start", {"loop": loop}, store=store, actor="cto")

    assert refusal(refused) == ("VALIDATION_FAILED", "check_unknown")
    assert refused["error"]["details"]["checks"] == ["missing"]
    assert loop_ok(store, "loop show", {"loop": loop}, actor="cto")["state"] == "draft"


def test_a_code_touch_test_plan_refuses_a_disabled_graph(tmp_path: Path) -> None:
    store = _store(
        tmp_path,
        {
            "graph": [
                {"kind": "test_plan", "select": "code_touch"},
                {"kind": "work"},
            ]
        },
        policy={"code_graph": "none"},
    )
    loop = loop_new(store, recipe="graph")
    task = loop_task(store)
    loop_ok(store, "loop add", {"loop": loop, "task": task}, actor="cto")

    refused = invoke("loop start", {"loop": loop}, store=store, actor="cto")

    assert refusal(refused) == ("INVALID_STATE", "code_graph_disabled")
    assert loop_ok(store, "loop show", {"loop": loop}, actor="cto")["state"] == "draft"


def _worked_task(store: Path, tmp_path: Path) -> tuple[str, str]:
    loop, task = loop_begin(store, "work-only")
    loop_ok(store, "task start", {"item": task}, actor="cto")
    loop_brief(store, task)
    _root, commit = loop_repository(store)
    loop_submit(store, task, tmp_path, commit)
    loop_ok(store, "loop advance", {"loop": loop}, actor="cto")
    loop_ok(store, "loop done", {"loop": loop}, actor="cto")
    return loop, task


def test_a_code_touch_test_plan_pins_checks_from_touched_files(
    tmp_path: Path,
) -> None:
    store = _store(
        tmp_path,
        {
            "work-only": [{"kind": "work"}],
            "graph": [
                {"kind": "test_plan", "select": "code_touch"},
                {"kind": "work"},
            ],
        },
    )
    _check(store, tmp_path, "smoke")
    _previous, task = _worked_task(store, tmp_path)

    loop = loop_new(store, recipe="graph")
    loop_ok(store, "loop add", {"loop": loop, "task": task}, actor="cto")
    loop_ok(store, "loop start", {"loop": loop}, actor="cto")

    shown = loop_ok(store, "loop show", {"loop": loop}, actor="cto")
    assert shown["step"]["met"] is True
    [selection] = records_of(store, "check.selection")
    assert selection["data"]["checks"] == ["smoke"]
    assert "src/app.py" in selection["data"]["paths"]


def test_an_all_test_plan_selects_every_declared_check(tmp_path: Path) -> None:
    store = _store(
        tmp_path,
        {
            "all": [
                {"kind": "test_plan", "select": "all"},
                {"kind": "work"},
            ]
        },
    )
    _check(store, tmp_path, "lint")
    _check(store, tmp_path, "test")

    loop, _task = loop_begin(store, "all")
    [selection] = records_of(store, "check.selection")

    assert selection["data"]["checks"] == ["lint", "test"]
    assert loop_ok(store, "loop show", {"loop": loop}, actor="cto")["step"]["met"] is True


def _at_human_step(store: Path, tmp_path: Path) -> tuple[str, str, str]:
    loop, task = loop_begin(store, "human")
    loop_ok(store, "task start", {"item": task}, actor="cto")
    loop_brief(store, task)
    _root, commit = loop_repository(store)
    loop_submit(store, task, tmp_path, commit)
    loop_ok(store, "loop advance", {"loop": loop}, actor="cto")
    shown = loop_ok(store, "show", {"slug": loop}, actor="cto")
    return loop, task, shown["doc"]["etag"]


def test_a_human_step_needs_a_consent_bound_to_the_loop_step(
    tmp_path: Path,
) -> None:
    store = _store(
        tmp_path,
        {
            "human": [
                {"kind": "work"},
                {"kind": "human", "name": "final review"},
            ]
        },
    )
    loop, task, etag = _at_human_step(store, tmp_path)

    missing = invoke(
        "consent",
        {
            "item": loop,
            "on_behalf_of": "Son Hoanh",
            "text": "Proceed.",
            "expect": etag,
        },
        store=store,
        actor="cto",
    )
    assert refusal(missing) == ("VALIDATION_FAILED", "step_required")
    assert loop_ok(store, "loop show", {"loop": loop}, actor="cto")["step"]["met"] is False

    shown = loop_ok(store, "show", {"slug": task}, actor="cto")
    item_consent = invoke(
        "consent",
        {
            "item": task,
            "on_behalf_of": "Son Hoanh",
            "text": "The task is fine.",
            "expect": shown["doc"]["etag"],
        },
        store=store,
        actor="cto",
    )
    assert item_consent["ok"] is True, item_consent
    assert loop_ok(store, "loop show", {"loop": loop}, actor="cto")["step"]["met"] is False

    [result] = records_of(store, "result.recorded")
    result_id = result["id"]
    with as_human():
        bound = invoke(
            "consent",
            {
                "item": loop,
                "step": "final review",
                "on_behalf_of": "Son Hoanh",
                "text": "Proceed with the final review.",
                "expect": etag,
                "result": [result_id],
            },
            store=store,
        )
    assert bound["ok"] is True, bound
    assert bound["value"]["loop"] == loop
    assert bound["value"]["step"] == "final review"
    assert bound["value"]["results"] == [
        {
            "task": task,
            "record": result_id,
            "digest": result["data"]["body_hash"],
        }
    ]
    [consent] = [
        record
        for record in records_of(store, "consent.recorded")
        if record["data"].get("step") == "final review"
    ]
    assert consent["data"]["loop"] == loop
    assert consent["data"]["results"][0]["record"] == result_id
    assert loop_ok(store, "loop show", {"loop": loop}, actor="cto")["step"]["met"] is True

    advanced = loop_ok(store, "loop advance", {"loop": loop}, actor="cto")
    assert advanced["complete"] is True


def test_a_human_step_after_work_refuses_a_consent_without_a_result(
    tmp_path: Path,
) -> None:
    store = _store(
        tmp_path,
        {"human": [{"kind": "work"}, {"kind": "human", "name": "final review"}]},
    )
    loop, _task, etag = _at_human_step(store, tmp_path)

    refused = invoke(
        "consent",
        {
            "item": loop,
            "step": "final review",
            "on_behalf_of": "Son Hoanh",
            "text": "Proceed.",
            "expect": etag,
        },
        store=store,
        actor="cto",
    )

    assert refusal(refused) == ("VALIDATION_FAILED", "result_required")
    assert loop_ok(store, "loop show", {"loop": loop}, actor="cto")["step"]["met"] is False


def test_a_wireframe_step_before_work_refuses_a_result(tmp_path: Path) -> None:
    store = _store(
        tmp_path,
        {"ui": [{"kind": "human", "name": "wireframe"}, {"kind": "work"}]},
    )
    loop = loop_new(store, recipe="ui")
    task = loop_task(store)
    loop_ok(store, "loop add", {"loop": loop, "task": task}, actor="cto")
    loop_ok(store, "loop start", {"loop": loop}, actor="cto")
    shown = loop_ok(store, "show", {"slug": loop}, actor="cto")

    refused = invoke(
        "consent",
        {
            "item": loop,
            "step": "wireframe",
            "on_behalf_of": "Son Hoanh",
            "text": "Approve the wireframe.",
            "expect": shown["doc"]["etag"],
            "result": ["01ZZZZZZZZZZZZZZZZZZZZZZZZ"],
        },
        store=store,
        actor="cto",
    )

    assert refusal(refused) == ("VALIDATION_FAILED", "result_before_work")
    assert loop_ok(store, "loop show", {"loop": loop}, actor="cto")["step"]["met"] is False


def test_a_gate_step_completes_on_the_named_gate(tmp_path: Path) -> None:
    store = _store(
        tmp_path,
        {
            "gated": [
                {"kind": "work"},
                {"kind": "gate", "gate": "item_done"},
                {"kind": "review"},
            ]
        },
    )
    loop, task = loop_begin(store, "gated")
    loop_ok(store, "task start", {"item": task}, actor="cto")
    loop_brief(store, task)
    _root, commit = loop_repository(store)
    loop_submit(store, task, tmp_path, commit)

    advanced = loop_ok(store, "loop advance", {"loop": loop}, actor="cto")
    assert advanced["step"]["kind"] == "gate"
    assert advanced["step"]["met"] is True

    advanced = loop_ok(store, "loop advance", {"loop": loop}, actor="cto")
    assert advanced["step"]["kind"] == "review"


def test_task_submit_refuses_without_a_brief(tmp_path: Path) -> None:
    store = _store(tmp_path, {"work-only": [{"kind": "work"}]})
    loop, task = loop_begin(store, "work-only")
    loop_ok(store, "task start", {"item": task}, actor="cto")
    _root, commit = loop_repository(store)
    body = loop_body(store, task)

    with as_human():
        refused = invoke(
            "task submit",
            {"item": task, "commit": commit, "body_file": str(body)},
            store=store,
        )

    assert refusal(refused) == ("VALIDATION_FAILED", "brief_required")
    assert refused["error"]["details"]["loop"] == loop
    assert records_of(store, "candidate.recorded") == []
    assert records_of(store, "result.recorded") == []

    loop_brief(store, task)
    with as_human():
        submitted = invoke(
            "task submit",
            {"item": task, "commit": commit, "body_file": str(body)},
            store=store,
        )
    assert submitted["ok"] is True, submitted
    assert len(records_of(store, "candidate.recorded")) == 1
    assert len(records_of(store, "result.recorded")) == 1
