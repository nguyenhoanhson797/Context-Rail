"""A workspace marker resolves the store, the bot and the task from anywhere below."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from context_rail.core.result import is_ok
from context_rail.gateway.gateway import invoke
from context_rail.store.location import MARKER_NAME
from helpers import as_human, edit_roles, open_test_session, run_cli


def grant(
    store: Path, bot: str, role: str, anchor: str, workspace: str | None = None
) -> dict[str, Any]:
    args: dict[str, Any] = {"bot": bot, "role": role, "anchor": anchor}
    if workspace is not None:
        args["workspace"] = workspace
    with as_human():
        result = invoke("bot grant", args, store=store)
    assert is_ok(result), result
    return result["value"]


def open_bot(
    store: Path,
    bot: str,
    *,
    task: str | None = None,
    pointer: Path | None = None,
) -> dict[str, Any]:
    args: dict[str, Any] = {"bot": bot, "print_env": True}
    if task is not None:
        args["task"] = task
    if pointer is not None:
        args["workspace_path"] = str(pointer)
    with as_human():
        result = invoke("bot open", args, store=store)
    assert is_ok(result), result
    return result["value"]


def write_marker(workspace: Path, payload: dict[str, Any]) -> Path:
    workspace.mkdir(parents=True, exist_ok=True)
    path = workspace / MARKER_NAME
    path.write_text(json.dumps(payload), encoding="utf-8", newline="\n")
    return path


def failed(proc: Any) -> dict[str, Any]:
    assert proc.returncode == 1, proc.stderr or proc.stdout
    assert proc.stdout.strip(), proc.stderr
    return json.loads(proc.stdout)["error"]


def test_a_marker_resolves_the_store_bot_and_task_from_a_subdirectory(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    grant(store, "impl-a", "implementer", role_store.o1, "external")
    workspace = store.parent / "orca" / "orders"
    with as_human():
        assigned = invoke(
            "task assign", {"item": role_store.o1, "bot": "impl-a"}, store=store
        )
    assert is_ok(assigned), assigned
    opened = open_bot(store, "impl-a", task=role_store.o1, pointer=workspace)
    assert set(opened["marker"]) == {"schema", "store", "session"}
    write_marker(workspace, opened["marker"])

    deep = workspace / "src" / "nested"
    deep.mkdir(parents=True)
    who = run_cli(deep, "bot", "whoami")
    assert who.returncode == 0, who.stderr or who.stdout
    value = json.loads(who.stdout)["value"]
    assert value["bot"] == "impl-a"
    assert value["task"] == role_store.o1
    assert value["workspace"] == "external"
    assert value["pointer"] == str(workspace)
    assert value["store"] == str(store.resolve())
    assert opened["token"] not in who.stdout + who.stderr

    today = run_cli(deep, "today")
    assert today.returncode == 0, today.stderr or today.stdout
    assert [task["slug"] for task in json.loads(today.stdout)["value"]["tasks"]] == [
        role_store.o1
    ]


def test_two_bots_in_two_workspaces_resolve_their_own_identity(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    pairs = (("impl-a", role_store.o1), ("impl-b", role_store.o2))
    for bot, item in pairs:
        grant(store, bot, "implementer", item, "external")
        with as_human():
            assigned = invoke("task assign", {"item": item, "bot": bot}, store=store)
        assert is_ok(assigned), assigned

    workspaces = {}
    for bot, item in pairs:
        workspace = store.parent / "orca" / bot
        opened = open_bot(store, bot, task=item, pointer=workspace)
        write_marker(workspace, opened["marker"])
        workspaces[bot] = (workspace, item)

    for bot, (workspace, item) in workspaces.items():
        who = run_cli(workspace, "bot", "whoami")
        assert who.returncode == 0, who.stderr or who.stdout
        value = json.loads(who.stdout)["value"]
        assert (value["bot"], value["task"]) == (bot, item)


def test_a_dead_marker_refuses_with_the_reopen_hint_and_names_the_bot(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    grant(store, "impl-a", "implementer", role_store.o1, "external")
    token = open_test_session(store, "impl-a", ttl_s=1, now=1.0)
    workspace = store.parent / "expired"
    write_marker(
        workspace,
        {"schema": 1, "store": str(store.resolve()), "session": token},
    )

    error = failed(run_cli(workspace, "today"))

    assert error["code"] == "PERMISSION_DENIED"
    assert error["details"]["reason"] == "session_invalid"
    assert "impl-a" in error["message"]
    assert "rail bot open impl-a --print-env" in error["message"]
    assert token not in json.dumps(error)


def test_a_closed_marker_session_never_falls_back(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    grant(store, "impl-a", "implementer", role_store.o1, "external")
    with as_human():
        opened = invoke(
            "bot open", {"bot": "impl-a", "print_env": True}, store=store
        )
        closed = invoke("bot close", {"bot": "impl-a"}, store=store)
    assert is_ok(opened), opened
    assert is_ok(closed), closed
    workspace = store.parent / "closed"
    write_marker(
        workspace,
        {"schema": 1, "store": str(store.resolve()), "session": opened["value"]["token"]},
    )

    error = failed(run_cli(workspace, "today"))

    assert error["code"] == "PERMISSION_DENIED"
    assert error["details"]["reason"] == "session_invalid"
    assert "rail bot open" in error["details"]["command"]


def test_invalid_markers_are_refused_fail_closed(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    cases = (
        (
            {"schema": 1, "store": str(store.parent / "missing"), "session": "s" * 32},
            "NOT_FOUND",
            "marker_store_missing",
        ),
        (
            {
                "schema": 1,
                "store": str(store.resolve()),
                "session": "s" * 32,
                "bot": "impl-a",
            },
            "VALIDATION_FAILED",
            "marker_fields",
        ),
        (
            {"schema": 2, "store": str(store.resolve()), "session": "s" * 32},
            "VALIDATION_FAILED",
            "marker_schema",
        ),
        (
            {"schema": 1, "store": str(store.resolve())},
            "VALIDATION_FAILED",
            "marker_fields",
        ),
    )
    for index, (payload, code, reason) in enumerate(cases):
        workspace = store.parent / f"invalid-{index}"
        write_marker(workspace, payload)
        error = failed(run_cli(workspace, "today"))
        assert (error["code"], error["details"]["reason"]) == (code, reason), error


def test_the_session_environment_outranks_the_marker(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    grant(store, "impl-a", "implementer", role_store.o1, "external")
    dead = open_test_session(store, "impl-a", ttl_s=1, now=1.0)
    lead = open_test_session(store, role_store.lead)
    workspace = store.parent / "environment"
    write_marker(
        workspace,
        {"schema": 1, "store": str(store.resolve()), "session": dead},
    )

    who = run_cli(workspace, "bot", "whoami", env={"RAIL_SESSION": lead})

    assert who.returncode == 0, who.stderr or who.stdout
    assert json.loads(who.stdout)["value"]["bot"] == role_store.lead
    assert dead not in who.stdout + who.stderr


def test_a_none_bot_receives_a_marker_without_a_rail_folder(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    assert grant(store, "impl-none", "implementer", role_store.o1)["workspace"] == "none"
    workspace = store.parent / "own-bot-system"
    opened = open_bot(store, "impl-none", task=role_store.o1)
    assert set(opened["marker"]) == {"schema", "store", "session"}
    assert not (store / "tasks" / role_store.o1).exists()
    write_marker(workspace, opened["marker"])

    who = run_cli(workspace, "bot", "whoami")
    assert who.returncode == 0, who.stderr or who.stdout
    value = json.loads(who.stdout)["value"]
    assert (value["bot"], value["task"], value["workspace"]) == (
        "impl-none",
        role_store.o1,
        "none",
    )

    read = run_cli(workspace, "task")
    assert read.returncode == 0, read.stderr or read.stdout
    assert json.loads(read.stdout)["value"]["slug"] == role_store.o1


def test_a_hosted_open_writes_no_marker(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    grant(store, "impl-host", "implementer", role_store.o1, "hosted")
    before = set(store.parent.rglob(MARKER_NAME))

    opened = open_bot(store, "impl-host", task=role_store.o1)

    assert set(opened["marker"]) == {"schema", "store", "session"}
    assert set(store.parent.rglob(MARKER_NAME)) == before
    assert (store / "tasks" / role_store.o1).is_dir()
    assert (store / "tasks" / role_store.o1 / "CONTEXT.md").is_file()
    assert not (store / "tasks" / role_store.o1 / "AGENTS.md").exists()


def test_two_hosted_tasks_share_cwd_and_use_their_own_session(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    edit_roles(store, lambda roles: roles["sprint-lead"].update({"workspace": "write"}))
    grant(store, "chief-h", "sprint-lead", role_store.orders, "hosted")
    first = open_bot(store, "chief-h", task=role_store.o1)
    second = open_bot(store, "chief-h", task=role_store.o2)
    cwd = store / "bots" / "chief-h"
    write_marker(cwd, first["marker"])

    by_marker = run_cli(cwd, "task")
    by_env = run_cli(
        cwd, "task", env={"RAIL_SESSION": second["token"]}
    )

    assert by_marker.returncode == 0, by_marker.stderr or by_marker.stdout
    assert json.loads(by_marker.stdout)["value"]["slug"] == role_store.o1
    assert by_env.returncode == 0, by_env.stderr or by_env.stdout
    assert json.loads(by_env.stdout)["value"]["slug"] == role_store.o2
    assert first["token"] not in by_marker.stdout + by_marker.stderr
    assert second["token"] not in by_env.stdout + by_env.stderr
