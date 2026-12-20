"""Scoped placement: bot and task workspaces derive from rail.yaml alone."""

from __future__ import annotations

import copy
import json
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from context_rail.gateway.gateway import invoke
from context_rail.model.manifest import DEFAULT_MANIFEST, load_manifest
from context_rail.model.pack import load_pack
from context_rail.model.starter import starter_roles
from context_rail.store.index import Index
from context_rail.store.placement import (
    PlacementContext,
    PlacementError,
    PlacementRequest,
    expected_path,
    expected_paths,
    is_rendered_artifact,
)
from helpers import as_human, approve_picture, write_pack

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
BOT_PRESETS = {
    "bot-profile": {"primitive": "actor", "tags": []},
    "bot-brief": {"primitive": "note", "tags": []},
    "bot-handoff": {"primitive": "note", "tags": []},
    "bot-memory": {"primitive": "note", "tags": []},
}


def _pack(with_operating: bool = False, store: Path | None = None) -> dict[str, Any]:
    document: dict[str, Any] = {
        "name": "scoped",
        "version": 2 if with_operating else 1,
        "statuses": {"todo": "not_started", "done": "done"},
        "initial": "todo",
        "transitions": {"todo": ["done"], "done": []},
        "presets": {
            "story": {"primitive": "item", "tags": ["story"]},
            "goal": {"primitive": "item", "tags": ["goal"]},
            "scope": {"primitive": "item", "tags": ["scope"]},
            "decision": {"primitive": "record", "tags": ["decision"]},
            "event": {"primitive": "record", "tags": ["event"]},
            "note": {"primitive": "note", "tags": []},
            "check": {"primitive": "check", "tags": []},
            "charter": {"primitive": "policy", "tags": []},
            "vision": {"primitive": "note", "tags": []},
            "wont": {"primitive": "note", "tags": []},
            "skill": {"primitive": "note", "tags": []},
            "cto": {"primitive": "actor", "tags": []},
            "profile": {"primitive": "actor", "tags": []},
        },
        "policy": {"stuck_hours": 24},
    }
    document["presets"].update(copy.deepcopy(BOT_PRESETS))
    if with_operating:
        assert store is not None
        document["operating"] = {
            "version": 2,
            "roles": starter_roles(load_pack("scoped", store)),
        }
    return document


def _scoped_manifest_payload() -> dict[str, Any]:
    payload = copy.deepcopy(DEFAULT_MANIFEST)
    payload["pack"] = "scoped"
    payload["bot"] = dict(BOT_MAP)
    payload["task"] = dict(TASK_MAP)
    return payload


def _scoped_manifest_payload(pack: str = "scoped") -> dict[str, Any]:
    payload = copy.deepcopy(DEFAULT_MANIFEST)
    payload["pack"] = pack
    payload["bot"] = dict(BOT_MAP)
    payload["task"] = dict(TASK_MAP)
    return payload


def _init(tmp_path: Path, *, roles: bool = False, answers: Path | None = None) -> Path:
    store = tmp_path / "context-rail"
    if not roles:
        write_pack(store, "scoped", _pack())
        templates = store / "packs" / "scoped" / "templates"
        templates.mkdir(parents=True, exist_ok=True)
        for entry in (
            resources.files("context_rail")
            .joinpath("packs/scrum/templates")
            .iterdir()
        ):
            if entry.is_file():
                templates.joinpath(entry.name).write_text(
                    entry.read_text(encoding="utf-8"), encoding="utf-8"
                )
        result = invoke(
            "init",
            {"dir": str(tmp_path), "pack": "scoped", "scaffold": True},
            actor="human",
        )
        assert result["ok"] is True, result
        path = store / "rail.yaml"
        path.write_text(
            yaml.safe_dump(_scoped_manifest_payload(), sort_keys=False),
            encoding="utf-8",
            newline="\n",
        )
        return store

    assert answers is not None
    result = invoke(
        "init",
        {
            "dir": str(tmp_path),
            "answers_file": str(answers),
            "pack": "scrum",
            "no_approve": True,
            "confirm": "APPROVE charter",
        },
        actor="human",
    )
    assert result["ok"] is True, result
    import context_rail
    import shutil

    local = store / "packs" / "scrum"
    shutil.copytree(Path(context_rail.__file__).parent / "packs" / "scrum", local)
    document = yaml.safe_load((local / "pack.yaml").read_text(encoding="utf-8"))
    document["operating"] = {
        "version": 2,
        "roles": starter_roles(load_pack("scrum", store)),
    }
    document["presets"].update(copy.deepcopy(BOT_PRESETS))
    (local / "pack.yaml").write_text(
        yaml.safe_dump(document, sort_keys=False), encoding="utf-8", newline="\n"
    )
    with as_human():
        approved = approve_picture(store, actor=None)
    assert approved["ok"] is True, approved
    path = store / "rail.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document["bot"] = dict(BOT_MAP)
    document["task"] = dict(TASK_MAP)
    path.write_text(
        yaml.safe_dump(document, sort_keys=False), encoding="utf-8", newline="\n"
    )
    return store


