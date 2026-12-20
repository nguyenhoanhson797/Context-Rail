"""Shared fixtures for the Context Rail test suite."""

from __future__ import annotations

import copy
import functools
import importlib
import itertools
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest
import yaml

from context_rail.core.result import is_ok
from context_rail.gateway.gateway import invoke
from context_rail.model.manifest import DEFAULT_MANIFEST, load_manifest
from context_rail.model.pack import Pack, load_pack
from context_rail.model.policy import DECISION_RIGHTS, HUMAN_ONLY_IDS
from context_rail.model.seats import SEAT_GRANTED
from context_rail.store.doc import etag
from context_rail.store.index import Index
from context_rail.store.location import local_dir
from helpers import (
    BOT_MAP,
    BOT_PRESETS,
    TASK_MAP,
    InjectedFault,
    approve_picture,
    approve_store,
    as_human,
    compiled_model,
    execution_pack_document,
    init_pack_store,
    init_result_store,
    init_store,
    require_git_identity,
    run_git,
    serve_ui,
    write_candidate,
    write_record,
    write_review_verdict,
)
from perf.gen import make_store

_STAMP = "2026-10-28T00:00:00Z"

_DUPLICATE_TASK = f"""---
primitive: item
preset: task
title: Duplicate X Task
status: todo
tags: [task]
created: '{_STAMP}'
updated: '{_STAMP}'
part_of: '[[g1]]'
---
# Duplicate X Task

Only this task body mentions dupxtask.
"""

_DUPLICATE_NOTE = f"""---
primitive: note
preset: note
title: Duplicate X Note
tags: []
created: '{_STAMP}'
updated: '{_STAMP}'
---
# Duplicate X Note

Only this note body mentions dupxnote.
"""


@pytest.fixture(autouse=True)
def no_daemon(monkeypatch: pytest.MonkeyPatch) -> None:
    """The suite runs direct unless a test asks for the daemon."""
    monkeypatch.setenv("RAIL_NO_DAEMON", "1")


@pytest.fixture(autouse=True)
def no_ambient_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """A developer's own session never decides who a test acts as."""
    for name in ("RAIL_SESSION",):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def named_human(monkeypatch: pytest.MonkeyPatch) -> None:
    """Calls with no ``actor`` act as the named human, for tests that are not about identity."""
    monkeypatch.setenv("RAIL_ACTOR", "human")


@pytest.fixture(autouse=True)
def isolated_external_code_graph_bins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """No test reaches a tool installed on the machine by accident."""
    if request.node.get_closest_marker("codegraph_live"):
        return
    monkeypatch.setenv("RAIL_GRAPHIFY_BIN", str(tmp_path / "missing-graphify"))
    monkeypatch.setenv("RAIL_GITNEXUS_BIN", str(tmp_path / "missing-gitnexus"))


@pytest.fixture
def popen_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[list[str], dict[str, Any]]]:
    """Record every detached process start instead of running it."""
    calls: list[tuple[list[str], dict[str, Any]]] = []

    def fake(args: list[str], **kwargs: Any) -> SimpleNamespace:
        calls.append((list(args), kwargs))
        return SimpleNamespace(pid=0)

    monkeypatch.setattr(subprocess, "Popen", fake)
    return calls


@pytest.fixture
def daemon_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let this test reach a daemon: clears the suite-wide switch.

    A call that falls back because a parallel run left the machine busy would
    fail a test that asks whether the daemon served it, so the reply budget is
    wide here. The perf lane measures the real default.
    """
    monkeypatch.delenv("RAIL_NO_DAEMON", raising=False)
    monkeypatch.setenv("RAIL_DAEMON_TIMEOUT_MS", "30000")


@pytest.fixture
def basic_pack(tmp_path: Path) -> Pack:
    """The built-in ``scrum`` pack, loaded for an empty store."""
    return load_pack("scrum", tmp_path)


@pytest.fixture
def store_factory(tmp_path: Path) -> Callable[..., Path]:
    """A generated store under a fresh child of ``tmp_path`` on every call."""
    counter = itertools.count()

    def factory(docs: int = 0, seed: int = 0) -> Path:
        return make_store(tmp_path / f"store{next(counter)}", docs, seed)

    return factory


def _indexed(store: Path) -> SimpleNamespace:
    pack = load_pack("scrum", store)
    index = Index.open(store, pack)
    index.sync()
    return SimpleNamespace(store=store, ix=index, pack=pack)


@pytest.fixture
def indexed_store(tmp_path: Path) -> Iterator[SimpleNamespace]:
    """The 200-document generated store, opened and synced."""
    opened = _indexed(make_store(tmp_path / "indexed", 200))
    try:
        yield opened
    finally:
        opened.ix.close()


@pytest.fixture
def seeded_store(tmp_path: Path) -> Iterator[SimpleNamespace]:
    """A small store with one Check and one reviewed candidate.

    The store holds the projected shapes the CTO reads: a Check doc, a passing
    verdict, a recorded candidate carrying usage and a skill pin, an approving
    review, a report bound to the candidate and a human approval.
    """
    store = make_store(tmp_path / "seeded", 12)
    item = "login-page"
    candidate = "a" * 40
    check_slug = "unit"
    check_at = "2026-10-28T10:05:00Z"
    candidate_id = "01JCANDIDATE00000000000001"
    verdict_id = "01JVERDICT000000000000001"
    report_id = "01JREPORT0000000000000001"
    review_id = "01JREVIEW0000000000000001"
    approval_id = "01JAPPROVAL00000000000001"

    task = f"""---
primitive: item
preset: task
title: Login page
status: doing
tags: [task]
created: '2026-10-28T00:00:00Z'
updated: '2026-10-28T00:00:00Z'
part_of: '[[g0]]'
---
# Login page

The login form accepts valid credentials.
"""
    task_path = store / "items" / "task" / f"{item}.md"
    task_path.parent.mkdir(parents=True, exist_ok=True)
    task_path.write_text(task, encoding="utf-8", newline="\n")

    check = f"""---
primitive: check
schema: 1
mode: cmd
acceptance: true
verifies: '[[{item}]]'
cmd: [py, -m, pytest, -q]
inputs: ['src/**/login*.py']
---
# Login works

