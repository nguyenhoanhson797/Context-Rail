"""An approved charter authorizes the live lead; a delegation narrows or pins it."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from helpers import approve_picture, as_human, as_seat, edit_roles, open_test_session, refusal

from context_rail.core.result import is_ok
from context_rail.core.util import dump_frontmatter, load_yaml
from context_rail.gateway.gateway import invoke
from context_rail.store.doc import etag


def _delegate(
    store: Path, to: str, actions: list[str] | None, *, role_mode: bool = True
) -> None:
    """Add the charter's delegation block and have the human approve it."""
    path = store / "charter.md"
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    end = text.find("\n---\n", 4)
    assert end > 0
    fields = load_yaml(text[4:end])
    fields["delegation"] = {"to": to}
    if actions is not None:
        fields["delegation"]["actions"] = actions
    path.write_text(
        "---\n" + dump_frontmatter(fields) + "---\n" + text[end + 5 :],
        encoding="utf-8",
        newline="\n",
    )
    if role_mode:
        with as_human():
            approved = approve_picture(store, actor=None)
    else:
        approved = approve_picture(store, actor="human")
    assert is_ok(approved), approved


def _used(store: Path) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for path in sorted((store / "records").rglob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("kind") == "delegation.used":
            found.append(payload)
    return found


@pytest.fixture
def deputy(role_store) -> str:
    """A live project-anchored lead that is not the derived master/root CTO."""

    def add(roles: dict[str, Any]) -> None:
        role = copy.deepcopy(roles["lead"])
        role["can"].pop("grant", None)
        roles["deputy"] = role

    edit_roles(role_store.store, add)
    with as_human():
        granted = invoke(
            "bot grant",
            {"bot": "deputy", "role": "deputy", "anchor": "project"},
            store=role_store.store,
        )
    assert is_ok(granted), granted
    return "deputy"


def test_init_writes_a_delegation_from_the_answers(
    tmp_path: Path, picture_answers: dict[str, Any]
) -> None:
    answers = json.loads(json.dumps(picture_answers))
    answers["charter"]["delegation"] = {
        "to": "cto",
        "actions": ["ops upgrade"],
    }
    answers_path = tmp_path / "answers-delegation.json"
    answers_path.write_text(json.dumps(answers), encoding="utf-8", newline="\n")

    created = invoke(
        "init",
        {
            "dir": str(tmp_path),
            "answers_file": str(answers_path),
            "pack": "scrum",
            "confirm": "APPROVE charter",
            "confirmer": "Ada",
        },
        actor="human",
    )

    assert is_ok(created), created
    store = tmp_path / "context-rail"
    charter = (store / "charter.md").read_text(encoding="utf-8")
    assert "delegation:" in charter
    assert "to: cto" in charter
    assert "ops upgrade" in charter
    shown = invoke("show", {"slug": "charter"}, store=store)
    assert shown["value"]["approval"]["state"] == "approved"


def test_the_human_sets_the_delegation_and_approval_makes_it_live(role_store, deputy) -> None:
    charter = role_store.store / "charter.md"
    before = etag(charter.read_bytes())

    with as_human():
        result = invoke(
            "delegate",
            {
                "to": deputy,
                "action": ["ops adapters render"],
                "confirm": f"DELEGATE {deputy}",
                "expect": before,
            },
            store=role_store.store,
        )

    assert is_ok(result), result
    assert result["value"]["delegation"] == {
        "to": deputy,
        "actions": ["ops adapters render"],
    }
    assert result["value"]["etag"] != before

    dormant = as_seat(
        role_store.store, deputy, "adapters sync", {"dry_run": True}
    )
    assert not is_ok(dormant)
    assert refusal(dormant) == ("PERMISSION_DENIED", "delegation_unapproved")

    with as_human():
        approved = approve_picture(role_store.store, actor=None)
    assert is_ok(approved), approved

    live = as_seat(
        role_store.store, deputy, "adapters sync", {"dry_run": True}
    )
    assert is_ok(live), live


def test_a_replayed_delegate_key_returns_the_current_state(role_store, deputy) -> None:
    charter = role_store.store / "charter.md"
    args = {
        "to": deputy,
        "action": ["ops adapters render"],
        "confirm": f"DELEGATE {deputy}",
        "expect": etag(charter.read_bytes()),
        "key": "delegate-once",
    }
    with as_human():
        first = invoke("delegate", args, store=role_store.store)
    assert is_ok(first), first
    with as_human():
        approved = approve_picture(role_store.store, actor=None)
    assert is_ok(approved), approved

    with as_human():
        second = invoke(
            "delegate",
            {**args, "expect": etag(charter.read_bytes())},
            store=role_store.store,
        )

    assert is_ok(second), second
    assert second["value"]["etag"] == etag(charter.read_bytes())
    assert second["value"]["next"] == []


def test_the_human_can_remove_the_delegation(role_store, deputy) -> None:
    _delegate(role_store.store, deputy, ["ops adapters render"])
    charter = role_store.store / "charter.md"

    with as_human():
        result = invoke(
            "delegate",
            {
                "to": deputy,
                "remove": True,
                "confirm": f"DELEGATE {deputy}",
                "expect": etag(charter.read_bytes()),
            },
            store=role_store.store,
        )

    assert is_ok(result), result
    assert result["value"]["delegation"] is None

    dormant = as_seat(
        role_store.store, deputy, "adapters sync", {"dry_run": True}
    )
    assert not is_ok(dormant)
    assert refusal(dormant) == ("PERMISSION_DENIED", "ops_human_only")

    with as_human():
        approved = approve_picture(role_store.store, actor=None)
    assert is_ok(approved), approved

    allowed = as_seat(role_store.store, deputy, "upgrade", {"dry_run": True})
    assert is_ok(allowed), allowed


def test_an_agent_cannot_set_a_delegation(role_store, deputy) -> None:
    charter = role_store.store / "charter.md"

    result = as_seat(
        role_store.store,
        deputy,
        "delegate",
        {
            "to": deputy,
            "action": ["ops upgrade"],
            "confirm": f"DELEGATE {deputy}",
            "expect": etag(charter.read_bytes()),
        },
    )

    assert not is_ok(result)
    assert result["error"]["code"] == "PERMISSION_DENIED"


def test_the_human_cannot_delegate_an_action_outside_the_allowlist(role_store, deputy) -> None:
    charter = role_store.store / "charter.md"

    with as_human():
        result = invoke(
            "delegate",
            {
                "to": deputy,
                "action": ["ops pack use"],
                "confirm": f"DELEGATE {deputy}",
                "expect": etag(charter.read_bytes()),
            },
            store=role_store.store,
        )

    assert result["error"]["code"] == "VALIDATION_FAILED"
    assert "cannot be delegated" in result["error"]["message"]


def test_the_lead_may_render_adapters_when_the_charter_delegates_it(role_store, deputy) -> None:
    _delegate(role_store.store, deputy, ["ops adapters render"])

    result = as_seat(
        role_store.store, deputy, "adapters sync", {"dry_run": True}
    )

    assert is_ok(result), result
    assert result["value"]["dry_run"] is True


def test_a_seat_that_is_not_the_delegate_is_refused(role_store, deputy) -> None:
    _delegate(role_store.store, deputy, ["ops adapters render"])

    result = as_seat(
        role_store.store, role_store.orders_seat, "adapters sync", {"dry_run": True}
    )

    assert not is_ok(result)
    assert refusal(result) == ("PERMISSION_DENIED", "ops_human_only")


def test_an_action_outside_the_list_is_still_human_only(role_store, deputy) -> None:
    _delegate(role_store.store, deputy, ["ops adapters render"])

    result = as_seat(
        role_store.store, deputy, "upgrade", {"confirm": "UPGRADE store"}
    )

    assert not is_ok(result)
    assert refusal(result) == ("PERMISSION_DENIED", "human_channel_required")


def test_a_stale_charter_approval_dormants_the_delegation(role_store, deputy) -> None:
    _delegate(role_store.store, deputy, ["ops adapters render"])
    charter = role_store.store / "charter.md"
    charter.write_text(
        charter.read_text(encoding="utf-8") + "\nA later, unapproved edit.\n",
        encoding="utf-8",
        newline="\n",
    )

    result = as_seat(
        role_store.store, deputy, "adapters sync", {"dry_run": True}
    )

    assert not is_ok(result)
    assert refusal(result) == ("PERMISSION_DENIED", "delegation_unapproved")


def test_a_delegated_action_records_who_ran_it_for_whom(role_store, deputy) -> None:
    _delegate(role_store.store, deputy, ["ops adapters render"])

    result = as_seat(role_store.store, deputy, "adapters sync", {})

    assert is_ok(result), result
    records = _used(role_store.store)
    assert len(records) == 1
    data = records[0]["data"]
    assert data["action"] == "ops adapters render"
    assert data["delegate"] == deputy
    assert data["approved_by"] == "validator"
    assert data["charter_approval"]

    gate = as_seat(role_store.store, deputy, "ci", {})
    assert gate["ok"], gate
    assert gate["value"]["counts"]["error"] == 0


def test_a_delegated_lead_cannot_force_adapters(role_store, deputy) -> None:
    _delegate(role_store.store, deputy, ["ops adapters render"])

    result = as_seat(
        role_store.store, deputy, "adapters sync", {"force": True}
    )

    assert not is_ok(result)
    assert "forcing generated adapter files" in result["error"]["message"]


def test_a_delegated_upgrade_leaves_its_audit_record(approved_store: Path) -> None:
    _delegate(approved_store, "cto", ["ops upgrade"], role_mode=False)

    result = invoke(
        "upgrade",
        {"confirm": "UPGRADE store"},
        store=approved_store,
        actor="cto",
    )

    assert is_ok(result), result
    records = _used(approved_store)
    assert len(records) == 1
    assert records[0]["data"]["action"] == "ops upgrade"
    assert records[0]["data"]["delegate"] == "cto"


def test_the_lead_may_upgrade_when_the_charter_delegates_it(role_store, deputy) -> None:
    _delegate(role_store.store, deputy, ["ops upgrade"])

    result = as_seat(role_store.store, deputy, "upgrade", {"dry_run": True})

    assert is_ok(result), result
    assert result["value"]["delegation"]["delegate"] == deputy


def test_an_approved_charter_lets_the_live_lead_act_without_a_delegation(
    role_store,
    deputy,
) -> None:
    preview = as_seat(role_store.store, deputy, "upgrade", {"dry_run": True})
    assert is_ok(preview), preview
    assert preview["value"]["delegation"]["delegate"] == deputy

    result = as_seat(role_store.store, deputy, "adapters sync", {})
    assert is_ok(result), result
    records = _used(role_store.store)
    assert [record["data"]["action"] for record in records] == ["ops adapters render"]
    assert records[0]["data"]["delegate"] == deputy


def test_a_non_lead_seat_has_no_implicit_operational_authority(role_store, deputy) -> None:
    result = as_seat(
        role_store.store, role_store.orders_seat, "adapters sync", {"dry_run": True}
    )

    assert not is_ok(result)
    assert refusal(result) == ("PERMISSION_DENIED", "ops_human_only")


def test_the_lead_sees_the_operational_tools_after_approval(role_store, deputy) -> None:
    from context_rail.gateway.execution import caller_identity
    from context_rail.gateway.gateway import _open_context
    from context_rail.gateway.identity import resolve_identity
    from context_rail.gateway.role_guard import tools_for
    from helpers import open_test_session

    def names() -> frozenset[str]:
        token = open_test_session(role_store.store, deputy)
        with caller_identity(None, None, session=token):
            context = _open_context(role_store.store, "human", False)
            try:
                context.identity = resolve_identity(
                    context, actor=None, session=token, tty=False
                )
                return tools_for(context)
            finally:
                context.close()

    assert {"upgrade", "adapters sync", "rollback"} <= names()

    _delegate(role_store.store, deputy, ["ops adapters render"])
    narrowed = names()
    assert "adapters sync" in narrowed
    assert "upgrade" not in narrowed and "rollback" not in narrowed


def test_delegating_without_a_list_covers_every_operational_action(role_store, deputy) -> None:
    charter = role_store.store / "charter.md"
    with as_human():
        result = invoke(
            "delegate",
            {
                "to": deputy,
                "confirm": f"DELEGATE {deputy}",
                "expect": etag(charter.read_bytes()),
            },
            store=role_store.store,
        )
    assert is_ok(result), result
    assert result["value"]["delegation"] == {"to": deputy}

    with as_human():
        approved = approve_picture(role_store.store, actor=None)
    assert is_ok(approved), approved

    preview = as_seat(role_store.store, deputy, "upgrade", {"dry_run": True})
    assert is_ok(preview), preview
    assert preview["value"]["delegation"]["delegate"] == deputy

    render = as_seat(
        role_store.store, deputy, "adapters sync", {"dry_run": True}
    )
    assert is_ok(render), render


def test_every_allowlisted_action_has_a_gateway_mapping() -> None:
    from context_rail.gateway.gateway import _DELEGATED_TOOLS
    from context_rail.model.delegation import DELEGABLE_ACTIONS

    assert set(_DELEGATED_TOOLS.values()) == set(DELEGABLE_ACTIONS)


def test_a_named_actor_may_upgrade_when_the_charter_delegates_it(
    approved_store: Path,
) -> None:
    _delegate(approved_store, "cto", ["ops upgrade"], role_mode=False)

    result = invoke("upgrade", {"dry_run": True}, store=approved_store, actor="cto")

    assert is_ok(result), result
    assert result["value"]["delegation"]["delegate"] == "cto"
    assert result["value"]["delegation"]["approved_by"] == "validator"
