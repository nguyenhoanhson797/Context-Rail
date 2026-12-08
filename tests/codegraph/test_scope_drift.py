"""A candidate's changed files are compared with the area its item allows; nothing is stored."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from helpers import run_git, write_candidate

from context_rail.context.code_area import OUTSIDE_SHOWN, outside_area
from context_rail.context.scope import scope_line, scope_view
from context_rail.core.result import is_ok
from context_rail.gateway.gateway import Context, invoke
from context_rail.model.codegraph import Edge, Node, Snapshot
from context_rail.model.manifest import load_manifest
from context_rail.model.pack import load_pack
from context_rail.store import query
from context_rail.store.codegraph import save_snapshot


def test_files_inside_the_allowed_area_are_not_listed() -> None:
    assert (
        outside_area(
            ["src/a.py", "docs/guide/x.md"],
            allowed_files=["src/a.py"],
            allowed_globs=["docs/**"],
        )
        == []
    )


def test_a_stray_file_is_listed_in_order() -> None:
    assert outside_area(
        ["src/a.py", "src/z.py", "lib/q.py"], allowed_files=["src/a.py"], allowed_globs=[]
    ) == ["src/z.py", "lib/q.py"]


def _snapshot(item: SimpleNamespace) -> str:
    head = run_git(item.root, "rev-parse", "HEAD").stdout.strip()
    files = ("src/app.py", "src/pay.py", "tests/test_app.py", "lib/other.py")
    nodes = tuple(Node(path, "file", path.rsplit("/", 1)[-1], path, None, None) for path in files)
    nodes += (
        Node("src/app.py:total", "function", "total", "src/app.py", 1, 2),
        Node("src/pay.py:pay", "function", "pay", "src/pay.py", 1, 2),
        Node("tests/test_app.py:test_total", "function", "test_total", "tests/test_app.py", 1, 2),
    )
    edges = (
        Edge("src/app.py", "src/app.py:total", "contains", "extracted"),
        Edge("src/pay.py:pay", "src/app.py:total", "calls", "inferred"),
        Edge("tests/test_app.py:test_total", "src/app.py:total", "calls", "inferred"),
    )
    save_snapshot(
        item.store,
        Snapshot(
            provider="builtin",
            provider_version="1",
            commit=head,
            built_at="2026-12-09T00:00:00Z",
            calls=True,
            lines=True,
            files_listed=len(files),
            files_parsed=len(files),
            skipped=(),
            nodes=nodes,
            edges=edges,
        ),
    )
    return head


def _anchor(item: SimpleNamespace, *anchors: str) -> None:
    shown = invoke("show", {"slug": item.slug}, store=item.store, actor="cto")
    updated = invoke(
        "update",
        {"slug": item.slug, "expect": shown["value"]["doc"]["etag"], "anchor": list(anchors)},
        store=item.store,
        actor="cto",
    )
    assert is_ok(updated), updated


def _view(
    item: SimpleNamespace, base: str, *files: str, slug: str | None = None
) -> dict[str, Any]:
    slug = slug or item.slug
    write_candidate(
        item.store,
        "01JCAND000000000000000000S1",
        slug,
        "a" * 40,
        base=base,
        files_changed=list(files),
    )
    invoke("show", {"slug": slug}, store=item.store, actor="cto")
    ctx = Context(
        store=item.store,
        manifest=load_manifest(item.store),
        pack=load_pack("basic", item.store),
        actor="cto",
    )
    row = query.candidate_by_record(ctx.index, "01JCAND000000000000000000S1")
    assert row is not None
    return scope_view(ctx, slug, row)


def test_callers_and_tests_of_the_anchored_code_are_inside(leaf_item: SimpleNamespace) -> None:
    head = _snapshot(leaf_item)
    _anchor(leaf_item, "src/app.py:total")

    view = _view(leaf_item, head, "src/app.py", "src/pay.py", "tests/test_app.py")

    assert view == {"state": "inside", "files": [], "more": 0}


def test_one_stray_file_is_listed(leaf_item: SimpleNamespace) -> None:
    head = _snapshot(leaf_item)
    _anchor(leaf_item, "src/app.py:total")

    view = _view(leaf_item, head, "src/app.py", "lib/other.py")

    assert view == {"state": "outside", "files": ["lib/other.py"], "more": 0}
    assert scope_line(view) == (
        "scope: 1 changed file outside the expected code area: lib/other.py"
        " (the result should say why)"
    )


def test_an_item_with_nothing_predicted_is_not_assessed(leaf_item: SimpleNamespace) -> None:
    added = invoke("add", {"preset": "task", "title": "Bare task"}, store=leaf_item.store, actor="cto")
    assert is_ok(added), added

    view = _view(leaf_item, "0" * 40, "lib/other.py", slug=added["value"]["slug"])

    assert view == {"state": "not assessed", "files": [], "more": 0}
    assert scope_line(view).startswith("scope: not assessed")


def test_more_than_twenty_stray_files_are_capped_with_a_count(
    leaf_item: SimpleNamespace,
) -> None:
    _anchor(leaf_item, "src/app.py")
    strays = [f"stray/f{number:02d}.py" for number in range(OUTSIDE_SHOWN + 5)]

    view = _view(leaf_item, "0" * 40, "src/app.py", *strays)

    assert view["state"] == "outside"
    assert view["files"] == strays[:OUTSIDE_SHOWN]
    assert view["more"] == 5


def test_the_review_brief_carries_the_scope_line(leaf_item: SimpleNamespace) -> None:
    head = _snapshot(leaf_item)
    _anchor(leaf_item, "src/app.py")
    write_candidate(
        leaf_item.store,
        "01JCAND000000000000000000S2",
        leaf_item.slug,
        "b" * 40,
        base=head,
        files_changed=["src/app.py", "lib/other.py"],
    )

    brief = invoke(
        "brief", {"item": leaf_item.slug, "role": "reviewer"}, store=leaf_item.store, actor="cto"
    )

    assert is_ok(brief), brief
    assert "scope: 1 changed file outside the expected code area: lib/other.py" in (
        brief["value"]["sections"]["evidence"]
    )