The login test suite passes.
"""
    check_path = store / "checks" / f"{check_slug}.md"
    check_path.parent.mkdir(parents=True, exist_ok=True)
    check_path.write_text(check, encoding="utf-8", newline="\n")
    check_etag = etag(check_path.read_bytes())

    write_record(
        store,
        verdict_id,
        "check.verdict",
        {
            "schema": 1,
            "check": check_slug,
            "check_etag": check_etag,
            "passed": True,
            "mode": "cmd",
            "input_blobs": {"src/login.py": "oid123"},
            "input_globs": ["src/**/login*.py"],
            "runner_digest": "sha256:verdict",
            "exit": 0,
            "evidence": [],
            "candidate_commit": candidate,
        },
        at=check_at,
        about=(check_slug, item),
    )
    write_candidate(
        store,
        candidate_id,
        item,
        candidate,
        actor="implementer",
        at="2026-10-28T10:00:32Z",
        attempt=2,
        files_changed=["src/login.py"],
        seat_role="implementer",
        profile="implementer",
        profile_version=1,
        skills=[
            {
                "identity": "workspace/skills/test-first.md",
                "version": 1,
                "etag": "abcdef0123456789",
            }
        ],
        model="custom:Deepseek-V4-flash-0",
        usage={"input_tokens": 2, "output_tokens": 4},
        duration_s=32.0,
    )
    write_record(
        store,
        report_id,
        "report.filed",
        {
            "schema": 1,
            "target_class": "engine",
            "target": "parser",
            "item": item,
            "run": None,
            "candidate": candidate_id,
            "nothing_to_report": False,
            "what_happened": "the parser dropped a token",
            "expected": "every token is kept",
            "observed": "one token is lost",
            "impact": "low",
            "evidence": [],
            "fingerprint": "engine|parser|every token is kept|one token is lost",
        },
        at="2026-10-28T10:11:00Z",
        about=(item,),
    )
    write_review_verdict(
        store,
        review_id,
        item,
        candidate,
        verdict="approve",
        reviewer="reviewer",
        at="2026-10-28T10:12:00Z",
    )
    write_record(
        store,
        approval_id,
        "approval.recorded",
        {
            "schema": 1,
            "target": "charter",
            "protected_hashes": {
                "rail.yaml": "a" * 64,
                "policies/charter.md": "b" * 64,
            },
            "confirmer": "validator",
            "confirmation": "APPROVE charter",
        },
        at="2026-10-28T10:20:00Z",
        actor="human",
        about=("charter",),
    )

    pack = load_pack("scrum", store)
    index = Index.open(store, pack)
    index.sync()
    try:
        yield SimpleNamespace(
            store=store,
            ix=index,
            pack=pack,
            item=item,
            check=check_slug,
            check_etag=check_etag,
            candidate_id=candidate_id,
            candidate=candidate,
            verdict=verdict_id,
            report=report_id,
            review=review_id,
            approval=approval_id,
        )
    finally:
        index.close()


_REPORT_STAMP = "2026-10-28T12:00:00Z"


def _report_data(**overrides: Any) -> dict[str, Any]:
    """One valid report payload, with overrides for the case under test."""
    payload: dict[str, Any] = {
        "schema": 1,
        "target_class": "item",
        "target": "t0",
        "item": "t0",
        "run": None,
        "candidate": None,
        "nothing_to_report": False,
        "what_happened": "the login form signed a user in with a bad password",
        "expected": "a bad password is refused",
        "observed": "the form signed the user in",
        "impact": "medium",
        "evidence": ["01JVERDICT000000000000001"],
        "fingerprint": None,
    }
    payload.update(overrides)
    return payload


def _write_report_file(path: Path, payload: dict[str, Any]) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8", newline="\n")
    return path


@pytest.fixture
def report_payload() -> Callable[..., dict[str, Any]]:
    """A factory for one valid report payload with overrides."""
    return _report_data


@pytest.fixture
def completed_run(tmp_path: Path) -> SimpleNamespace:
    """A store with one item and a valid report file about it."""
    store = make_store(tmp_path / "completed", 3)
    report_file = _write_report_file(tmp_path / "rail-report.json", _report_data())
    return SimpleNamespace(store=store, item="t0", report_file=report_file)


def _seed_report(
    store: Path, report_id: str, **overrides: Any
) -> str:
    payload = _report_data(**overrides)
    write_record(store, report_id, "report.filed", payload, at=_REPORT_STAMP)
    return report_id


@pytest.fixture
def triage_store(tmp_path: Path) -> SimpleNamespace:
    """One nonempty report whose single run recorded no failure."""
    store = make_store(tmp_path / "triage-one", 3)
    run = "01JRUN000000000000000201"
    report = _seed_report(
        store,
        "01JREPORT0000000000000201",
        run=run,
        fingerprint="item|t0|a bad password is refused|the form signed the user in",
    )
    return SimpleNamespace(store=store, item="t0", run=run, report=report)


@pytest.fixture
def triage_store_two_reports(tmp_path: Path) -> SimpleNamespace:
    """Two candidates, one rejected, whose reports share one exact fingerprint."""
    store = make_store(tmp_path / "triage-two", 3)
    fingerprint = "item|t0|a bad password is refused|the form signed the user in"
    good = "01JCAND000000000000000301"
    bad = "01JCAND000000000000000302"
    write_candidate(store, good, "t0", "a" * 40, at=_REPORT_STAMP)
    write_candidate(store, bad, "t0", "b" * 40, at=_REPORT_STAMP)
    write_review_verdict(store, "01JREVIEW000000000000302", "t0", "b" * 40, at=_REPORT_STAMP)
    first = _seed_report(
        store, "01JREPORT0000000000000301", candidate=good, fingerprint=fingerprint
    )
    second = _seed_report(
        store, "01JREPORT0000000000000302", candidate=bad, fingerprint=fingerprint
    )
    return SimpleNamespace(
        store=store,
        item="t0",
        candidates=(good, bad),
        report_ids=(first, second),
        fingerprint=fingerprint,
    )


@pytest.fixture
def triage_store_human_target(tmp_path: Path, answers: Path) -> SimpleNamespace:
    """Two reports whose cluster asks for a change to the approved charter."""
    result = invoke(
        "init",
        {
            "dir": str(tmp_path),
            "answers_file": str(answers),
            "pack": "scrum",
            "confirm": "APPROVE charter",
        },
        actor="human",
    )
    assert is_ok(result), result
    store = tmp_path / "context-rail"
    approved = approve_picture(store)
    assert is_ok(approved), approved
    fingerprint = "item|charter|the charter keeps the budget|the budget grew"
    runs = ("01JRUN000000000000000401", "01JRUN000000000000000402")
    reports = (
        _seed_report(
            store,
            "01JREPORT0000000000000401",
            target="charter",
            item="charter",
            run=runs[0],
            fingerprint=fingerprint,
            what_happened="a worker grew the charter budget without approval",
            expected="the charter keeps the budget",
            observed="the budget grew",
        ),
        _seed_report(
            store,
            "01JREPORT0000000000000402",
            target="charter",
            item="charter",
            run=runs[1],
            fingerprint=fingerprint,
            what_happened="a worker grew the charter budget without approval",
            expected="the charter keeps the budget",
            observed="the budget grew",
        ),
    )
    return SimpleNamespace(
        store=store, item="charter", report_ids=reports, fingerprint=fingerprint
    )


@pytest.fixture
def triage_store_engine(tmp_path: Path) -> SimpleNamespace:
    """Two engine reports that share one fingerprint and bounded evidence."""
    store = make_store(tmp_path / "triage-engine", 3)
    fingerprint = "engine|parser|every token is kept|one token is lost"
    runs = ("01JRUN000000000000000501", "01JRUN000000000000000502")
    for run in runs:
        reports = (
        _seed_report(
            store,
            "01JREPORT0000000000000501",
            target_class="engine",
            target="parser",
            run=runs[0],
            fingerprint=fingerprint,
            what_happened="the parser dropped a token",
            expected="every token is kept",
            observed="one token is lost",
            evidence=[f"evidence-{number}" for number in range(15)],
        ),
        _seed_report(
            store,
            "01JREPORT0000000000000502",
            target_class="engine",
            target="parser",
            run=runs[1],
            fingerprint=fingerprint,
            what_happened="the parser dropped a token",
            expected="every token is kept",
            observed="one token is lost",
            evidence=[f"evidence-{number}" for number in range(15, 30)],
        ),
    )
    return SimpleNamespace(
        store=store, item="t0", report_ids=reports, fingerprint=fingerprint
    )


@pytest.fixture
def triage_store_anonymous(tmp_path: Path) -> SimpleNamespace:
    """Two reports that carry no run id and share one exact fingerprint."""
    store = make_store(tmp_path / "triage-anonymous", 2)
    fingerprint = "item|t0|a bad password is refused|the form signed the user in"
    reports = (
        _seed_report(
            store, "01JREPORT0000000000000701", run=None, fingerprint=fingerprint
        ),
        _seed_report(
            store, "01JREPORT0000000000000702", run=None, fingerprint=fingerprint
        ),
    )
    return SimpleNamespace(
        store=store, item="t0", report_ids=reports, fingerprint=fingerprint
    )


@pytest.fixture
def triage_store_nothing(tmp_path: Path) -> SimpleNamespace:
    """One nothing-to-report record, filed by a verified run."""
    store = make_store(tmp_path / "triage-nothing", 3)
    run = "01JRUN000000000000000601"
    report = _seed_report(
        store,
        "01JREPORT0000000000000601",
        run=run,
        nothing_to_report=True,
        what_happened="",
        expected="",
        observed="",
        evidence=[],
        fingerprint="item|t0||",
    )
    return SimpleNamespace(store=store, item="t0", run=run, report=report)


@pytest.fixture
def skill_store(tmp_path: Path) -> Path:
    """A store holding one shared skill Note at ``workspace/skills/test-first.md``."""
    store = make_store(tmp_path / "skill", 1)
    added = invoke(
        "add",
        {
            "preset": "skill",
            "title": "test-first",
            "set": ["version=1", "description=Write the failing test first"],
        },
        store=store,
        actor="cto",
    )
    assert is_ok(added), added
    assert (store / "workspace" / "skills" / "test-first.md").is_file()
    return store


@pytest.fixture
def edited_block(skill_store: Path) -> Path:
    """The synced ``AGENTS.md`` whose managed block was then hand edited."""
    synced = invoke("adapters sync", {}, store=skill_store, actor="cto")
    assert is_ok(synced), synced
    agents = skill_store.parent / "AGENTS.md"
    text = agents.read_text(encoding="utf-8")
    agents.write_text(
        text.replace(
            "<!-- CONTEXT-RAIL-END -->",
            "A human typed this line.\n<!-- CONTEXT-RAIL-END -->",
        ),
        encoding="utf-8",
        newline="\n",
    )
    return agents


class _Interrupted(Exception):
    """A crash raised from the replace step, before any target is swapped in."""


@pytest.fixture
def crash_before_replace(skill_store: Path) -> None:
    """Leave one interrupted adapter commit: published intent and staged temps."""
    from context_rail.store import write as write_module

    original = write_module._replace

    def crash(tmp: Path, target: Path, rel: str) -> None:
        raise _Interrupted()

    write_module._replace = crash
    try:
        invoke("adapters sync", {}, store=skill_store, actor="cto")
    finally:
        write_module._replace = original
    intents = local_dir(skill_store) / "intents"
    assert intents.is_dir() and list(intents.glob("*.json")), "the crash never published an intent"
    assert not (skill_store.parent / "AGENTS.md").exists()


@pytest.fixture
def store_with_duplicate(tmp_path: Path) -> Path:
    """A generated store plus a task and a note that share the slug ``x``."""
    store = make_store(tmp_path / "duplicate", 20)
    (store / "items/task/x.md").write_text(
        _DUPLICATE_TASK, encoding="utf-8", newline="\n"
    )
    (store / "notes/note/x.md").write_text(
        _DUPLICATE_NOTE, encoding="utf-8", newline="\n"
    )
    return store


@pytest.fixture
def indexed_store_with_duplicate(
    store_with_duplicate: Path,
) -> Iterator[SimpleNamespace]:
    """``store_with_duplicate`` opened and synced."""
    opened = _indexed(store_with_duplicate)
    try:
        yield opened
    finally:
        opened.ix.close()


@pytest.fixture
def store_with_links(tmp_path: Path) -> Path:
    """An initialized store holding goal ``auth`` and tasks t1-t3 linked to it."""
    created = invoke(
        "init", {"dir": str(tmp_path), "pack": "scrum", "scaffold": True}, actor="human"
    )
    assert is_ok(created), created
    store = Path(created["value"]["store"])
    goal = invoke("add", {"preset": "goal", "title": "auth"}, store=store, actor="cto")
    assert is_ok(goal), goal
    for name in ("t1", "t2", "t3"):
        task = invoke(
            "add",
            {"preset": "task", "title": name, "rel": ["part_of=auth"]},
            store=store,
            actor="cto",
        )
        assert is_ok(task), task
    return store


def _rail_yaml() -> str:
    return yaml.safe_dump(DEFAULT_MANIFEST, sort_keys=False)


@pytest.fixture
def git_repo_with_worktree(tmp_path: Path) -> tuple[Path, Path]:
    """A repo and one linked worktree, each checkout holding a store."""
    repo = tmp_path / "repo"
    store = repo / "context-rail"
    store.mkdir(parents=True)
    (store / "rail.yaml").write_text(_rail_yaml(), encoding="utf-8")
    (repo / "README.md").write_text("fixture\n", encoding="utf-8")
    run_git(repo, "init")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-m", "fixture")
    worktree = tmp_path / "wt"
    run_git(repo, "worktree", "add", str(worktree))
    wt_store = worktree / "context-rail"
    if not (wt_store / "rail.yaml").is_file():
        wt_store.mkdir(parents=True, exist_ok=True)
        (wt_store / "rail.yaml").write_text(_rail_yaml(), encoding="utf-8")
    return store, wt_store


_INDEX_VERSIONS = {"v2": 2, "v3": 3, "v4": 4}

_INDEX_FILES: dict[str, str] = {
    "README.md": "# fixture\n",
    "data/notes.txt": "notes\n",
    "docs/guide/intro.md": "# intro\n",
    "docs/readme.md": "# docs\n",
    "pkg/deep/nested/module.py": "MODULE = 1\n",
    "scripts/run.py": "print('run')\n",
    "src/main.py": "VALUE = 1\n",
    "src/pkg/a.py": "A = 1\n",
    "src/pkg/b.py": "B = 1\n",
    "tests/test_main.py": "def test_main():\n    assert True\n",
}


@pytest.fixture(params=["v2", "v3", "v4"])
def index_version(request: pytest.FixtureRequest) -> str:
    """The git index format a repository fixture writes."""
    return request.param


@pytest.fixture
def git_index_repo(tmp_path: Path, index_version: str) -> SimpleNamespace:
    """A committed repo whose index is written in ``index_version``'s format."""
    root = tmp_path / "index-repo"
    for rel, text in _INDEX_FILES.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
    run_git(root, "init")
    run_git(root, "add", "-A")
    run_git(root, "commit", "-m", "fixture")
    version = _INDEX_VERSIONS[index_version]
    run_git(root, "update-index", f"--index-version={version}")
    skip = "src/pkg/a.py" if version == 3 else None
    if skip is not None:
        # git demotes a version 3 index to 2 unless an extended flag needs it.
        run_git(root, "update-index", "--skip-worktree", skip)
    written = int.from_bytes((root / ".git" / "index").read_bytes()[4:8], "big")
    assert written == version, f"git wrote index version {written}, not {version}"
    paths = tuple(run_git(root, "ls-files").stdout.splitlines())
    return SimpleNamespace(
        root=root,
        git_dir=root / ".git",
        worktree=root,
        paths=paths,
        version=version,
        skip_worktree=skip,
    )


