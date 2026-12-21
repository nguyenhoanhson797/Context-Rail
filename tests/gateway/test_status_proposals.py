"""Status proposals: an agent proposes a status and a human applies it in one batch."""

from __future__ import annotations

from pathlib import Path

from context_rail.core.result import is_ok
from context_rail.gateway.gateway import invoke
from helpers import init_store, latest_record


def _store(tmp_path: Path) -> Path:
    return init_store(tmp_path, pack="vibe")


def _task(store: Path, title: str = "Legacy task") -> dict:
    added = invoke("add", {"preset": "task", "title": title}, store=store, actor="cto")
    assert is_ok(added), added
    shown = invoke("show", {"slug": added["value"]["slug"]}, store=store, actor="cto")
    assert is_ok(shown), shown
    return shown["value"]["doc"]


def _propose(store: Path, *pairs: str, actor: str = "cto", **extra: object) -> dict:
    return invoke(
        "propose",
        {"changes": list(pairs), **extra},
        store=store,
        actor=actor,
    )


def _apply(store: Path, *proposals: str, actor: str = "human", **extra: object) -> dict:
    return invoke(
        "apply",
        {
            "proposal": list(proposals),
            "confirm": "APPLY proposals",
            **extra,
        },
        store=store,
        actor=actor,
    )


def test_propose_records_without_moving_the_item(tmp_path: Path) -> None:
    store = _store(tmp_path)
    task = _task(store)

    proposed = _propose(store, f"{task['slug']}=done", reason="done in the old pack")

    assert is_ok(proposed), proposed
    assert proposed["value"]["changes"] == [
        {"slug": task["slug"], "from": "todo", "to": "done", "etag": task["etag"]}
    ]
    assert invoke("show", {"slug": task["slug"]}, store=store, actor="cto")["value"][
        "doc"
    ]["status"] == "todo"
    queue = invoke("proposals", {}, store=store, actor="human")["value"]
    assert queue["total"] == 1 and queue["proposals"][0]["changes"][0]["to"] == "done"


def test_apply_moves_without_a_loop_and_resolves_the_proposal(tmp_path: Path) -> None:
    store = _store(tmp_path)
    task = _task(store)
    proposal = _propose(store, f"{task['slug']}=done")["value"]["proposal"]

    applied = _apply(store, all=True)

    assert is_ok(applied), applied
    assert applied["value"]["applied"] == [
        {"slug": task["slug"], "from": "todo", "to": "done"}
    ]
    assert invoke("show", {"slug": task["slug"]}, store=store, actor="cto")["value"][
        "doc"
    ]["status"] == "done"
    assert invoke("proposals", {}, store=store, actor="human")["value"]["total"] == 0
    record = latest_record(store, "status.applied")
    assert record["data"]["resolves"] == [proposal]


def test_agent_cannot_apply(tmp_path: Path) -> None:
    store = _store(tmp_path)
    task = _task(store)
    _propose(store, f"{task['slug']}=done")

    refused = _apply(store, all=True, actor="cto")

    assert refused["error"]["code"] == "PERMISSION_DENIED"


def test_apply_needs_the_exact_phrase(tmp_path: Path) -> None:
    store = _store(tmp_path)
    task = _task(store)
    _propose(store, f"{task['slug']}=done")

    refused = invoke(
        "apply",
        {"all": True, "confirm": "APPLY all"},
        store=store,
        actor="human",
    )

    assert refused["error"]["code"] == "VALIDATION_FAILED"
    assert refused["error"]["details"]["confirm"] == "APPLY proposals"


def test_a_stale_change_refuses_the_whole_batch(tmp_path: Path) -> None:
    store = _store(tmp_path)
    first, second = _task(store, "First"), _task(store, "Second")
    _propose(store, f"{first['slug']}=done")
    _propose(store, f"{second['slug']}=done")
    changed = invoke(
        "update",
        {"slug": first["slug"], "tag": ["+extra"], "expect": first["etag"]},
        store=store,
        actor="cto",
    )
    assert is_ok(changed), changed

    refused = _apply(store, all=True)

    assert refused["error"]["code"] == "CONFLICT"
    assert refused["error"]["details"]["stale"][0]["slug"] == first["slug"]
    assert invoke("show", {"slug": second["slug"]}, store=store, actor="cto")["value"][
        "doc"
    ]["status"] == "todo"


def test_one_open_proposal_per_target(tmp_path: Path) -> None:
    store = _store(tmp_path)
    task = _task(store)
    assert is_ok(_propose(store, f"{task['slug']}=doing"))

    refused = _propose(store, f"{task['slug']}=done")

    assert refused["error"]["code"] == "CONFLICT"


def test_reject_closes_without_touching_the_target(tmp_path: Path) -> None:
    store = _store(tmp_path)
    task = _task(store)
    proposal = _propose(store, f"{task['slug']}=done")["value"]["proposal"]

    rejected = invoke(
        "reject",
        {"proposal": [proposal], "reason": "not wanted"},
        store=store,
        actor="human",
    )

    assert is_ok(rejected), rejected
    assert invoke("show", {"slug": task["slug"]}, store=store, actor="cto")["value"][
        "doc"
    ]["status"] == "todo"
    assert invoke("proposals", {}, store=store, actor="human")["value"]["total"] == 0
    assert latest_record(store, "status.rejected")["data"]["resolves"] == [proposal]


def test_unknown_status_or_target_is_refused(tmp_path: Path) -> None:
    store = _store(tmp_path)
    task = _task(store)

    bad_status = _propose(store, f"{task['slug']}=nosuch")
    missing = _propose(store, "nosuch=done")

    assert bad_status["error"]["code"] == "VALIDATION_FAILED"
    assert missing["error"]["code"] == "NOT_FOUND"


def test_apply_replays_by_key(tmp_path: Path) -> None:
    store = _store(tmp_path)
    task = _task(store)
    _propose(store, f"{task['slug']}=done")

    first = _apply(store, all=True, key="once")
    second = _apply(store, all=True, key="once")

    assert is_ok(first) and is_ok(second), (first, second)
    assert second["value"]["record"] == first["value"]["record"]