def _add(
    store: Path,
    preset: str,
    title: str,
    rel: list[str] | None = None,
    set_values: list[str] | None = None,
) -> dict[str, Any]:
    with as_human():
        result = invoke(
            "add",
            {
                "preset": preset,
                "title": title,
                "rel": rel or [],
                "set": set_values or [],
            },
            store=store,
        )
    assert result["ok"] is True, result
    return result["value"]


def _write_doc(store: Path, rel: str, text: str) -> None:
    target = store / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")


def test_bot_documents_place_in_their_own_folder(tmp_path: Path) -> None:
    store = _init(tmp_path)

    alice = _add(store, "bot-memory", "Lesson", set_values=["bot=alice"])
    bob = _add(store, "bot-memory", "Lesson", set_values=["bot=bob"])

    assert alice["path"] == f"bots/alice/journal/{alice['slug']}.md"
    assert bob["path"] == f"bots/bob/journal/{bob['slug']}.md"
    assert (store / alice["path"]).is_file()


def test_task_documents_place_under_their_task(tmp_path: Path) -> None:
    store = _init(tmp_path)
    story = _add(store, "story", "Checkout")

    brief = _add(store, "bot-brief", "Checkout brief", rel=[f"about={story['slug']}"])
    memory = _add(store, "bot-memory", "Finding", rel=[f"about={story['slug']}"])

    assert brief["path"] == f"tasks/{story['slug']}/brief.md"
    assert memory["path"] == f"tasks/{story['slug']}/memory/{memory['slug']}.md"


def test_a_memory_note_selects_its_scope_by_its_own_data(tmp_path: Path) -> None:
    store = _init(tmp_path)
    story = _add(store, "story", "Checkout")

    journal = _add(store, "bot-memory", "Lesson", set_values=["bot=alice"])
    memory = _add(
        store, "bot-memory", "Lesson", rel=[f"about={story['slug']}"]
    )

    assert journal["path"] == f"bots/alice/journal/{journal['slug']}.md"
    assert memory["path"] == f"tasks/{story['slug']}/memory/{memory['slug']}.md"

    with as_human():
        plain = invoke(
            "add",
            {"preset": "bot-memory", "title": "Bare"},
            store=store,
        )
        both = invoke(
            "add",
            {
                "preset": "bot-memory",
                "title": "Torn",
                "rel": [f"about={story['slug']}"],
                "set": ["bot=alice"],
            },
            store=store,
        )
    # A mapped preset without its scope signal is refused, never guessed.
    assert plain["ok"] is False, plain
    assert plain["error"]["code"] == "VALIDATION_FAILED"
    assert "needs a bot field or an about target" in plain["error"]["message"]
    assert both["ok"] is False, both
    assert both["error"]["code"] == "CONFLICT"


def test_the_profile_places_per_bot_and_needs_the_bot(tmp_path: Path) -> None:
    store = _init(tmp_path)
    manifest = load_manifest(store)
    pack = load_pack("scoped", store)

    context = PlacementContext(manifest=manifest, pack=pack)
    placed = expected_path(
        context,
        PlacementRequest(
            primitive="actor",
            preset="bot-profile",
            slug="alice",
            fields={"bot": "alice"},
        ),
    )
    assert placed == "bots/alice/profile.md"

    try:
        expected_path(
            context,
            PlacementRequest(primitive="actor", preset="bot-profile", slug="alice"),
        )
    except PlacementError as error:
        assert error.code == "placement_unresolved"
        assert "needs a bot field or an about target" in error.message
    else:
        raise AssertionError("a profile without its bot must not resolve")


