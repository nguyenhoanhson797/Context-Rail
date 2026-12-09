"""Code anchors parse in three forms and refuse everything else."""

from __future__ import annotations

from typing import Any

import pytest

from context_rail.model.anchors import (
    Anchor,
    anchor_covers,
    parse_anchor,
    parse_anchors,
)
from context_rail.model.errors import ModelError

BACKSLASH = chr(92)


def test_the_three_forms_parse() -> None:
    assert parse_anchors(
        ["src/billing/charge.py", "src/billing/charge.py:Charger.round", "src/billing/**"]
    ) == (
        Anchor("path", "src/billing/charge.py", None, None, "src/billing/charge.py"),
        Anchor(
            "symbol",
            "src/billing/charge.py",
            "Charger.round",
            None,
            "src/billing/charge.py:Charger.round",
        ),
        Anchor("glob", None, None, "src/billing/**", "src/billing/**"),
    )


@pytest.mark.parametrize(
    "value",
    [
        "/etc/passwd",
        "C:/repo/a.py",
        "C:" + BACKSLASH + "repo" + BACKSLASH + "a.py",
        "src/../a.py",
        "src" + BACKSLASH + "a.py",
        "src//a.py",
        "src/[z-a].py",
        "src/*.py:Symbol",
        "src/a.py:",
        "src/a.py:two words",
        "src/a.py:a:b",
        " src/a.py",
        "x" * 301,
        "",
        7,
    ],
)
def test_a_bad_anchor_is_refused(value: Any) -> None:
    with pytest.raises(ModelError) as refused:
        parse_anchor(value)
    assert refused.value.code == "VALIDATION_FAILED"


@pytest.mark.parametrize(
    "value",
    [
        "src/a.py",
        [],
        ["src/a.py", "src/a.py"],
        [f"src/f{number}.py" for number in range(21)],
        [3],
    ],
)
def test_a_bad_list_is_refused(value: Any) -> None:
    with pytest.raises(ModelError):
        parse_anchors(value)


def test_a_list_of_twenty_is_accepted() -> None:
    assert len(parse_anchors([f"src/f{number}.py" for number in range(20)])) == 20


def test_coverage_follows_the_form() -> None:
    path, symbol, glob = parse_anchors(
        ["src/a.py", "src/a.py:Charger.round", "docs/**/*.md"]
    )

    assert anchor_covers(path, "src/a.py") and anchor_covers(path, "src/a.py", "Other.run")
    assert not anchor_covers(path, "src/b.py")
    assert anchor_covers(symbol, "src/a.py")
    assert anchor_covers(symbol, "src/a.py", "Charger.round")
    assert anchor_covers(symbol, "src/a.py", "round")
    assert not anchor_covers(symbol, "src/a.py", "Other.run")
    assert not anchor_covers(symbol, "src/b.py", "Charger.round")
    assert anchor_covers(glob, "docs/guide/intro.md")
    assert not anchor_covers(glob, "src/a.py")