# ── the reference onboarding picture ─────────────────────────────────────

PICTURE_ANSWERS: dict[str, Any] = {
    "schema": 1,
    "pack": "scrum",
    "goal": {
        "title": "Ship invoicing",
        "body": "Small teams send invoices without keeping a spreadsheet.",
    },
    "vision": {
        "title": "Invoices on autopilot",
        "body": "Every invoice goes out and gets paid without a human chasing it.",
    },
    "scope": [
        {
            "title": "Send invoice",
            "body": "Create an invoice and email it to the payer.",
            "priority": "must",
        },
        {
            "title": "Track payment",
            "body": "See which invoices are paid and which are not.",
            "priority": "should",
        },
        {
            "title": "Chase overdue",
            "body": "Send one reminder to a late payer.",
            "priority": "could",
        },
    ],
    "wont": [{"title": "Payroll", "reason": "A payroll product does it better."}],
    "charter": {
        "schema": 1,
        "project": {
            "goal": "ship-invoicing",
            "vision": "invoices-on-autopilot",
            "scope": ["send-invoice", "track-payment", "chase-overdue"],
            "wont": ["wont"],
        },
        "protected_files": [
            "rail.yaml",
            "charter.md",
            "project/ship-invoicing.md",
            "project/invoices-on-autopilot.md",
            "project/wont.md",
            "project/send-invoice.md",
            "project/track-payment.md",
        ],
        "gates": {
            "item_done": {
                "require_checks": True,
                "require_acceptance": False,
                "require_review": True,
                "require_human": False,
            },
            "scope_done": {
                "require_checks": True,
                "require_acceptance": True,
                "require_review": True,
                "require_human": False,
            },
            "merge": {
                "require_checks": True,
                "require_acceptance": False,
                "require_review": True,
                "require_human": False,
            },
            "release": {
                "require_checks": True,
                "require_acceptance": True,
                "require_review": True,
                "require_human": True,
            },
        },
        "human_in_loop": list(HUMAN_ONLY_IDS),
        "budgets": {
            "item": {"attempts": 4, "seconds": 7200, "tokens": None, "credits": None},
            "project": {"attempts": None, "seconds": None, "tokens": None, "credits": None},
        },
        "thresholds": {
            "stuck_hours": 24,
            "near_budget_ratio": 0.8,
            "triage_reports": 2,
            "triage_weight": 2,
        },
        "change_rule": {"approval_required": True, "delegable": False},
        "decision_rights": {name: list(ids) for name, ids in DECISION_RIGHTS.items()},
        "default_branch": "main",
        "remote": "origin",
        "allow_push": False,
        "reviewer_different_model": True,
    },
}


