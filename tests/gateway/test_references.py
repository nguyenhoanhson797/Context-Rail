"""Reference gates, snapshots, staleness and map/surface exposure."""

from __future__ import annotations

from pathlib import Path

from helpers import (
    init_loop_store,
    init_pack_store,
    loop_begin,
    loop_body,
    loop_brief,
    loop_new,
    loop_ok,
    loop_pack_document,
    loop_repository,
    loop_submit,
    loop_task,
    nested_pack_document,
    records_of,
)

from context_rail.gateway.gateway import Context, invoke
from context_rail.model.manifest import load_manifest
from context_rail.model.pack import load_pack
from context_rail.ui import snapshot

_STAMP = "2026-10-28T00:00:00Z"


def _document(name: str = "refs") -> dict:
    document = nested_pack_document(name)
    document["statuses"] = {
        "draft": "not_started",
        "approved": "active",
        "done": "done",
        "dropped": "dropped",
    }
    document["initial"] = "draft"
    document["transitions"] = {
        "draft": ["approved", "done", "dropped"],
        "approved": ["done", "dropped"],
        "done": [],
        "dropped": ["draft"],
    }
    document["workflows"] = {
        "requirement_flow": {
            "initial": "draft",
            "transitions": {
                "draft": ["approved", "dropped"],
                "approved": ["done", "dropped"],
                "done": [],
                "dropped": ["draft"],
            },
        },
        "task_flow": {
            "initial": "draft",
            "transitions": {
                "draft": ["done", "dropped"],
                "approved": ["done", "dropped"],
                "done": [],
                "dropped": ["draft"],
            },
            "quality": {
                "done": {
                    "gate": "item_done",
                    "requires": [{"preset": "requirement", "states": ["approved"]}],
                }
            },
        },
    }
    document["presets"]["requirement"] = {
        "primitive": "item",
        "tags": ["requirement"],
        "container": False,
        "workflow": "requirement_flow",
    }
    document["presets"]["ba-doc"] = {
        "primitive": "item",
        "tags": ["ba-doc"],
        "container": False,
        "workflow": "requirement_flow",
    }
    document["presets"]["task"]["workflow"] = "task_flow"
    return document


def _add(store: Path, preset: str, title: str, rel: list[str] | None = None) -> str:
    args = {"preset": preset, "title": title}
    if rel:
        args["rel"] = rel
    result = invoke("add", args, store=store, actor="cto")
    assert result["ok"], result
    return result["value"]["slug"]


def _move(store: Path, slug: str, status: str) -> dict:
    shown = invoke("show", {"slug": slug}, store=store, actor="cto")
    assert shown["ok"], shown
    return invoke(
        "move",
        {
            "slug": slug,
            "status": status,
            "expect": shown["value"]["doc"]["etag"],
        },
        store=store,
        actor="cto",
    )


def test_a_reference_gate_waits_for_a_matching_item_in_an_allowed_state(
    tmp_path: Path,
) -> None:
    store = init_pack_store(tmp_path, _document())
    ba = _add(store, "ba-doc", "Requirements note")
    task = _add(store, "task", "Build it", rel=[f"references={ba}"])

    refused = _move(store, task, "done")

    assert refused["ok"] is False, refused
    assert refused["error"]["code"] == "BUSINESS_RULE_VIOLATED"
    assert refused["error"]["details"]["gate"] == "item_done"
    assert any(
        "no referenced 'requirement' item" in reason
        for reason in refused["error"]["details"]["reasons"]
    )

    requirement = _add(store, "requirement", "Requirement one")
    task2 = _add(store, "task", "Build two", rel=[f"references={requirement}"])
    refused = _move(store, task2, "done")
    assert refused["ok"] is False
    assert any(
        "not one of 'approved'" in reason
        for reason in refused["error"]["details"]["reasons"]
    )

    accepted = _move(store, requirement, "approved")
    assert accepted["ok"] is True, accepted
    moved = _move(store, task2, "done")
    assert moved["ok"] is True, moved


def test_the_gate_passes_only_when_every_matching_reference_satisfies_it(
    tmp_path: Path,
) -> None:
    store = init_pack_store(tmp_path, _document())
    approved = _add(store, "requirement", "Approved requirement")
    draft = _add(store, "requirement", "Draft requirement")
    assert _move(store, approved, "approved")["ok"] is True
    task = _add(
        store,
        "task",
        "Build both",
        rel=[f"references={approved}", f"references={draft}"],
    )

    refused = _move(store, task, "done")

    assert refused["ok"] is False
    reasons = refused["error"]["details"]["reasons"]
    assert any("'draft-requirement'" in reason for reason in reasons)


