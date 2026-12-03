"""rail.yaml validation and placement rendering (fail closed)."""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import pytest
import yaml

from context_rail.model.manifest import (
    DEFAULT_MANIFEST,
    Manifest,
    ModelError,
    load_manifest,
    render_path,
)

PINNED_MANIFEST = {
    "schema": 5,
    "pack": "basic",
    "placement": {
        "item": "items/{preset}/{slug}.md",
        "note": "notes/{preset}/{slug}.md",
        "check": "checks/{slug}.md",
        "record": "records/{yyyy}-{mm}/{id}.json",
        "actor": "workspace/profiles/{slug}/profile.md",
        "policy": "policies/{slug}.md",
    },
    "presets": {
        "decision": "records/decisions/{slug}.md",
        "charter": "charter.md",
        "goal": "project/{slug}.md",
        "vision": "project/{slug}.md",
        "scope": "project/{slug}.md",
        "wont": "project/{slug}.md",
        "skill": "workspace/skills/{slug}.md",
        "cto": "workspace/cto/profile.md",
        "profile": "workspace/profiles/{slug}/profile.md",
    },
    "loop": "loops/{preset}/{slug}.md",
}


def _write_manifest(store: Path, payload: dict | str) -> Path:
    store.mkdir(parents=True, exist_ok=True)
    path = store / "rail.yaml"
    if isinstance(payload, str):
        path.write_text(payload, encoding="utf-8")
    else:
        path.write_text(yaml.safe_dump(payload), encoding="utf-8")
    return path


def _manifest(**overrides: object) -> dict:
    payload = copy.deepcopy(DEFAULT_MANIFEST)
    payload.update(overrides)
    return payload


LOCAL_PACK: dict[str, Any] = {
    "name": "basic",
    "version": 1,
    "statuses": {"todo": "not_started", "done": "done"},
    "initial": "todo",
    "transitions": {"todo": ["done"], "done": []},
    "presets": {
        "task": {"primitive": "item", "tags": ["task"]},
        "goal": {"primitive": "item", "tags": ["goal"]},
        "scope": {"primitive": "item", "tags": ["scope"]},
        "decision": {"primitive": "record", "tags": ["decision"]},
        "charter": {"primitive": "policy", "tags": []},
        "vision": {"primitive": "note", "tags": []},
        "wont": {"primitive": "note", "tags": []},
        "skill": {"primitive": "note", "tags": []},
        "cto": {"primitive": "actor", "tags": []},
        "profile": {"primitive": "actor", "tags": []},
    },
    "policy": {"stuck_hours": 24},
}


def _write_pack(store: Path, payload: dict[str, Any]) -> Path:
    path = store / "packs" / "basic" / "pack.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    stale = path.stat()
    os.utime(path, ns=(stale.st_atime_ns, stale.st_mtime_ns + 2_000_000_000))
    return path


def _load_error(store: Path) -> ModelError:
    with pytest.raises(ModelError) as err:
        load_manifest(store)
    return err.value


def test_default_manifest_is_pinned() -> None:
    assert DEFAULT_MANIFEST == PINNED_MANIFEST


def test_render_default_paths(tmp_path: Path) -> None:
    _write_manifest(tmp_path, DEFAULT_MANIFEST)
    m = load_manifest(tmp_path)
    assert isinstance(m, Manifest)
    assert render_path(m, primitive="item", preset="task", slug="login") == (
        "items/task/login.md"
    )
    assert render_path(m, primitive="record", preset="decision", slug="use-sqlite") == (
        "records/decisions/use-sqlite.md"
    )
    assert render_path(
        m,
        primitive="record",
        preset="event",
        slug="x",
        record_id="01J",
        at="2026-10-28T00:00:00Z",
    ) == "records/2026-10/01J.json"