def picture_answers_payload() -> dict[str, Any]:
    """A deep copy of the reference picture answers."""
    return copy.deepcopy(PICTURE_ANSWERS)


def _write_answers(path: Path, payload: dict[str, Any]) -> Path:
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8", newline="\n")
    return path


@pytest.fixture
def picture_answers() -> dict[str, Any]:
    """The reference picture answers, ready to be adjusted by a test."""
    return picture_answers_payload()


@pytest.fixture
def answers(tmp_path: Path, picture_answers: dict[str, Any]) -> Path:
    """The reference answers file."""
    return _write_answers(tmp_path / "answers.json", picture_answers)


@pytest.fixture
def answers_with_extra_key(tmp_path: Path, picture_answers: dict[str, Any]) -> Path:
    """The reference answers file plus one unknown top-level key."""
    payload = {**picture_answers, "foo": 1}
    return _write_answers(tmp_path / "answers-extra.json", payload)


@pytest.fixture
def draft_file(tmp_path: Path, picture_answers: dict[str, Any]) -> Path:
    """The reference picture as a CTO draft file."""
    return _write_answers(tmp_path / "draft.json", picture_answers)


def _copy_template(source: Path, target: Path) -> None:
    """Copy a session template into a test's own folder, dropping local caches."""
    shutil.copytree(
        source,
        target,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns(".rail-local"),
    )


@pytest.fixture(scope="session")
def _approved_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("approved-store-template")
    answers = _write_answers(root / "answers.json", picture_answers_payload())
    result = invoke(
        "init",
        {
            "dir": str(root),
            "answers_file": str(answers),
            "pack": "scrum",
            "confirm": "APPROVE charter",
        },
        actor="human",
    )
    assert is_ok(result), result
    store = root / "context-rail"
    approved = approve_picture(store)
    assert is_ok(approved), approved
    shown = invoke("show", {"slug": "charter"}, store=store, actor="human")["value"]
    assert shown["approval"]["state"] == "approved"
    return root


@pytest.fixture
def approved_store(tmp_path: Path, _approved_template: Path) -> Path:
    """A store whose picture the human onboarded and approved."""
    _copy_template(_approved_template, tmp_path)
    return tmp_path / "context-rail"


@pytest.fixture
def git_approved_store(tmp_path: Path, approved_store: Path) -> SimpleNamespace:
    """The approved picture committed in a git worktree with a ``Feature A`` task."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("VALUE = 1\n", encoding="utf-8", newline="\n")
    (tmp_path / "README.md").write_text("fixture\n", encoding="utf-8", newline="\n")
    added = invoke(
        "add", {"preset": "task", "title": "Feature A"}, store=approved_store, actor="cto"
    )
    assert is_ok(added), added
    run_git(tmp_path, "init")
    run_git(tmp_path, "add", "-A")
    run_git(tmp_path, "commit", "-m", "picture")
    return SimpleNamespace(store=approved_store, root=tmp_path, item="feature-a")


def _build_role_store(tmp_path: Path) -> SimpleNamespace:
    import context_rail
    from context_rail.model.seats import SEAT_GRANTED
    from context_rail.model.starter import starter_roles

    answers = _write_answers(
        tmp_path / "answers-scrum.json", {**picture_answers_payload(), "pack": "scrum"}
    )
    result = invoke(
        "init",
        {
            "dir": str(tmp_path),
            "answers_file": str(answers),
            "pack": "scrum",
            "no_approve": True,
            "confirm": "APPROVE charter",
        },
        actor="human",
    )
    assert is_ok(result), result
    store = tmp_path / "context-rail"
    local = store / "packs" / "scrum"
    shutil.copytree(Path(context_rail.__file__).parent / "packs" / "scrum", local)
    document = yaml.safe_load((local / "pack.yaml").read_text(encoding="utf-8"))
    document["operating"]["version"] = 2
    document["operating"]["roles"] = starter_roles(load_pack("scrum", store))
    document["presets"].update(copy.deepcopy(BOT_PRESETS))
    (local / "pack.yaml").write_text(
        yaml.safe_dump(document, sort_keys=False), encoding="utf-8", newline="\n"
    )
    manifest_path = store / "rail.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    manifest["bot"] = dict(BOT_MAP)
    manifest["task"] = dict(TASK_MAP)
    manifest_path.write_text(
        yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8", newline="\n"
    )
    with as_human():
        approved = approve_picture(store, actor=None)
    assert is_ok(approved), approved

    def add(preset: str, title: str, *relations: str) -> str:
        with as_human():
            added = invoke(
                "add",
                {"preset": preset, "title": title, "rel": list(relations)},
                store=store,
            )
        assert is_ok(added), added
        return added["value"]["slug"]

    orders = add("sprint", "Orders")
    billing = add("sprint", "Billing")
    o1 = add("story", "O1", f"part_of={orders}")
    o2 = add("story", "O2", f"part_of={orders}")
    b1 = add("story", "B1", f"part_of={billing}")
    b2 = add("story", "B2", f"part_of={billing}")
    rules = add("convention", "Rules")

    def grant(record_id: str, seat: str, role: str, anchor: str, by: str, at: str) -> None:
        data = {
            "schema": 1,
            "seat": seat,
            "role": role,
            "anchor": anchor,
            "granted_by": by,
        }
        write_record(store, record_id, SEAT_GRANTED, data, at=at, actor=by)

    grant("seat-lead-1", "lead-1", "lead", "project", "human", "2026-11-10T10:00:00Z")
    grant("seat-mgr-orders", "mgr-orders", "sprint-lead", orders, "lead-1", "2026-11-10T10:01:00Z")
    grant("seat-mgr-billing", "mgr-billing", "sprint-lead", billing, "lead-1", "2026-11-10T10:02:00Z")
    return SimpleNamespace(
        store=store,
        lead="lead-1",
        orders=orders,
        billing=billing,
        orders_seat="mgr-orders",
        billing_seat="mgr-billing",
        o1=o1,
        o2=o2,
        b1=b1,
        b2=b2,
        rules=rules,
    )


@pytest.fixture(scope="session")
def _role_store_template(tmp_path_factory: pytest.TempPathFactory) -> SimpleNamespace:
    return _build_role_store(tmp_path_factory.mktemp("role-store-template"))


@pytest.fixture
def role_store(tmp_path: Path, _role_store_template: SimpleNamespace) -> SimpleNamespace:
    """An approved scrum store with starter roles, two sprints and three live seats.

    ``orders`` and ``billing`` are sprints holding stories ``o1, o2`` and
    ``b1, b2``; ``rules`` is a convention note. ``lead-1`` holds ``lead`` on the
    project and ``mgr-orders`` and ``mgr-billing`` hold ``sprint-lead``. Each test
    gets its own copy, built once per session, without the local index.
    """
    store = tmp_path / "context-rail"
    shutil.copytree(
        _role_store_template.store, store, ignore=shutil.ignore_patterns(".rail-local")
    )
    return SimpleNamespace(**{**vars(_role_store_template), "store": store})


@pytest.fixture
def bot_store(role_store: SimpleNamespace) -> SimpleNamespace:
    """The role store, with the bot presets and both placement maps adopted."""
    store = role_store.store
    pack_path = store / "packs" / "scrum" / "pack.yaml"
    document = yaml.safe_load(pack_path.read_text(encoding="utf-8"))
    for name, spec in BOT_PRESETS.items():
        document["presets"][name] = dict(spec)
    pack_path.write_text(
        yaml.safe_dump(document, sort_keys=False), encoding="utf-8", newline="\n"
    )
    manifest_path = store / "rail.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    manifest["bot"] = dict(BOT_MAP)
    manifest["task"] = dict(TASK_MAP)
    manifest_path.write_text(
        yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8", newline="\n"
    )
    with as_human():
        approved = approve_picture(store, actor=None)
    assert is_ok(approved), approved
    return role_store


def _grant_bot_fixture(
    store: Path, bot: str, role: str, anchor: str, workspace: str | None = None
) -> None:
    args: dict[str, Any] = {"bot": bot, "role": role, "anchor": anchor}
    if workspace is not None:
        args["workspace"] = workspace
    with as_human():
        granted = invoke("bot grant", args, store=store)
    assert is_ok(granted), granted


@pytest.fixture
def fleet(bot_store: SimpleNamespace) -> SimpleNamespace:
    """One live bot of each workspace shape, plus the store's master."""
    store = bot_store.store
    _grant_bot_fixture(store, "impl-a", "implementer", bot_store.o1, "external")
    _grant_bot_fixture(store, "impl-b", "implementer", bot_store.o2, "external")
    _grant_bot_fixture(store, "rev-a", "reviewer", bot_store.o1, "external")
    _grant_bot_fixture(store, "chief", "sprint-lead", bot_store.orders, "none")
    return bot_store


