"""``rail start``: one read that tells a session who it is and what to do next."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from context_rail.core.result import is_ok
from context_rail.gateway.execution import caller_identity
from context_rail.gateway.gateway import invoke
from helpers import as_human, init_store, open_test_session, refusal, run_cli


def _grant(store: Path, bot: str, role: str, anchor: str) -> None:
    with as_human():
        granted = invoke("bot grant", {"bot": bot, "role": role, "anchor": anchor}, store=store)
    assert is_ok(granted), granted


def _assign(store: Path, item: str, bot: str) -> None:
    with as_human():
        assigned = invoke("task assign", {"item": item, "bot": bot}, store=store)
    assert is_ok(assigned), assigned


def _start(store: Path, bot: str, *, task: str | None = None, **args: Any) -> dict[str, Any]:
    token = open_test_session(store, bot, task=task)
    with caller_identity(None, None, session=token):
        return invoke("start", args, store=store)


def test_a_bound_bot_gets_its_task_and_the_next_command(role_store: SimpleNamespace) -> None:
    store = role_store.store
    _grant(store, "chief", "sprint-lead", role_store.orders)
    with as_human():
        brief = invoke(
            "task brief",
            {"item": role_store.o2, "text": "Bound brief body."},
            store=store,
        )
    assert is_ok(brief), brief

    started = _start(store, "chief", task=role_store.o2)

    assert is_ok(started), started
    value = started["value"]
    assert value["view"] == "bot"
    assert value["task"]["slug"] == role_store.o2
    assert value["next_step"]["command"] == f"rail task start {role_store.o2}"
    assert value["next_step"]["why"]
    assert role_store.o2 in value["text"]
    assert value["context"]["path"] == f"tasks/{role_store.o2}/CONTEXT.md"
    assert "Bound brief body." in value["context"]["text"]
    assert value["text"].count("## Context") == 1
    assert "Bound brief body." in value["text"]
    assert not (store / value["context"]["path"]).exists()


def test_bot_start_bounds_context_to_max_chars(role_store: SimpleNamespace) -> None:
    store = role_store.store
    _grant(store, "chief", "sprint-lead", role_store.orders)
    with as_human():
        brief = invoke(
            "task brief",
            {"item": role_store.o2, "text": "word " * 900},
            store=store,
        )
    assert is_ok(brief), brief

    started = _start(store, "chief", task=role_store.o2, max_chars=500)

    assert is_ok(started), started
    value = started["value"]
    assert len(value["text"]) <= 500
    assert value["context"]["truncated"] is True
    assert len(value["context"]["text"]) <= 500


def test_an_unbound_bot_gets_its_first_assigned_task(role_store: SimpleNamespace) -> None:
    store = role_store.store
    _grant(store, "chief", "sprint-lead", role_store.orders)
    _assign(store, role_store.o1, "chief")
    _assign(store, role_store.o2, "chief")

    started = _start(store, "chief")

    assert is_ok(started), started
    value = started["value"]
    assert value["task"]["slug"] == role_store.o1
    assert [entry["slug"] for entry in value["today"]["tasks"]] == [role_store.o2]


def test_the_master_seat_gets_the_overview(role_store: SimpleNamespace) -> None:
    store = role_store.store
    _grant(store, "root", "lead", "project")

    started = _start(store, "root")

    assert is_ok(started), started
    assert started["value"]["view"] == "overview"
    assert not (store / "bots" / "root").exists()


def test_the_human_gets_the_overview_head(tmp_path: Path) -> None:
    store = init_store(tmp_path)

    started = invoke("start", {}, store=store, actor="cto")

    assert is_ok(started), started
    assert started["value"]["view"] == "overview"
    assert started["value"]["next_step"]["command"] == "rail next"


def test_a_role_store_without_a_session_is_sent_to_bot_open(
    role_store: SimpleNamespace,
) -> None:
    refused = invoke("start", {}, store=role_store.store)

    code, reason = refusal(refused)
    assert code == "PERMISSION_DENIED"
    assert reason == "session_required"
    assert refused["error"]["details"]["command"].startswith("rail bot open")


def test_the_hook_format_prints_plain_text_within_budget(tmp_path: Path) -> None:
    store = init_store(tmp_path)

    proc = run_cli(
        tmp_path, "--actor", "cto", "start", "--format", "hook", "--max-chars", "600", store=store
    )

    assert proc.returncode == 0, proc.stderr
    assert not proc.stdout.lstrip().startswith("{")
    assert proc.stdout.startswith("Context Rail:")
    assert len(proc.stdout.rstrip("\n")) <= 600
