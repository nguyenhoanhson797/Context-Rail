"""The project's own words find documents and predict code: show, why, map and the brief."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from helpers import run_git, write_candidate

from context_rail.core.result import is_ok
from context_rail.gateway.gateway import invoke
from context_rail.model.codegraph import Node, Snapshot
from context_rail.store.codegraph import save_snapshot


def _note(item: SimpleNamespace, title: str, *aliases: str, anchor: str | None = None) -> str:
    args: dict[str, Any] = {"preset": "note", "title": title, "alias": list(aliases)}
    if anchor is not None:
        args["anchor"] = [anchor]
    added = invoke("add", args, store=item.store, actor="cto")
    assert is_ok(added), added
    return added["value"]["slug"]


def _task(item: SimpleNamespace, title: str) -> str:
    added = invoke("add", {"preset": "task", "title": title}, store=item.store, actor="cto")
    assert is_ok(added), added
    return added["value"]["slug"]


def _alias_on(item: SimpleNamespace, slug: str, *aliases: str) -> None:
    shown = invoke("show", {"slug": slug}, store=item.store, actor="cto")
    updated = invoke(
        "update",
        {"slug": slug, "expect": shown["value"]["doc"]["etag"], "alias": list(aliases)},
        store=item.store,
        actor="cto",
    )
    assert is_ok(updated), updated


def _snapshot(item: SimpleNamespace, *paths: str) -> None:
    head = run_git(item.root, "rev-parse", "HEAD").stdout.strip()
    save_snapshot(
        item.store,
        Snapshot(
            provider="builtin",
            provider_version="1",
            commit=head,
            built_at="2026-12-09T00:00:00Z",
            calls=True,
            lines=True,
            files_listed=len(paths),
            files_parsed=len(paths),
            skipped=(),
            nodes=tuple(Node(p, "file", p.rsplit("/", 1)[-1], p, None, None) for p in paths),
            edges=(),
        ),
    )


def _brief_area(item: SimpleNamespace, slug: str) -> str:
    brief = invoke("brief", {"item": slug}, store=item.store, actor="dev")
    assert is_ok(brief), brief
    return brief["value"]["sections"]["code area"]


def _refusal(result: dict[str, Any]) -> dict[str, Any]:
    assert not is_ok(result), result
    return result["error"]


def test_show_and_why_resolve_a_phrase_to_its_one_document(leaf_item: SimpleNamespace) -> None:
    rule = _note(leaf_item, "Billing run rule", "Billing Run")
    _alias_on(leaf_item, leaf_item.slug, "sign in flow")

    shown = invoke("show", {"slug": "billing run"}, store=leaf_item.store, actor="cto")
    why = invoke("why", {"slug": "sign in flow"}, store=leaf_item.store, actor="cto")

    assert is_ok(shown), shown
    assert shown["value"]["doc"]["slug"] == rule and shown["value"]["alias"] == "billing run"
    assert is_ok(why), why
    assert why["value"]["slug"] == leaf_item.slug and why["value"]["alias"] == "sign in flow"


def test_a_phrase_two_documents_hold_is_refused_with_both(leaf_item: SimpleNamespace) -> None:
    first = _note(leaf_item, "Billing run rule", "billing run")
    second = _note(leaf_item, "Billing run notes", "billing run")

    error = _refusal(invoke("show", {"slug": "billing run"}, store=leaf_item.store, actor="cto"))

    assert error["code"] == "CONFLICT" and error["details"]["reason"] == "alias_ambiguous"
    assert {row["slug"] for row in error["details"]["candidates"]} == {first, second}


def test_an_unknown_phrase_is_not_found_and_says_how_to_teach_it(
    leaf_item: SimpleNamespace,
) -> None:
    for tool in ("show", "why"):
        error = _refusal(invoke(tool, {"slug": "month end close"}, store=leaf_item.store, actor="cto"))
        assert error["code"] == "NOT_FOUND"
        assert error["details"]["hint"] == 'once you find it: rail alias propose "month end close" <slug>'
    long_text = "one two three four five six seven"
    error = _refusal(invoke("show", {"slug": long_text}, store=leaf_item.store, actor="cto"))
    assert error["code"] == "NOT_FOUND" and "hint" not in error["details"]


def test_map_find_falls_back_to_aliases_and_hints_on_a_miss(leaf_item: SimpleNamespace) -> None:
    _alias_on(leaf_item, leaf_item.slug, "sign in flow")

    by_alias = invoke("map", {"find": "sign in flow"}, store=leaf_item.store, actor="cto")
    missed = invoke("map", {"find": "month end close"}, store=leaf_item.store, actor="cto")

    assert is_ok(by_alias), by_alias
    assert [row["slug"] for row in by_alias["value"]["matches"]] == [leaf_item.slug]
    assert by_alias["value"]["aliases"] == ["sign in flow"]
    assert is_ok(missed), missed
    assert missed["value"]["matches"] == []
    assert missed["value"]["hint"] == 'once you find it: rail alias propose "month end close" <slug>'


def test_the_brief_predicts_from_the_anchors_of_a_document_the_text_names(
    leaf_item: SimpleNamespace,
) -> None:
    _snapshot(leaf_item, "src/app.py", "lib/util.py")
    task = _task(leaf_item, "Fix the billing run")
    assert "lib/util.py" not in _brief_area(leaf_item, task)

    _note(leaf_item, "Billing run rule", "billing run", anchor="lib/util.py")

    assert "lib/util.py" in _brief_area(leaf_item, task)


def test_the_brief_predicts_from_the_files_an_aliased_item_changed(
    leaf_item: SimpleNamespace,
) -> None:
    _snapshot(leaf_item, "src/app.py", "lib/util.py")
    _alias_on(leaf_item, leaf_item.slug, "sign in flow")
    write_candidate(
        leaf_item.store, "cand-signin", leaf_item.slug, "a" * 40, files_changed=["lib/util.py"]
    )
    task = _task(leaf_item, "Polish the sign in flow")

    assert "lib/util.py" in _brief_area(leaf_item, task)


def test_the_doctor_warns_when_two_live_documents_claim_one_phrase(
    leaf_item: SimpleNamespace,
) -> None:
    first = _note(leaf_item, "Billing run rule", "billing run")
    second = _note(leaf_item, "Billing run notes", "billing run")
    _note(leaf_item, "Unrelated", "month end")

    def conflicts() -> list[dict[str, Any]]:
        issues = invoke("doctor", {}, store=leaf_item.store, actor="human")["value"]["issues"]
        return [issue for issue in issues if issue["code"] == "alias_conflict"]

    [issue] = conflicts()
    assert issue["severity"] == "warning"
    assert issue["details"]["phrase"] == "billing run"
    assert set(issue["details"]["slugs"]) == {first, second}

    replaced = invoke(
        "add",
        {"preset": "note", "title": "Billing run v2", "rel": [f"supersedes={second}"], "alias": ["billing run"]},
        store=leaf_item.store,
        actor="cto",
    )
    assert is_ok(replaced), replaced
    [still] = conflicts()
    assert set(still["details"]["slugs"]) == {first, replaced["value"]["slug"]}
