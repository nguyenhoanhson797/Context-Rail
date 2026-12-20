"""Starter roles: a role block generated from any pack, and `pack create --roles`."""

from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml
from helpers import (
    init_pack_store,
    init_store,
    loop_pack_document,
    records_of,
    write_pack,
)

import context_rail
from context_rail.gateway.gateway import invoke
from context_rail.model.errors import ModelError
from context_rail.model.operating import HierarchyLevel
from context_rail.model.pack import load_pack
from context_rail.model.roles import parse_roles
from context_rail.model.starter import starter_roles

SHIPPED = ["scrum", "waterfall"]

_OLD_PACK: dict[str, Any] = {
    "name": "old",
    "version": 1,
    "statuses": {
        "todo": "not_started",
        "doing": "active",
        "done": "done",
        "dropped": "dropped",
    },
    "initial": "todo",
    "transitions": {
        "todo": ["doing", "dropped"],
        "doing": ["done", "dropped"],
        "done": ["doing"],
        "dropped": ["todo"],
    },
    "presets": {
        "goal": {"primitive": "item", "tags": ["goal"], "container": True},
        "task": {"primitive": "item", "tags": ["task"], "container": False},
        "note": {"primitive": "note", "tags": []},
        "decision": {"primitive": "record", "tags": ["decision"]},
        "event": {"primitive": "record", "tags": ["event"]},
        "check": {"primitive": "check", "tags": []},
        "charter": {"primitive": "policy", "tags": []},
        "vision": {"primitive": "note", "tags": []},
        "wont": {"primitive": "note", "tags": []},
        "skill": {"primitive": "note", "tags": []},
        "cto": {"primitive": "actor", "tags": []},
        "profile": {"primitive": "actor", "tags": []},
        "scope": {"primitive": "item", "tags": ["scope"], "container": True},
    },
    "policy": {"stuck_hours": 24},
}


def _levels(pack: Any) -> list[str]:
    return (
        []
        if pack.operating is None
        else [level.preset for level in pack.operating.hierarchy]
    )






def test_starter_roles_are_deterministic(tmp_path: Path) -> None:
    pack = load_pack("scrum", tmp_path)

    assert starter_roles(pack) == starter_roles(pack)


def test_two_levels_that_make_the_same_role_name_are_refused(tmp_path: Path) -> None:
    pack = load_pack("scrum", tmp_path)
    levels = (HierarchyLevel("scene_x"), HierarchyLevel("scene-x"))
    clash = replace(pack, operating=replace(pack.operating, hierarchy=levels))

    with pytest.raises(ModelError, match="same level-lead role name"):
        starter_roles(clash)


def test_a_pack_without_leaf_presets_gets_no_workers(tmp_path: Path) -> None:
    pack = load_pack("scrum", tmp_path)
    containers = {
        name: replace(preset, container=True) if preset.primitive == "item" else preset
        for name, preset in pack.presets.items()
    }

    roles = starter_roles(replace(pack, presets=containers))

    assert "implementer" not in roles and "reviewer" not in roles
    assert roles["lead"]["can"]["grant"] == ["feature-lead", "epic-lead", "sprint-lead"]
    assert "grant" not in roles["sprint-lead"]["can"]


def test_budgets_follow_the_role_kind(tmp_path: Path) -> None:
    pack = load_pack("scrum", tmp_path)

    roles = parse_roles(starter_roles(pack), pack)

    assert (roles["lead"].sees.chars, roles["lead"].sees.docs) == (12000, 60)
    assert (roles["feature-lead"].sees.chars, roles["feature-lead"].sees.docs) == (8000, 40)
    assert (roles["implementer"].sees.chars, roles["implementer"].sees.docs) == (
        16000,
        20,
    )
    assert (roles["reviewer"].sees.chars, roles["reviewer"].sees.docs) == (16000, 20)


def test_starter_roles_link_runs_in_for_a_loop_pack(tmp_path: Path) -> None:
    from helpers import loop_pack_document

    document = loop_pack_document("loop-roles")
    document["presets"]["bot-profile"] = {"primitive": "actor", "tags": []}
    write_pack(tmp_path, "loop-roles", document)
    pack = load_pack("loop-roles", tmp_path)

    roles = parse_roles(starter_roles(pack), pack)

    assert "runs_in" in roles["lead"].can.methods["link"]
    assert "runs_in" in roles["goal-lead"].can.methods["link"]


