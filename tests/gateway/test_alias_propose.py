"""Alias proposals: a proposal never edits its target; an accept does, in one commit."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from context_rail.core.result import is_ok
from context_rail.gateway.execution import caller_identity
from context_rail.gateway.gateway import invoke
from helpers import as_human, open_test_session


def _add_note(item: SimpleNamespace, title: str = "Round money") -> None:
    added = invoke(
        "add", {"preset": "note", "title": title}, store=item.store, actor="cto"
    )
    assert is_ok(added), added


def _propose(item: SimpleNamespace, phrase: str, slug: str) -> dict[str, Any]:
    return invoke(
        "alias propose", {"phrase": phrase, "slug": slug}, store=item.store, actor="cto"
    )


def _decide(item: SimpleNamespace, verb: str, record: str) -> dict[str, Any]:
    return invoke(f"alias {verb}", {"record": record}, store=item.store, actor="cto")


def _shown(store: Path, slug: str) -> dict[str, Any]:
    with as_human():
        result = invoke("show", {"slug": slug}, store=store, actor=None)
    assert is_ok(result), result
    return result["value"]["doc"]


def _overview(item: SimpleNamespace) -> str:
    result = invoke("cto brief", {}, store=item.store, actor="cto")
    assert is_ok(result), result
    return json.dumps(result["value"])


def _reason(result: dict[str, Any]) -> tuple[str, Any]:
    assert not is_ok(result), result
    error = result["error"]
    return error["code"], (error.get("details") or {}).get("reason")


def test_a_proposal_waits_in_the_overview_and_leaves_the_target_alone(
    leaf_item: SimpleNamespace,
) -> None:
    _add_note(leaf_item)
    before = _shown(leaf_item.store, "round-money")

    proposed = _propose(leaf_item, "Round  Off!", "round-money")

    assert is_ok(proposed), proposed
    record = proposed["value"]["record"]
    assert proposed["value"]["phrase"] == "round off"
    after = _shown(leaf_item.store, "round-money")
    assert after["etag"] == before["etag"] and "aliases" not in after
    assert f"rail alias accept {record}" in _overview(leaf_item)
    again = _propose(leaf_item, "round off", "round-money")
    assert again["value"]["record"] == record, "the same open proposal is not written twice"


def test_accept_adds_the_alias_and_resolves_the_proposal(leaf_item: SimpleNamespace) -> None:
    _add_note(leaf_item)
    record = _propose(leaf_item, "round off", "round-money")["value"]["record"]

    accepted = _decide(leaf_item, "accept", record)

    assert is_ok(accepted), accepted
    assert _shown(leaf_item.store, "round-money")["aliases"] == ["round off"]
    assert f"rail alias accept {record}" not in _overview(leaf_item)
    assert _reason(_decide(leaf_item, "accept", record)) == ("INVALID_STATE", "proposal_decided")
    assert _reason(_decide(leaf_item, "reject", record)) == ("INVALID_STATE", "proposal_decided")
    assert _reason(_propose(leaf_item, "round off", "round-money")) == (
        "VALIDATION_FAILED",
        "alias_present",
    )


def test_reject_closes_the_proposal_without_touching_the_target(
    leaf_item: SimpleNamespace,
) -> None:
    _add_note(leaf_item)
    record = _propose(leaf_item, "round off", "round-money")["value"]["record"]
    before = _shown(leaf_item.store, "round-money")

    rejected = _decide(leaf_item, "reject", record)

    assert is_ok(rejected), rejected
    assert _shown(leaf_item.store, "round-money")["etag"] == before["etag"]
    assert f"rail alias accept {record}" not in _overview(leaf_item)
    assert _reason(_decide(leaf_item, "accept", record)) == ("INVALID_STATE", "proposal_decided")


def test_proposals_for_nothing_or_nonsense_are_refused(leaf_item: SimpleNamespace) -> None:
    _add_note(leaf_item)

    assert _reason(_propose(leaf_item, "round off", "no-such-doc")) == (
        "NOT_FOUND",
        "alias_target_unknown",
    )
    assert _reason(_propose(leaf_item, "one two three four five six seven", "round-money")) == (
        "VALIDATION_FAILED",
        "invalid_aliases",
    )
    assert _reason(_decide(leaf_item, "accept", "no-such-record")) == (
        "NOT_FOUND",
        "proposal_unknown",
    )


def test_a_decision_needs_write_reach_on_the_target(role_store: SimpleNamespace) -> None:
    def as_seat(seat: str, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        with caller_identity(None, None, session=open_test_session(role_store.store, seat)):
            return invoke(tool, args, store=role_store.store)

    proposed = as_seat(
        role_store.billing_seat, "alias propose", {"phrase": "invoice run", "slug": role_store.b1}
    )
    assert is_ok(proposed), proposed
    record = proposed["value"]["record"]

    outside = as_seat(role_store.orders_seat, "alias accept", {"record": record})
    assert _reason(outside) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert "aliases" not in _shown(role_store.store, role_store.b1)

    inside = as_seat(role_store.billing_seat, "alias accept", {"record": record})
    assert is_ok(inside), inside
    assert _shown(role_store.store, role_store.b1)["aliases"] == ["invoice run"]
