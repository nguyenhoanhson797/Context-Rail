"""The loop lifecycle: draft membership, start, advance, done and drop."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from helpers import (
    git_change_commit,
    init_loop_store,
    loop_brief,
    loop_new,
    loop_ok,
    loop_plan_note,
    loop_review,
    loop_submit,
    loop_task,
    records_of,
    refusal,
    run_git,
)

from context_rail.gateway.gateway import invoke

_ok = loop_ok
_new_loop = loop_new
_task = loop_task
_plan_note = loop_plan_note
_brief = loop_brief
_commit = git_change_commit
_submit = loop_submit
_review = loop_review


def test_the_lifecycle_runs_from_draft_to_done(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    loop = _new_loop(store)
    task = _task(store)
    assert _ok(
        store, "loop add", {"loop": loop, "task": task}, actor="cto"
    )["added"] is True

    started = _ok(store, "loop start", {"loop": loop}, actor="cto")
    assert started["state"] == "live"
    assert started["step"]["index"] == 1
    assert started["step"]["kind"] == "plan"
    assert started["step"]["met"] is False

    refused = invoke("loop advance", {"loop": loop}, store=store, actor="cto")
    assert refusal(refused)[0] == "BUSINESS_RULE_VIOLATED"

    _plan_note(store, loop)
    advanced = _ok(store, "loop advance", {"loop": loop}, actor="cto")
    assert advanced["step"]["kind"] == "work"

    _brief(store, task)
    root = store.parent
    run_git(root, "init", "-b", "main")
    run_git(root, "add", "-A")
    run_git(root, "commit", "-m", "picture")
    commit = _commit(root)
    _submit(store, task, tmp_path, commit)
    advanced = _ok(store, "loop advance", {"loop": loop}, actor="cto")
    assert advanced["step"]["kind"] == "review"

    _review(store, task, commit, tmp_path)
    advanced = _ok(store, "loop advance", {"loop": loop}, actor="cto")
    assert advanced["complete"] is True

    done = _ok(store, "loop done", {"loop": loop}, actor="cto")
    assert done["state"] == "done"
    assert done["slug"] == loop


def test_an_empty_loop_cannot_start(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    loop = _new_loop(store)

    refused = invoke("loop start", {"loop": loop}, store=store, actor="cto")

    assert refusal(refused) == ("VALIDATION_FAILED", "loop_empty")
    assert _ok(store, "loop show", {"loop": loop}, actor="cto")["state"] == "draft"


def test_membership_is_frozen_after_start(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    loop = _new_loop(store)
    task = _task(store)
    _ok(store, "loop add", {"loop": loop, "task": task}, actor="cto")
    _ok(store, "loop start", {"loop": loop}, actor="cto")
    other = _task(store, "Task two")

    refused = invoke(
        "loop add", {"loop": loop, "task": other}, store=store, actor="cto"
    )
    assert refusal(refused) == ("INVALID_STATE", "loop_membership_frozen")

    removed = invoke(
        "loop remove", {"loop": loop, "task": task}, store=store, actor="cto"
    )
    assert refusal(removed) == ("INVALID_STATE", "loop_membership_frozen")


def test_a_task_cannot_join_a_second_live_loop(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    first = _new_loop(store, "Batch one")
    second = _new_loop(store, "Batch two")
    task = _task(store)
    _ok(store, "loop add", {"loop": first, "task": task}, actor="cto")
    _ok(store, "loop start", {"loop": first}, actor="cto")

    refused = invoke(
        "loop add", {"loop": second, "task": task}, store=store, actor="cto"
    )

    assert refusal(refused) == ("CONFLICT", "task_in_another_loop")
    details = refused["error"]["details"]
    assert details["loops"] == [first, second]


def test_a_live_recipe_cannot_change(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    loop = _new_loop(store)
    task = _task(store)
    _ok(store, "loop add", {"loop": loop, "task": task}, actor="cto")
    _ok(store, "loop start", {"loop": loop}, actor="cto")
    shown = _ok(store, "show", {"slug": loop}, actor="cto")
    etag = shown["doc"]["etag"]

    refused = invoke(
        "update",
        {"slug": loop, "set": ["recipe=work-only"], "expect": etag},
        store=store,
        actor="cto",
    )

    assert refusal(refused) == ("INVALID_STATE", "loop_recipe_locked")
    assert "recipe" in refused["error"]["message"]
    assert _ok(store, "show", {"slug": loop}, actor="cto")["doc"]["fields"]["recipe"] == "simple"


def test_dropping_a_live_loop_requires_blocking_it_first(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    loop = _new_loop(store)
    task = _task(store)
    _ok(store, "loop add", {"loop": loop, "task": task}, actor="cto")
    _ok(store, "loop start", {"loop": loop}, actor="cto")

    refused = invoke("loop drop", {"loop": loop}, store=store, actor="cto")
    assert refusal(refused) == ("INVALID_STATE", "loop_block_required")

    shown = _ok(store, "show", {"slug": loop}, actor="cto")
    _ok(
        store,
        "move",
        {"slug": loop, "status": "blocked", "expect": shown["doc"]["etag"]},
        actor="cto",
    )
    blocked = _ok(store, "loop show", {"loop": loop}, actor="cto")
    assert blocked["state"] == "blocked" and blocked["blocked"] is True

    shown = _ok(store, "show", {"slug": loop}, actor="cto")
    _ok(
        store,
        "move",
        {"slug": loop, "status": "doing", "expect": shown["doc"]["etag"]},
        actor="cto",
    )
    assert _ok(store, "loop show", {"loop": loop}, actor="cto")["state"] == "live"

    shown = _ok(store, "show", {"slug": loop}, actor="cto")
    _ok(
        store,
        "move",
        {"slug": loop, "status": "blocked", "expect": shown["doc"]["etag"]},
        actor="cto",
    )
    dropped = _ok(store, "loop drop", {"loop": loop}, actor="cto")
    assert dropped["state"] == "dropped"
    assert _ok(store, "loop show", {"loop": loop}, actor="cto")["tasks"][0]["slug"] == task

    third = _new_loop(store, "Batch three")
    added = _ok(store, "loop add", {"loop": third, "task": task}, actor="cto")
    assert added["added"] is True


def test_loop_done_lists_unmet_steps(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    loop = _new_loop(store)
    task = _task(store)
    _ok(store, "loop add", {"loop": loop, "task": task}, actor="cto")
    _ok(store, "loop start", {"loop": loop}, actor="cto")

    refused = invoke("loop done", {"loop": loop}, store=store, actor="cto")

    assert refusal(refused) == ("BUSINESS_RULE_VIOLATED", "loop_steps_unmet")
    missing = refused["error"]["details"]["missing"]
    assert [step["kind"] for step in missing] == ["plan", "work", "review"]

    shown = _ok(store, "show", {"slug": loop}, actor="cto")
    generic = invoke(
        "move",
        {"slug": loop, "status": "done", "expect": shown["doc"]["etag"]},
        store=store,
        actor="cto",
    )
    assert refusal(generic) == ("BUSINESS_RULE_VIOLATED", "loop_steps_unmet")


def test_a_keyed_start_replays_without_a_second_record(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    loop = _new_loop(store)
    task = _task(store)
    _ok(store, "loop add", {"loop": loop, "task": task}, actor="cto")

    first = _ok(store, "loop start", {"loop": loop, "key": "start-one"}, actor="cto")
    second = _ok(store, "loop start", {"loop": loop, "key": "start-one"}, actor="cto")

    assert first["started"] is True and first["replayed"] is False
    assert second["started"] is True and second["replayed"] is True
    assert len(records_of(store, "status.changed")) == 1


def test_a_non_master_bot_may_not_run_the_lifecycle(role_store: Any) -> None:
    from context_rail.gateway.execution import caller_identity
    from helpers import open_test_session

    store = role_store.store
    session = open_test_session(store, role_store.orders_seat)
    with caller_identity(None, None, session=session):
        refused = invoke(
            "loop new",
            {"preset": "batch", "title": "Sneaky", "recipe": "simple"},
            store=store,
        )
    assert refusal(refused)[0] == "PERMISSION_DENIED"
    assert refused["error"]["details"]["reason"] == "master_required"


def test_loop_show_is_bounded_and_reports_draft_state(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path)
    loop = _new_loop(store)
    task = _task(store)
    _ok(store, "loop add", {"loop": loop, "task": task}, actor="cto")

    shown = _ok(store, "loop show", {"loop": loop, "limit": 1}, actor="cto")

    assert shown["state"] == "draft"
    assert shown["step"] is None
    assert shown["tasks"][0]["slug"] == task
    assert shown["omitted_outside_reach"] == 0