def test_a_gate_passing_move_records_a_snapshot_and_staleness_tracks_changes(
    tmp_path: Path,
) -> None:
    store = init_pack_store(tmp_path, _document())
    requirement = _add(store, "requirement", "Requirement one")
    task = _add(store, "task", "Build it", rel=[f"references={requirement}"])
    assert _move(store, requirement, "approved")["ok"] is True
    assert _move(store, task, "done")["ok"] is True

    records = [
        record
        for record in records_of(store, "status.changed")
        if task in (record.get("about") or ())
    ]
    snapshot_data = records[-1]["data"]["references"]
    assert snapshot_data == [
        {
            "slug": requirement,
            "preset": "requirement",
            "status": "approved",
            "category": "active",
            "etag": snapshot_data[0]["etag"],
            "origin": "self",
            "digest": snapshot_data[0]["etag"],
        }
    ]

    why = invoke("why", {"slug": task}, store=store, actor="cto")["value"]
    assert why["staleness"] == {"state": "fresh", "stale": False, "changes": []}
    assert why["reference_gate"]["satisfied"] is True
    assert why["references"][0]["slug"] == requirement

    shown = invoke("show", {"slug": task}, store=store, actor="cto")["value"]
    assert shown["card"]["references"][0]["slug"] == requirement
    assert shown["card"]["staleness"]["state"] == "fresh"
    assert shown["card"]["proof"]["requires"] == [
        {"preset": "requirement", "states": ["approved"], "category": None}
    ]
    assert shown["card"]["proof"]["references_ok"] is True

    map_value = invoke("map", {}, store=store, actor="cto")["value"]
    node = next(entry for entry in map_value["nodes"] if entry["slug"] == task)
    assert node["references"][0]["slug"] == requirement
    assert node["staleness"]["state"] == "fresh"
    assert {"src": task, "dst": requirement, "via": "self", "readable": True} in (
        map_value["reference_edges"]
    )

    explain = invoke("explain", {"name": "task_flow"}, store=store, actor="cto")["value"]
    assert explain["quality"]["done"]["requires"] == [
        {"preset": "requirement", "states": ["approved"], "category": None}
    ]

    body = tmp_path / "req-body.md"
    body.write_text("# Requirement one\n\nChanged.\n", encoding="utf-8", newline="\n")
    etag = shown["doc"]["etag"] if "doc" in shown else None
    req_shown = invoke("show", {"slug": requirement}, store=store, actor="cto")["value"]
    updated = invoke(
        "update",
        {
            "slug": requirement,
            "expect": req_shown["doc"]["etag"],
            "body_file": str(body),
        },
        store=store,
        actor="cto",
    )
    assert updated["ok"] is True, updated

    stale = invoke("why", {"slug": task}, store=store, actor="cto")["value"]
    assert stale["staleness"]["state"] == "stale"
    assert stale["staleness"]["stale"] is True
    assert stale["staleness"]["changes"] == [
        {"slug": requirement, "reason": "changed"}
    ]

    context = Context(
        store=store,
        manifest=load_manifest(store),
        pack=load_pack("refs", store),
        actor="cto",
    )
    try:
        built = snapshot.build(context)
    finally:
        context.close()
    doc = next(doc for doc in built["tasks"] if doc["id"] == task)
    assert doc["reference_states"][0]["slug"] == requirement
    assert doc["staleness"]["state"] == "stale"
    assert doc["gate_requirements"][0]["status"] == "done"


def test_a_dangling_reference_blocks_the_gate(tmp_path: Path) -> None:
    store = init_pack_store(tmp_path, _document())
    requirement = _add(store, "requirement", "Requirement one")
    task = _add(store, "task", "Build it", rel=[f"references={requirement}"])
    assert _move(store, requirement, "approved")["ok"] is True
    shown = invoke("show", {"slug": requirement}, store=store, actor="cto")["value"]
    (store / shown["doc"]["path"]).unlink()
    reindexed = invoke("reindex", {}, store=store, actor="human")
    assert reindexed["ok"] is True, reindexed

    refused = _move(store, task, "done")

    assert refused["ok"] is False
    assert any(
        "does not exist" in reason
        for reason in refused["error"]["details"]["reasons"]
    )


