"""Rules anchored to code lead the context; an item's own anchors seed its area."""

from __future__ import annotations

from types import SimpleNamespace

from helpers import run_git

from context_rail.core.result import is_ok
from context_rail.gateway.gateway import invoke
from context_rail.model.codegraph import Node, Snapshot
from context_rail.store.codegraph import save_snapshot


def _snapshot(item: SimpleNamespace, *paths: str) -> None:
    head = run_git(item.root, "rev-parse", "HEAD").stdout.strip()
    save_snapshot(
        item.store,
        Snapshot(
            provider="builtin",
            provider_version="1",
            commit=head,
            built_at="2026-11-07T00:00:00Z",
            calls=True,
            lines=True,
            files_listed=len(paths),
            files_parsed=len(paths),
            skipped=(),
            nodes=tuple(Node(path, "file", path.rsplit("/", 1)[-1], path, None, None) for path in paths),
            edges=(),
        ),
    )


def _rule(item: SimpleNamespace, title: str, anchor: str, **extra: object) -> str:
    added = invoke(
        "add",
        {"preset": "note", "title": title, "anchor": [anchor], **extra},
        store=item.store,
        actor="cto",
    )
    assert is_ok(added), added
    return added["value"]["slug"]


def _brief(item: SimpleNamespace) -> dict:
    brief = invoke("brief", {"item": item.slug}, store=item.store, actor="dev")
    assert is_ok(brief), brief
    return brief["value"]["sections"]


def test_a_rule_on_code_nobody_touched_yet_appears_first(leaf_item: SimpleNamespace) -> None:
    _snapshot(leaf_item, "src/app.py")
    rule = _rule(leaf_item, "Keep app pure", "src/app.py")

    conventions = _brief(leaf_item)["conventions"]

    assert "Context on this code:" in conventions
    assert f"- [anchored src/app.py] {rule} Keep app pure" in conventions


def test_an_item_anchor_seeds_the_predicted_area(leaf_item: SimpleNamespace) -> None:
    _snapshot(leaf_item, "src/app.py", "lib/util.py")
    assert "lib/util.py" not in _brief(leaf_item)["code area"]
    shown = invoke("show", {"slug": leaf_item.slug}, store=leaf_item.store, actor="cto")
    updated = invoke(
        "update",
        {
            "slug": leaf_item.slug,
            "expect": shown["value"]["doc"]["etag"],
            "anchor": ["lib/util.py"],
        },
        store=leaf_item.store,
        actor="cto",
    )
    assert is_ok(updated), updated

    sections = _brief(leaf_item)

    assert "lib/util.py" in sections["code area"]


def test_a_superseded_rule_does_not_appear(leaf_item: SimpleNamespace) -> None:
    _snapshot(leaf_item, "src/app.py")
    old = _rule(leaf_item, "Old rule", "src/app.py")
    _rule(leaf_item, "New rule", "src/app.py", rel=[f"supersedes={old}"])

    conventions = _brief(leaf_item)["conventions"]

    assert "new-rule" in conventions
    assert "old-rule" not in conventions


def test_why_lists_anchored_rules_before_attachments(leaf_item: SimpleNamespace) -> None:
    rule = _rule(leaf_item, "Keep app pure", "src/app.py")

    result = invoke("why", {"slug": "src/app.py"}, store=leaf_item.store, actor="cto")

    assert is_ok(result), result
    context = result["value"]["context"]
    assert [(row["slug"], row.get("anchor")) for row in context] == [(rule, "src/app.py")]


def test_a_file_the_graph_does_not_know_still_answers_with_its_rule(
    leaf_item: SimpleNamespace,
) -> None:
    _snapshot(leaf_item, "src/app.py")
    rule = _rule(leaf_item, "Keep config flat", "conf/settings.yaml")

    result = invoke("why", {"slug": "conf/settings.yaml"}, store=leaf_item.store, actor="cto")

    assert is_ok(result), result
    assert [row["slug"] for row in result["value"]["context"]] == [rule]