def test_loaded_manifest_exposes_schema_pack_and_placement(tmp_path: Path) -> None:
    _write_manifest(tmp_path, DEFAULT_MANIFEST)
    m = load_manifest(tmp_path)
    assert m.schema == 5
    assert m.pack == "basic"
    assert m.placement == PINNED_MANIFEST["placement"]
    assert m.preset_placement == PINNED_MANIFEST["presets"]


def test_unknown_schema_fails_closed(tmp_path: Path) -> None:
    _write_manifest(tmp_path, "schema: 6\npack: small\nplacement: {}\n")
    assert _load_error(tmp_path).code == "SCHEMA_UNSUPPORTED"


def test_schema_is_checked_before_mandatory_fields(tmp_path: Path) -> None:
    _write_manifest(tmp_path, "schema: 6\n")
    assert _load_error(tmp_path).code == "SCHEMA_UNSUPPORTED"


def test_unknown_manifest_key_fails_closed(tmp_path: Path) -> None:
    _write_manifest(tmp_path, _manifest(foo=1))
    assert _load_error(tmp_path).code == "VALIDATION_FAILED"


def test_missing_primitive_placement_fails_closed(tmp_path: Path) -> None:
    payload = copy.deepcopy(DEFAULT_MANIFEST)
    del payload["placement"]["actor"]
    _write_manifest(tmp_path, payload)
    assert _load_error(tmp_path).code == "VALIDATION_FAILED"


def test_extra_placement_key_fails_closed(tmp_path: Path) -> None:
    payload = copy.deepcopy(DEFAULT_MANIFEST)
    payload["placement"]["bogus"] = "x/{slug}.md"
    _write_manifest(tmp_path, payload)
    assert _load_error(tmp_path).code == "VALIDATION_FAILED"


def test_unknown_placement_token_fails_closed(tmp_path: Path) -> None:
    payload = copy.deepcopy(DEFAULT_MANIFEST)
    payload["placement"]["item"] = "items/{bogus}/{slug}.md"
    _write_manifest(tmp_path, payload)
    assert _load_error(tmp_path).code == "VALIDATION_FAILED"


def test_unknown_preset_placement_token_fails_closed(tmp_path: Path) -> None:
    payload = copy.deepcopy(DEFAULT_MANIFEST)
    payload["presets"]["decision"] = "records/decisions/{bogus}.md"
    _write_manifest(tmp_path, payload)
    assert _load_error(tmp_path).code == "VALIDATION_FAILED"


def test_unmatched_brace_fails_closed(tmp_path: Path) -> None:
    payload = copy.deepcopy(DEFAULT_MANIFEST)
    payload["placement"]["check"] = "checks/{slug.md"
    _write_manifest(tmp_path, payload)
    assert _load_error(tmp_path).code == "VALIDATION_FAILED"


def test_missing_pack_key_fails_closed(tmp_path: Path) -> None:
    payload = copy.deepcopy(DEFAULT_MANIFEST)
    del payload["pack"]
    _write_manifest(tmp_path, payload)
    assert _load_error(tmp_path).code == "VALIDATION_FAILED"


def test_list_root_fails_closed(tmp_path: Path) -> None:
    _write_manifest(tmp_path, "- a\n- b\n")
    assert _load_error(tmp_path).code == "VALIDATION_FAILED"


def test_non_string_placement_key_fails_closed(tmp_path: Path) -> None:
    _write_manifest(
        tmp_path,
        "schema: 3\n"
        "pack: small\n"
        "placement:\n"
        '  item: "items/{preset}/{slug}.md"\n'
        '  note: "notes/{preset}/{slug}.md"\n'
        '  check: "checks/{slug}.md"\n'
        '  record: "records/{yyyy}-{mm}/{id}.json"\n'
        '  actor: "workspace/profiles/{slug}/profile.md"\n'
        '  policy: "policies/{slug}.md"\n'
        '  1: "x/{slug}.md"\n',
    )
    assert _load_error(tmp_path).code == "VALIDATION_FAILED"


