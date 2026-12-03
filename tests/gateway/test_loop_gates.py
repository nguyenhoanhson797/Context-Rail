"""The start gate and the step gates: no execution outside a live loop."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from helpers import (
    as_human,
    git_change_commit,
    init_loop_store,
    init_pack_store,
    loop_new,
    loop_ok,
    loop_pack_document,
    loop_plan_note,
    loop_review,
    loop_submit,
    loop_task,
    records_of,
    refusal,
    result_body,
    run_git,
)

from context_rail.context import loops as loop_context
from context_rail.gateway.gateway import Context, invoke
from context_rail.model.manifest import load_manifest
from context_rail.model.pack import load_pack
from context_rail.store.write import WriteRefused


def _begin(store: Path, recipe: str = "simple") -> tuple[str, str]:
    loop = loop_new(store, recipe=recipe)
    task = loop_task(store)
    loop_ok(store, "loop add", {"loop": loop, "task": task}, actor="cto")
    loop_ok(store, "loop start", {"loop": loop}, actor="cto")
    return loop, task


def _start_task(store: Path, task: str) -> dict[str, Any]:
    return loop_ok(store, "task start", {"item": task}, actor="cto")


def _repository(store: Path) -> tuple[Path, str]:
    root = store.parent
    run_git(root, "init", "-b", "main")
    run_git(root, "add", "-A")
    run_git(root, "commit", "-m", "picture")
    return root, git_change_commit(root)


def _body(store: Path, task: str) -> Path:
    body = store.parent / f"{task}-result.md"
    body.write_text(
        result_body(("Summary", "Findings", "Decisions", "Evidence", "Next steps")),
        encoding="utf-8",
        newline="\n",
    )
    return body


def test_starting_a_task_without_a_loop_is_refused(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    task = loop_task(store)

    refused = invoke("task start", {"item": task}, store=store, actor="cto")

    assert refusal(refused) == ("INVALID_STATE", "loop_required")
    details = refused["error"]["details"]
    assert details["loops"] == []
    assert details["commands"] == [f"rail loop add <loop> {task}", "rail loop start <loop>"]


def test_a_draft_loop_does_not_satisfy_the_start_gate(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    loop = loop_new(store)
    task = loop_task(store)
    loop_ok(store, "loop add", {"loop": loop, "task": task}, actor="cto")

    refused = invoke("task start", {"item": task}, store=store, actor="cto")

    assert refusal(refused) == ("INVALID_STATE", "loop_required")
    assert refused["error"]["details"]["commands"] == [f"rail loop start {loop}"]


def test_a_live_loop_satisfies_the_start_gate(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    _, task = _begin(store)

    started = _start_task(store, task)

    assert started["moved"] is True
    assert started["from"] == "todo"
    assert started["to"] == "doing"


def test_candidate_and_result_are_refused_before_the_work_step(
    tmp_path: Path,
) -> None:
    store = init_loop_store(tmp_path)
    loop, task = _begin(store)
    _root, commit = _repository(store)
    _start_task(store, task)

    refused = invoke(
        "candidate", {"item": task, "commit": commit}, store=store, actor="impl"
    )

    assert refusal(refused) == ("BUSINESS_RULE_VIOLATED", "loop_step_mismatch")
    assert refused["error"]["details"]["step"] == {"index": 1, "kind": "plan"}

    refused = invoke(
        "result",
        {"item": task, "commit": commit, "body_file": str(_body(store, task))},
        store=store,
        actor="impl",
    )
    assert refusal(refused) == ("BUSINESS_RULE_VIOLATED", "loop_step_mismatch")
    assert refused["error"]["details"]["recording"] == "work"

    loop_plan_note(store, loop)
    loop_ok(store, "loop advance", {"loop": loop}, actor="cto")

    assert loop_ok(
        store, "candidate", {"item": task, "commit": commit}, actor="impl"
    )["commit"] == commit


def test_review_is_refused_before_the_review_step(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    loop, task = _begin(store)
    _repository(store)
    _start_task(store, task)
    loop_plan_note(store, loop)
    loop_ok(store, "loop advance", {"loop": loop}, actor="cto")
    notes = store.parent / "review.md"
    notes.write_text("## Summary\nFine\n", encoding="utf-8", newline="\n")

    refused = invoke(
        "task review",
        {
            "item": task,
            "commit": "HEAD",
            "verdict": "approve",
            "notes_file": str(notes),
        },
        store=store,
        actor="rev",
    )

    assert refusal(refused) == ("BUSINESS_RULE_VIOLATED", "loop_step_mismatch")
    assert refused["error"]["details"]["step"] == {"index": 2, "kind": "work"}


def test_a_blocked_loop_refuses_step_evidence(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    loop, task = _begin(store, "work-only")
    _root, commit = _repository(store)
    _start_task(store, task)
    loop_ok(store, "candidate", {"item": task, "commit": commit}, actor="impl")

    shown = loop_ok(store, "show", {"slug": loop}, actor="cto")
    loop_ok(
        store,
        "move",
        {"slug": loop, "status": "blocked", "expect": shown["doc"]["etag"]},
        actor="cto",
    )

    refused = invoke(
        "candidate", {"item": task, "commit": commit}, store=store, actor="impl"
    )
    assert refusal(refused) == ("INVALID_STATE", "loop_blocked")
    assert refused["error"]["details"]["loop"] == loop

    refused = invoke(
        "result",
        {"item": task, "commit": commit, "body_file": str(_body(store, task))},
        store=store,
        actor="impl",
    )
    assert refusal(refused) == ("INVALID_STATE", "loop_blocked")


def test_task_submit_at_a_non_work_step_is_refused(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    loop, task = _begin(store)
    _root, commit = _repository(store)
    _start_task(store, task)

    with as_human():
        refused = invoke(
            "task submit",
            {"item": task, "commit": commit, "body_file": str(_body(store, task))},
            store=store,
        )

    assert refusal(refused) == ("BUSINESS_RULE_VIOLATED", "loop_step_mismatch")
    assert refused["error"]["details"]["recording"] == "work"

    loop_plan_note(store, loop)
    loop_ok(store, "loop advance", {"loop": loop}, actor="cto")
    with as_human():
        submitted = loop_ok(
            store,
            "task submit",
            {"item": task, "commit": commit, "body_file": str(_body(store, task))},
        )
    assert submitted["result"]["outcome"] == "completed"


def test_task_review_at_a_non_review_step_is_refused(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    _loop, task = _begin(store, "work-only")
    _repository(store)
    _start_task(store, task)
    notes = store.parent / "review.md"
    notes.write_text("## Summary\nFine\n", encoding="utf-8", newline="\n")

    refused = invoke(
        "task review",
        {
            "item": task,
            "commit": "HEAD",
            "verdict": "approve",
            "notes_file": str(notes),
        },
        store=store,
        actor="rev",
    )

    assert refusal(refused) == ("BUSINESS_RULE_VIOLATED", "loop_step_mismatch")
    assert refused["error"]["details"]["recording"] == "review"


def test_a_done_move_lists_unmet_loop_steps(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    loop, task = _begin(store)
    _start_task(store, task)
    shown = loop_ok(store, "show", {"slug": task}, actor="cto")

    refused = invoke(
        "move",
        {"slug": task, "status": "done", "expect": shown["doc"]["etag"]},
        store=store,
        actor="cto",
    )

    assert refusal(refused) == ("BUSINESS_RULE_VIOLATED", "loop_steps_unmet")
    problems = refused["error"]["details"]["loops"]
    assert problems[0]["loop"] == loop
    assert [step["kind"] for step in problems[0]["missing"]] == [
        "plan",
        "work",
        "review",
    ]


def test_a_create_into_an_active_status_is_refused_as_a_backstop(
    tmp_path: Path,
) -> None:
    store = init_loop_store(tmp_path)
    loop, _task_slug = _begin(store)
    context = Context(
        store=store,
        manifest=load_manifest(store),
        pack=load_pack("loops", store),
        actor="cto",
    )
    context.index.sync()

    with pytest.raises(WriteRefused) as caught:
        loop_context.check_create_start(context, "new-task", "task", "doing")
    assert caught.value.details["reason"] == "loop_required"

    loop_context.check_create_start(
        context, "new-task", "task", "doing", [loop]
    )


def test_a_version_2_store_needs_no_loop(tmp_path: Path) -> None:
    document = loop_pack_document("legacy")
    document["version"] = 2
    document["presets"].pop("batch")
    operating = document["operating"]
    operating.pop("recipes")
    operating["version"] = 2
    store = init_pack_store(
        tmp_path,
        document,
        layout={
            "result": "records/results/{about.slug}/{id}.md",
            "review-result": "records/reviews/{about.slug}/{id}.md",
        },
    )
    task = loop_task(store)
    _root, commit = _repository(store)

    started = _start_task(store, task)
    assert started["moved"] is True
    loop_submit(store, task, tmp_path, commit)
    loop_review(store, task, commit, tmp_path)
    assert len(records_of(store, "status.changed")) == 1
