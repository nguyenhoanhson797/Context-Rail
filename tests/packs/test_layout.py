"""A pack's optional layout.yaml seeds a new store's rail.yaml."""

from __future__ import annotations

import copy
import shutil
from importlib import resources
from pathlib import Path

import pytest
import yaml

from context_rail.gateway.gateway import invoke
from context_rail.model.errors import ModelError
from context_rail.model.manifest import DEFAULT_MANIFEST, initial_manifest, load_manifest
from context_rail.model.pack import pack_layout
from helpers import init_store

PACKS = ("adaptive-contract", "basic", "flow", "portfolio", "project-canvas", "scrum", "video", "waterfall")
SCOPED_FREE_PACKS = tuple(name for name in PACKS if name != "project-canvas")
BOT_MAP = {
    "bot-profile": "bots/{bot}/profile.md",
    "bot-memory": "bots/{bot}/journal/{slug}.md",
    "bot-handoff": "bots/{bot}/inbox/{slug}.md",
}
TASK_MAP = {
    "bot-brief": "tasks/{about.slug}/brief.md",
    "bot-memory": "tasks/{about.slug}/memory/{slug}.md",
    "bot-handoff": "tasks/{about.slug}/handoffs/{slug}.md",
}


def _pack_document(name: str) -> dict:
    text = (
        resources.files("context_rail")
        .joinpath("packs", name, "pack.yaml")
        .read_text(encoding="utf-8")
    )
    data = yaml.safe_load(text)
    assert isinstance(data, dict)
    return data


def _write_local_pack(
    store: Path, name: str, *, layout: dict | None = None
) -> Path:
    root = store / "packs" / name
    root.mkdir(parents=True, exist_ok=True)
    document = _pack_document("basic")
    document["name"] = name
    (root / "pack.yaml").write_text(
        yaml.safe_dump(document, sort_keys=False), encoding="utf-8"
    )
    if layout is not None:
        (root / "layout.yaml").write_text(
            yaml.safe_dump(layout, sort_keys=False), encoding="utf-8"
        )
    return root


def _copy_builtin_pack(store: Path, name: str) -> Path:
    source = Path(str(resources.files("context_rail") / "packs" / name))
    root = store / "packs" / name
    root.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, root)
    return root


@pytest.mark.parametrize("name", PACKS)
def test_builtin_packs_ship_layout_defaults(name: str) -> None:
    layout = pack_layout(name, Path("."))
    assert layout is not None
    assert layout["placement"] == DEFAULT_MANIFEST["placement"]
    for key in DEFAULT_MANIFEST["presets"]:
        assert layout["presets"][key] == DEFAULT_MANIFEST["presets"][key]
    assert "result" not in DEFAULT_MANIFEST["presets"]
    assert "review-result" not in DEFAULT_MANIFEST["presets"]
    assert "result" in layout["presets"]
    assert "review-result" in layout["presets"]


def test_init_uses_the_pack_layout_and_pins_its_folders(tmp_path: Path) -> None:
    store = tmp_path / "context-rail"
    _write_local_pack(
        store, "custom", layout={"placement": {"item": "work/{preset}/{slug}.md"}}
    )

    result = invoke(
        "init", {"dir": str(tmp_path), "pack": "custom", "scaffold": True}, actor="human"
    )

    assert result["ok"] is True, result
    manifest = load_manifest(store)
    assert manifest.placement["item"] == "work/{preset}/{slug}.md"
    assert manifest.placement["note"] == DEFAULT_MANIFEST["placement"]["note"]
    assert (store / "work").is_dir()
    assert not (store / "items").exists()


def test_a_pack_without_a_layout_keeps_the_default_manifest(tmp_path: Path) -> None:
    store = tmp_path / "context-rail"
    _write_local_pack(store, "custom")

    manifest, data = initial_manifest("custom", store)

    assert data == {**DEFAULT_MANIFEST, "pack": "custom"}
    assert manifest.placement == DEFAULT_MANIFEST["placement"]


