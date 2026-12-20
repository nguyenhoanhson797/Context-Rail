"""Anchors are indexed beside fields, rebuilt from the files and queried by code."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from perf.gen import make_store

from context_rail.core.util import dump_frontmatter
from context_rail.model.pack import load_pack
from context_rail.store import query
from context_rail.store.index import Index


def _doc(
    store: Path, primitive: str, slug: str, anchors: list[str] | None, **front: object
) -> Path:
    folder = {"note": "notes/note", "item": "items/task"}[primitive]
    payload: dict[str, object] = {
        "primitive": primitive,
        "preset": "note" if primitive == "note" else "task",
        "title": slug.replace("-", " ").title(),
        "created": "2026-11-01T00:00:00Z",
        "updated": "2026-11-01T00:00:00Z",
        **front,
    }
    if primitive == "item":
        payload["status"] = "todo"
        payload["tags"] = ["task"]
    if anchors is not None:
        payload["anchors"] = anchors
    path = store / folder / f"{slug}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "---\n" + dump_frontmatter(payload) + "---\nbody\n", encoding="utf-8", newline="\n"
    )
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))
    return path


@contextmanager
def _synced(store: Path) -> Iterator[Index]:
    index = Index.open(store, load_pack("scrum", store))
    index.sync()
    try:
        yield index
    finally:
        index.close()


def _rows(index: Index) -> list[tuple[str, str, str, str | None, str | None, str | None]]:
    return index.conn.execute(
        "SELECT slug, primitive, form, file, symbol, pattern FROM anchors ORDER BY slug, text"
    ).fetchall()


def test_anchor_rows_follow_write_edit_and_delete(tmp_path: Path) -> None:
    store = make_store(tmp_path, 5)
    rule = _doc(store, "note", "round-money", ["src/billing/charge.py:Charger.round", "docs/**"])
    with _synced(store) as index:
        assert _rows(index) == [
            ("round-money", "note", "glob", None, None, "docs/**"),
            ("round-money", "note", "symbol", "src/billing/charge.py", "Charger.round", None),
        ]
        _doc(store, "note", "round-money", ["src/billing/charge.py"])
        index.sync()
        assert _rows(index) == [
            ("round-money", "note", "path", "src/billing/charge.py", None, None)
        ]
        rule.unlink()
        index.sync()
        assert _rows(index) == []


def test_rebuild_restores_every_anchor_row_from_the_files(tmp_path: Path) -> None:
    store = make_store(tmp_path, 5)
    _doc(store, "note", "round-money", ["src/a.py", "src/b.py"])
    _doc(store, "item", "add-tax", ["src/tax/**"])
    with _synced(store) as index:
        before = _rows(index)
        index.conn.execute("DELETE FROM anchors")
        index.conn.commit()
        index.rebuild()
        assert _rows(index) == before and len(before) == 3


def test_a_malformed_anchor_is_never_indexed(tmp_path: Path) -> None:
    store = make_store(tmp_path, 5)
    _doc(store, "note", "bad-rule", ["/etc/passwd"])
    with _synced(store) as index:
        assert _rows(index) == []
        assert index.conn.execute(
            "SELECT problems FROM docs WHERE slug = 'bad-rule'"
        ).fetchone()[0] == '["invalid_anchors"]'


def test_anchored_finds_live_rules_for_each_form(tmp_path: Path) -> None:
    store = make_store(tmp_path, 5)
    _doc(store, "note", "file-rule", ["src/a.py"])
    _doc(store, "note", "symbol-rule", ["src/a.py:Cart.run"])
    _doc(store, "note", "glob-rule", ["src/**"])
    _doc(store, "note", "elsewhere", ["lib/x.py"])
    _doc(store, "item", "scope", ["src/a.py"])
    with _synced(store) as index:
        rules = query.anchored(index, files=["src/a.py"], primitives=["note", "record"], limit=10)
        scoped = query.anchored(index, files=["src/a.py"], primitives=["item"], limit=10)
        named = query.anchored(
            index, files=["src/a.py"], symbols=["Other.run"], primitives=["note"], limit=10
        )
        cut = query.anchored(index, files=["src/a.py"], primitives=["note"], limit=1)

    assert {row["slug"]: row["anchor"] for row in rules} == {
        "file-rule": "src/a.py",
        "symbol-rule": "src/a.py:Cart.run",
        "glob-rule": "src/**",
    }
    assert [row["slug"] for row in scoped] == ["scope"]
    assert {row["slug"] for row in named} == {"file-rule", "glob-rule"}
    assert len(cut) == 1


def test_a_superseded_rule_is_not_live(tmp_path: Path) -> None:
    store = make_store(tmp_path, 5)
    _doc(store, "note", "old-rule", ["src/a.py"])
    _doc(store, "note", "new-rule", ["src/a.py"], supersedes=["[[old-rule]]"])
    with _synced(store) as index:
        live = query.live_rule_slugs(index, ["old-rule", "new-rule", "missing"])
        found = query.anchored(index, files=["src/a.py"], primitives=["note"], limit=10)
        own = query.item_anchors(index, "new-rule")

    assert live == {"new-rule"}
    assert [row["slug"] for row in found] == ["new-rule"]
    assert [row["text"] for row in own] == ["src/a.py"]