def test_reindex_places_both_scopes(tmp_path: Path) -> None:
    store = _init(tmp_path)
    story = _add(store, "story", "Checkout")
    alice = _add(store, "bot-memory", "Lesson", set_values=["bot=alice"])
    memory = _add(store, "bot-memory", "Finding", rel=[f"about={story['slug']}"])
    brief = _add(store, "bot-brief", "Brief", rel=[f"about={story['slug']}"])

    pack = load_pack("scoped", store)
    manifest = load_manifest(store)
    index = Index.open(store, pack)
    try:
        index.rebuild()
        found, errors = expected_paths(index, manifest, pack)
    finally:
        index.close()

    assert errors == []
    assert found[alice["slug"]] == alice["path"]
    assert found[memory["slug"]] == memory["path"]
    assert found[brief["slug"]] == brief["path"]


def test_rendered_artifacts_stay_out_of_the_docs_index(tmp_path: Path) -> None:
    store = _init(tmp_path)
    story = _add(store, "story", "Checkout")
    _add(store, "bot-brief", "Brief", rel=[f"about={story['slug']}"])
    _write_doc(
        store,
        f"bots/alice/skills/skill-a/SKILL.md",
        "---\ntitle: copy\n---\nrendered\n",
    )
    _write_doc(
        store, "bots/alice/AGENTS.md", "# Hosted instructions\n"
    )
    _write_doc(
        store, f"tasks/{story['slug']}/CONTEXT.md", "# Task context\n"
    )

    pack = load_pack("scoped", store)
    index = Index.open(store, pack)
    try:
        index.rebuild()
        paths = {
            row[0] for row in index.conn.execute("SELECT path FROM docs")
        }
        assert f"tasks/{story['slug']}/brief.md" in paths
        assert not any(is_rendered_artifact(path) for path in paths)
        manifest = load_manifest(store)
        found, errors = expected_paths(index, manifest, pack)
    finally:
        index.close()

    assert errors == []
    assert all(not is_rendered_artifact(path) for path in found.values())


def test_rendered_artifact_paths(tmp_path: Path) -> None:
    assert is_rendered_artifact("bots/alice/skills")
    assert is_rendered_artifact("bots/alice/skills/skill-a/SKILL.md")
    assert is_rendered_artifact("bots/alice/AGENTS.md")
    assert is_rendered_artifact("tasks/checkout/CONTEXT.md")
    assert not is_rendered_artifact("bots/alice/profile.md")
    assert not is_rendered_artifact("bots/alice/journal/lesson.md")
    assert not is_rendered_artifact("tasks/checkout/brief.md")
    assert not is_rendered_artifact("notes/bot-memory/lesson.md")


def test_a_revoke_keeps_the_bot_folder_and_the_task_folder(
    tmp_path: Path, picture_answers: dict[str, Any]
) -> None:
    answers = tmp_path / "answers-basic.json"
    answers.write_text(
        json.dumps(picture_answers, indent=2), encoding="utf-8", newline="\n"
    )
    store = _init(tmp_path, roles=True, answers=answers)
    story = _add(store, "task", "Checkout")
    with as_human():
        granted = invoke(
            "bot grant",
            {"bot": "alice", "role": "implementer", "anchor": story["slug"]},
            store=store,
        )
    assert granted["ok"] is True, granted
    journal = _add(store, "bot-memory", "Lesson", set_values=["bot=alice"])
    memory = _add(store, "bot-memory", "Finding", rel=[f"about={story['slug']}"])

    with as_human():
        revoked = invoke("bot revoke", {"bot": "alice"}, store=store)
    assert revoked["ok"] is True, revoked

    assert (store / journal["path"]).is_file()
    assert (store / memory["path"]).is_file()
    assert (store / "bots" / "alice").is_dir()
    assert (store / "tasks" / story["slug"]).is_dir()

    pack = load_pack("scrum", store)
    index = Index.open(store, pack)
    try:
        index.sync()
        paths = {row[0] for row in index.conn.execute("SELECT path FROM docs")}
    finally:
        index.close()
    assert journal["path"] in paths
    assert memory["path"] in paths
