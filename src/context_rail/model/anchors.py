"""Code anchors: the files, symbols and globs a document names directly.

Pure parsing only. A document says which code it is about; what that means
comes from the primitive that carries it, never from a preset or a tag.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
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
    "MAX_ALIASES",
    "MAX_ALIAS_CHARS",
    "MAX_ALIAS_WORDS",
    "MAX_ANCHORS",
    "MAX_ANCHOR_CHARS",
    "Anchor",
    "anchor_covers",
    "normalize_phrase",
    "parse_aliases",
    "parse_anchor",
    "parse_anchors",
    "phrases_in",
]

ANCHOR_FORMS = ("path", "symbol", "glob")
#: Primitives that may carry anchors: an item's scope, or a rule in a note or record.
ANCHOR_PRIMITIVES = ("item", "note", "record")
MAX_ANCHORS = 20
MAX_ANCHOR_CHARS = 300
MAX_ALIASES = 12
MAX_ALIAS_WORDS = 6
MAX_ALIAS_CHARS = 80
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


def normalize_phrase(value: str) -> str:
    """Casefold, drop combining marks, strip punctuation at each word's edges
    and collapse whitespace: ``"Café  Checkout!"`` becomes ``"cafe checkout"``."""
    folded = unicodedata.normalize("NFKD", value.casefold())
    plain = "".join(char for char in folded if not unicodedata.combining(char))
    return " ".join(word for word in map(_trim, plain.split()) if word)


def _trim(word: str) -> str:
    start, end = 0, len(word)
    while start < end and unicodedata.category(word[start])[0] in "PS":
        start += 1
    while end > start and unicodedata.category(word[end - 1])[0] in "PS":
        end -= 1
    return word[start:end]


def parse_aliases(value: Any, what: str = "aliases") -> tuple[str, ...]:
    """Parse 1 to 12 phrases of 1 to 6 words, distinct once normalized."""
    if not isinstance(value, list):
        refuse(f"{what} must be a list of phrases")
    if not value:
        refuse(f"{what} must not be empty")
    if len(value) > MAX_ALIASES:
        refuse(f"{what} may hold at most {MAX_ALIASES} phrases")
    phrases: list[str] = []
    for entry in value:
        text = string(entry, what)
        if len(text) > MAX_ALIAS_CHARS:
            refuse(f"{what} phrases must be at most {MAX_ALIAS_CHARS} characters")
        phrase = normalize_phrase(text)
        if not phrase:
            refuse(f"{what} must not hold a phrase without words: {text!r}")
        if len(phrase.split()) > MAX_ALIAS_WORDS:
            refuse(f"{what} phrases may have at most {MAX_ALIAS_WORDS} words: {text!r}")
        phrases.append(phrase)
    if len(set(phrases)) != len(phrases):
        refuse(f"{what} must not repeat a phrase")
    return tuple(phrases)


def phrases_in(text: str, phrases: Iterable[str]) -> list[str]:
    """The normalized ``phrases`` that appear in ``text`` as whole words."""
    padded = f" {normalize_phrase(text)} "
    return [phrase for phrase in phrases if f" {phrase} " in padded]