def _loop_document() -> dict:
    document = loop_pack_document()
    document["presets"]["requirement"] = {
        "primitive": "item",
        "tags": ["requirement"],
        "container": True,
        "workflow": "requirement_flow",
    }
    document["workflows"]["requirement_flow"] = {
        "initial": "todo",
        "transitions": {
            "todo": ["review", "dropped"],
            "review": ["dropped"],
            "dropped": ["todo"],
        },
    }
    document["workflows"]["task_flow"] = {
        "initial": "todo",
        "transitions": {
            "todo": ["doing", "dropped"],
            "doing": ["blocked", "done", "dropped"],
            "blocked": ["doing", "dropped"],
            "done": [],
            "dropped": [],
        },
        "quality": {
            "done": {
                "gate": "item_done",
                "requires": [{"preset": "requirement", "states": ["review"]}],
            }
        },
    }
    document["presets"]["task"]["workflow"] = "task_flow"
    document["operating"]["recipes"]["gate-work"] = [
        {"kind": "work"},
        {"kind": "gate", "gate": "item_done"},
    ]
    return document


def test_a_loop_reference_satisfies_its_tasks_and_a_gate_step(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path, _loop_document())
    requirement = _add(store, "requirement", "Requirement one")
    loop = loop_new(store, title="Batch one", recipe="gate-work")
    task = loop_task(store)
    loop_ok(store, "loop add", {"loop": loop, "task": task}, actor="cto")
    loop_shown = loop_ok(store, "show", {"slug": loop}, actor="cto")
    linked = loop_ok(
        store,
        "link",
        {
            "src": loop,
            "rel": "references",
            "dst": requirement,
            "expect": loop_shown["doc"]["etag"],
        },
        actor="cto",
    )
    assert linked["rel"] == "references"
    loop_ok(store, "loop start", {"loop": loop}, actor="cto")
    loop_ok(store, "task start", {"item": task}, actor="cto")
    loop_brief(store, task)
    _root, commit = loop_repository(store)
    loop_submit(store, task, tmp_path, commit)
    loop_ok(store, "loop advance", {"loop": loop}, actor="cto")

    shown = loop_ok(store, "loop show", {"loop": loop}, actor="cto")
    assert shown["step"]["kind"] == "gate"
    assert shown["step"]["met"] is False
    assert any("gate" in reason for reason in shown["step"]["missing"])
    assert shown["references"][0]["slug"] == requirement

    task_card = loop_ok(store, "show", {"slug": task}, actor="cto")["card"]
    assert task_card["references"] == [
        {
            "slug": requirement,
            "preset": "requirement",
            "status": "todo",
            "origin": loop,
            "readable": True,
            "etag": task_card["references"][0]["etag"],
        }
    ]

    assert _move(store, requirement, "review")["ok"] is True
    shown = loop_ok(store, "loop show", {"loop": loop}, actor="cto")
    assert shown["step"]["met"] is True
    loop_ok(store, "loop advance", {"loop": loop}, actor="cto")
    loop_ok(store, "loop done", {"loop": loop}, actor="cto")

    moved = _move(store, task, "done")
    assert moved["ok"] is True, moved


def test_a_loop_gate_step_blocks_on_an_unsatisfied_reference(tmp_path: Path) -> None:
    store = init_loop_store(tmp_path, _loop_document())
    requirement = _add(store, "requirement", "Requirement one")
    loop = loop_new(store, title="Batch two", recipe="gate-work")
    task = loop_task(store)
    loop_ok(store, "loop add", {"loop": loop, "task": task}, actor="cto")
    loop_ok(store, "loop start", {"loop": loop}, actor="cto")
    loop_ok(store, "task start", {"item": task}, actor="cto")
    loop_brief(store, task)
    _root, commit = loop_repository(store)
    loop_submit(store, task, tmp_path, commit)
    loop_ok(store, "loop advance", {"loop": loop}, actor="cto")

    shown = loop_ok(store, "loop show", {"loop": loop}, actor="cto")

    assert shown["step"]["met"] is False
    assert any("no referenced 'requirement'" in reason for reason in shown["step"]["missing"])
    assert requirement