def test_pack_layout_can_override_one_preset(tmp_path: Path) -> None:
    store = tmp_path / "context-rail"
    _write_local_pack(
        store, "custom", layout={"presets": {"task": "backlog/{slug}.md"}}
    )

    manifest, _data = initial_manifest("custom", store)

    assert manifest.preset_placement["task"] == "backlog/{slug}.md"
    assert manifest.placement["item"] == DEFAULT_MANIFEST["placement"]["item"]


def test_pack_layout_uses_the_manifest_fail_closed_rules(tmp_path: Path) -> None:
    store = tmp_path / "context-rail"
    _write_local_pack(
        store,
        "custom",
        layout={"placement": {"item": "items/{bogus}/{slug}.md"}},
    )

    with pytest.raises(ModelError) as error:
        initial_manifest("custom", store)

    assert error.value.code == "VALIDATION_FAILED"
    assert "bogus" in error.value.message


def test_pack_layout_refuses_an_unknown_key(tmp_path: Path) -> None:
    store = tmp_path / "context-rail"
    _write_local_pack(store, "custom", layout={"schema": 1})

    with pytest.raises(ModelError) as error:
        initial_manifest("custom", store)

    assert error.value.code == "VALIDATION_FAILED"
    assert "unknown key" in error.value.message


def test_pack_layout_refuses_an_undeclared_preset(tmp_path: Path) -> None:
    store = tmp_path / "context-rail"
    _write_local_pack(
        store, "custom", layout={"presets": {"bogus": "bogus/{slug}.md"}}
    )

    with pytest.raises(ModelError) as error:
        initial_manifest("custom", store)

    assert error.value.code == "VALIDATION_FAILED"
    assert "bogus" in error.value.message


def test_pack_validate_reports_an_invalid_layout(tmp_path: Path) -> None:
    store = init_store(tmp_path)
    _write_local_pack(
        store,
        "bad",
        layout={"placement": {"item": "items/{bogus}/{slug}.md"}},
    )

    result = invoke("pack validate", {"name": "bad"}, store=store, actor="human")

    assert result["ok"] is True
    assert result["value"]["valid"] is False
    assert any(
        problem["path"] == "layout.yaml"
        for problem in result["value"]["problems"]
    )


def test_pack_create_copies_the_layout(tmp_path: Path) -> None:
    store = init_store(tmp_path)

    result = invoke(
        "pack create", {"name": "mine", "from": "basic"}, store=store, actor="cto"
    )

    assert result["ok"] is True, result
    assert (store / "packs" / "mine" / "layout.yaml").is_file()


def test_onboarding_uses_the_pack_layout(
    tmp_path: Path, answers: Path
) -> None:
    store = tmp_path / "context-rail"
    root = _copy_builtin_pack(store, "basic")
    layout = yaml.safe_load((root / "layout.yaml").read_text(encoding="utf-8"))
    layout["placement"]["item"] = "work/{preset}/{slug}.md"
    (root / "layout.yaml").write_text(
        yaml.safe_dump(layout, sort_keys=False),
        encoding="utf-8",
    )

    result = invoke(
        "init",
        {
            "dir": str(tmp_path),
            "answers_file": str(answers),
            "confirm": "APPROVE charter",
        },
        actor="human",
    )

    assert result["ok"] is True, result
    assert load_manifest(store).placement["item"] == "work/{preset}/{slug}.md"
    assert (store / "work").is_dir()


def test_migrate_uses_the_pack_layout(
    legacy_v2_store: Path, tmp_path: Path
) -> None:
    target_dir = tmp_path / "target"
    store = target_dir / "context-rail"
    root = _copy_builtin_pack(store, "basic")
    layout = yaml.safe_load((root / "layout.yaml").read_text(encoding="utf-8"))
    layout["placement"]["item"] = "work/{preset}/{slug}.md"
    (root / "layout.yaml").write_text(
        yaml.safe_dump(layout, sort_keys=False),
        encoding="utf-8",
    )

    result = invoke(
        "migrate",
        {"source": str(legacy_v2_store), "dir": str(target_dir)},
        actor="human",
    )

    assert result["ok"] is True, result
    assert load_manifest(store).placement["item"] == "work/{preset}/{slug}.md"
    assert (store / "work" / "task" / "login.md").is_file()