def test_pack_create_roles_writes_a_valid_draft(tmp_path: Path) -> None:
    store = init_store(tmp_path)

    created = invoke(
        "pack create",
        {"name": "mine", "from": "scrum", "roles": True},
        store=store,
        actor="cto",
    )

    assert created["ok"] is True, created
    text = (store / "packs" / "mine" / "pack.yaml").read_text(encoding="utf-8")
    assert "&id" not in text and "*id" not in text
    draft = yaml.safe_load(text)
    assert draft["operating"]["version"] == 2
    assert {"lead", "sprint-lead", "implementer", "reviewer"} <= set(
        draft["operating"]["roles"]
    )
    assert draft["operating"]["unit"] == "story"
    checked = invoke("pack validate", {"name": "mine"}, store=store, actor="cto")
    assert checked["ok"] is True and checked["value"]["valid"] is True
    assert list(load_pack("mine", store).operating.roles) == list(
        draft["operating"]["roles"]
    )




def test_pack_create_roles_refuses_a_version_1_pack(tmp_path: Path) -> None:
    store = init_store(tmp_path)
    write_pack(store, "old", copy.deepcopy(_OLD_PACK))

    refused = invoke(
        "pack create",
        {"name": "mine", "from": "old", "roles": True},
        store=store,
        actor="cto",
    )

    assert refused["error"]["code"] == "VALIDATION_FAILED"
    assert "version" in refused["error"]["message"]
    assert not (store / "packs" / "mine").exists()


def test_pack_create_roles_keeps_v3_operating_and_recipes(tmp_path: Path) -> None:
    document = loop_pack_document("loops")
    document["presets"]["bot-profile"] = {"primitive": "actor", "tags": []}
    store = init_pack_store(
        tmp_path,
        document,
        layout={
            "result": "records/results/{about.slug}/{id}.md",
            "review-result": "records/reviews/{about.slug}/{id}.md",
        },
    )

    created = invoke(
        "pack create",
        {"name": "mine", "from": "loops", "roles": True},
        store=store,
        actor="cto",
    )

    assert created["ok"] is True, created
    draft = yaml.safe_load(
        (store / "packs" / "mine" / "pack.yaml").read_text(encoding="utf-8")
    )
    assert draft["version"] == 3
    assert draft["operating"]["version"] == 3
    assert draft["operating"]["recipes"] == document["operating"]["recipes"]
    assert draft["operating"]["unit"] == document["operating"]["unit"]
    assert {"lead", "goal-lead", "implementer", "reviewer"} <= set(
        draft["operating"]["roles"]
    )
    loaded = load_pack("mine", store)
    assert loaded.operating.version == 3
    assert loaded.operating.recipes
    checked = invoke("pack validate", {"name": "mine"}, store=store, actor="cto")
    assert checked["ok"] is True and checked["value"]["valid"] is True


def test_pack_create_roles_refuses_unknown_operating_version(
    tmp_path: Path,
) -> None:
    store = init_store(tmp_path)
    document = copy.deepcopy(_OLD_PACK)
    document["name"] = "neutral"
    document["version"] = 2
    document["operating"] = {"version": 99}
    write_pack(store, "neutral", document)

    refused = invoke(
        "pack create",
        {"name": "mine", "from": "neutral", "roles": True},
        store=store,
        actor="cto",
    )

    assert refused["error"]["code"] in ("VALIDATION_FAILED", "SCHEMA_UNSUPPORTED")
    assert "operating version" in refused["error"]["message"]
    assert not (store / "packs" / "mine").exists()


def test_pack_create_roles_refuses_inherited_pack_without_operating(
    tmp_path: Path,
) -> None:
    store = init_store(tmp_path)
    document = copy.deepcopy(_OLD_PACK)
    document["name"] = "child"
    document["version"] = 2
    document["extends"] = "scrum"
    write_pack(store, "child", document)

    refused = invoke(
        "pack create",
        {"name": "mine", "from": "child", "roles": True},
        store=store,
        actor="cto",
    )

    assert refused["error"]["code"] == "VALIDATION_FAILED"
    assert "extends another pack" in refused["error"]["message"]
    assert not (store / "packs" / "mine").exists()


def test_pack_create_roles_refuses_invalid_starter_roles_before_write(
    tmp_path: Path,
) -> None:
    store = init_store(tmp_path)
    document = copy.deepcopy(_OLD_PACK)
    document["name"] = "partial-bot"
    document["version"] = 2
    document["presets"]["bot-profile"] = {"primitive": "actor", "tags": []}
    document["operating"] = {"version": 2}
    write_pack(store, "partial-bot", document)

    refused = invoke(
        "pack create",
        {"name": "mine", "from": "partial-bot", "roles": True},
        store=store,
        actor="cto",
    )

    assert not refused["ok"]
    assert refused["error"]["code"] == "VALIDATION_FAILED"
    assert not (store / "packs" / "mine").exists()
    assert records_of(store, "pack.created") == []
