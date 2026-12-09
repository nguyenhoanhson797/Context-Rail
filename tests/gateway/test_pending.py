"""``rail pending``: unrecorded work is listed with the command that records it."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from context_rail.core.result import is_ok
from context_rail.gateway.execution import caller_identity
from context_rail.gateway.gateway import invoke
from helpers import as_human, open_test_session, result_body, run_git

SECTIONS = (
    "Summary",
    "Acceptance findings",
    "Design notes",
    "Evidence",
    "Open issues",
    "Next steps",
)


def _as(store: Path, bot: str, tool: str, args: dict[str, Any], task: str) -> dict[str, Any]:
    token = open_test_session(store, bot, task=task)
    with caller_identity(None, None, session=token):
        return invoke(tool, args, store=store)


def _bound_worker(role_store: SimpleNamespace) -> Path:
    store = role_store.store
    with as_human():
        granted = invoke(
            "bot grant",
            {"bot": "impl-a", "role": "implementer", "anchor": role_store.o1, "workspace": "external"},
            store=store,
        )
    assert is_ok(granted), granted
    started = _as(store, "lead-1", "task start", {"item": role_store.o1}, role_store.o1)
    assert is_ok(started), started
    return store


def _branch_commit(store: Path) -> str:
    root = store.parent
    run_git(root, "init", "-b", "main")
    run_git(root, "add", "-A")
    run_git(root, "commit", "-m", "picture")
    run_git(root, "checkout", "-b", "work")
    (root / "src").mkdir(exist_ok=True)
    (root / "src" / "app.py").write_text("VALUE = 2\n", encoding="utf-8", newline="\n")
    run_git(root, "add", "src/app.py")
    run_git(root, "commit", "-m", "change")
    return run_git(root, "rev-parse", "HEAD").stdout.strip()


def test_a_branch_commit_with_no_candidate_is_listed_until_a_result_records_it(
    role_store: SimpleNamespace, tmp_path: Path
) -> None:
    store = _bound_worker(role_store)
    commit = _branch_commit(store)

    listed = _as(store, "impl-a", "pending", {}, role_store.o1)

    assert is_ok(listed), listed
    [entry] = [e for e in listed["value"]["pending"] if e["kind"] == "commit"]
    assert entry["commit"] == commit
    assert entry["command"].startswith(f"rail task submit {role_store.o1} --commit {commit[:12]}")
    assert listed["value"]["next_step"]["command"]

    body = tmp_path / "result.md"
    body.write_text(result_body(SECTIONS), encoding="utf-8", newline="\n")
    submitted = _as(
        store,
        "impl-a",
        "task submit",
        {"item": role_store.o1, "commit": commit, "body_file": str(body)},
        role_store.o1,
    )
    assert is_ok(submitted), submitted

    cleared = _as(store, "impl-a", "pending", {}, role_store.o1)
    assert is_ok(cleared), cleared
    assert cleared["value"]["pending"] == []
    assert cleared["value"]["done"] is True


def test_a_store_outside_git_lists_no_commits_and_says_so(role_store: SimpleNamespace) -> None:
    store = _bound_worker(role_store)

    listed = _as(store, "impl-a", "pending", {}, role_store.o1)

    assert is_ok(listed), listed
    assert listed["value"]["git"]["available"] is False
    assert listed["value"]["git"]["reason"]
    assert [e["kind"] for e in listed["value"]["pending"]] == ["task"]
    assert "commits not checked" in listed["value"]["text"]
