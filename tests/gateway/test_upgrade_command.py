"""`rail ops upgrade` repairs a store the new engine refuses."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from context_rail.core.result import is_ok
from context_rail.gateway.gateway import invoke
from helpers import (
    add_retired_cto_placement,
    as_human,
    as_seat,
    latest_record,
    refusal,
    tree_bytes,
    write_legacy_runtime_files,
)

PHRASE = "UPGRADE store"
PROFILE = "workspace/profiles/implementer/profile.md"


def _upgrade(store: Path, **args: object) -> dict:
    return invoke("upgrade", args, store=store, actor="human")


def _frontmatter(store: Path, rel: str) -> dict:
    return yaml.safe_load((store / rel).read_text(encoding="utf-8").split("---\n")[1])


def test_upgrade_strips_runtime_keys_from_store_profiles(approved_store: Path) -> None:
    write_legacy_runtime_files(approved_store)

    result = _upgrade(approved_store, confirm=PHRASE)

    assert is_ok(result), result
    assert PROFILE in result["value"]["changed"]
    fields = _frontmatter(approved_store, PROFILE)
    assert not {"model", "effort", "auto", "tools"} & set(fields)
    assert fields["allowed_methods"] == ["do", "find", "show", "report"]


def test_upgrade_renames_dispatch_flag_and_drops_merge_and_retries(approved_store: Path) -> None:
    write_legacy_runtime_files(approved_store)

    assert is_ok(_upgrade(approved_store, confirm=PHRASE))

    pack = yaml.safe_load((approved_store / "packs/scrum/pack.yaml").read_text(encoding="utf-8"))
    assert "retries" not in pack["policy"]
    assert pack["execution"] == {"review": {"queue": False}, "doing": {"queue": False}}


def test_upgrade_pins_reviewer_different_model_when_absent(approved_store: Path) -> None:
    write_legacy_runtime_files(approved_store)

    assert is_ok(_upgrade(approved_store, confirm=PHRASE))

    assert _frontmatter(approved_store, "charter.md")["reviewer_different_model"] is True


def test_upgrade_leaves_explicit_false_alone(approved_store: Path) -> None:
    write_legacy_runtime_files(approved_store)
    charter = approved_store / "charter.md"
    text = charter.read_text(encoding="utf-8")
    charter.write_text(
        text.replace("---\n", "---\nreviewer_different_model: false\n", 1),
        encoding="utf-8",
        newline="\n",
    )

    assert is_ok(_upgrade(approved_store, confirm=PHRASE))

    assert _frontmatter(approved_store, "charter.md")["reviewer_different_model"] is False


def test_upgrade_dry_run_writes_nothing(approved_store: Path) -> None:
    write_legacy_runtime_files(approved_store)
    before = tree_bytes(approved_store)

    result = _upgrade(approved_store, dry_run=True)

    assert is_ok(result), result
    assert result["value"]["dry_run"] is True and PROFILE in result["value"]["changed"]
    assert tree_bytes(approved_store) == before


def test_upgrade_is_idempotent(approved_store: Path) -> None:
    write_legacy_runtime_files(approved_store)
    assert is_ok(_upgrade(approved_store, confirm=PHRASE))
    settled = tree_bytes(approved_store)

    again = _upgrade(approved_store, confirm=PHRASE)

    assert is_ok(again), again
    assert again["value"]["changed"] == [] and again["value"]["next"] == []
    assert "No shipped files changed." in again["value"]["summary"]
    assert tree_bytes(approved_store) == settled


def test_commands_refuse_old_store_with_upgrade_hint_and_upgrade_still_runs(
    approved_store: Path,
) -> None:
    write_legacy_runtime_files(approved_store)

    refused = invoke("status", {}, store=approved_store, actor="human")

    assert refused["ok"] is False
    assert "rail ops upgrade" in refused["error"]["message"]
    assert is_ok(_upgrade(approved_store, confirm=PHRASE))
    assert is_ok(invoke("status", {}, store=approved_store, actor="human"))


def test_upgrade_requires_human_and_phrase(approved_store: Path) -> None:
    write_legacy_runtime_files(approved_store)
    before = tree_bytes(approved_store)

    cto = invoke("upgrade", {"confirm": PHRASE}, store=approved_store, actor="cto")
    bare = invoke("upgrade", {}, store=approved_store, actor="human")
    wrong = invoke("upgrade", {"confirm": "upgrade store"}, store=approved_store, actor="human")

    assert cto["ok"] is False and cto["error"]["code"] == "PERMISSION_DENIED"
    for refused in (bare, wrong):
        assert refused["ok"] is False and refused["error"]["code"] == "VALIDATION_FAILED"
        assert refused["error"]["details"]["confirm"] == PHRASE
    assert tree_bytes(approved_store) == before


def test_upgrade_reports_reapproval_next_step(approved_store: Path) -> None:
    write_legacy_runtime_files(approved_store)

    result = _upgrade(approved_store, confirm=PHRASE)

    steps = result["value"]["next"]
    assert any(step.startswith("rail approve charter") for step in steps)
    assert "rail ops adapters render" in steps
    assert "changed" in result["value"]["summary"]
    assert "Next:" in result["value"]["summary"]
    record = latest_record(approved_store, "upgrade.completed")
    assert PROFILE in record["data"]["changed"]


def test_upgrade_does_not_send_a_conflicting_skill_to_adapters_render(
    approved_store: Path,
) -> None:
    added = invoke(
        "add",
        {
            "preset": "skill",
            "title": "lean-testing",
            "set": ["version=1", "description=Prove the test first"],
        },
        store=approved_store,
        actor="cto",
    )
    assert is_ok(added), added
    slug = added["value"]["slug"]
    shared_rel = added["value"]["path"]
    copy_rel = f"workspace/profiles/implementer/skills/{slug}.md"
    shared = approved_store / shared_rel
    copy = approved_store / copy_rel
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_text(
        shared.read_text(encoding="utf-8") + "\nA different copy.\n",
        encoding="utf-8",
        newline="\n",
    )
    write_legacy_runtime_files(approved_store)

    result = _upgrade(approved_store, confirm=PHRASE)

    assert is_ok(result), result
    steps = result["value"]["next"]
    assert "rail ops adapters render" not in steps
    repair = next(
        step for step in steps if slug in step and "rename or remove" in step
    )
    assert shared_rel in repair
    assert copy_rel in repair

    refused = invoke("adapters sync", {}, store=approved_store, actor="cto")
    assert refused["error"]["code"] == "CONFLICT"
    assert refused["error"]["details"]["paths"] == sorted([shared_rel, copy_rel])


def test_role_mode_upgrade_refuses_an_actor_flag(role_store: SimpleNamespace) -> None:
    result = invoke("upgrade", {"dry_run": True}, store=role_store.store, actor="human")

    assert refusal(result) == ("PERMISSION_DENIED", "actor_flag_refused")
    assert "re-run the dry run without it" in result["error"]["message"]


def test_a_name_mode_dry_run_needs_no_actor(approved_store: Path) -> None:
    write_legacy_runtime_files(approved_store)

    result = invoke("upgrade", {"dry_run": True}, store=approved_store)

    assert is_ok(result), result
    assert result["value"]["dry_run"] is True


def test_role_mode_upgrade_dry_run_runs_without_a_terminal(
    role_store: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("RAIL_ACTOR", raising=False)

    result = invoke("upgrade", {"dry_run": True}, store=role_store.store)

    assert is_ok(result), result
    assert result["value"]["dry_run"] is True


def test_role_mode_upgrade_write_still_needs_the_human_terminal(
    role_store: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("RAIL_ACTOR", raising=False)

    result = invoke("upgrade", {"confirm": PHRASE}, store=role_store.store)

    assert refusal(result)[0] == "PERMISSION_DENIED"


def test_role_mode_upgrade_accepts_the_humans_chat_words(
    role_store: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("RAIL_ACTOR", raising=False)
    write_legacy_runtime_files(role_store.store)

    result = invoke(
        "upgrade",
        {
            "confirm": PHRASE,
            "approved_by": "Ada",
            "user_approval": "Yes, upgrade this store.",
        },
        store=role_store.store,
    )

    assert is_ok(result), result
    evidence = result["value"]["attestation"]
    assert evidence["approved_by"] == "Ada"
    assert evidence["text"] == "Yes, upgrade this store."
    assert evidence["verified"] is False
    assert evidence["channel"] == "chat"
    record = latest_record(role_store.store, "upgrade.completed")
    assert record["data"]["attestation"] == evidence


def test_a_chat_attestation_needs_both_halves(
    role_store: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("RAIL_ACTOR", raising=False)

    result = invoke(
        "upgrade",
        {"confirm": PHRASE, "approved_by": "Ada"},
        store=role_store.store,
    )

    assert refusal(result) == ("VALIDATION_FAILED", "attestation_incomplete")
    assert result["error"]["details"]["missing"] == "user_approval"


def test_a_seated_agent_may_upgrade_with_the_humans_chat_words(
    role_store: SimpleNamespace,
) -> None:
    write_legacy_runtime_files(role_store.store)

    result = as_seat(
        role_store.store,
        role_store.lead,
        "upgrade",
        {
            "confirm": PHRASE,
            "approved_by": "Ada",
            "user_approval": "Yes, upgrade this store.",
        },
    )

    assert is_ok(result), result
    assert result["value"]["attestation"]["recorded_by"] == role_store.lead
    record = latest_record(role_store.store, "upgrade.completed")
    assert record["actor"] == role_store.lead
    assert record["data"]["attestation"]["approved_by"] == "Ada"


def test_role_mode_upgrade_runs_for_the_human_on_a_terminal(
    role_store: SimpleNamespace,
) -> None:
    with as_human():
        result = invoke("upgrade", {"dry_run": True}, store=role_store.store, actor=None)

    assert is_ok(result), result
    assert result["value"]["dry_run"] is True


def test_role_mode_upgrade_accepts_the_documented_human_actor_on_a_human_channel(
    role_store: SimpleNamespace,
) -> None:
    write_legacy_runtime_files(role_store.store)
    with as_human():
        result = invoke(
            "upgrade",
            {"confirm": PHRASE},
            store=role_store.store,
            actor="human",
        )

    assert is_ok(result), result
    assert latest_record(role_store.store, "upgrade.completed")["actor"] == "human"


def _schema_three(store: Path, *, scoped: bool) -> dict:
    path = store / "rail.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document["schema"] = 3
    document.pop("loop", None)
    if not scoped:
        document.pop("bot")
        document.pop("task")
    path.write_text(
        yaml.safe_dump(document, sort_keys=False), encoding="utf-8", newline="\n"
    )
    return document


def test_upgrade_promotes_an_owner_adopted_schema_three_store(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    before = _schema_three(store, scoped=True)

    with as_human():
        upgraded = invoke("upgrade", {"confirm": PHRASE}, store=store, actor=None)
    assert is_ok(upgraded), upgraded

    assert "rail.yaml" in upgraded["value"]["changed"]
    after = yaml.safe_load((store / "rail.yaml").read_text(encoding="utf-8"))
    assert after["schema"] == 4
    assert after["bot"] == before["bot"] and after["task"] == before["task"]
    with as_human():
        listed = invoke("bot list", {}, store=store, actor=None)
    assert is_ok(listed), listed


def test_upgrade_leaves_a_schema_three_store_without_the_scoped_maps(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    _schema_three(store, scoped=False)

    with as_human():
        upgraded = invoke("upgrade", {"confirm": PHRASE}, store=store, actor=None)
    assert is_ok(upgraded), upgraded

    assert "rail.yaml" not in upgraded["value"]["changed"]
    after = yaml.safe_load((store / "rail.yaml").read_text(encoding="utf-8"))
    assert after["schema"] == 3
    assert "bot" not in after and "task" not in after


def test_upgrade_promotes_a_schema_four_store_that_declares_loop(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    _schema_three(store, scoped=True)
    path = store / "rail.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document["schema"] = 4
    document["loop"] = "loops/{preset}/{slug}.md"
    path.write_text(
        yaml.safe_dump(document, sort_keys=False), encoding="utf-8", newline="\n"
    )

    with as_human():
        upgraded = invoke("upgrade", {"confirm": PHRASE}, store=store, actor=None)
    assert is_ok(upgraded), upgraded

    assert "rail.yaml" in upgraded["value"]["changed"]
    after = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert after["schema"] == 5
    assert after["loop"] == "loops/{preset}/{slug}.md"

    with as_human():
        again = invoke("upgrade", {"confirm": PHRASE}, store=store, actor=None)
    assert is_ok(again), again
    assert "rail.yaml" not in again["value"]["changed"]


@pytest.mark.parametrize(
    "schema",
    (pytest.param(3, id="schema-three-bot-task"), pytest.param(4, id="schema-four-loop")),
)
def test_upgrade_promotes_a_schema_with_the_retired_cto_placement(
    role_store: SimpleNamespace, schema: int
) -> None:
    store = role_store.store
    before = _schema_three(store, scoped=True)
    path = store / "rail.yaml"
    if schema == 4:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        document["schema"] = 4
        document["loop"] = "loops/{preset}/{slug}.md"
        path.write_text(
            yaml.safe_dump(document, sort_keys=False), encoding="utf-8", newline="\n"
        )
    add_retired_cto_placement(store)
    untouched = tree_bytes(store)

    dry = invoke("upgrade", {"dry_run": True}, store=store)

    assert is_ok(dry), dry
    assert "rail.yaml" in dry["value"]["changed"]
    assert "removed the retired cto preset placement" in dry["value"]["reasons"]["rail.yaml"]
    assert dry["value"]["shipped"] is not None
    assert tree_bytes(store) == untouched

    with as_human():
        upgraded = invoke("upgrade", {"confirm": PHRASE}, store=store, actor=None)

    assert is_ok(upgraded), upgraded
    after = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert after["schema"] == (5 if schema == 4 else 4)
    assert "cto" not in after["presets"]
    assert after["bot"] == before["bot"] and after["task"] == before["task"]
    if schema == 4:
        assert after["loop"] == "loops/{preset}/{slug}.md"


def test_upgrade_leaves_a_schema_four_store_without_loop(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    _schema_three(store, scoped=True)
    path = store / "rail.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document["schema"] = 4
    path.write_text(
        yaml.safe_dump(document, sort_keys=False), encoding="utf-8", newline="\n"
    )

    with as_human():
        upgraded = invoke("upgrade", {"confirm": PHRASE}, store=store, actor=None)
    assert is_ok(upgraded), upgraded

    assert "rail.yaml" not in upgraded["value"]["changed"]
    after = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert after["schema"] == 4
    assert "loop" not in after

