"""A brief shows the context attached to the items that touched the same code."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from context_rail.context.attached import attached_to_code
from context_rail.context.work_brief import EXPECTED_AREA
from context_rail.core.result import is_ok
from context_rail.gateway.gateway import invoke
from context_rail.model.codegraph import Node, Snapshot
from context_rail.store.codegraph import save_snapshot
from helpers import run_git, write_candidate

PLAIN = "Follow the repository's own conventions."


def _earlier_item(item: SimpleNamespace, note_title: str) -> None:
    """An earlier task that changed ``src/app.py``, with a note about it."""
    for args in (
        {"preset": "task", "title": "Old work", "rel": ["part_of=send-invoice"]},
        {"preset": "note", "title": note_title, "rel": ["about=old-work"]},
    ):
        added = invoke("add", args, store=item.store, actor="cto")
        assert is_ok(added), added
    write_candidate(
        item.store,
        "01JCAND000000000000000000B1",
        "old-work",
        "b" * 40,
        at="2026-11-01T10:00:00Z",
        files_changed=["src/app.py"],
    )


def _conventions(item: SimpleNamespace, role: str) -> str:
    brief = invoke(
        "brief", {"item": item.slug, "role": role}, store=item.store, actor="dev"
    )
    assert is_ok(brief), brief
    return brief["value"]["sections"]["conventions"]


def test_an_implementer_sees_what_is_attached_to_items_that_touched_its_code(
    leaf_item: SimpleNamespace,
) -> None:
    _earlier_item(leaf_item, "Keep app flat")

    text = _conventions(leaf_item, "implementer")

    assert text.startswith(PLAIN)
    assert "Context on this code:" in text
    assert "- keep-app-flat Keep app flat (via old-work, touched src/app.py)" in text


def test_a_store_with_no_touches_keeps_the_plain_sentence(
    leaf_item: SimpleNamespace,
) -> None:
    assert _conventions(leaf_item, "implementer") == PLAIN


def test_the_items_own_attachments_are_not_repeated(leaf_item: SimpleNamespace) -> None:
    _earlier_item(leaf_item, "Keep app flat")
    own = invoke(
        "add",
        {"preset": "note", "title": "About this task", "rel": [f"about={leaf_item.slug}"]},
        store=leaf_item.store,
        actor="cto",
    )
    assert is_ok(own), own

    text = _conventions(leaf_item, "implementer")

    assert "about-this-task" not in text
    assert "keep-app-flat" in text


def test_a_reviewer_sees_the_context_a_change_crosses(leaf_item: SimpleNamespace) -> None:
    _earlier_item(leaf_item, "Keep app flat")
    path = leaf_item.root / "src" / "app.py"
    path.write_text("VALUE = 2\n", encoding="utf-8", newline="\n")
    run_git(leaf_item.root, "add", "src/app.py")
    run_git(leaf_item.root, "commit", "-m", "change")
    recorded = invoke(
        "candidate",
        {"item": leaf_item.slug, "commit": "HEAD"},
        store=leaf_item.store,
        actor="dev",
    )
    assert is_ok(recorded), recorded

    text = _conventions(leaf_item, "reviewer")

    assert "Context this change crosses:" in text
    assert "keep-app-flat" in text


def test_a_document_outside_the_callers_reach_is_left_out(
    leaf_item: SimpleNamespace,
) -> None:
    _earlier_item(leaf_item, "Keep app flat")
    from context_rail.model.pack import load_pack
    from context_rail.store.index import Index

    index = Index.open(leaf_item.store, load_pack("basic", leaf_item.store))
    index.sync()

    class Reach:
        def __init__(self, hidden: set[str]) -> None:
            self.hidden = hidden

        def can_read(self, slug: str, *, path: str, preset: str | None) -> bool:
            return slug not in self.hidden

    def rows(hidden: set[str]) -> list[dict[str, Any]]:
        ctx = SimpleNamespace(index=index, reach=Reach(hidden))
        return attached_to_code(ctx, ["src/app.py"])  # type: ignore[arg-type]

    try:
        assert [row["slug"] for row in rows(set())] == ["keep-app-flat"]
        assert rows({"keep-app-flat"}) == []
        assert rows({"old-work"}) == []
    finally:
        index.close()


def _constraints(item: SimpleNamespace, role: str) -> str:
    brief = invoke(
        "brief", {"item": item.slug, "role": role}, store=item.store, actor="dev"
    )
    assert is_ok(brief), brief
    return brief["value"]["sections"]["constraints"]


def test_the_expected_code_area_is_stated_only_when_one_exists(
    leaf_item: SimpleNamespace,
) -> None:
    assert EXPECTED_AREA not in _constraints(leaf_item, "implementer")

    head = run_git(leaf_item.root, "rev-parse", "HEAD").stdout.strip()
    save_snapshot(
        leaf_item.store,
        Snapshot(
            provider="builtin",
            provider_version="1",
            commit=head,
            built_at="2026-11-07T00:00:00Z",
            calls=True,
            lines=True,
            files_listed=1,
            files_parsed=1,
            skipped=(),
            nodes=(Node("src/app.py", "file", "app.py", "src/app.py", None, None),),
            edges=(),
        ),
    )

    assert EXPECTED_AREA in _constraints(leaf_item, "implementer")
