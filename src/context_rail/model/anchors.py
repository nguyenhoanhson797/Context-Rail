"""Code anchors: the files, symbols and globs a document names directly.

Pure parsing only. A document says which code it is about; what that means
comes from the primitive that carries it, never from a preset or a tag.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from context_rail.model.fields import (
    glob_regex,
    invalid_glob,
    refuse,
    relative_path,
    string,
)

__all__ = [
    "ANCHOR_FORMS",
    "ANCHOR_PRIMITIVES",
    "MAX_ANCHORS",
    "MAX_ANCHOR_CHARS",
    "Anchor",
    "anchor_covers",
    "parse_anchor",
    "parse_anchors",
]

ANCHOR_FORMS = ("path", "symbol", "glob")
#: Primitives that may carry anchors: an item's scope, or a rule in a note or record.
ANCHOR_PRIMITIVES = ("item", "note", "record")
MAX_ANCHORS = 20
MAX_ANCHOR_CHARS = 300
_GLOB_CHARS = frozenset("*?[")
_DRIVE = re.compile(r"^[A-Za-z]:")
_SYMBOL = re.compile(r"^[^\s:\x5c/*?\[\]]+$")


@dataclass(frozen=True)
class Anchor:
    """One parsed anchor; ``text`` is the string the author wrote."""

    form: str
    file: str | None
    symbol: str | None
    pattern: str | None
    text: str


def parse_anchor(value: Any, what: str = "anchor") -> Anchor:
    """Parse one anchor string, refusing anything that is not a path, a
    ``path:Symbol`` or a glob inside the repository."""
    text = string(value, what)
    if len(text) > MAX_ANCHOR_CHARS:
        refuse(f"{what} must be at most {MAX_ANCHOR_CHARS} characters")
    if text != text.strip():
        refuse(f"{what} must not start or end with whitespace: {text!r}")
    if _DRIVE.match(text):
        refuse(f"{what} must be relative, not {text!r}")
    if _GLOB_CHARS & set(text):
        if ":" in text:
            refuse(f"{what} cannot name a symbol in a glob: {text!r}")
        relative_path(text, what, glob=True)
        reason = invalid_glob(text)
        if reason is not None:
            refuse(f"{what} is not a valid glob ({reason}): {text!r}")
        return Anchor("glob", None, None, text, text)
    path, separator, symbol = text.partition(":")
    relative_path(path, what)
    if not separator:
        return Anchor("path", path, None, None, text)
    if not _SYMBOL.match(symbol):
        refuse(f"{what} names a symbol that is not path:Symbol: {text!r}")
    return Anchor("symbol", path, symbol, None, text)


def parse_anchors(value: Any, what: str = "anchors") -> tuple[Anchor, ...]:
    """Parse a list of 1 to 20 distinct anchors."""
    if not isinstance(value, list):
        refuse(f"{what} must be a list of anchors")
    if not value:
        refuse(f"{what} must not be empty")
    if len(value) > MAX_ANCHORS:
        refuse(f"{what} may hold at most {MAX_ANCHORS} anchors")
    anchors = tuple(parse_anchor(entry, what) for entry in value)
    texts = [anchor.text for anchor in anchors]
    if len(set(texts)) != len(texts):
        refuse(f"{what} must not repeat an anchor")
    return anchors


def anchor_covers(anchor: Anchor, file: str, symbol: str | None = None) -> bool:
    """Whether ``anchor`` names ``file``, or ``symbol`` inside it.

    A file-level touch answers for any symbol in the file, so a symbol anchor
    covers a file given without a symbol.
    """
    if anchor.form == "glob":
        return glob_regex(anchor.pattern or "").match(file) is not None
    if anchor.file != file:
        return False
    if anchor.form == "path" or symbol is None:
        return True
    wanted = anchor.symbol or ""
    return (
        symbol == wanted
        or symbol.endswith("." + wanted)
        or wanted.endswith("." + symbol)
    )