def test_init_seeds_the_project_canvas_bot_and_task_maps(tmp_path: Path) -> None:
    store = tmp_path / "context-rail"

    result = invoke(
        "init",
        {"dir": str(tmp_path), "pack": "project-canvas", "scaffold": True},
        actor="human",
    )

    assert result["ok"] is True, result
    data = yaml.safe_load((store / "rail.yaml").read_text(encoding="utf-8"))
    assert data["bot"] == BOT_MAP
    assert data["task"] == TASK_MAP
    manifest = load_manifest(store)
    assert manifest.bot_placement == BOT_MAP
    assert manifest.task_placement == TASK_MAP


def test_pack_create_with_roles_keeps_the_scoped_maps(tmp_path: Path) -> None:
    store = init_store(tmp_path)

    result = invoke(
        "pack create",
        {"name": "canvas", "from": "project-canvas", "roles": True},
        store=store,
        actor="cto",
    )

    assert result["ok"] is True, result
    layout = yaml.safe_load(
        (store / "packs" / "canvas" / "layout.yaml").read_text(encoding="utf-8")
    )
    assert layout["bot"] == BOT_MAP
    assert layout["task"] == TASK_MAP


def test_a_bot_map_with_an_undeclared_preset_refuses_init_before_writes(
    tmp_path: Path,
) -> None:
    store = tmp_path / "context-rail"
    _write_local_pack(
        store, "bad", layout={"bot": {"bogus": "bots/{bot}/{slug}.md"}}
    )

    result = invoke(
        "init", {"dir": str(tmp_path), "pack": "bad", "scaffold": True}, actor="human"
    )

    assert result["ok"] is False
    assert result["error"]["code"] == "VALIDATION_FAILED"
    assert "bogus" in result["error"]["message"]
    assert not (store / "rail.yaml").exists()


def test_pack_validate_reports_an_invalid_scoped_map(tmp_path: Path) -> None:
    store = init_store(tmp_path)
    _write_local_pack(
        store, "bad", layout={"task": {"bogus": "tasks/{about.slug}/{slug}.md"}}
    )

    result = invoke("pack validate", {"name": "bad"}, store=store, actor="human")

    assert result["ok"] is True
    assert result["value"]["valid"] is False
    assert any(
        problem["path"] == "layout.yaml" and "bogus" in problem["message"]
        for problem in result["value"]["problems"]
    )


def test_a_pack_without_bot_presets_refuses_a_bot_map(tmp_path: Path) -> None:
    store = tmp_path / "context-rail"
    _write_local_pack(
        store,
        "custom",
        layout={"bot": {"bot-profile": "bots/{bot}/profile.md"}},
    )

    with pytest.raises(ModelError) as error:
        initial_manifest("custom", store)

    assert error.value.code == "VALIDATION_FAILED"
    assert "bot-profile" in error.value.message


@pytest.mark.parametrize("name", SCOPED_FREE_PACKS)
def test_packs_without_scoped_layouts_generate_the_same_manifest(
    name: str, tmp_path: Path
) -> None:
    layout = pack_layout(name, tmp_path)
    assert layout is not None
    assert "bot" not in layout
    assert "task" not in layout

    manifest, data = initial_manifest(name, tmp_path)

    expected = copy.deepcopy(DEFAULT_MANIFEST)
    expected["pack"] = name
    expected["placement"].update(layout["placement"])
    expected["presets"].update(layout["presets"])
    assert data == expected
    assert manifest.bot_placement == {}
    assert manifest.task_placement == {}
