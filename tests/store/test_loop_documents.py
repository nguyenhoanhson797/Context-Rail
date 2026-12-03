"""Loop documents are placed, indexed and read, but never counted as items."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from helpers import init_pack_store, nested_pack_document
from context_rail.core.result import is_ok
from context_rail.gateway.gateway import invoke


def _loop_pack(name: str = "loopy") -> dict[str, Any]:
    document = nested_pack_document(name)
    document["version"] = 3
    document["statuses"] = {
        "todo": "not_started",
        "doing": "active",
        "blocked": "blocked",
        "done": "done",
        "dropped": "dropped",
    }
    document["initial"] = "todo"
    document["transitions"] = {
        "todo": ["doing", "dropped"],
        "doing": ["blocked", "done", "dropped"],
        "blocked": ["doing", "dropped"],
        "done": [],
        "dropped": [],
    }
    document["workflows"] = {
        "loop": {
            "initial": "todo",
            "transitions": {
                "todo": ["doing", "dropped"],
                "doing": ["blocked", "done", "dropped"],
                "blocked": ["doing", "dropped"],
                "done": [],
                "dropped": [],
            },
        }
    }
    document["presets"]["batch"] = {
        "primitive": "loop",
        "workflow": "loop",
        "tags": ["batch"],
        "template": "templates/item.md",
    }
    document["operating"] = {
        "version": 3,
        "unit": "task",
        "hierarchy": [{"preset": "phase"}],
        "queue": {"presets": ["task"]},
        "progress": {
            "group": "phase",
            "of": ["task"],
            "complete": {"category": "done"},
        },
        "recipes": {"simple": [{"kind": "work"}]},
    }
    return document


def _store(tmp_path: Path) -> Path:
    return init_pack_store(tmp_path, _loop_pack())


def _add(store: Path, preset: str, title: str, **extra: Any) -> dict[str, Any]:
    result = invoke(
        "add",
        {"preset": preset, "title": title, **extra},
        store=store,
        actor="cto",
    )
    assert is_ok(result), result
    return result["value"]


def test_a_loop_document_is_placed_like_an_item(tmp_path: Path) -> None:
    store = _store(tmp_path)

    added = _add(store, "batch", "Sprint one", set=["recipe=simple"])

    assert added["path"] == "loops/batch/sprint-one.md"
    assert added["etag"] and added["record"]
    text = (store / added["path"]).read_text(encoding="utf-8")
    assert "primitive: loop" in text
    assert "preset: batch" in text
    assert "status: todo" in text
    shown = invoke("show", {"slug": "sprint-one"}, store=store, actor="cto")
    assert is_ok(shown), shown
    assert shown["value"]["doc"]["primitive"] == "loop"
    assert shown["value"]["history"], shown["value"]


def test_reindex_keeps_a_loop_document_in_the_index(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _add(store, "batch", "Sprint one", set=["recipe=simple"])

    result = invoke("reindex", {"full": True}, store=store, actor="cto")

    assert is_ok(result), result
    found = invoke("find", {"primitive": "loop"}, store=store, actor="cto")
    assert is_ok(found), found
    assert [row["slug"] for row in found["value"]["items"]] == ["sprint-one"]


def test_no_item_query_counts_a_loop(tmp_path: Path) -> None:
    store = _store(tmp_path)
    phase = _add(store, "phase", "Phase one")
    _add(store, "task", "Task one", rel=[f"part_of={phase['slug']}"])
    _add(store, "batch", "Sprint one", set=["recipe=simple"])

    status = invoke("status", {}, store=store, actor="cto")
    assert is_ok(status), status
    value = status["value"]
    assert value["counts"]["not_started"] == 2
    assert value["progress"]["total"] == 1
    assert [row["slug"] for row in value["queue"]["items"]] == ["task-one"]
    assert value["executable"] == ["task-one"]
    assert "sprint-one" not in json.dumps(value)

    next_result = invoke("next", {"brief": True}, store=store, actor="cto")
    assert is_ok(next_result), next_result
    assert next_result["value"]["queue"] == ["task-one"]