def test_preset_override_of_undeclared_preset_fails_closed(tmp_path: Path) -> None:
    payload = copy.deepcopy(DEFAULT_MANIFEST)
    payload["presets"] = {"bogus": "x/{slug}.md"}
    _write_manifest(tmp_path, payload)
    assert _load_error(tmp_path).code == "VALIDATION_FAILED"


def test_declared_preset_override_loads(tmp_path: Path) -> None:
    payload = copy.deepcopy(DEFAULT_MANIFEST)
    payload["presets"]["task"] = "items/{preset}/{yyyy}/{slug}.md"
    _write_manifest(tmp_path, payload)
    m = load_manifest(tmp_path)
    assert render_path(
        m, primitive="item", preset="task", slug="login", at="2026-10-28T00:00:00Z"
    ) == "items/task/2026/login.md"


def test_preset_placement_wins_over_primitive_placement(tmp_path: Path) -> None:
    payload = copy.deepcopy(DEFAULT_MANIFEST)
    payload["presets"]["goal"] = "workspace/goals/{slug}.md"
    _write_manifest(tmp_path, payload)
    m = load_manifest(tmp_path)
    assert render_path(m, primitive="item", preset="goal", slug="auth") == (
        "workspace/goals/auth.md"
    )
    assert render_path(m, primitive="item", preset="task", slug="auth") == (
        "items/task/auth.md"
    )


def test_positive_control_multi_token_placement_loads(tmp_path: Path) -> None:
    payload = copy.deepcopy(DEFAULT_MANIFEST)
    payload["placement"]["item"] = "items/{preset}/{yyyy}-{mm}/{slug}.md"
    _write_manifest(tmp_path, payload)
    m = load_manifest(tmp_path)
    assert render_path(
        m, primitive="item", preset="task", slug="login", at="2026-10-28T00:00:00Z"
    ) == "items/task/2026-10/login.md"


def test_manifest_without_presets_loads(tmp_path: Path) -> None:
    payload = copy.deepcopy(DEFAULT_MANIFEST)
    del payload["presets"]
    _write_manifest(tmp_path, payload)
    assert load_manifest(tmp_path).preset_placement == {}


def test_missing_rail_yaml_fails_closed(tmp_path: Path) -> None:
    assert _load_error(tmp_path).code == "VALIDATION_FAILED"


def test_render_requires_the_tokens_the_template_uses(tmp_path: Path) -> None:
    _write_manifest(tmp_path, DEFAULT_MANIFEST)
    m = load_manifest(tmp_path)
    with pytest.raises(ModelError) as err:
        render_path(m, primitive="record", preset="event", slug="x")
    assert err.value.code == "VALIDATION_FAILED"


def test_render_refuses_an_unknown_primitive(tmp_path: Path) -> None:
    _write_manifest(tmp_path, DEFAULT_MANIFEST)
    m = load_manifest(tmp_path)
    with pytest.raises(ModelError) as err:
        render_path(m, primitive="widget", preset="task", slug="x")
    assert err.value.code == "VALIDATION_FAILED"


def test_manifest_cache_follows_path_mtime_and_size(tmp_path: Path) -> None:
    payload = copy.deepcopy(DEFAULT_MANIFEST)
    _write_manifest(tmp_path, payload)
    assert load_manifest(tmp_path).placement["note"] == "notes/{preset}/{slug}.md"

    payload["placement"]["note"] = "notex/{preset}/{slug}.md"
    path = _write_manifest(tmp_path, payload)
    stale = path.stat()
    os.utime(path, ns=(stale.st_atime_ns, stale.st_mtime_ns + 2_000_000_000))
    assert load_manifest(tmp_path).placement["note"] == "notex/{preset}/{slug}.md"


