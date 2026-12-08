"""The doctor reports anchors the code no longer matches."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from helpers import git

from context_rail.core.result import is_ok
from context_rail.doctor.checks import SEVERITIES
from context_rail.gateway.gateway import invoke
from context_rail.model.codegraph import Node, Snapshot
from context_rail.store.codegraph import save_snapshot


def _snapshot(commit: str) -> Snapshot:
    nodes = (
        Node("src/app.py", "file", "app.py", "src/app.py", None, None),
        Node("src/app.py:compute", "function", "compute", "src/app.py", 1, 2),
    )
    return Snapshot(
        provider="builtin",
        provider_version="1",
        commit=commit,
        built_at="2026-12-09T00:00:00Z",
        calls=True,
        lines=True,
        files_listed=1,
        files_parsed=1,
        skipped=(),
        nodes=nodes,
        edges=(),
    )


def _rule(store: Path, title: str, *anchors: str) -> str:
    added = invoke(
        "add",
        {"preset": "note", "title": title, "anchor": list(anchors)},
        store=store,
        actor="human",
    )
    assert is_ok(added), added
    return added["value"]["path"]


def _anchor_issues(store: Path) -> list[dict[str, Any]]:
    issues = invoke("doctor", {}, store=store, actor="human")["value"]["issues"]
    return [issue for issue in issues if issue["code"].startswith("anchor_")]


def test_both_anchor_codes_are_warnings() -> None:
    assert SEVERITIES["anchor_unresolved"] == "warning"
    assert SEVERITIES["anchor_unchecked"] == "warning"


def test_a_renamed_symbol_and_a_deleted_file_are_unresolved(
    git_approved_store: SimpleNamespace,
) -> None:
    store, root = git_approved_store.store, git_approved_store.root
    save_snapshot(store, _snapshot(git(root, "rev-parse", "HEAD").strip()))
    renamed = _rule(store, "Totals rule", "src/app.py:total", "src/app.py:compute")
    gone = _rule(store, "Gone rule", "src/gone.py")
    _rule(store, "Fine rule", "src/app.py", "README.md", "src/**")

    found = _anchor_issues(store)

    assert {issue["path"]: issue["code"] for issue in found} == {
        renamed: "anchor_unresolved",
        gone: "anchor_unresolved",
    }
    assert next(issue for issue in found if issue["path"] == renamed)["details"] == {
        "anchors": ["src/app.py:total"]
    }


def test_without_a_snapshot_paths_are_checked_and_the_rest_is_noted_once(
    git_approved_store: SimpleNamespace,
) -> None:
    store = git_approved_store.store
    gone = _rule(store, "Gone rule", "src/gone.py")
    _rule(store, "Symbol rule", "src/app.py:compute", "src/app.py")
    _rule(store, "Glob rule", "src/**")

    found = _anchor_issues(store)

    assert sorted((issue["code"], issue["path"]) for issue in found) == [
        ("anchor_unchecked", "rail.yaml"),
        ("anchor_unresolved", gone),
    ]
    unchecked = next(issue for issue in found if issue["code"] == "anchor_unchecked")
    assert unchecked["details"] == {"unchecked": 2}
