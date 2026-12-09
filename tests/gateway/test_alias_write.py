"""Aliases are written with --alias, normalized before any byte moves, and kept by every rewrite."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from context_rail.core.result import is_ok
from context_rail.gateway.gateway import invoke

ALIASES = ["Café  Checkout!", "billing"]
NORMALIZED = ["cafe checkout", "billing"]


def _add(item: SimpleNamespace, preset: str, title: str, **extra: object) -> dict:
    return invoke(
        "add", {"preset": preset, "title": title, **extra}, store=item.store, actor="cto"
    )


def _shown(item: SimpleNamespace, slug: str) -> dict:
    result = invoke("show", {"slug": slug}, store=item.store, actor="cto")
    assert is_ok(result), result
    return result["value"]["doc"]


def test_a_note_is_added_with_aliases_and_reads_back_normalized(
    leaf_item: SimpleNamespace,
) -> None:
    added = _add(leaf_item, "note", "Round money", alias=ALIASES)

    assert is_ok(added), added
    assert _shown(leaf_item, "round-money")["aliases"] == NORMALIZED


def test_update_replaces_removes_and_never_loses_aliases(leaf_item: SimpleNamespace) -> None:
    _add(leaf_item, "note", "Round money", alias=ALIASES)

    def update(**args: object) -> dict:
        doc = _shown(leaf_item, "round-money")
        return invoke(
            "update",
            {"slug": "round-money", "expect": doc["etag"], **args},
            store=leaf_item.store,
            actor="cto",
        )

    assert is_ok(update(set=["owner=finance"])), "an unrelated update must keep the aliases"
    assert _shown(leaf_item, "round-money")["aliases"] == NORMALIZED
    assert is_ok(update(alias=["invoicing"]))
    assert _shown(leaf_item, "round-money")["aliases"] == ["invoicing"]
    assert is_ok(update(no_aliases=True))
    assert "aliases" not in _shown(leaf_item, "round-money")


@pytest.mark.parametrize(
    ("args", "reason"),
    [
        ({"set": ["aliases=[billing]"]}, "use_alias"),
        ({"alias": ["   "]}, "invalid_aliases"),
        ({"alias": ["one two three four five six seven"]}, "invalid_aliases"),
        ({"alias": ["Billing", "billing!"]}, "invalid_aliases"),
    ],
)
def test_bad_aliases_are_refused_on_add(
    leaf_item: SimpleNamespace, args: dict, reason: str
) -> None:
    result = _add(leaf_item, "note", "Round money", **args)

    assert result["ok"] is False
    assert result["error"]["code"] == "VALIDATION_FAILED"
    assert result["error"]["details"]["reason"] == reason
