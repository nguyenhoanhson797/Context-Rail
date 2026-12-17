"""The root CTO/master works at the project root, never in bots/<master>/."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from context_rail.core.result import is_ok
from context_rail.gateway.execution import caller_identity
from context_rail.gateway.gateway import Context, invoke
from context_rail.gateway.handlers.bots import _check_master_order, bot_packet
from context_rail.gateway.handlers.workspace import root_workspace
from context_rail.gateway.identity import Identity
from context_rail.kernel.seats import LiveSeat
from context_rail.model.manifest import load_manifest
from context_rail.model.pack import load_pack
from context_rail.store import query
from context_rail.store.index import Index
from context_rail.store.write import WriteRefused
from helpers import as_human, edit_roles, open_test_session, refusal, run_cli


def _enable(store: Path, bot: str, role: str, anchor: str) -> dict[str, Any]:
    with as_human():
        result = invoke(
            "bot enable",
            {"bot": bot, "role": role, "anchor": anchor},
            store=store,
            actor=None,
        )
    assert is_ok(result), result
    return result["value"]


def _live(store: Path) -> dict[str, Any]:
    manifest = load_manifest(store)
    pack = load_pack(manifest.pack, store)
    index = Index.open(store, pack)
    try:
        index.sync()
        return query.live_seats(index)
    finally:
        index.close()


def _store_files(store: Path) -> dict[str, bytes]:
    return {
        path.relative_to(store).as_posix(): path.read_bytes()
        for path in store.rglob("*")
        if path.is_file() and ".rail-local" not in path.relative_to(store).parts
    }


def test_the_human_enables_the_root_cto_without_a_bot_folder(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    enabled = _enable(store, "root", "lead", "project")

    assert enabled["enabled"] is True
    assert enabled["profile_actor"] is None
    assert "token" not in enabled
    assert not (store / "bots" / "root").exists()
    root = root_workspace(store)
    with as_human():
        synced = invoke("adapters sync", {}, store=store, actor=None)
    assert is_ok(synced), synced
    assert (root / "AGENTS.md").is_file()
    assert not (store / "bots" / "root").exists()


def test_the_root_cto_packet_uses_the_project_root_and_start_is_overview(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    _enable(store, "root", "lead", "project")
    root = root_workspace(store)
    with as_human():
        packet = invoke(
            "bot packet", {"bot": "root", "task": role_store.o1}, store=store
        )
    assert is_ok(packet), packet
    workspace = packet["value"]["workspace"]
    assert workspace["cwd"] == str(root)
    assert workspace["marker"]["path"] == str(root / ".rail-workspace.json")
    assert packet["value"]["context"] == {"path": f"tasks/{role_store.o1}/CONTEXT.md"}

    token = open_test_session(store, "root")
    with caller_identity(None, None, session=token):
        started = invoke("start", {}, store=store)
        shown = invoke("bot show", {"bot": "root"}, store=store)
        shown_task = invoke("task", {"item": role_store.o1}, store=store)
    assert is_ok(started), started
    assert started["value"]["view"] == "overview"
    assert is_ok(shown), shown
    assert shown["value"]["workspace_root"] == str(root)
    assert is_ok(shown_task), shown_task
    assert shown_task["value"]["context"]["path"] == f"tasks/{role_store.o1}/CONTEXT.md"


def test_the_root_cto_grants_a_worker_with_the_right_lineage(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    _enable(store, "root", "lead", "project")
    token = open_test_session(store, "root")
    with caller_identity(None, None, session=token):
        granted = invoke(
            "bot grant",
            {
                "bot": "worker-1",
                "role": "implementer",
                "anchor": role_store.o1,
                "workspace": "hosted",
            },
            store=store,
        )
    assert is_ok(granted), granted
    assert granted["value"]["granted_by"] == "root"
    assert granted["value"]["profile_actor"] == "bots/worker-1/profile.md"
    assert (store / "bots" / "worker-1" / "profile.md").is_file()
    live = _live(store)
    assert live["worker-1"].granted_by == "root"
    assert live["root"].granted_by == "human"


def test_a_non_master_cannot_grant_before_a_live_master(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    manifest = load_manifest(store)
    pack = load_pack(manifest.pack, store)
    context = Context(store=store, manifest=manifest, pack=pack, actor="worker")
    role = pack.operating.roles["implementer"]
    identity = Identity(
        kind="seat",
        name="worker",
        role=role,
        seat=LiveSeat(
            "worker", role.name, role_store.o1, None, "human", "2026-12-01T00:00:00Z"
        ),
    )
    with pytest.raises(WriteRefused) as caught:
        _check_master_order(context, identity, {})
    assert caught.value.details["reason"] == "master_required"


def test_bot_render_refuses_the_master_and_writes_nothing(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    _enable(store, "root", "lead", "project")
    before = _store_files(store)
    with as_human():
        refused = invoke("bot render", {"bot": "root"}, store=store)
        forced = invoke("bot render", {"bot": "root", "force": True}, store=store)
    assert refusal(refused) == ("VALIDATION_FAILED", "root_workspace_not_rendered")
    assert refused["error"]["details"]["hint"] == "rail ops adapters sync"
    assert refusal(forced) == ("VALIDATION_FAILED", "root_workspace_not_rendered")
    assert _store_files(store) == before


def test_a_hosted_master_grant_creates_no_bot_folder(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    edit_roles(store, lambda roles: roles["lead"].update({"workspace": "write"}))
    with as_human():
        granted = invoke(
            "bot grant",
            {
                "bot": "root-hosted",
                "role": "lead",
                "anchor": "project",
                "workspace": "hosted",
            },
            store=store,
        )
    assert is_ok(granted), granted
    assert granted["value"]["profile_actor"] is None
    assert not (store / "bots" / "root-hosted").exists()
    with as_human():
        opened = invoke(
            "bot open",
            {"bot": "root-hosted", "task": role_store.o1},
            store=store,
        )
    assert is_ok(opened), opened
    assert opened["value"]["workspace_root"] == str(root_workspace(store))
    assert not (store / "bots" / "root-hosted").exists()
    assert not (store / "tasks" / role_store.o1 / "AGENTS.md").exists()


def test_worker_local_credential_yields_to_an_explicit_session(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    _enable(store, "worker-local", "implementer", role_store.o1)
    assert (store / "bots" / "worker-local" / "profile.md").is_file()
    root_token = open_test_session(store, role_store.lead)

    proc = run_cli(
        store.parent,
        "bot",
        "whoami",
        store=store,
        env={"RAIL_SESSION": root_token},
    )

    assert proc.returncode == 0, proc.stderr or proc.stdout
    value = json.loads(proc.stdout)["value"]
    assert value["bot"] == role_store.lead
