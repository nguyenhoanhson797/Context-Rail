"""The pack flag that keeps a status out of the work queue is `queue`; the old vocabulary is refused."""

from __future__ import annotations

from importlib import resources
from pathlib import Path

import pytest
import yaml

from context_rail.gateway.gateway import invoke
from context_rail.model.errors import ModelError
from context_rail.model.pack import load_pack
from helpers import init_store, write_pack


def _document(name: str) -> dict:
    text = (
        resources.files("context_rail")
        .joinpath("packs", "scrum", "pack.yaml")
        .read_text(encoding="utf-8")
    )
    data = yaml.safe_load(text)
    data["name"] = name
    return data


def test_queue_false_keeps_status_out_of_the_queue(tmp_path: Path) -> None:
    store = init_store(tmp_path)
    document = _document("scrum")
    document["workflows"]["sprint"]["execution"] = {"todo": {"queue": False}}
    write_pack(store, "scrum", document)
    assert invoke("add", {"preset": "sprint", "title": "Sprint 1"}, store=store, actor="cto")["ok"]
    created = invoke(
        "add",
        {"preset": "task", "title": "Held", "rel": ["part_of=sprint-1"]},
        store=store,
        actor="cto",
    )["value"]

    value = invoke("status", {}, store=store, actor="cto")["value"]

    assert created["slug"] not in value["executable"]
    assert load_pack("scrum", store).workflow("sprint").queued("todo") is False


def _refused(tmp_path: Path, mutate) -> ModelError:
    document = _document("slim")
    mutate(document)
    write_pack(tmp_path, "slim", document)
    with pytest.raises(ModelError) as caught:
        load_pack("slim", tmp_path)
    return caught.value


def test_pack_dispatch_flag_refused_with_upgrade_hint(tmp_path: Path) -> None:
    error = _refused(tmp_path, lambda d: d.update(execution={"doing": {"dispatch": False}}))

    assert error.code == "VALIDATION_FAILED"
    assert "'queue'" in error.message and "rail ops upgrade" in error.message


def test_pack_merge_flag_refused_with_upgrade_hint(tmp_path: Path) -> None:
    error = _refused(tmp_path, lambda d: d.update(execution={"doing": {"merge": True}}))

    assert error.code == "VALIDATION_FAILED"
    assert "was removed" in error.message and "rail ops upgrade" in error.message


def test_pack_policy_retries_refused_with_upgrade_hint(tmp_path: Path) -> None:
    error = _refused(tmp_path, lambda d: d["policy"].update(retries=1))

    assert error.code == "VALIDATION_FAILED"
    assert "retries" in error.message and "rail ops upgrade" in error.message


