"""Finding the items whose candidates touched a set of files."""

from __future__ import annotations

from pathlib import Path

from helpers import write_candidate
from perf.gen import make_store

from context_rail.model.pack import load_pack
from context_rail.store import query
from context_rail.store.index import Index


def _synced(tmp_path: Path) -> Index:
    store = make_store(tmp_path, 10)
    for number, (item, at, files) in enumerate(
        (
            ("t0", "2026-10-28T10:00:00Z", ["src/billing/pay.py", "README.md"]),
            ("t1", "2026-10-28T11:00:00Z", ["src/billing/refund.py"]),
            ("t2", "2026-10-28T12:00:00Z", ["src/auth/login.py", "src/billing/pay.py"]),
        )
    ):
        write_candidate(
            store,
            f"01JCAND00000000000000000{number:02d}",
            item,
            str(number + 1) * 40,
            at=at,
            files_changed=files,
        )
    index = Index.open(store, load_pack("basic", store))
    index.sync()
    return index


def test_exact_files_return_one_row_per_item_newest_first(tmp_path: Path) -> None:
    index = _synced(tmp_path)
    try:
        found = query.items_touching(
            index, ["src/billing/pay.py", "README.md"], limit=10
        )
    finally:
        index.close()

    assert found == [("t2", "src/billing/pay.py"), ("t0", "src/billing/pay.py")]


def test_globs_match_paths_and_exclusions_leave_items_out(tmp_path: Path) -> None:
    index = _synced(tmp_path)
    try:
        found = query.items_touching(
            index, [], globs=["src/billing/*.py"], exclude_items=["t2"], limit=10
        )
        none = query.items_touching(index, ["src/missing.py"], globs=["docs/**"], limit=10)
        cut = query.items_touching(index, [], globs=["src/**"], limit=1)
    finally:
        index.close()

    assert [item for item, _ in found] == ["t1", "t0"]
    assert none == []
    assert [item for item, _ in cut] == ["t2"]