@pytest.fixture
def unapproved_store(tmp_path: Path, answers: Path) -> Path:
    """A store whose picture exists but the human has not approved yet."""
    result = invoke(
        "init",
        {
            "dir": str(tmp_path),
            "answers_file": str(answers),
            "pack": "scrum",
            "confirm": "APPROVE charter",
        },
        actor="human",
    )
    assert is_ok(result), result
    return tmp_path / "context-rail"


#: The leaf task's cmd Check passes unless the worker leaves the marker ``bad``.
UNIT_COMMAND = (
    "import sys\n"
    "from pathlib import Path\n"
    "work = Path('fake-droid-work.txt')\n"
    "ok = work.is_file() and 'bad' not in work.read_text(encoding='utf-8')\n"
    "sys.exit(0 if ok else 1)\n"
)


@pytest.fixture(scope="session")
def _leaf_templates(
    tmp_path_factory: pytest.TempPathFactory,
) -> dict[str, Any]:
    return {"base": tmp_path_factory.mktemp("leaf-template"), "items": {}}


@pytest.fixture
def leaf_item(
    tmp_path: Path,
    picture_answers: dict[str, Any],
    _leaf_templates: dict[str, Any],
) -> SimpleNamespace:
    """An approved git checkout with one executable leaf task and a cmd Check.

    The project lives in its own child folder so a test's other temporary
    files (the fake droid, for one) never appear as changes in the checkout.
    """
    key = json.dumps(picture_answers, sort_keys=True)
    template = _leaf_templates["items"].get(key)
    if template is None:
        root = _leaf_templates["base"] / f"item-{len(_leaf_templates['items'])}"
        root.mkdir()
        answers = _write_answers(root / "answers.json", picture_answers)
        template = build_leaf_item(root / "project", answers)
        _leaf_templates["items"][key] = template
    _copy_template(template.root.parent, tmp_path)
    return SimpleNamespace(
        **{
            **vars(template),
            "store": tmp_path / "project" / "context-rail",
            "root": tmp_path / "project",
        }
    )


@pytest.fixture
def rooted_item(tmp_path: Path, answers: Path) -> SimpleNamespace:
    """The leaf task in a checkout that is itself the store (``--root .``)."""
    return build_leaf_item(tmp_path / "rooted", answers, root=".")


def build_leaf_item(
    project: Path, answers: Path, *, root: str | None = None
) -> SimpleNamespace:
    """An approved checkout with one executable leaf task and a cmd Check.

    ``root`` selects the store's own folder inside the checkout; ``None`` keeps
    the default ``context-rail`` child, ``"."`` makes the checkout the store.
    """
    project = Path(project)
    project.mkdir(exist_ok=True)
    args: dict[str, Any] = {
        "dir": str(project),
        "answers_file": str(answers),
        "pack": "scrum",
        "confirm": "APPROVE charter",
    }
    if root is not None:
        args["root"] = root
    result = invoke("init", args, actor="human")
    assert is_ok(result), result
    store = project if root == "." else project / "context-rail"
    approved = approve_picture(store)
    assert is_ok(approved), approved
    added = invoke(
        "add",
        {"preset": "task", "title": "Login page", "rel": ["part_of=send-invoice"]},
        store=store,
        actor="cto",
    )
    assert is_ok(added), added
    spec = project.parent / f"{project.name}-unit.json"
    spec.write_text(
        json.dumps(
            {
                "schema": 1,
                "mode": "cmd",
                "acceptance": False,
                "cmd": [sys.executable, "-c", UNIT_COMMAND],
                "inputs": ["src/*.py"],
                "timeout_s": 60,
            }
        ),
        encoding="utf-8",
    )
    declared = invoke(
        "check",
        {
            "slug": "unit",
            "target": "login-page",
            "spec_file": str(spec),
            "expect": "absent",
        },
        store=store,
        actor="cto",
    )
    assert is_ok(declared), declared
    (project / "src").mkdir()
    (project / "src" / "app.py").write_text("VALUE = 1\n", encoding="utf-8", newline="\n")
    (project / "README.md").write_text("fixture\n", encoding="utf-8", newline="\n")
    run_git(project, "init", "-b", "main")
    run_git(project, "add", "-A")
    run_git(project, "commit", "-m", "picture and leaf task")
    shown = invoke("show", {"slug": "login-page"}, store=store, actor="cto")
    assert is_ok(shown), shown
    return SimpleNamespace(
        store=store,
        root=project,
        slug="login-page",
        etag=shown["value"]["doc"]["etag"],
        check="unit",
    )


#: The real ``os.fsync``, kept so a durability test can restore it.
REAL_FSYNC = os.fsync


@pytest.fixture(scope="session", autouse=True)
def _fast_store_writes() -> Iterator[None]:
    """Skip ``fsync`` for the whole session.

    Every store write syncs its file and its directory, which costs more than
    the write itself and dominates the suite's runtime. What that sync buys is
    durability across a crash; no test asserts it, and none of them survives the
    process that would have to lose power. A test that does check sync behaviour
    sets ``os.fsync`` back to ``REAL_FSYNC`` through ``monkeypatch``.
    """
    os.fsync = lambda fd: None  # type: ignore[assignment]
    try:
        yield
    finally:
        os.fsync = REAL_FSYNC


@pytest.fixture(scope="session", autouse=True)
def _test_git_identity(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Every git process gets an author identity, including on a bare runner.

    A temporary home carries a ``.gitconfig`` that keeps the developer's own
    global config when one exists and always sets a test identity. ``HOME`` and
    ``USERPROFILE`` are the allow-listed variables the runner hands to a git
    child, so the identity reaches both a test's direct git call and rail's own,
    and no test depends on the machine having a git author.
    """
    real = _real_global_gitconfig()
    home = tmp_path_factory.mktemp("git-home")
    include = f"[include]\n\tpath = {real}\n" if real else ""
    (home / ".gitconfig").write_text(
        include
        + "[user]\n\tname = Context Rail Tests\n\temail = tests@example.invalid\n",
        encoding="utf-8",
        newline="\n",
    )
    saved = {name: os.environ.get(name) for name in ("HOME", "USERPROFILE")}
    os.environ["HOME"] = str(home)
    os.environ["USERPROFILE"] = str(home)
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


@pytest.fixture
def global_excludes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Path]:
    """A real global git excludesfile, returned by a writer of ignore patterns.

    A temporary home carries a ``.gitconfig`` that includes the developer's own
    global config (so an identity and every other setting stay intact) and then
    points ``core.excludesfile`` at a temp ignore file. ``HOME`` and
    ``USERPROFILE`` are the allow-listed variables the runner hands to a git
    child, so the override reaches both a test's direct git call and rail's own.
    """
    real = _real_global_gitconfig()
    home = tmp_path / "global-home"
    home.mkdir(exist_ok=True)
    ignore = tmp_path / "global-ignore"
    include = f"[include]\n\tpath = {real}\n" if real else ""
    (home / ".gitconfig").write_text(
        include + f"[core]\n\texcludesfile = {ignore.as_posix()}\n",
        encoding="utf-8",
        newline="\n",
    )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))

    def writer(*patterns: str) -> Path:
        ignore.write_text("".join(f"{pattern}\n" for pattern in patterns), encoding="utf-8")
        return ignore

    return writer


def _real_global_gitconfig() -> str | None:
    """The developer's real global gitconfig, so an identity survives the override."""
    for candidate in (
        Path(os.environ.get("USERPROFILE", "")) / ".gitconfig",
        Path(os.environ.get("HOME", "")) / ".gitconfig",
        Path(os.environ.get("HOME", "")) / ".config" / "git" / "config",
    ):
        if candidate.is_file():
            return candidate.as_posix()
    return None


@pytest.fixture
def pilot_repo(tmp_path: Path) -> SimpleNamespace:
    """The generated pilot project and its local bare remote.

    The generator refuses to build without a configured git identity; that is an
    environment failure, so the test skips instead of inventing one.
    """
    from helpers import make_pilot_repo
    from support.pilot_repo import PilotError

    try:
        return make_pilot_repo(tmp_path / "pilot-root")
    except PilotError as error:
        pytest.skip(f"the pilot generator needs a git identity: {error}")


_VIEW_STAMP = "2026-10-28T12:00:00Z"


def _hours_ago(hours: float) -> str:
    stamp = datetime.now(timezone.utc) - timedelta(hours=hours)
    return stamp.strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_item_doc(store: Path, slug: str, title: str, status: str) -> Path:
    """Seed one plain Item file, as a hand-created document looks on disk."""
    path = Path(store) / "items" / "task" / f"{slug}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "---\n"
        "primitive: item\n"
        "preset: task\n"
        f"title: {title}\n"
        f"status: {status}\n"
        "tags: [task]\n"
        f"created: '{_VIEW_STAMP}'\n"
        f"updated: '{_VIEW_STAMP}'\n"
        "---\n"
        f"# {title}\n\n{title}.\n",
        encoding="utf-8",
        newline="\n",
    )
    return path