def test_preset_override_is_rechecked_after_local_pack_edit(tmp_path: Path) -> None:
    _write_manifest(tmp_path, DEFAULT_MANIFEST)
    _write_pack(tmp_path, LOCAL_PACK)
    expected = PINNED_MANIFEST["presets"]
    assert load_manifest(tmp_path).preset_placement == expected

    without_decision = copy.deepcopy(LOCAL_PACK)
    del without_decision["presets"]["decision"]
    _write_pack(tmp_path, without_decision)

    with pytest.raises(ModelError) as err:
        load_manifest(tmp_path)
    assert err.value.code == "VALIDATION_FAILED"

    _write_pack(tmp_path, LOCAL_PACK)
    assert load_manifest(tmp_path).preset_placement == expected


def test_local_pack_appearance_and_removal_recheck_preset_override(
    tmp_path: Path,
) -> None:
    _write_manifest(tmp_path, DEFAULT_MANIFEST)
    expected = PINNED_MANIFEST["presets"]
    assert load_manifest(tmp_path).preset_placement == expected

    without_decision = copy.deepcopy(LOCAL_PACK)
    del without_decision["presets"]["decision"]
    path = _write_pack(tmp_path, without_decision)

    with pytest.raises(ModelError) as err:
        load_manifest(tmp_path)
    assert err.value.code == "VALIDATION_FAILED"

    path.unlink()
    assert load_manifest(tmp_path).preset_placement == expected


def test_z_timestamps_canonicalize_the_same_way() -> None:
    from context_rail.model.manifest import manifest_from_mapping

    manifest = manifest_from_mapping(copy.deepcopy(DEFAULT_MANIFEST))
    stamps = (
        "2026-10-28T12:00:00Z",
        "2026-10-28T12:00:00z",
        "2026-10-28T13:00:00+01:00",
    )
    rendered = {
        render_path(
            manifest,
            primitive="record",
            preset="event",
            slug="event",
            record_id="01J00000000000000000000000",
            at=stamp,
        )
        for stamp in stamps
    }

    assert len(rendered) == 1


# ── schema 4: the bot and task placement maps ─────────────────────────────────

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


def _bot_pack(store: Path) -> Path:
    payload = copy.deepcopy(LOCAL_PACK)
    payload["presets"].update(copy.deepcopy(BOT_PRESETS))
    return _write_pack(store, payload)


def _scoped_payload(**overrides: Any) -> dict:
    payload = copy.deepcopy(DEFAULT_MANIFEST)
    payload.update(overrides)
    if payload.get("schema", 5) < 5:
        payload.pop("loop", None)
    return payload


def test_either_scoped_key_on_a_schema_three_manifest_is_refused(
    tmp_path: Path,
) -> None:
    for key, mapping in (("bot", BOT_MAP), ("task", TASK_MAP)):
        payload = _scoped_payload(**{"schema": 3, key: mapping})
        _write_manifest(tmp_path, payload)
        error = _load_error(tmp_path)
        assert error.code == "VALIDATION_FAILED"
        assert f"may not declare {key}" in error.message


def test_schema_four_loads_the_scoped_maps(tmp_path: Path) -> None:
    _bot_pack(tmp_path)
    _write_manifest(tmp_path, _scoped_payload(schema=4, bot=BOT_MAP, task=TASK_MAP))
    m = load_manifest(tmp_path)
    assert m.schema == 4
    assert m.bot_placement == BOT_MAP
    assert m.task_placement == TASK_MAP


def test_a_scoped_pattern_outside_its_root_is_refused(tmp_path: Path) -> None:
    _bot_pack(tmp_path)
    payload = _scoped_payload(
        bot={"bot-profile": "workspace/{bot}/profile.md"}
    )
    _write_manifest(tmp_path, payload)
    error = _load_error(tmp_path)
    assert error.code == "VALIDATION_FAILED"
    assert "must place under bots/{bot}/" in error.message


