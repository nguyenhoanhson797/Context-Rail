"""Loop presets, loop workflows and the runs_in assignment rules."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
from helpers import write_pack

from context_rail.model.errors import ModelError
from context_rail.model.pack import Pack, load_pack
from context_rail.model.roles import parse_roles

_LOOP_PACK: dict[str, Any] = {
    "name": "loopy",
    "version": 3,
    "statuses": {
        "todo": "not_started",
        "doing": "active",
        "blocked": "blocked",
        "review": "active",
        "done": "done",
        "dropped": "dropped",
    },
    "initial": "todo",
    "transitions": {
        "todo": ["doing", "dropped"],
        "doing": ["blocked", "done", "dropped"],
        "blocked": ["doing", "dropped"],
        "done": [],
        "dropped": [],
    },
    "workflows": {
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
    },
    "presets": {
        "goal": {"primitive": "item", "container": True},
        "task": {"primitive": "item", "container": False},
        "batch": {"primitive": "loop", "workflow": "loop"},
        "note": {"primitive": "note"},
    },
    "policy": {"stuck_hours": 24},
}

_LOOP_ROLES: dict[str, Any] = {
    "lead": {
        "anchor": "project",
        "reach": {"read": ["project"], "write": ["project"]},
        "can": {
            "add": ["batch"],
            "move": {"batch": ["doing", "blocked", "done", "dropped"]},
            "link": ["runs_in"],
            "grant": ["worker"],
        },
    },
    "worker": {
        "anchor": {"item": ["task"]},
        "reach": {"read": ["anchor"], "write": ["anchor"]},
        "can": {"add": ["task"], "link": ["runs_in"]},
    },
}

_DELETE = object()


def _pack(tmp_path: Path, *mutations: tuple[str, object]) -> Pack:
    document = copy.deepcopy(_LOOP_PACK)
    for path, value in mutations:
        keys = path.split(".")
        target: Any = document
        for key in keys[:-1]:
            target = target[key]
        if value is _DELETE:
            del target[keys[-1]]
        else:
            target[keys[-1]] = value
    write_pack(tmp_path, "loopy", document)
    return load_pack("loopy", tmp_path)


def _roles(*mutations: tuple[str, object]) -> dict[str, Any]:
    payload = copy.deepcopy(_LOOP_ROLES)
    for path, value in mutations:
        keys = path.split(".")
        target: Any = payload
        for key in keys[:-1]:
            target = target[key]
        if value is _DELETE:
            del target[keys[-1]]
        else:
            target[keys[-1]] = value
    return payload


def test_a_v3_pack_declares_a_loop_preset_and_its_workflow(tmp_path: Path) -> None:
    pack = _pack(tmp_path)

    assert pack.version == 3
    assert pack.presets["batch"].primitive == "loop"
    assert pack.workflow_for("batch").name == "loop"
    assert pack.workflow_for("batch").statuses["doing"] == "active"


def test_a_version_2_pack_may_not_declare_a_loop_preset(tmp_path: Path) -> None:
    with pytest.raises(ModelError) as caught:
        _pack(tmp_path, ("version", 2))

    assert caught.value.code == "VALIDATION_FAILED"
    assert "pack version 3" in caught.value.message


def test_a_loop_preset_is_validated_like_an_item_preset(tmp_path: Path) -> None:
    with pytest.raises(ModelError, match="container"):
        _pack(tmp_path, ("presets.batch.container", True))
    with pytest.raises(ModelError, match="unknown workflow"):
        _pack(tmp_path, ("presets.batch.workflow", "ghost"))


def test_the_master_may_add_and_move_loops(tmp_path: Path) -> None:
    pack = _pack(tmp_path)
    roles = parse_roles(_roles(), pack)

    assert roles["lead"].can.methods["add"] == ("batch",)
    assert roles["lead"].can.methods["move"]["batch"] == (
        "doing",
        "blocked",
        "done",
        "dropped",
    )


@pytest.mark.parametrize("key", ["add", "move"])
def test_a_non_master_role_may_not_hold_loop_add_or_move(
    tmp_path: Path, key: str
) -> None:
    pack = _pack(tmp_path)
    if key == "add":
        raw = _roles(("worker.can.add", ["task", "batch"]))
    else:
        raw = _roles(("worker.can.move", {"batch": ["doing"]}))

    with pytest.raises(ModelError, match="only the master"):
        parse_roles(raw, pack)


def test_an_assigning_role_must_declare_runs_in(tmp_path: Path) -> None:
    pack = _pack(tmp_path)
    raw = _roles(("worker.can.link", []))

    with pytest.raises(ModelError, match="runs_in"):
        parse_roles(raw, pack)

    assert parse_roles(_roles(), pack)["worker"].can.methods["link"] == ("runs_in",)


def test_a_loop_preset_outside_can_link_is_refused(tmp_path: Path) -> None:
    pack = _pack(tmp_path)

    with pytest.raises(ModelError, match="unknown relation"):
        parse_roles(_roles(("lead.can.link", ["cites"])), pack)


def test_a_loop_move_must_stay_in_its_workflow(tmp_path: Path) -> None:
    pack = _pack(tmp_path)

    with pytest.raises(ModelError, match="unknown status"):
        parse_roles(_roles(("lead.can.move", {"batch": ["nope"]})), pack)
    with pytest.raises(ModelError, match="workflow"):
        parse_roles(_roles(("lead.can.move", {"batch": ["review"]})), pack)
