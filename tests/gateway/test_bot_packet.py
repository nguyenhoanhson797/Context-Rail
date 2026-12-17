"""A bot launch packet is read-only eligibility, pointers and commands, no secret."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from context_rail.core.result import is_ok
from context_rail.gateway.execution import caller_identity
from context_rail.gateway.gateway import invoke
from context_rail.store.location import local_dir
from helpers import (
    add_dead_end_status,
    as_human,
    as_seat,
    edit_roles,
    open_test_session,
    refusal,
)


def _etag(store: Path, slug: str) -> str:
    with as_human():
        shown = invoke("show", {"slug": slug}, store=store)
    assert is_ok(shown), shown
    return shown["value"]["doc"]["etag"]


def _grant(
    store: Path, bot: str, role: str, anchor: str, workspace: str = "external"
) -> None:
    with as_human():
        granted = invoke(
            "bot grant",
            {"bot": bot, "role": role, "anchor": anchor, "workspace": workspace},
            store=store,
        )
    assert is_ok(granted), granted


def _packet(store: Path, bot: str, task: str) -> dict[str, Any]:
    with as_human():
        return invoke("bot packet", {"bot": bot, "task": task}, store=store)


def _store_files(store: Path) -> dict[str, bytes]:
    return {
        path.relative_to(store).as_posix(): path.read_bytes()
        for path in store.rglob("*")
        if path.is_file() and ".rail-local" not in path.relative_to(store).parts
    }


def _session_names(store: Path) -> list[str]:
    folder = local_dir(store) / "sessions"
    if not folder.is_dir():
        return []
    return sorted(path.name for path in folder.glob("*.json"))


def _markers(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob(".rail-workspace.json") if path.is_file())


def test_packet_refuses_unknown_and_out_of_reach_tasks(fleet: SimpleNamespace) -> None:
    store = fleet.store

    missing = _packet(store, "impl-a", "ghost")
    outside = _packet(store, "impl-b", fleet.o1)
    unknown_bot = _packet(store, "ghost", fleet.o1)

    assert refusal(missing) == ("NOT_FOUND", "task_unknown")
    assert refusal(outside) == ("PERMISSION_DENIED", "task_out_of_reach")
    assert refusal(unknown_bot) == ("NOT_FOUND", "seat_unknown")
    assert unknown_bot["error"]["details"]["live"] == sorted(
        ["chief", "impl-a", "impl-b", "lead-1", "mgr-billing", "mgr-orders", "rev-a"]
    )


def test_packet_refuses_a_terminal_task(fleet: SimpleNamespace) -> None:
    store = fleet.store
    with as_human():
        moved = invoke(
            "move",
            {"slug": fleet.o1, "status": "dropped", "expect": _etag(store, fleet.o1)},
            store=store,
        )
    assert is_ok(moved), moved

    refused = _packet(store, "impl-a", fleet.o1)

    assert refusal(refused) == ("INVALID_STATE", "task_terminal")
    assert refused["error"]["details"]["status"] == "dropped"
    assert refused["error"]["details"]["category"] == "dropped"


def test_packet_refuses_a_claimed_task(fleet: SimpleNamespace) -> None:
    store = fleet.store
    with as_human():
        opened = invoke("bot open", {"bot": "impl-a", "task": fleet.o1}, store=store)
    assert is_ok(opened), opened

    refused = _packet(store, "impl-a", fleet.o1)

    assert refusal(refused) == ("CONFLICT", "task_claimed")
    assert refused["error"]["details"]["seat"] == "impl-a"


def test_packet_refuses_a_task_assigned_to_another_bot(fleet: SimpleNamespace) -> None:
    store = fleet.store
    _grant(store, "impl-c", "implementer", fleet.o1)
    with as_human():
        assigned = invoke(
            "task assign", {"item": fleet.o1, "bot": "impl-c"}, store=store
        )
    assert is_ok(assigned), assigned

    refused = _packet(store, "impl-a", fleet.o1)

    assert refusal(refused) == ("PERMISSION_DENIED", "task_assigned_other")
    assert refused["error"]["details"]["owner"] == "impl-c"


def test_packet_refuses_a_task_the_role_cannot_act_on(fleet: SimpleNamespace) -> None:
    store = fleet.store
    status = add_dead_end_status(store)
    with as_human():
        moved = invoke(
            "move",
            {"slug": fleet.o1, "status": status, "expect": _etag(store, fleet.o1)},
            store=store,
        )
    assert is_ok(moved), moved

    refused = _packet(store, "impl-a", fleet.o1)

    assert refusal(refused) == ("PERMISSION_DENIED", "task_not_actionable")
    assert refused["error"]["details"] == {
        "reason": "task_not_actionable",
        "task": fleet.o1,
        "bot": "impl-a",
        "role": "implementer",
        "status": status,
    }


def test_packet_refuses_unknown_or_missing_arguments(fleet: SimpleNamespace) -> None:
    store = fleet.store
    extra = _packet(store, "impl-a", fleet.o1)
    assert is_ok(extra), extra

    with as_human():
        unknown = invoke(
            "bot packet",
            {"bot": "impl-a", "task": fleet.o1, "extra": True},
            store=store,
        )
        missing = invoke("bot packet", {"bot": "impl-a"}, store=store)
        empty = invoke(
            "bot packet", {"bot": "impl-a", "task": "   "}, store=store
        )

    assert refusal(unknown) == ("VALIDATION_FAILED", "unknown_argument")
    assert unknown["error"]["details"]["arguments"] == ["extra"]
    assert refusal(missing) == ("VALIDATION_FAILED", "task_invalid")
    assert refusal(empty) == ("VALIDATION_FAILED", "task_invalid")


def test_packet_writes_no_store_file_marker_or_session(fleet: SimpleNamespace) -> None:
    store = fleet.store
    # Warm the cache with a read outside the snapshot concern.
    assert is_ok(as_seat(store, "lead-1", "show", {"slug": fleet.o1}))
    before = _store_files(store)
    sessions = _session_names(store)

    result = _packet(store, "impl-a", fleet.o1)

    assert is_ok(result), result
    value = result["value"]
    assert value["schema"] == 2
    assert "token" not in value
    assert "session" not in json.dumps(value)
    assert _store_files(store) == before
    assert _session_names(store) == sessions
    assert _markers(store.parent) == []
    assert not (store / "tasks").exists()


def test_a_stale_packet_claim_refuses_and_launches_nothing(
    fleet: SimpleNamespace,
) -> None:
    store = fleet.store
    _grant(store, "impl-c", "implementer", fleet.o1)
    result = _packet(store, "impl-a", fleet.o1)
    assert is_ok(result), result
    packet = result["value"]
    assert "token" not in json.dumps(packet).lower()

    with as_human():
        first = invoke(
            "bot open",
            {"bot": "impl-c", "task": fleet.o1, "print_env": True},
            store=store,
        )
    assert is_ok(first), first

    with as_human():
        late = invoke(
            "bot open",
            {"bot": "impl-a", "task": fleet.o1, "print_env": True},
            store=store,
        )
    assert refusal(late) == ("CONFLICT", "task_claimed")
    assert late["error"]["details"]["seat"] == "impl-c"
    assert "token" not in json.dumps(late)
    assert _markers(store.parent) == []
    assert len(_session_names(store)) == 1


def test_packet_matches_a_hosted_open_and_lists_path_only_pointers(
    fleet: SimpleNamespace, tmp_path: Path
) -> None:
    store = fleet.store
    with as_human():
        skill = invoke(
            "add",
            {
                "preset": "skill",
                "title": "lean",
                "set": ["version=1", "description=Write the test first"],
            },
            store=store,
        )
    assert is_ok(skill), skill
    edit_roles(store, lambda roles: roles["implementer"].update({"skills": ["lean"]}))
    _grant(store, "impl-h", "implementer", fleet.o1, "hosted")

    with as_human():
        brief = invoke(
            "task brief",
            {"item": fleet.o1, "text": "Secret brief body"},
            store=store,
        )
        memory = invoke(
            "task note",
            {"item": fleet.o1, "title": "Finding", "text": "Secret memory body"},
            store=store,
        )
        handoff = invoke(
            "task handoff",
            {"item": fleet.o1, "text": "Secret handoff body"},
            store=store,
        )
        old = invoke(
            "task handoff",
            {"item": fleet.o1, "text": "Resolved handoff body"},
            store=store,
        )
        reply = invoke(
            "task handoff",
            {
                "item": fleet.o1,
                "text": "Reply body",
                "reply": old["value"]["slug"],
            },
            store=store,
        )
    assert all(is_ok(found) for found in (brief, memory, handoff, old, reply))

    result = as_seat(
        store, "lead-1", "bot packet", {"bot": "impl-h", "task": fleet.o1}
    )

    assert is_ok(result), result
    packet = result["value"]
    assert set(packet) == {
        "schema",
        "bot",
        "role",
        "anchor",
        "task",
        "eligible",
        "workspace",
        "surface",
        "tools",
        "skills",
        "brief",
        "memory",
        "handoffs",
        "context",
        "open",
        "completion",
    }
    assert packet["schema"] == 2
    assert packet["bot"] == "impl-h"
    assert packet["role"] == "implementer"
    assert packet["anchor"] == fleet.o1
    assert packet["task"] == fleet.o1
    assert packet["eligible"] == {
        "reachable": True,
        "terminal": False,
        "claimed": False,
        "assigned_to": "unassigned",
        "actionable": True,
    }
    cwd = str((store / "bots" / "impl-h").resolve())
    assert packet["workspace"] == {
        "mode": "hosted",
        "harness_owned": True,
        "cwd": cwd,
        "marker": {
            "name": ".rail-workspace.json",
            "path": str(Path(cwd) / ".rail-workspace.json"),
        },
    }
    assert packet["surface"] == "agent"
    assert packet["tools"] == sorted(
        {
            "brief",
            "find",
            "map",
            "next",
            "pending",
            "report",
            "show",
            "start",
            "task",
            "task note",
            "task submit",
            "why",
        }
    )
    assert [pin["identity"] for pin in packet["skills"]] == [
        "workspace/skills/lean.md"
    ]
    assert packet["brief"] == brief["value"]["path"]
    assert packet["memory"] == [memory["value"]["path"]]
    assert set(packet["handoffs"]) == {
        handoff["value"]["path"],
        reply["value"]["path"],
    }
    assert old["value"]["path"] not in packet["handoffs"]
    assert packet["context"] == {"path": f"tasks/{fleet.o1}/CONTEXT.md"}
    assert packet["open"] == f"rail bot open impl-h --task {fleet.o1} --print-env"
    assert packet["completion"] == [
        "rail task submit",
        "rail pending",
        f"rail bot close impl-h --task {fleet.o1}",
    ]
    text = json.dumps(packet)
    for body in (
        "Secret brief body",
        "Secret memory body",
        "Secret handoff body",
        "Resolved handoff body",
    ):
        assert body not in text
    assert "token" not in text.lower()
    assert not (store / "tasks" / fleet.o1 / "AGENTS.md").exists()
    assert not (store / "tasks" / fleet.o1 / "CONTEXT.md").exists()

    with as_human():
        opened = invoke(
            "bot open",
            {"bot": "impl-h", "task": fleet.o1, "print_env": True},
            store=store,
        )
    assert is_ok(opened), opened
    assert opened["value"]["seat"] == packet["bot"]
    assert opened["value"]["task"] == packet["task"]
    assert opened["value"]["marker"]["store"] == str(store.resolve())
    assert opened["value"]["marker"]["schema"] == 1
    assert "hosted" in opened["value"]["note"]
    assert "RAIL_SESSION" in opened["value"]["note"]
    assert Path(packet["workspace"]["cwd"]).is_dir()
    assert (Path(packet["workspace"]["cwd"]) / "AGENTS.md").is_file()
    assert (store / "tasks" / fleet.o1 / "CONTEXT.md").is_file()
    assert not (store / "tasks" / fleet.o1 / "AGENTS.md").exists()


def test_packet_reports_a_recorded_external_pointer_and_this_bot_assignment(
    fleet: SimpleNamespace,
) -> None:
    store = fleet.store
    with as_human():
        assigned = invoke(
            "task assign", {"item": fleet.o1, "bot": "impl-a"}, store=store
        )
    assert is_ok(assigned), assigned
    open_test_session(
        store,
        "impl-a",
        role="implementer",
        anchor=fleet.o1,
        task=fleet.o1,
        pointer="D:/work/o1",
        ttl_s=0,
    )

    result = _packet(store, "impl-a", fleet.o1)

    assert is_ok(result), result
    packet = result["value"]
    assert packet["eligible"]["assigned_to"] == "this_bot"
    assert packet["workspace"] == {
        "mode": "external",
        "harness_owned": True,
        "cwd": "D:/work/o1",
        "marker": {
            "name": ".rail-workspace.json",
            "path": str(Path("D:/work/o1") / ".rail-workspace.json"),
        },
    }
