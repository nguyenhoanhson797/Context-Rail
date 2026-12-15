"""Quality rule reference requirements: strict shape, validation and digest."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from helpers import nested_pack_document, write_pack

from context_rail.kernel.gates import ReferenceRequirement
from context_rail.model.compiler import semantic_digest
from context_rail.model.errors import ModelError
from context_rail.model.pack import load_pack

_TRANSITIONS = {
    "todo": ["approved", "done"],
    "approved": ["done"],
    "done": [],
}


def _document(requires: Any, *, include_key: bool = True) -> dict[str, Any]:
    document = nested_pack_document("requires")
    document["statuses"] = {
        "todo": "not_started",
        "approved": "active",
        "done": "done",
        "dropped": "dropped",
    }
    document["initial"] = "todo"
    document["transitions"] = _TRANSITIONS
    rule: dict[str, Any] = {"gate": "item_done"}
    if include_key:
        rule["requires"] = requires
    document["workflows"] = {
        "gated": {
            "initial": "todo",
            "transitions": _TRANSITIONS,
            "quality": {"done": rule},
        }
    }
    document["presets"]["task"]["workflow"] = "gated"
    return document


def _load(tmp_path: Path, requires: Any, *, include_key: bool = True) -> Any:
    write_pack(tmp_path, "requires", _document(requires, include_key=include_key))
    return load_pack("requires", tmp_path)


def test_a_requirement_is_parsed_and_resolved_by_workflow(tmp_path: Path) -> None:
    pack = _load(
        tmp_path,
        [
            {"preset": "task", "states": ["approved"]},
            {"preset": "sprint", "category": "active"},
        ],
    )

    rule = pack.workflows["gated"].quality["done"]
    assert rule.requires == (
        ReferenceRequirement("task", ("approved",)),
        ReferenceRequirement("sprint", category="active"),
    )
    assert pack.workflow_for("task").requires_for("done") == rule.requires
    assert pack.workflow_for("task").requires_for("todo") == ()


@pytest.mark.parametrize(
    ("requires", "message"),
    [
        ({"preset": "task"}, "must be a list"),
        ([{"preset": "task", "states": ["approved"], "mood": "x"}], "unknown key"),
        ([{"states": ["approved"]}], "missing preset"),
        (
            [{"preset": "task", "states": ["approved"], "category": "active"}],
            "exactly one",
        ),
        ([{"preset": "task"}], "exactly one"),
        ([{"preset": "task", "states": []}], "must not be empty"),
        ([{"preset": "task", "states": ["approved", "approved"]}], "repeats"),
        ([{"preset": "task", "states": ["ghost"]}], "ghost"),
        ([{"preset": "task", "category": "bogus"}], "category"),
        ([{"preset": "ghost", "category": "active"}], "ghost"),
        ([{"preset": "note", "category": "active"}], "not an item"),
    ],
)
def test_an_invalid_require_is_refused(
    tmp_path: Path, requires: Any, message: str
) -> None:
    with pytest.raises(ModelError) as caught:
        _load(tmp_path, requires)

    assert caught.value.code == "VALIDATION_FAILED"
    assert message in caught.value.message


def test_empty_requires_keeps_the_semantic_digest(tmp_path: Path) -> None:
    without = _load(tmp_path, [], include_key=False)
    empty = _load(tmp_path, [])
    required = _load(tmp_path, [{"preset": "task", "states": ["approved"]}])

    assert semantic_digest(without) == semantic_digest(empty)
    assert semantic_digest(without) != semantic_digest(required)


def test_requires_are_validated_on_a_child_pack_too(tmp_path: Path) -> None:
    base = _document([])
    base["name"] = "base"
    write_pack(tmp_path, "base", base)
    child = {
        "name": "child",
        "version": 1,
        "extends": "base",
        "statuses": {"todo": "not_started", "approved": "active", "done": "done", "dropped": "dropped"},
        "initial": "todo",
        "transitions": _TRANSITIONS,
        "presets": {"task": {"primitive": "item", "tags": ["task"], "container": False, "workflow": "gated"}},
        "policy": {"stuck_hours": 24},
        "workflows": {
            "gated": {
                "initial": "todo",
                "transitions": _TRANSITIONS,
                "quality": {
                    "done": {
                        "gate": "item_done",
                        "requires": [{"preset": "task", "states": ["ghost"]}],
                    }
                },
            }
        },
    }
    write_pack(tmp_path, "child", child)

    with pytest.raises(ModelError) as caught:
        load_pack("child", tmp_path)

    assert "ghost" in caught.value.message
