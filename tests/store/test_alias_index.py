"""Aliases are a team's own words for code: parsed, indexed and matched on whole words."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from perf.gen import make_store

from context_rail.core.util import dump_frontmatter
from context_rail.model.pack import load_pack
from context_rail.store import query
from context_rail.store.doc import INVALID_ALIASES, parse_doc
from context_rail.store.index import INDEX_SCHEMA, Index


def _note(store: Path, slug: str, aliases: object = None, **front: object) -> Path:
    payload: dict[str, object] = {
        "primitive": "note",
        "preset": "note",
        "title": slug.replace("-", " ").title(),
        "created": "2026-11-01T00:00:00Z",
        "updated": "2026-11-01T00:00:00Z",
        **front,
    }
    if aliases is not None:
        payload["aliases"] = aliases
    path = store / "notes" / "note" / f"{slug}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "---\n" + dump_frontmatter(payload) + "---\nbody\n", encoding="utf-8", newline="\n"
    )
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))
    return path


@contextmanager
def _synced(store: Path) -> Iterator[Index]:
    index = Index.open(store, load_pack("basic", store))
    index.sync()
    try:
        yield index
    finally:
        index.close()


def _rows(index: Index) -> list[tuple[str, str, str]]:
    return index.conn.execute(
        "SELECT slug, phrase, first_word FROM aliases ORDER BY slug, phrase"
    ).fetchall()


def _md(primitive: str, aliases: str) -> bytes:
    return (
        f"---\nprimitive: {primitive}\npreset: x\ntitle: Rule\naliases: {aliases}\n---\nbody\n"
    ).encode()


def test_the_index_schema_carries_the_aliases_table() -> None:
    assert INDEX_SCHEMA == 17


def test_aliases_parse_normalized_on_a_note() -> None:
    doc = parse_doc("notes/note/a.md", _md("note", "['Café  Checkout!', billing]"))

    assert doc.problems == () and doc.aliases == ("cafe checkout", "billing")
    assert "aliases" not in doc.fields


@pytest.mark.parametrize("value", ["[]", "[' ']", "billing", "[1]", "[a, A]"])
def test_a_malformed_aliases_value_is_a_problem(value: str) -> None:
    doc = parse_doc("notes/note/a.md", _md("note", value))

    assert INVALID_ALIASES in doc.problems and doc.aliases == ()


def test_an_actor_cannot_carry_aliases() -> None:
    assert INVALID_ALIASES in parse_doc("a.md", _md("actor", "[billing]")).problems


def test_rows_follow_write_edit_and_delete(tmp_path: Path) -> None:
    store = make_store(tmp_path, 5)
    note = _note(store, "billing-rules", ["Billing", "charge flow"])
    with _synced(store) as index:
        assert _rows(index) == [
            ("billing-rules", "billing", "billing"),
            ("billing-rules", "charge flow", "charge"),
        ]
        _note(store, "billing-rules", ["invoices"])
        index.sync()
        assert _rows(index) == [("billing-rules", "invoices", "invoices")]
        note.unlink()
        index.sync()
        assert _rows(index) == []


def test_a_rebuild_restores_every_row_from_the_files(tmp_path: Path) -> None:
    store = make_store(tmp_path, 5)
    _note(store, "billing-rules", ["billing", "charge flow"])
    with _synced(store) as index:
        before = _rows(index)
        index.conn.execute("DELETE FROM aliases")
        index.conn.commit()
        index.rebuild()
        assert _rows(index) == before and len(before) == 2


def test_alias_matches_follow_whole_words_and_liveness(tmp_path: Path) -> None:
    store = make_store(tmp_path, 5)
    _note(store, "charge-rules", ["charge"])
    _note(store, "checkout-rules", ["cafe checkout"])
    _note(store, "old-rules", ["checkout"])
    _note(store, "new-rules", ["checkout"], supersedes=["[[old-rules]]"])
    with _synced(store) as index:
        found = query.alias_matches(index, "Recharged at Café Checkout", limit=10)
        assert [(row["slug"], row["phrase"]) for row in found] == [
            ("checkout-rules", "cafe checkout"),
            ("new-rules", "checkout"),
        ]
        assert [row["slug"] for row in query.alias_matches(index, "charge it", limit=10)] == [
            "charge-rules"
        ]
        assert len(query.alias_matches(index, "cafe checkout", limit=1)) == 1
