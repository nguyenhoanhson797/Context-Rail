"""The daily read and the task facade, without loops or rendered workspaces."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from context_rail.core.result import is_ok
from context_rail.gateway.execution import caller_identity
from context_rail.gateway.gateway import invoke
from helpers import (
    as_human,
    open_test_session,
    records_of,
    refusal,
    result_body,
    run_git,
    write_review_notes_for_test,
)

RESULT_SECTIONS = (
    "Summary",
    "Acceptance findings",
    "Design notes",
    "Evidence",
    "Open issues",
    "Next steps",
)


def grant(
    store: Path, bot: str, role: str, anchor: str, workspace: str | None = None
) -> dict[str, Any]:
    args: dict[str, Any] = {"bot": bot, "role": role, "anchor": anchor}
    if workspace is not None:
        args["workspace"] = workspace
    with as_human():
        result = invoke("bot grant", args, store=store)
    assert is_ok(result), result
    return result["value"]


def as_seat(
    store: Path,
    seat: str,
    tool: str,
    args: dict[str, Any],
    *,
    task: str | None = None,
) -> dict[str, Any]:
    token = open_test_session(store, seat, task=task)
    with caller_identity(None, None, session=token):
        return invoke(tool, args, store=store)


def prepare_repo(store: Path) -> Path:
    root = store.parent
    run_git(root, "init", "-b", "main")
    run_git(root, "add", "-A")
    run_git(root, "commit", "-m", "picture")
    return root


def commit_change(root: Path) -> str:
    (root / "src").mkdir(exist_ok=True)
    (root / "src" / "app.py").write_text("VALUE = 2\n", encoding="utf-8", newline="\n")
    run_git(root, "add", "src/app.py")
    run_git(root, "commit", "-m", "change")
    return run_git(root, "rev-parse", "HEAD").stdout.strip()


def submit_body(tmp_path: Path, name: str = "result.md") -> Path:
    path = tmp_path / name
    path.write_text(result_body(RESULT_SECTIONS), encoding="utf-8", newline="\n")
    return path


def test_today_lists_assigned_tasks_in_queue_order_and_open_handoffs(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    grant(store, "chief", "sprint-lead", role_store.orders)
    grant(store, "impl-a", "implementer", role_store.o1, "external")
    with as_human():
        first = invoke(
            "task assign", {"item": role_store.o1, "bot": "chief"}, store=store
        )
        second = invoke(
            "task assign", {"item": role_store.o2, "bot": "chief"}, store=store
        )
        third = invoke(
            "task assign", {"item": role_store.o1, "bot": "impl-a"}, store=store
        )
        handoff = invoke(
            "bot handoff", {"bot": "impl-a", "text": "Read the brief first"}, store=store
        )
    assert is_ok(first), first
    assert is_ok(second), second
    assert is_ok(third), third
    assert is_ok(handoff), handoff

    today = as_seat(store, "chief", "today", {})
    assert is_ok(today), today
    value = today["value"]
    assert [task["slug"] for task in value["tasks"]] == [
        role_store.o1,
        role_store.o2,
    ]
    for task in value["tasks"]:
        assert task["state"] == "new"
        assert task["spawn"] == f"rail bot open chief --task {task['slug']} --print-env"
        assert "brief" not in task
        assert "memory" not in task
        assert "loop" not in task
        assert "step" not in task
    assert "bot" not in value
    assert "role" not in value

    worker = as_seat(store, "impl-a", "today", {})
    assert is_ok(worker), worker
    assert [task["slug"] for task in worker["value"]["tasks"]] == [role_store.o1]
    assert [item["slug"] for item in worker["value"]["handoffs"]] == [
        handoff["value"]["slug"]
    ]


def test_task_read_returns_context_and_pointers_without_memory_content(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    grant(store, "impl-a", "implementer", role_store.o1, "external")
    with as_human():
        brief = invoke(
            "task brief",
            {"item": role_store.o1, "text": "Secret brief body"},
            store=store,
        )
        assert is_ok(brief), brief
    note = as_seat(
        store,
        "impl-a",
        "task note",
        {"item": role_store.o1, "title": "Finding", "text": "Private memory body"},
        task=role_store.o1,
    )
    assert is_ok(note), note
    handoff = as_seat(
        store,
        "impl-a",
        "task handoff",
        {"item": role_store.o1, "text": "Please review"},
        task=role_store.o1,
    )
    assert is_ok(handoff), handoff

    read = as_seat(store, "impl-a", "task", {}, task=role_store.o1)
    assert is_ok(read), read
    value = read["value"]
    assert value["slug"] == role_store.o1
    assert value["state"] == "new"
    assert value["brief"].endswith("tasks/o1/brief.md")
    assert value["memory"] == [note["value"]["path"]]
    assert [item["slug"] for item in value["handoffs"]] == [handoff["value"]["slug"]]
    assert value["command"] == f"rail task start {role_store.o1}"
    assert "step" not in value
    assert "loop" not in value
    assert value["context"]["path"] == f"tasks/{role_store.o1}/CONTEXT.md"
    assert "Secret brief body" in value["context"]["text"]
    assert not (store / value["context"]["path"]).exists()
    text = json.dumps(value)
    assert "Private memory body" not in text


def test_task_submit_writes_candidate_and_result_atomically(
    role_store: SimpleNamespace, tmp_path: Path
) -> None:
    store = role_store.store
    grant(store, "impl-a", "implementer", role_store.o1, "external")
    started = as_seat(store, "lead-1", "task start", {"item": role_store.o1})
    assert is_ok(started), started
    root = prepare_repo(store)
    commit = commit_change(root)
    body = submit_body(tmp_path)

    bad = tmp_path / "bad.md"
    bad.write_text("# not a result\n", encoding="utf-8", newline="\n")
    refused = as_seat(
        store,
        "impl-a",
        "task submit",
        {"item": role_store.o1, "commit": commit, "body_file": str(bad)},
        task=role_store.o1,
    )
    assert refusal(refused)[0] == "VALIDATION_FAILED"
    assert records_of(store, "candidate.recorded") == []
    assert records_of(store, "result.recorded") == []

    submitted = as_seat(
        store,
        "impl-a",
        "task submit",
        {"item": role_store.o1, "commit": commit, "body_file": str(body), "model": "model-a"},
        task=role_store.o1,
    )
    assert is_ok(submitted), submitted
    assert submitted["value"]["result"]["candidate_commit"] == commit
    assert submitted["value"]["candidate"]["commit"] == commit
    [candidate] = records_of(store, "candidate.recorded")
    [result] = records_of(store, "result.recorded")
    assert candidate["data"]["item"] == role_store.o1
    assert result["data"]["candidate_commit"] == commit

    again = as_seat(
        store,
        "impl-a",
        "task submit",
        {"item": role_store.o1, "commit": commit, "body_file": str(body), "model": "model-a"},
        task=role_store.o1,
    )
    assert is_ok(again), again
    assert len(records_of(store, "candidate.recorded")) == 1
    assert len(records_of(store, "result.recorded")) == 2

    attached_body = tmp_path / "attached.md"
    attached_body.write_text(
        result_body(RESULT_SECTIONS, values={"Summary": "Attached to the live candidate"}),
        encoding="utf-8",
        newline="\n",
    )
    attached = as_seat(
        store,
        "impl-a",
        "task submit",
        {"item": role_store.o1, "body_file": str(attached_body), "model": "model-a"},
        task=role_store.o1,
    )
    assert is_ok(attached), attached
    assert attached["value"]["result"]["candidate_commit"] == commit
    assert len(records_of(store, "candidate.recorded")) == 1
    assert len(records_of(store, "result.recorded")) == 3

    replay = as_seat(
        store,
        "impl-a",
        "task submit",
        {"item": role_store.o1, "commit": commit, "body_file": str(body), "key": "submit-key"},
        task=role_store.o1,
    )
    assert is_ok(replay), replay
    replay_again = as_seat(
        store,
        "impl-a",
        "task submit",
        {"item": role_store.o1, "commit": commit, "body_file": str(body), "key": "submit-key"},
        task=role_store.o1,
    )
    assert is_ok(replay_again), replay_again
    assert replay_again["value"]["replayed"] is True
    assert len(records_of(store, "result.recorded")) == 4


def test_task_review_uses_the_existing_separation(
    role_store: SimpleNamespace, tmp_path: Path
) -> None:
    store = role_store.store
    grant(store, "impl-a", "implementer", role_store.o1, "external")
    grant(store, "rev-a", "reviewer", role_store.o1, "external")
    assert is_ok(as_seat(store, "lead-1", "task start", {"item": role_store.o1}))
    root = prepare_repo(store)
    commit = commit_change(root)
    body = submit_body(tmp_path)
    submitted = as_seat(
        store,
        "impl-a",
        "task submit",
        {"item": role_store.o1, "commit": commit, "body_file": str(body), "model": "model-a"},
        task=role_store.o1,
    )
    assert is_ok(submitted), submitted

    notes = write_review_notes_for_test(store, role_store.o1, tmp_path)
    reviewed = as_seat(
        store,
        "rev-a",
        "task review",
        {
            "item": role_store.o1,
            "commit": commit,
            "verdict": "approve",
            "notes_file": str(notes),
            "model": "model-b",
        },
        task=role_store.o1,
    )
    assert is_ok(reviewed), reviewed
    [record] = records_of(store, "review.verdict")
    assert record["data"]["reviewer_seat"] == "rev-a"


def test_task_start_block_and_note(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    grant(store, "impl-a", "implementer", role_store.o1, "external")
    started = as_seat(store, "lead-1", "task start", {"item": role_store.o1})
    assert is_ok(started), started
    assert started["value"]["moved"] is True
    assert started["value"]["to"] == "doing"
    again = as_seat(store, "lead-1", "task start", {"item": role_store.o1})
    assert is_ok(again), again
    assert again["value"]["moved"] is False

    note = as_seat(
        store,
        "impl-a",
        "task note",
        {"item": role_store.o1, "title": "Careful", "text": "Read the tests"},
        task=role_store.o1,
    )
    assert is_ok(note), note
    assert note["value"]["path"].startswith(f"tasks/{role_store.o1}/memory/")

    blocked = as_seat(
        store,
        "lead-1",
        "task block",
        {"item": role_store.o1, "reason": "waiting on the API"},
    )
    assert is_ok(blocked), blocked
    assert blocked["value"]["moved"] is True
    assert blocked["value"]["handoff"]["path"].startswith(
        f"tasks/{role_store.o1}/handoffs/"
    )
    read = as_seat(store, "impl-a", "task", {}, task=role_store.o1)
    assert read["value"]["state"] == "blocked"
    assert read["value"]["blocked"] == "status"


def test_task_brief_assign_and_handoff_reply(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    grant(store, "impl-a", "implementer", role_store.o1, "external")
    with as_human():
        brief = invoke(
            "task brief", {"item": role_store.o1, "text": "First brief"}, store=store
        )
        refreshed = invoke(
            "task brief", {"item": role_store.o1, "text": "Second brief"}, store=store
        )
        assigned = invoke(
            "task assign", {"item": role_store.o1, "bot": "impl-a"}, store=store
        )
        handoff = invoke(
            "task handoff",
            {"item": role_store.o1, "text": "Please take this"},
            store=store,
        )
    assert is_ok(brief), brief
    assert is_ok(refreshed), refreshed
    assert refreshed["value"]["path"] == brief["value"]["path"]
    assert is_ok(assigned), assigned
    assert is_ok(handoff), handoff

    reply = as_seat(
        store,
        "impl-a",
        "task handoff",
        {"item": role_store.o1, "text": "Done", "reply": handoff["value"]["slug"]},
        task=role_store.o1,
    )
    assert is_ok(reply), reply
    read = as_seat(store, "impl-a", "task", {}, task=role_store.o1)
    assert is_ok(read), read
    assert handoff["value"]["slug"] not in [
        item["slug"] for item in read["value"]["handoffs"]
    ]
    with as_human():
        shown = invoke("show", {"slug": reply["value"]["slug"]}, store=store)
    assert shown["value"]["out"]["resolves"] == [handoff["value"]["slug"]]

    with as_human():
        unknown = invoke(
            "task assign", {"item": role_store.o1, "bot": "ghost"}, store=store
        )
    assert refusal(unknown) == ("NOT_FOUND", "seat_unknown")


def test_a_none_bot_records_evidence_but_writes_no_task_documents(
    role_store: SimpleNamespace, tmp_path: Path
) -> None:
    store = role_store.store
    grant(store, "impl-none", "implementer", role_store.o1)
    with as_human():
        brief = invoke(
            "task brief", {"item": role_store.o1, "text": "Read me"}, store=store
        )
    assert is_ok(brief), brief
    assert is_ok(as_seat(store, "lead-1", "task start", {"item": role_store.o1}))
    root = prepare_repo(store)
    commit = commit_change(root)
    body = submit_body(tmp_path)

    note = as_seat(
        store,
        "impl-none",
        "task note",
        {"item": role_store.o1, "title": "No", "text": "No folder"},
        task=role_store.o1,
    )
    assert refusal(note) == ("PERMISSION_DENIED", "write_out_of_reach")
    handoff = as_seat(
        store,
        "impl-none",
        "task handoff",
        {"item": role_store.o1, "text": "No folder"},
        task=role_store.o1,
    )
    assert refusal(handoff) == ("PERMISSION_DENIED", "write_out_of_reach")

    submitted = as_seat(
        store,
        "impl-none",
        "task submit",
        {"item": role_store.o1, "commit": commit, "body_file": str(body)},
        task=role_store.o1,
    )
    assert is_ok(submitted), submitted
    assert submitted["value"]["candidate"]["commit"] == commit
    read = as_seat(store, "impl-none", "task", {}, task=role_store.o1)
    assert is_ok(read), read
    assert read["value"]["brief"].endswith("tasks/o1/brief.md")
    today = as_seat(store, "impl-none", "today", {}, task=role_store.o1)
    assert [task["slug"] for task in today["value"]["tasks"]] == [role_store.o1]


def test_today_is_task_scoped_and_bounded(role_store: SimpleNamespace) -> None:
    store = role_store.store
    grant(store, "chief", "sprint-lead", role_store.orders)
    with as_human():
        assert is_ok(
            invoke(
                "task assign", {"item": role_store.o1, "bot": "chief"}, store=store
            )
        )
        assert is_ok(
            invoke(
                "task assign", {"item": role_store.o2, "bot": "chief"}, store=store
            )
        )
    bounded = as_seat(store, "chief", "today", {"limit": 1})
    assert is_ok(bounded), bounded
    assert [task["slug"] for task in bounded["value"]["tasks"]] == [role_store.o1]
    assert bounded["value"]["omitted"]["tasks"] == 1

    scoped = as_seat(store, "chief", "today", {}, task=role_store.o2)
    assert is_ok(scoped), scoped
    assert [task["slug"] for task in scoped["value"]["tasks"]] == [role_store.o2]


def _declare_result_check(
    store: Path, tmp_path: Path, slug: str, target: str, seat: str
) -> None:
    spec = tmp_path / f"{slug}.json"
    spec.write_text(
        json.dumps({"schema": 1, "mode": "result", "acceptance": False}),
        encoding="utf-8",
        newline="\n",
    )
    declared = as_seat(
        store,
        seat,
        "check",
        {
            "slug": slug,
            "target": target,
            "spec_file": str(spec),
            "expect": "absent",
        },
    )
    assert is_ok(declared), declared


def test_task_submit_verify_needs_the_verify_permission(
    role_store: SimpleNamespace, tmp_path: Path
) -> None:
    store = role_store.store
    grant(store, "impl-a", "implementer", role_store.o1, "external")
    assert is_ok(as_seat(store, "lead-1", "task start", {"item": role_store.o1}))
    _declare_result_check(
        store, tmp_path, f"{role_store.o1}-check", role_store.o1, "lead-1"
    )
    body = submit_body(tmp_path)

    refused = as_seat(
        store,
        "impl-a",
        "task submit",
        {
            "item": role_store.o1,
            "body_file": str(body),
            "verify": True,
        },
        task=role_store.o1,
    )
    assert refusal(refused) == ("PERMISSION_DENIED", "preset_not_in_can_verify")
    assert records_of(store, "result.recorded") == []

    submitted = as_seat(
        store,
        "lead-1",
        "task submit",
        {
            "item": role_store.o1,
            "body_file": str(body),
            "verify": True,
        },
    )
    assert is_ok(submitted), submitted
    assert submitted["value"]["checks"]["passed"] is True
    assert [row["check"] for row in submitted["value"]["checks"]["verdicts"]] == [
        f"{role_store.o1}-check"
    ]


def test_task_review_close_needs_the_move_permission(
    role_store: SimpleNamespace, tmp_path: Path
) -> None:
    store = role_store.store
    grant(store, "impl-a", "implementer", role_store.o1, "external")
    grant(store, "rev-a", "reviewer", role_store.o1, "external")
    assert is_ok(as_seat(store, "lead-1", "task start", {"item": role_store.o1}))
    root = prepare_repo(store)
    commit = commit_change(root)
    body = submit_body(tmp_path)
    submitted = as_seat(
        store,
        "impl-a",
        "task submit",
        {
            "item": role_store.o1,
            "commit": commit,
            "body_file": str(body),
            "model": "model-a",
        },
        task=role_store.o1,
    )
    assert is_ok(submitted), submitted

    notes = write_review_notes_for_test(store, role_store.o1, tmp_path)
    refused = as_seat(
        store,
        "rev-a",
        "task review",
        {
            "item": role_store.o1,
            "commit": commit,
            "verdict": "approve",
            "notes_file": str(notes),
            "model": "model-b",
            "close": True,
        },
        task=role_store.o1,
    )
    assert refusal(refused) == ("PERMISSION_DENIED", "status_not_in_can_move")
    assert records_of(store, "review.verdict") == []


def test_today_marks_a_task_folder_older_than_the_model(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    grant(store, "impl-a", "implementer", role_store.o1, "external")
    with as_human():
        assert is_ok(
            invoke(
                "task assign", {"item": role_store.o1, "bot": "impl-a"}, store=store
            )
        )
    note = as_seat(
        store,
        "impl-a",
        "task note",
        {"item": role_store.o1, "title": "Stale", "text": "A file exists"},
        task=role_store.o1,
    )
    assert is_ok(note), note
    future = time.time() + 30
    os.utime(store / "rail.yaml", (future, future))
    today = as_seat(store, "impl-a", "today", {})
    assert is_ok(today), today
    assert today["value"]["tasks"][0]["stale"] is True