def _write_report(
    store: Path,
    record_id: str,
    *,
    item: str,
    target_class: str,
    target: str,
    what_happened: str,
    at: str = _VIEW_STAMP,
    run: str | None = None,
) -> Path:
    """Seed one valid report Record about an Item."""
    return write_record(
        store,
        record_id,
        "report.filed",
        {
            "schema": 1,
            "target_class": target_class,
            "target": target,
            "item": item,
            "run": run,
            "nothing_to_report": False,
            "what_happened": what_happened,
            "expected": "the declared behaviour holds",
            "observed": "it did not",
            "impact": "medium",
            "evidence": [],
            "fingerprint": f"{target_class}|{target}|the declared behaviour holds|it did not",
        },
        at=at,
        about=(item,),
    )


@pytest.fixture
def brief_store(approved_store: Path) -> Path:
    """An approved picture with a leaf Item, an untriaged report and a reversible decision."""
    store = approved_store
    for title in ("Login page", "Sign in"):
        added = invoke("add", {"preset": "task", "title": title}, store=store, actor="cto")
        assert is_ok(added), added
    linked = invoke(
        "link",
        {
            "src": "sign-in",
            "rel": "depends_on",
            "dst": "login-page",
            "expect": invoke("show", {"slug": "sign-in"}, store=store)["value"]["doc"]["etag"],
            "reason": "reuses the login parser",
        },
        store=store,
        actor="cto",
    )
    assert is_ok(linked), linked
    _write_report(
        store,
        "01JVIEWREPORT00000000001",
        item="login-page",
        target_class="item",
        target="login-page",
        what_happened="the form rejects the demo account",
    )
    return store


@pytest.fixture
def large_brief_store(tmp_path: Path) -> Path:
    """A 120-document store with far more Items than one brief page shows."""
    return make_store(tmp_path / "brief-large", 120)


@pytest.fixture
def unknown_usage_run(tmp_path: Path) -> SimpleNamespace:
    """One candidate whose recorder reported its counters as unknown."""
    store = make_store(tmp_path / "unknown-usage", 6)
    write_candidate(
        store, "01JUNKNOWNUSAGE0000000001", "t0",
        "9" * 40,
        usage={"input_tokens": "unknown", "factory_credits": "unknown"},
        duration_s=1.0,
        profile="implementer",
        model="custom:Deepseek-V4-flash-0",
        at=_VIEW_STAMP,
    )
    return SimpleNamespace(store=store, item="t0")


@pytest.fixture(scope="session")
def _digest_template(tmp_path_factory: pytest.TempPathFactory) -> SimpleNamespace:
    root = tmp_path_factory.mktemp("digest-store-template")
    picture = picture_answers_payload()
    picture["charter"]["thresholds"]["stuck_hours"] = 1
    picture["charter"]["budgets"]["item"]["seconds"] = 60
    answers = _write_answers(root / "digest-answers.json", picture)
    started = invoke(
        "init",
        {
            "dir": str(root),
            "answers_file": str(answers),
            "pack": "scrum",
            "confirm": "APPROVE charter",
        },
        actor="human",
    )
    assert is_ok(started), started
    store = root / "context-rail"
    approved = approve_picture(store)
    assert is_ok(approved), approved

    stuck = "stuck-task"
    too_long = "long-task"
    _write_item_doc(store, stuck, "Stuck task", "doing")
    _write_item_doc(store, too_long, "Long task", "todo")
    write_record(
        store,
        "01JSTUCKACTIVITY0000000001",
        "item.updated",
        {"schema": 1, "item": stuck},
        at=_hours_ago(3),
        about=(stuck,),
    )
    # The candidates and the wait sit inside the rolling window a digest queries with
    # ``since = now - 24h``, so the fixture keeps working as real time moves on.
    for number in range(5):
        write_candidate(
            store,
            f"01JLONGCAND0000000000000000{number}",
            too_long,
            str(number) * 40,
            at=_hours_ago(1),
            **(
                {"duration_s": 120.0, "usage": {"input_tokens": 100, "factory_credits": "unknown"}}
                if number == 0
                else {}
            ),
        )
    _write_report(
        store,
        "01JHUMANWAIT000000000000001",
        item=stuck,
        target_class="human-wait",
        target="payer copy",
        what_happened="the reminder copy needs a human decision",
        at=_hours_ago(1),
    )
    for title in ("Login page", "Sign in"):
        added = invoke("add", {"preset": "task", "title": title}, store=store, actor="cto")
        assert is_ok(added), added
    linked = invoke(
        "link",
        {
            "src": "sign-in",
            "rel": "depends_on",
            "dst": "login-page",
            "expect": invoke("show", {"slug": "sign-in"}, store=store)["value"]["doc"]["etag"],
            "reason": "reuses the login parser",
        },
        store=store,
        actor="cto",
    )
    assert is_ok(linked), linked
    return SimpleNamespace(store=store, stuck=stuck, too_long=too_long)


@pytest.fixture
def digest_store(tmp_path: Path, _digest_template: SimpleNamespace) -> SimpleNamespace:
    """An approved picture with a stuck Item, an over-budget Item and a human wait.

    The charter sets ``stuck_hours`` to 1 and the Item budget to 60 seconds, so a
    three-hour-old activity Record and a 120-second implementer run both exceed it.
    """
    _copy_template(_digest_template.store.parent, tmp_path)
    return SimpleNamespace(
        store=tmp_path / "context-rail",
        stuck=_digest_template.stuck,
        too_long=_digest_template.too_long,
    )




@pytest.fixture
def inject_fault() -> Iterator[Callable[..., None]]:
    """Replace ``module.attr`` for one call, then restore it at teardown."""
    patched: list[tuple[Any, str, bool, Any]] = []

    def patch(
        module: str,
        attr: str,
        *,
        nth: int = 1,
        mode: str = "raise",
        value: object = None,
    ) -> None:
        if mode not in {"raise", "return"}:
            raise ValueError(f"unknown inject_fault mode {mode!r}")
        target = importlib.import_module(module)
        had = hasattr(target, attr)
        original = getattr(target, attr)
        calls = {"n": 0}

        @functools.wraps(original)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            calls["n"] += 1
            if calls["n"] == nth:
                if mode == "raise":
                    raise InjectedFault(f"{module}.{attr} fault")
                return value
            return original(*args, **kwargs)

        setattr(target, attr, wrapper)
        patched.append((target, attr, had, original))

    yield patch
    for target, attr, had, original in reversed(patched):
        if had:
            setattr(target, attr, original)
        else:
            delattr(target, attr)


@pytest.fixture
def measure_store(tmp_path: Path) -> Iterator[SimpleNamespace]:
    """A fresh small-pack store with an open, synced index for measurement."""
    store = init_store(tmp_path)
    pack = load_pack("scrum", store)
    index = Index.open(store, pack)
    index.sync()
    try:
        yield SimpleNamespace(store=store, ix=index, pack=pack)
    finally:
        index.close()