def test_a_scoped_pattern_with_an_unknown_token_is_refused(tmp_path: Path) -> None:
    _bot_pack(tmp_path)
    payload = _scoped_payload(bot={"bot-profile": "bots/{bot}/{zonk}.md"})
    _write_manifest(tmp_path, payload)
    error = _load_error(tmp_path)
    assert error.code == "VALIDATION_FAILED"
    assert "unknown placement token {zonk}" in error.message


def test_a_scoped_pattern_with_a_foreign_scope_token_is_refused(
    tmp_path: Path,
) -> None:
    _bot_pack(tmp_path)
    _write_manifest(
        tmp_path, _scoped_payload(bot={"bot-profile": "bots/{bot}/{about.slug}.md"})
    )
    assert "may only use" in _load_error(tmp_path).message
    _write_manifest(
        tmp_path, _scoped_payload(task={"bot-brief": "tasks/{about.slug}/{bot}.md"})
    )
    assert "may only use" in _load_error(tmp_path).message


def test_a_preset_placed_twice_in_one_map_is_refused(tmp_path: Path) -> None:
    _bot_pack(tmp_path)
    payload = _scoped_payload(
        bot={
            "bot-profile": "bots/{bot}/profile.md",
            "bot-memory": "bots/{bot}/profile.md",
        }
    )
    _write_manifest(tmp_path, payload)
    error = _load_error(tmp_path)
    assert error.code == "VALIDATION_FAILED"
    assert "both place a preset at" in error.message


def test_a_record_preset_in_a_scoped_map_is_refused(tmp_path: Path) -> None:
    _bot_pack(tmp_path)
    payload = _scoped_payload(bot={"decision": "bots/{bot}/{slug}.md"})
    _write_manifest(tmp_path, payload)
    error = _load_error(tmp_path)
    assert error.code == "VALIDATION_FAILED"
    assert "may not place a record" in error.message


def test_a_scoped_preset_the_pack_does_not_declare_is_refused(
    tmp_path: Path,
) -> None:
    _write_pack(tmp_path, copy.deepcopy(LOCAL_PACK))
    _write_manifest(tmp_path, _scoped_payload(bot=BOT_MAP))
    error = _load_error(tmp_path)
    assert error.code == "VALIDATION_FAILED"
    assert "bot placement for undeclared preset(s): bot-handoff" in error.message


def test_an_unsafe_scoped_preset_name_is_refused(tmp_path: Path) -> None:
    _bot_pack(tmp_path)
    payload = _scoped_payload(bot={"kind:review": "bots/{bot}/{slug}.md"})
    _write_manifest(tmp_path, payload)
    error = _load_error(tmp_path)
    assert error.code == "VALIDATION_FAILED"
    assert "is not a safe preset name" in error.message


# ── schema 5: the loop placement ─────────────────────────────────────────────


def test_a_schema_four_manifest_may_not_declare_loop(tmp_path: Path) -> None:
    payload = _scoped_payload(schema=4)
    payload["loop"] = "loops/{preset}/{slug}.md"
    _write_manifest(tmp_path, payload)
    error = _load_error(tmp_path)
    assert error.code == "VALIDATION_FAILED"
    assert "may not declare loop" in error.message


def test_schema_five_loads_the_loop_placement(tmp_path: Path) -> None:
    _write_manifest(tmp_path, _scoped_payload())
    m = load_manifest(tmp_path)
    assert m.schema == 5
    assert m.loop_placement == "loops/{preset}/{slug}.md"


@pytest.mark.parametrize(
    ("template", "needle"),
    [
        ("runs/{preset}/{slug}.md", "under loops/"),
        ("loops/{slug}.md", "{preset}"),
        ("loops/{preset}/{about.slug}.md", "{slug}"),
        ("loops/{preset}.md", "{slug}"),
    ],
)
def test_a_bad_loop_placement_is_refused(
    tmp_path: Path, template: str, needle: str
) -> None:
    _write_manifest(tmp_path, _scoped_payload(loop=template))
    error = _load_error(tmp_path)
    assert error.code == "VALIDATION_FAILED"
    assert needle in error.message
