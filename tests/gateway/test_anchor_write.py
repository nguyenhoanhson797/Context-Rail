"""Anchors are written with --anchor, checked before any byte moves, and kept by every rewrite."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from helpers import refusal

from context_rail.core.result import is_ok
from context_rail.gateway.gateway import invoke

ANCHORS = ["src/billing/charge.py:Charger.round", "src/billing/**"]


def _add(item: SimpleNamespace, preset: str, title: str, **extra: object) -> dict:
    return invoke(
        "add", {"preset": preset, "title": title, **extra}, store=item.store, actor="cto"
    )


def _shown(item: SimpleNamespace, slug: str) -> dict:
    result = invoke("show", {"slug": slug}, store=item.store, actor="cto")
    assert is_ok(result), result
    return result["value"]["doc"]


def test_a_note_is_added_with_anchors_and_reads_back(leaf_item: SimpleNamespace) -> None:
    added = _add(leaf_item, "note", "Round money", anchor=ANCHORS)

    assert is_ok(added), added
    assert _shown(leaf_item, "round-money")["anchors"] == ANCHORS


def test_a_decision_record_carries_anchors(leaf_item: SimpleNamespace) -> None:
    added = _add(
        leaf_item,
        "decision",
        "Pay by card first",
        anchor=["src/billing/charge.py"],
        rel=[f"about={leaf_item.slug}"],
    )

    assert is_ok(added), added
    assert _shown(leaf_item, "pay-by-card-first")["anchors"] == ["src/billing/charge.py"]


def test_update_replaces_removes_and_never_loses_anchors(leaf_item: SimpleNamespace) -> None:
    _add(leaf_item, "note", "Round money", anchor=ANCHORS)

    def update(**args: object) -> dict:
        doc = _shown(leaf_item, "round-money")
        return invoke(
            "update",
            {"slug": "round-money", "expect": doc["etag"], **args},
            store=leaf_item.store,
            actor="cto",
        )

    assert is_ok(update(set=["owner=finance"])), "an unrelated update must keep the anchors"
    assert _shown(leaf_item, "round-money")["anchors"] == ANCHORS
    assert is_ok(update(anchor=["src/tax.py"]))
    assert _shown(leaf_item, "round-money")["anchors"] == ["src/tax.py"]
    assert is_ok(update(no_anchors=True))
    assert "anchors" not in _shown(leaf_item, "round-money")


@pytest.mark.parametrize(
    ("args", "reason"),
    [
        ({"set": ["anchors=[a.py]"]}, "use_anchor"),
        ({"anchor": ["/etc/passwd"]}, "invalid_anchors"),
        ({"anchor": ["a.py", "a.py"]}, "invalid_anchors"),
    ],
)
def test_bad_anchors_are_refused_on_add(
    leaf_item: SimpleNamespace, args: dict, reason: str
) -> None:
    result = _add(leaf_item, "note", "Round money", **args)

    assert result["ok"] is False
    assert result["error"]["code"] == "VALIDATION_FAILED"
    assert result["error"]["details"]["reason"] == reason


def test_anchors_on_an_actor_are_refused(leaf_item: SimpleNamespace) -> None:
    result = _add(leaf_item, "task", "Nope", anchor=["a.py"])
    assert is_ok(result), "an item may carry anchors"

    refused = invoke(
        "add",
        {"preset": "bot-profile", "title": "A bot", "anchor": ["a.py"]},
        store=leaf_item.store,
        actor="cto",
    )
    assert refusal(refused)[0] == "VALIDATION_FAILED"


def test_anchor_and_no_anchors_together_are_refused(leaf_item: SimpleNamespace) -> None:
    _add(leaf_item, "note", "Round money", anchor=ANCHORS)
    doc = _shown(leaf_item, "round-money")

    result = invoke(
        "update",
        {"slug": "round-money", "expect": doc["etag"], "anchor": ["a.py"], "no_anchors": True},
        store=leaf_item.store,
        actor="cto",
    )

    assert refusal(result) == ("VALIDATION_FAILED", "anchor_conflict")
