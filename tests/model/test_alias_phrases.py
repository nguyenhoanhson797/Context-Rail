"""Aliases are normalized phrases; matching is on whole words and never fuzzy."""

from __future__ import annotations

from typing import Any

import pytest

from context_rail.model.anchors import (
    MAX_ALIASES,
    normalize_phrase,
    parse_aliases,
    phrases_in,
)
from context_rail.model.errors import ModelError


def test_a_phrase_is_folded_to_plain_lowercase_words() -> None:
    assert normalize_phrase("Café  Checkout!") == "cafe checkout"
    assert normalize_phrase("  (Re-try)  the   QUEUE. ") == "re-try the queue"


def test_matching_is_on_whole_words_only() -> None:
    assert phrases_in("we recharged the card", ["charge"]) == []
    assert phrases_in("Charge the card at Café checkout.", ["cafe checkout", "charge"]) == [
        "cafe checkout",
        "charge",
    ]
    assert phrases_in("charged twice", ["charge"]) == []


def test_aliases_parse_to_distinct_normalized_phrases() -> None:
    assert parse_aliases(["Café  Checkout!", "billing"]) == ("cafe checkout", "billing")
    assert len(parse_aliases([f"word{number}" for number in range(MAX_ALIASES)])) == MAX_ALIASES


@pytest.mark.parametrize(
    "value",
    [
        "billing",
        [],
        [""],
        ["  !! "],
        ["one two three four five six seven"],
        ["Billing", "billing!"],
        ["x" * 81],
        [3],
        [f"word{number}" for number in range(MAX_ALIASES + 1)],
    ],
)
def test_a_bad_aliases_value_is_refused(value: Any) -> None:
    with pytest.raises(ModelError) as refused:
        parse_aliases(value)
    assert refused.value.code == "VALIDATION_FAILED"