@pytest.fixture
def effort_store(tmp_path: Path) -> Iterator[SimpleNamespace]:
    """A result-contract store with one task, for joining candidate and result effort."""
    store = init_result_store(tmp_path / "proj")
    phase = invoke("add", {"preset": "phase", "title": "Phase"}, store=store, actor="cto")
    assert is_ok(phase), phase
    added = invoke(
        "add",
        {"preset": "task", "title": "Task", "rel": [f"part_of={phase['value']['slug']}"]},
        store=store,
        actor="cto",
    )
    assert is_ok(added), added
    manifest = load_manifest(store)
    index = Index.open(store, load_pack(manifest.pack, store))
    index.sync()
    try:
        yield SimpleNamespace(store=store, ix=index, task=added["value"]["slug"])
    finally:
        index.close()


class _FixedClock(str):
    """The fixed timestamp, carrying a resettable ULID counter."""

    def __new__(cls, value: str) -> "_FixedClock":
        instance = super().__new__(cls, value)
        instance.counter = 0
        return instance

    def reset(self) -> None:
        self.counter = 0

    def mark(self) -> int:
        return self.counter

    def seek(self, position: int) -> None:
        self.counter = position


@pytest.fixture
def fixed_clock(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Freeze ``now_iso`` and make ``new_ulid`` deterministic and resettable."""
    import context_rail.core.util as util

    clock = _FixedClock("2026-10-28T12:00:00Z")
    original_now, original_ulid = util.now_iso, util.new_ulid
    patched: list[tuple[Any, str]] = []
    for name, module in list(sys.modules.items()):
        if not name.startswith("context_rail") or module is util:
            continue
        if getattr(module, "now_iso", None) is original_now:
            setattr(module, "now_iso", lambda: str(clock))
            patched.append((module, "now_iso"))
        if getattr(module, "new_ulid", None) is original_ulid:
            setattr(module, "new_ulid", lambda ms=None: _next_ulid(clock))
            patched.append((module, "new_ulid"))

    def fixed_now() -> str:
        return str(clock)

    def fixed_ulid(ms: int | None = None) -> str:
        return _next_ulid(clock)

    monkeypatch.setattr(util, "now_iso", fixed_now)
    monkeypatch.setattr(util, "new_ulid", fixed_ulid)
    try:
        yield clock
    finally:
        for name, module in list(sys.modules.items()):
            if not name.startswith("context_rail") or module is util:
                continue
            if getattr(module, "now_iso", None) is fixed_now:
                setattr(module, "now_iso", original_now)
            if getattr(module, "new_ulid", None) is fixed_ulid:
                setattr(module, "new_ulid", original_ulid)
        for module, attr in reversed(patched):
            setattr(module, attr, original_now if attr == "now_iso" else original_ulid)


def _next_ulid(clock: _FixedClock) -> str:
    value = f"01J{clock.counter:023d}"
    clock.counter += 1
    return value


@pytest.fixture
def sync_scratch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A scratch-only driver context with its manifest in the environment."""
    store = init_store(tmp_path)
    nonce = "n1"
    scratch = local_dir(store) / "sync" / "scratch" / nonce
    scratch.mkdir(parents=True, exist_ok=True)
    manifest = scratch / "manifest.json"
    manifest.write_text(
        json.dumps(
            {"schema": 1, "store": str(store), "scratch": str(scratch), "nonce": nonce}
        ),
        encoding="utf-8",
        newline="\n",
    )
    monkeypatch.setenv("RAIL_SYNC_SCRATCH", str(manifest))
    return SimpleNamespace(store=store, scratch=scratch, manifest=manifest, nonce=nonce)


@pytest.fixture
def branch_fixture_repo(tmp_path: Path) -> SimpleNamespace:
    """A repository path carrying a space and a non-ASCII character."""
    root = tmp_path / "repo with space \u00fc"
    root.mkdir()
    run_git(root, "init")
    return SimpleNamespace(root=root, path_with_space=str(root))


@pytest.fixture
def two_clones(tmp_path: Path, picture_answers: dict[str, Any]) -> SimpleNamespace:
    """An approved, pushed store cloned twice from a bare remote."""
    require_git_identity()
    picture = copy.deepcopy(picture_answers)
    picture["charter"]["allow_push"] = True
    picture["charter"]["default_branch"] = "main"
    answers = _write_answers(tmp_path / "sync-answers.json", picture)
    root = tmp_path / "origin"
    root.mkdir()
    started = invoke(
        "init",
        {
            "dir": str(root),
            "answers_file": str(answers),
            "pack": "scrum",
            "confirm": "APPROVE charter",
        },
        actor="human",
    )
    assert is_ok(started), started
    store = root / "context-rail"
    approve_picture(store)
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("VALUE = 1\n", encoding="utf-8", newline="\n")
    (root / "README.md").write_text("fixture\n", encoding="utf-8", newline="\n")
    run_git(root, "init", "-b", "main")
    run_git(root, "add", "-A")
    run_git(root, "commit", "-m", "picture")
    bare = tmp_path / "remote.git"
    run_git(tmp_path, "init", "--bare", str(bare))
    run_git(root, "remote", "add", "origin", str(bare))
    run_git(root, "push", "-u", "origin", "main")
    a = tmp_path / "a"
    b = tmp_path / "b"
    run_git(tmp_path, "clone", "-c", "core.autocrlf=false", "-b", "main", str(bare), str(a))
    run_git(tmp_path, "clone", "-c", "core.autocrlf=false", "-b", "main", str(bare), str(b))
    run_git(a, "config", "core.autocrlf", "false")
    run_git(b, "config", "core.autocrlf", "false")
    return SimpleNamespace(bare=bare, a=a, b=b, store_a=a / "context-rail", store_b=b / "context-rail")


def _write_legacy(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


@pytest.fixture
def legacy_v2_store(tmp_path: Path) -> Path:
    """A representative v2 tree with documents, links and two event forms."""
    root = tmp_path / "legacy-v2"
    root.mkdir()
    _write_legacy(
        root,
        "rail.json",
        '{"schema_version": 2, "project_id": "legacy-fixture", "overrides": {}}\n',
    )
    _write_legacy(
        root,
        "context/Goal.md",
        "---\ntype: goal\ntitle: Ship invoicing\nstatus: active\n"
        "created: 2026-01-01\nupdated: 2026-01-02\n---\n# Ship invoicing\n\nOne goal.\n",
    )
    _write_legacy(
        root,
        "context/scope/SC-01.md",
        "---\ntype: scope\nid: SC-01\ntitle: Invoicing core\nstatus: done\n"
        "created: 2026-01-01\n---\n# Invoicing core\n\nScope body.\n",
    )
    _write_legacy(
        root,
        "what/tasks/login.md",
        "---\ntype: task\ntitle: Login page\nstatus: doing\nsupports: ['[[SC-01]]']\n"
        "created: 2026-01-03\nupdated: 2026-01-04\n---\n# Login page\n\nBuild it. See [[SC-01]].\n",
    )
    _write_legacy(
        root,
        "what/requirements/req-1.md",
        "---\ntype: requirement\ntitle: Email login\nstatus: todo\nscope:\n  item: SC-01\n"
        "---\n# Email login\n\nRequirement body.\n",
    )
    _write_legacy(
        root,
        "when/phases/phase-1.md",
        "---\ntype: phase\ntitle: Build\nstatus: active\n---\n# Build\n\nPhase body.\n",
    )
    _write_legacy(
        root,
        "now/Current.md",
        "---\ntype: note\ntitle: Current\n---\n# Current\n\nNow.\n",
    )
    _write_legacy(
        root,
        "history/decisions/use-sqlite.md",
        "---\ntype: decision\ntitle: Use SQLite\nstatus: done\n---\n# Use SQLite\n\nBecause it ships.\n",
    )
    _write_legacy(
        root,
        "inbox/idea.md",
        "---\ntype: idea\ntitle: An idea\n---\n# An idea\n\nUnconfirmed.\n",
    )
    _write_legacy(
        root,
        "log/2026-01/01JLEGACYEVENT00000000001.json",
        '{"v": 1, "id": "01JLEGACYEVENT00000000001", "at": "2026-01-05T10:00:00.000Z", '
        '"actor": "a+cli", "kind": "task.status", "subject": "task:login", '
        '"data": {"from": "todo", "to": "doing"}}\n',
    )
    _write_legacy(
        root,
        "log.jsonl",
        '{"v": 1, "id": "01JLEGACYEVENT00000000002", "at": "2026-01-06T10:00:00.000Z", '
        '"actor": "a+cli", "kind": "check.tick", "subject": "task:login", "data": {"ok": true}}\n',
    )
    return root


@pytest.fixture
def legacy_v1_store(tmp_path: Path) -> Path:
    """A representative v1 numbered tree with its registry."""
    root = tmp_path / "legacy-v1"
    root.mkdir()
    _write_legacy(
        root,
        "01-docs/tasks/old-task.md",
        "---\ntype: task\ntitle: Old task\nstatus: todo\n---\n# Old task\n\nLegacy body.\n",
    )
    _write_legacy(
        root,
        "01-docs/decisions/old-decision.md",
        "---\ntype: decision\ntitle: Old decision\n---\n# Old decision\n\nDecided.\n",
    )
    _write_legacy(
        root,
        "02-wiki/Goal.md",
        "---\ntitle: Old goal\n---\n# Old goal\n\nThe goal.\n",
    )
    _write_legacy(
        root,
        "05-meta/context-rail.json",
        '{"core_types": ["task"], "known_types": ["task", "decision"]}\n',
    )
    return root


@pytest.fixture
def ui_server(tmp_path: Path) -> Iterator[SimpleNamespace]:
    """A loopback UI bound to port 0, stopped at teardown."""
    store = init_store(tmp_path)
    approve_store(store)
    with serve_ui(store) as created:
        yield created


# ── the v5 operating fixtures ──────────────────────────────────────────────

def _created(store: Path, preset: str, title: str, **extra: Any) -> dict[str, Any]:
    """One ``add`` through the gateway, failing the fixture when it refuses."""
    args: dict[str, Any] = {"preset": preset, "title": title, **extra}
    result = invoke("add", args, store=store, actor="cto")
    assert is_ok(result), result
    return result["value"]


def _slug(value: dict[str, Any]) -> str:
    return value.get("slug") or value["doc"]["slug"]


def _etag(store: Path, slug: str) -> str:
    shown = invoke("show", {"slug": slug}, store=store, actor="cto")
    assert is_ok(shown), shown
    return shown["value"]["doc"]["etag"]


def _move(store: Path, slug: str, status: str) -> None:
    moved = invoke(
        "move",
        {"slug": slug, "status": status, "expect": _etag(store, slug)},
        store=store,
        actor="cto",
    )
    assert is_ok(moved), moved


def _onboarded_store(
    tmp_path: Path, pack: str, edit: Callable[[dict[str, Any]], None] | None = None
) -> Path:
    """An approved store of any pack, built through onboarding as a person would.

    A scaffolded store carries no charter, so it is locked out: nothing may
    move into an active or done category until a human approves a picture.
    ``edit`` changes the answers before they are written.
    """
    tmp_path.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {**picture_answers_payload(), "pack": pack}
    if edit is not None:
        edit(payload)
    answers = _write_answers(tmp_path / "answers.json", payload)
    result = invoke(
        "init",
        {
            "dir": str(tmp_path),
            "answers_file": str(answers),
            "pack": pack,
            "confirm": "APPROVE charter",
        },
        actor="human",
    )
    assert is_ok(result), result
    store = tmp_path / "context-rail"
    approved = approve_picture(store)
    assert is_ok(approved), approved
    return store


def _no_done_gate(payload: dict[str, Any]) -> None:
    """Ask for no proof of completion, so a test may drive an item to done."""
    payload["charter"]["gates"]["item_done"] = {
        "require_checks": False,
        "require_acceptance": False,
        "require_review": False,
        "require_human": False,
    }


@pytest.fixture
def operating_scrum_store(tmp_path: Path) -> SimpleNamespace:
    """A scrum store with an active sprint, stories, a task, a bug and a scope item."""
    store = _onboarded_store(tmp_path / "scrum", "scrum", edit=_no_done_gate)
    sprint = _slug(_created(store, "sprint", "Sprint one"))
    story = _slug(
        _created(
            store,
            "story",
            "Checkout story",
            rel=[f"part_of={sprint}"],
            set=["priority=must"],
        )
    )
    task = _slug(_created(store, "task", "Write the copy", rel=[f"part_of={sprint}"]))
    bug = _slug(_created(store, "bug", "Export crashes"))
    scope = _slug(_created(store, "scope", "Invoicing", set=["priority=must"]))
    _move(store, sprint, "doing")
    return SimpleNamespace(
        store=store,
        pack="scrum",
        model=compiled_model(store, "scrum"),
        sprint=sprint,
        story=story,
        task=task,
        bug=bug,
        scope=scope,
    )


@pytest.fixture
def operating_waterfall_store(tmp_path: Path) -> SimpleNamespace:
    """A waterfall store with ordered phases and deliverables."""
    store = _onboarded_store(tmp_path / "waterfall", "waterfall")
    first = _slug(
        _created(store, "phase", "Design", set=["sequence=1"])
    )
    second = _slug(
        _created(store, "phase", "Build", set=["sequence=2"])
    )
    deliverable = _slug(
        _created(store, "deliverable", "Design document", rel=[f"part_of={first}"])
    )
    second_deliverable = _slug(
        _created(store, "deliverable", "Service", rel=[f"part_of={second}"])
    )
    _move(store, first, "designing")
    return SimpleNamespace(
        store=store,
        pack="waterfall",
        model=compiled_model(store, "waterfall"),
        phase=first,
        next_phase=second,
        deliverable=deliverable,
        other_deliverable=second_deliverable,
    )


@pytest.fixture
def operating_video_store(tmp_path: Path) -> SimpleNamespace:
    """A scrum store with an active sprint, two stories and an unrelated question.

    The attribute names date from the retired video pack; consumers now use
    scrum vocabulary: ``scene`` is the active sprint, ``shot`` and
    ``second_shot`` are stories in it, and ``asset`` is a standalone question.
    """
    store = _onboarded_store(tmp_path / "video", "scrum", edit=_no_done_gate)
    scene = _slug(_created(store, "sprint", "Sprint one"))
    shot = _slug(
        _created(
            store,
            "story",
            "Opening story",
            rel=[f"part_of={scene}"],
            set=["priority=must"],
        )
    )
    second_shot = _slug(
        _created(store, "story", "Close up story", rel=[f"part_of={scene}"])
    )
    asset = _slug(_created(store, "question", "Hero question"))
    _move(store, scene, "doing")
    return SimpleNamespace(
        store=store,
        pack="scrum",
        model=compiled_model(store, "scrum"),
        scene=scene,
        shot=shot,
        second_shot=second_shot,
        asset=asset,
    )


@pytest.fixture
def operating_execution_store(tmp_path: Path) -> SimpleNamespace:
    """A studio store whose pack declares one execution action on a shot."""
    store = init_pack_store(tmp_path / "execution", execution_pack_document())
    scene = _slug(_created(store, "scene", "Studio"))
    shot = _slug(_created(store, "shot", "Opening shot", rel=[f"part_of={scene}"]))
    return SimpleNamespace(
        store=store,
        pack="studio",
        model=compiled_model(store, "studio"),
        scene=scene,
        shot=shot,
    )


@pytest.fixture
def seated(role_store: SimpleNamespace, tmp_path: Path) -> SimpleNamespace:
    """A role store in a checkout with a task and an implementer seat on it."""
    root = tmp_path
    (root / "src").mkdir(exist_ok=True)
    (root / "src" / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs" / "x.md").write_text("x\n", encoding="utf-8")
    with as_human():
        added = invoke(
            "add",
            {"preset": "task", "title": "Seated", "rel": [f"part_of={role_store.o1}"]},
            store=role_store.store,
            actor=None,
        )
    assert is_ok(added), added
    task = added["value"]["slug"]
    write_record(
        role_store.store,
        "seat-impl-1",
        SEAT_GRANTED,
        {
            "schema": 1,
            "seat": "impl-1",
            "role": "implementer",
            "anchor": task,
            "granted_by": role_store.lead,
        },
        at="2026-11-10T10:03:00Z",
        actor=role_store.lead,
    )
    return SimpleNamespace(store=role_store.store, root=root, task=task, seat="impl-1")
