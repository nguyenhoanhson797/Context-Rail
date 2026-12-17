"""Bot workspaces: scoped reads and writes, grant ordering and task sessions."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from context_rail.core.locate import local_dir
from context_rail.core.result import is_ok
from context_rail.gateway.execution import caller_identity
from context_rail.gateway.gateway import Context, invoke
from context_rail.gateway.handlers.bots import _check_master_order
from context_rail.gateway.identity import Identity
from context_rail.kernel.seats import LiveSeat
from context_rail.model.manifest import load_manifest
from context_rail.model.pack import load_pack
from context_rail.model.roles import master_role
from context_rail.store import query
from context_rail.store.index import Index
from context_rail.store.write import WriteRefused
from helpers import (
    add_dead_end_status,
    as_human,
    approve_picture,
    open_test_session,
    record_result_for_test,
    records_of,
    refusal,
    run_git,
    write_review_notes_for_test,
)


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


def as_seat(
    store: Path,
    seat: str,
    tool: str,
    args: dict[str, Any],
    *,
    task: str | None = None,
    lens: str | None = None,
) -> dict[str, Any]:
    token = open_test_session(store, seat, task=task)
    with caller_identity(None, None, session=token, lens=lens):
        return invoke(tool, args, store=store)


def etag(store: Path, slug: str) -> str:
    with as_human():
        shown = invoke("show", {"slug": slug}, store=store)
    assert is_ok(shown), shown
    return shown["value"]["doc"]["etag"]


def add_bot_note(
    store: Path,
    seat: str,
    preset: str,
    title: str,
    *,
    bot: str | None = None,
    about: str | None = None,
) -> dict[str, Any]:
    args: dict[str, Any] = {"preset": preset, "title": title}
    if bot is not None:
        args["set"] = [f"bot={bot}"]
    if about is not None:
        args["rel"] = [f"about={about}"]
    return as_seat(store, seat, "add", args)


def test_a_bot_writes_its_own_journal_but_not_a_peers(
    fleet: SimpleNamespace,
) -> None:
    mine = add_bot_note(fleet.store, "impl-a", "bot-memory", "Lesson", bot="impl-a")

    assert is_ok(mine), mine
    assert mine["value"]["path"] == (
        f"bots/impl-a/journal/{mine['value']['slug']}.md"
    )
    refused = add_bot_note(fleet.store, "impl-a", "bot-memory", "Stolen", bot="impl-b")
    assert refusal(refused) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert refused["error"]["details"]["bot"] == "impl-b"


def test_a_bot_cannot_move_its_journal_into_a_peers_folder(
    fleet: SimpleNamespace,
) -> None:
    journal = add_bot_note(fleet.store, "impl-a", "bot-memory", "Lesson", bot="impl-a")
    assert is_ok(journal), journal
    moved = as_seat(
        fleet.store,
        "impl-a",
        "update",
        {
            "slug": journal["value"]["slug"],
            "expect": journal["value"]["etag"],
            "set": ["bot=impl-b"],
        },
    )

    assert refusal(moved) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert moved["error"]["details"]["bot"] == "impl-b"


def test_a_none_bot_writes_no_journal_or_inbox(fleet: SimpleNamespace) -> None:
    journal = add_bot_note(fleet.store, "chief", "bot-memory", "Lesson", bot="chief")
    inbox = add_bot_note(fleet.store, "chief", "bot-handoff", "Note", bot="chief")

    assert refusal(journal) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert refusal(inbox) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert journal["error"]["details"]["mode"] == "none"


def test_a_read_ceiling_bot_writes_no_journal(fleet: SimpleNamespace) -> None:
    refused = add_bot_note(fleet.store, "rev-a", "bot-memory", "Lesson", bot="rev-a")

    assert refusal(refused) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert refused["error"]["details"]["workspace"] == "read"


def test_the_master_writes_an_inbox_but_never_a_journal_or_dead_inbox(
    fleet: SimpleNamespace,
) -> None:
    inbox = add_bot_note(fleet.store, "lead-1", "bot-handoff", "Task", bot="impl-a")
    journal = add_bot_note(fleet.store, "lead-1", "bot-memory", "Lesson", bot="impl-a")
    no_inbox = add_bot_note(fleet.store, "lead-1", "bot-handoff", "Note", bot="chief")
    dead = add_bot_note(fleet.store, "lead-1", "bot-handoff", "Note", bot="ghost")

    assert is_ok(inbox), inbox
    assert inbox["value"]["path"].startswith("bots/impl-a/inbox/")
    assert refusal(journal) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert refusal(no_inbox) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert no_inbox["error"]["details"]["bot"] == "chief"
    assert refusal(dead) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert dead["error"]["details"]["bot"] == "ghost"


def test_task_memory_follows_the_task_reach_and_the_grant_mode(
    fleet: SimpleNamespace,
) -> None:
    memory = add_bot_note(
        fleet.store, "impl-a", "bot-memory", "Finding", about=fleet.o1
    )
    outside = add_bot_note(
        fleet.store, "impl-a", "bot-memory", "Elsewhere", about=fleet.o2
    )
    none_mode = add_bot_note(
        fleet.store, "chief", "bot-memory", "Finding", about=fleet.o1
    )
    read_mode = add_bot_note(
        fleet.store, "rev-a", "bot-memory", "Finding", about=fleet.o1
    )
    master = add_bot_note(
        fleet.store, "lead-1", "bot-memory", "Finding", about=fleet.o1
    )

    assert is_ok(memory), memory
    assert memory["value"]["path"] == (
        f"tasks/{fleet.o1}/memory/{memory['value']['slug']}.md"
    )
    assert refusal(outside) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert outside["error"]["details"]["task"] == fleet.o2
    assert refusal(none_mode) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert none_mode["error"]["details"]["mode"] == "none"
    assert refusal(read_mode) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert refusal(master) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert master["error"]["details"]["task"] == fleet.o1


def test_a_task_brief_belongs_to_the_master_or_the_human(
    fleet: SimpleNamespace,
) -> None:
    worker = add_bot_note(fleet.store, "impl-a", "bot-brief", "Brief", about=fleet.o1)
    master = add_bot_note(fleet.store, "lead-1", "bot-brief", "Brief", about=fleet.o1)
    with as_human():
        human = invoke(
            "add",
            {
                "preset": "bot-brief",
                "title": "Brief",
                "rel": [f"about={fleet.o2}"],
            },
            store=fleet.store,
        )

    assert refusal(worker) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert is_ok(master), master
    assert master["value"]["path"] == f"tasks/{fleet.o1}/brief.md"
    assert is_ok(human), human
    assert human["value"]["path"] == f"tasks/{fleet.o2}/brief.md"


def test_task_handoffs_follow_the_worker_rule(fleet: SimpleNamespace) -> None:
    worker = add_bot_note(
        fleet.store, "impl-a", "bot-handoff", "Reply", about=fleet.o1
    )
    peer = add_bot_note(
        fleet.store, "impl-b", "bot-handoff", "Reply", about=fleet.o1
    )
    master = add_bot_note(
        fleet.store, "lead-1", "bot-handoff", "Order", about=fleet.o1
    )

    assert is_ok(worker), worker
    assert worker["value"]["path"].startswith(f"tasks/{fleet.o1}/handoffs/")
    assert refusal(peer) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert peer["error"]["details"]["task"] == fleet.o1
    assert is_ok(master), master


def test_reads_follow_the_bot_folder_and_the_task_reach(
    fleet: SimpleNamespace,
) -> None:
    journal = add_bot_note(fleet.store, "impl-a", "bot-memory", "Lesson", bot="impl-a")
    memory = add_bot_note(
        fleet.store, "impl-a", "bot-memory", "Finding", about=fleet.o1
    )
    assert is_ok(journal) and is_ok(memory), (journal, memory)
    journal_slug = journal["value"]["slug"]
    memory_slug = memory["value"]["slug"]

    own = as_seat(fleet.store, "impl-a", "show", {"slug": journal_slug})
    peer_journal = as_seat(fleet.store, "impl-b", "show", {"slug": journal_slug})
    own_task = as_seat(fleet.store, "impl-a", "show", {"slug": memory_slug})
    peer_task = as_seat(fleet.store, "impl-b", "show", {"slug": memory_slug})
    none_task = as_seat(fleet.store, "chief", "show", {"slug": memory_slug})
    master_journal = as_seat(fleet.store, "lead-1", "show", {"slug": journal_slug})
    master_task = as_seat(fleet.store, "lead-1", "show", {"slug": memory_slug})

    assert is_ok(own), own
    assert refusal(peer_journal) == ("PERMISSION_DENIED", "read_out_of_reach")
    assert peer_journal["error"]["details"]["bot"] == "impl-a"
    assert is_ok(own_task), own_task
    assert refusal(peer_task) == ("PERMISSION_DENIED", "read_out_of_reach")
    assert peer_task["error"]["details"]["task"] == fleet.o1
    assert is_ok(none_task), none_task
    assert is_ok(master_journal), master_journal
    assert is_ok(master_task), master_task


def test_a_peer_list_omits_the_other_bots_documents(fleet: SimpleNamespace) -> None:
    journal = add_bot_note(fleet.store, "impl-a", "bot-memory", "Lesson", bot="impl-a")
    memory = add_bot_note(
        fleet.store, "impl-a", "bot-memory", "Finding", about=fleet.o1
    )
    assert is_ok(journal) and is_ok(memory), (journal, memory)

    listed = as_seat(fleet.store, "impl-b", "find", {"preset": "bot-memory"})
    master = as_seat(fleet.store, "lead-1", "find", {"preset": "bot-memory"})

    assert is_ok(listed), listed
    assert listed["value"]["items"] == []
    assert listed["value"]["omitted_outside_reach"] == 2
    assert is_ok(master), master
    assert master["value"]["omitted_outside_reach"] == 0
    assert {item["slug"] for item in master["value"]["items"]} >= {
        journal["value"]["slug"],
        memory["value"]["slug"],
    }


def test_a_lens_cannot_write_a_bot_document(fleet: SimpleNamespace) -> None:
    refused = as_seat(
        fleet.store,
        "lead-1",
        "add",
        {"preset": "bot-memory", "title": "Lens", "set": ["bot=impl-a"]},
        lens="impl-a",
    )

    assert refusal(refused) == ("PERMISSION_DENIED", "lens_read_only")


def test_a_scoped_preset_needs_exactly_one_scope_signal(
    fleet: SimpleNamespace,
) -> None:
    bare = add_bot_note(fleet.store, "impl-a", "bot-memory", "Bare")
    torn = as_seat(
        fleet.store,
        "impl-a",
        "add",
        {
            "preset": "bot-memory",
            "title": "Torn",
            "set": ["bot=impl-a"],
            "rel": [f"about={fleet.o1}"],
        },
    )

    assert refusal(bare) == ("VALIDATION_FAILED", "placement_unresolved")
    assert refusal(torn) == ("CONFLICT", "placement_ambiguous")


def test_assignment_checks_the_target_bots_write_reach(fleet: SimpleNamespace) -> None:
    with as_human():
        outside = invoke(
            "link",
            {
                "src": fleet.o1,
                "rel": "owned_by",
                "dst": "impl-b",
                "expect": etag(fleet.store, fleet.o1),
            },
            store=fleet.store,
        )
        inside = invoke(
            "link",
            {
                "src": fleet.o2,
                "rel": "owned_by",
                "dst": "impl-b",
                "expect": etag(fleet.store, fleet.o2),
            },
            store=fleet.store,
        )

    assert refusal(outside) == ("PERMISSION_DENIED", "assignment_out_of_reach")
    assert outside["error"]["details"]["bot"] == "impl-b"
    assert is_ok(inside), inside


def test_a_bot_open_task_refuses_out_of_reach_and_a_second_claim(
    fleet: SimpleNamespace,
) -> None:
    with as_human():
        unknown = invoke(
            "bot open", {"bot": "impl-a", "task": "ghost"}, store=fleet.store
        )
        outside = invoke(
            "bot open", {"bot": "impl-b", "task": fleet.o1}, store=fleet.store
        )
        first = invoke(
            "bot open", {"bot": "impl-a", "task": fleet.o1}, store=fleet.store
        )
        second = invoke(
            "bot open", {"bot": "impl-a", "task": fleet.o1}, store=fleet.store
        )

    assert refusal(unknown) == ("NOT_FOUND", "task_unknown")
    assert refusal(outside) == ("PERMISSION_DENIED", "task_out_of_reach")
    assert is_ok(first), first
    assert refusal(second) == ("CONFLICT", "task_claimed")
    assert second["error"]["details"]["seat"] == "impl-a"

    with as_human():
        closed = invoke("bot close", {"bot": "impl-a"}, store=fleet.store)
        successor = invoke(
            "bot open", {"bot": "impl-a", "task": fleet.o1}, store=fleet.store
        )
    assert is_ok(closed), closed
    assert is_ok(successor), successor


def _store_files(store: Path) -> dict[str, bytes]:
    return {
        path.relative_to(store).as_posix(): path.read_bytes()
        for path in store.rglob("*")
        if path.is_file() and ".rail-local" not in path.relative_to(store).parts
    }


def _task_sessions(store: Path, task: str) -> list[dict[str, Any]]:
    folder = local_dir(store) / "sessions"
    if not folder.is_dir():
        return []
    found: list[dict[str, Any]] = []
    for path in sorted(folder.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("task") == task:
            found.append(payload)
    return found


def test_today_lists_an_eligible_unclaimed_task_and_open_claims_it(
    fleet: SimpleNamespace,
) -> None:
    store = fleet.store
    listed = as_seat(store, "impl-a", "today", {})

    assert is_ok(listed), listed
    tasks = listed["value"]["tasks"]
    assert [task["slug"] for task in tasks] == [fleet.o1]
    entry = tasks[0]
    assert entry["status"] == "todo"
    assert entry["state"] == "new"
    assert entry["stale"] is False
    assert entry["spawn"] == f"rail bot open impl-a --task {fleet.o1} --print-env"
    for absent in ("brief", "memory", "handoffs", "lease", "heartbeat", "expires"):
        assert absent not in entry, absent

    before = _store_files(store)
    with as_human():
        opened = invoke(
            "bot open",
            {"bot": "impl-a", "task": fleet.o1, "print_env": True},
            store=store,
        )
    assert is_ok(opened), opened
    assert _store_files(store) == before
    assert _task_sessions(store, fleet.o1)[0]["seat"] == "impl-a"
    assert set(opened["value"]["marker"]) == {"schema", "store", "session"}


def test_two_bots_cannot_hold_one_task_while_one_bot_holds_two(
    fleet: SimpleNamespace,
) -> None:
    store = fleet.store
    grant(store, "impl-c", "implementer", fleet.o1, "external")
    with as_human():
        extra = invoke(
            "add",
            {
                "preset": "story",
                "title": "Extra",
                "rel": [f"part_of={fleet.o1}"],
            },
            store=store,
        )
    assert is_ok(extra), extra
    extra_slug = extra["value"]["slug"]

    with as_human():
        first = invoke(
            "bot open",
            {"bot": "impl-a", "task": fleet.o1, "print_env": True},
            store=store,
        )
        stolen = invoke(
            "bot open", {"bot": "impl-c", "task": fleet.o1}, store=store
        )
        second = invoke(
            "bot open", {"bot": "impl-a", "task": extra_slug}, store=store
        )
    assert is_ok(first), first
    assert refusal(stolen) == ("CONFLICT", "task_claimed")
    assert stolen["error"]["details"]["seat"] == "impl-a"
    assert is_ok(second), second
    assert len(_task_sessions(store, fleet.o1)) == 1
    assert len(_task_sessions(store, extra_slug)) == 1
    payloads = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((local_dir(store) / "sessions").glob("*.json"))
    ]
    assert set(payloads[0]) == {
        "id",
        "seat",
        "role",
        "anchor",
        "profile",
        "granted_by",
        "created",
        "expires",
        "task",
        "pointer",
    }
    assert not any(
        word in key
        for payload in payloads
        for key in payload
        for word in ("lease", "heartbeat", "renew")
    )

    with as_human():
        closed = invoke(
            "bot close", {"bot": "impl-a", "task": fleet.o1}, store=store
        )
        successor = invoke(
            "bot open", {"bot": "impl-c", "task": fleet.o1}, store=store
        )
    assert is_ok(closed), closed
    assert is_ok(successor), successor
    with as_human():
        revoked = invoke("bot revoke", {"bot": "impl-c"}, store=store)
    assert is_ok(revoked), revoked
    assert revoked["value"]["closed"] >= 1
    assert _task_sessions(store, fleet.o1) == []
    grant(store, "impl-d", "implementer", fleet.o1, "external")
    with as_human():
        freed = invoke("bot open", {"bot": "impl-d", "task": fleet.o1}, store=store)
    assert is_ok(freed), freed
    assert _task_sessions(store, fleet.o1)[0]["seat"] == "impl-d"


def test_self_claim_refuses_a_terminal_task(fleet: SimpleNamespace) -> None:
    store = fleet.store
    with as_human():
        moved = invoke(
            "move",
            {"slug": fleet.o1, "status": "dropped", "expect": etag(store, fleet.o1)},
            store=store,
        )
    assert is_ok(moved), moved

    with as_human():
        refused = invoke("bot open", {"bot": "impl-a", "task": fleet.o1}, store=store)

    assert refusal(refused) == ("INVALID_STATE", "task_terminal")
    assert refused["error"]["details"]["category"] == "dropped"
    assert _task_sessions(store, fleet.o1) == []


def test_self_claim_refuses_a_task_assigned_to_another_bot(
    fleet: SimpleNamespace,
) -> None:
    store = fleet.store
    grant(store, "impl-c", "implementer", fleet.o1, "external")
    with as_human():
        assigned = invoke(
            "task assign", {"item": fleet.o1, "bot": "impl-c"}, store=store
        )
    assert is_ok(assigned), assigned

    with as_human():
        refused = invoke("bot open", {"bot": "impl-a", "task": fleet.o1}, store=store)

    assert refusal(refused) == ("PERMISSION_DENIED", "task_assigned_other")
    assert refused["error"]["details"]["owner"] == "impl-c"
    assert _task_sessions(store, fleet.o1) == []


def test_self_claim_refuses_a_task_the_role_cannot_act_on(
    fleet: SimpleNamespace,
) -> None:
    store = fleet.store
    status = add_dead_end_status(store)
    with as_human():
        moved = invoke(
            "move",
            {"slug": fleet.o1, "status": status, "expect": etag(store, fleet.o1)},
            store=store,
        )
    assert is_ok(moved), moved

    with as_human():
        refused = invoke("bot open", {"bot": "impl-a", "task": fleet.o1}, store=store)

    assert refusal(refused) == ("PERMISSION_DENIED", "task_not_actionable")
    assert refused["error"]["details"] == {
        "reason": "task_not_actionable",
        "task": fleet.o1,
        "bot": "impl-a",
        "role": "implementer",
        "status": status,
    }
    assert _task_sessions(store, fleet.o1) == []


def test_a_task_session_does_not_widen_the_bots_reach(fleet: SimpleNamespace) -> None:
    token = open_test_session(fleet.store, "impl-b", task=fleet.o1)
    with caller_identity(None, None, session=token):
        refused = invoke(
            "add",
            {
                "preset": "bot-memory",
                "title": "Crossover",
                "rel": [f"about={fleet.o1}"],
            },
            store=fleet.store,
        )

    assert refusal(refused) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert refused["error"]["details"]["task"] == fleet.o1


def test_grant_modes_are_checked_against_the_roles_ceiling(
    fleet: SimpleNamespace,
) -> None:
    with as_human():
        refused = invoke(
            "bot grant",
            {
                "bot": "second-lead",
                "role": "lead",
                "anchor": "project",
                "workspace": "external",
            },
            store=fleet.store,
        )
    assert refusal(refused) == ("VALIDATION_FAILED", "workspace_not_in_ceiling")

    hosted = grant(fleet.store, "impl-c", "implementer", fleet.o2, "hosted")
    assert hosted["workspace"] == "hosted"
    assert _live_seats(fleet.store)["impl-c"].workspace == "hosted"
    journal = add_bot_note(fleet.store, "impl-c", "bot-memory", "Lesson", bot="impl-c")
    assert is_ok(journal), journal


def test_a_bot_cannot_grant_before_a_live_master(fleet: SimpleNamespace) -> None:
    manifest = load_manifest(fleet.store)
    pack = load_pack(manifest.pack, fleet.store)
    context = Context(
        store=fleet.store, manifest=manifest, pack=pack, actor="lead-2"
    )
    master = master_role(pack.operating.roles)
    assert master is not None
    identity = Identity(
        kind="seat",
        name="lead-2",
        role=master,
        seat=LiveSeat(
            "lead-2", master.name, "project", None, "human", "2026-12-01T00:00:00Z"
        ),
    )

    with pytest.raises(WriteRefused) as caught:
        _check_master_order(context, identity, {})

    assert caught.value.details["reason"] == "master_required"


def test_the_human_writes_any_workspace_document(fleet: SimpleNamespace) -> None:
    with as_human():
        journal = invoke(
            "add",
            {"preset": "bot-memory", "title": "Lesson", "set": ["bot=impl-a"]},
            store=fleet.store,
        )
        memory = invoke(
            "add",
            {
                "preset": "bot-memory",
                "title": "Finding",
                "rel": [f"about={fleet.o1}"],
            },
            store=fleet.store,
        )

    assert is_ok(journal), journal
    assert journal["value"]["path"] == (
        f"bots/impl-a/journal/{journal['value']['slug']}.md"
    )
    assert is_ok(memory), memory
    assert memory["value"]["path"] == (
        f"tasks/{fleet.o1}/memory/{memory['value']['slug']}.md"
    )


def _live_seats(store: Path) -> dict[str, Any]:
    index = Index.open(store, load_pack("scrum", store))
    try:
        index.sync()
        return query.live_seats(index)
    finally:
        index.close()


def test_a_grant_seeds_the_profile_actor_in_every_mode(
    bot_store: SimpleNamespace,
) -> None:
    store = bot_store.store
    grant(store, "p-none", "implementer", bot_store.o1)
    grant(store, "p-ext", "implementer", bot_store.o1, "external")

    for bot in ("p-none", "p-ext"):
        assert (store / "bots" / bot / "profile.md").is_file()
        with as_human():
            shown = invoke("show", {"slug": bot}, store=store)
        assert is_ok(shown), shown
        doc = shown["value"]["doc"]
        assert doc["preset"] == "bot-profile"
        assert doc["fields"]["bot"] == bot
        assert doc["fields"]["version"] == 1
        assert doc["fields"]["skills"] == []
        assert doc["fields"]["budget"] == {"max_chars": 16000, "max_docs": 20}


def test_a_grant_profile_carries_role_skills_only_with_a_workspace(
    bot_store: SimpleNamespace,
) -> None:
    store = bot_store.store
    with as_human():
        added = invoke(
            "add",
            {
                "preset": "skill",
                "title": "lean",
                "set": ["version=1", "description=Write the test first"],
            },
            store=store,
        )
    assert is_ok(added), added
    pack_path = store / "packs" / "scrum" / "pack.yaml"
    document = yaml.safe_load(pack_path.read_text(encoding="utf-8"))
    document["operating"]["roles"]["implementer"]["skills"] = ["lean"]
    pack_path.write_text(
        yaml.safe_dump(document, sort_keys=False), encoding="utf-8", newline="\n"
    )
    with as_human():
        approved = approve_picture(store, actor=None)
    assert is_ok(approved), approved

    grant(store, "k-none", "implementer", bot_store.o1)
    grant(store, "k-ext", "implementer", bot_store.o1, "external")

    for bot, skills in (("k-none", []), ("k-ext", ["workspace/skills/lean.md"])):
        with as_human():
            shown = invoke("show", {"slug": bot}, store=store)
        assert is_ok(shown), shown
        assert shown["value"]["doc"]["fields"]["skills"] == skills


def test_a_second_grant_keeps_an_existing_profile(
    fleet: SimpleNamespace, tmp_path: Path
) -> None:
    store = fleet.store
    body = tmp_path / "profile.md"
    body.write_text("# My own prompt\n", encoding="utf-8", newline="\n")
    with as_human():
        shown = invoke("show", {"slug": "impl-a"}, store=store)
        updated = invoke(
            "update",
            {
                "slug": "impl-a",
                "expect": shown["value"]["doc"]["etag"],
                "body_file": str(body),
            },
            store=store,
        )
    assert is_ok(updated), updated

    with as_human():
        revoked = invoke("bot revoke", {"bot": "impl-a"}, store=store)
        regranted = invoke(
            "bot grant",
            {
                "bot": "impl-a",
                "role": "implementer",
                "anchor": fleet.o1,
                "workspace": "external",
            },
            store=store,
        )
    assert is_ok(revoked), revoked
    assert is_ok(regranted), regranted
    text = (store / "bots" / "impl-a" / "profile.md").read_text(encoding="utf-8")
    assert "My own prompt" in text


def test_a_pack_without_bot_profile_refuses_a_grant(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    pack_path = store / "packs" / "scrum" / "pack.yaml"
    document = yaml.safe_load(pack_path.read_text(encoding="utf-8"))
    for name in ("bot-profile", "bot-brief", "bot-handoff", "bot-memory"):
        document["presets"].pop(name, None)
    pack_path.write_text(
        yaml.safe_dump(document, sort_keys=False), encoding="utf-8", newline="\n"
    )
    manifest_path = store / "rail.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    manifest.pop("bot", None)
    manifest.pop("task", None)
    manifest_path.write_text(
        yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8", newline="\n"
    )
    with as_human():
        approved = approve_picture(store, actor=None)
        refused = invoke(
            "bot grant",
            {"bot": "no-profile", "role": "implementer", "anchor": role_store.o1},
            store=store,
        )

    assert is_ok(approved), approved
    assert refusal(refused) == ("VALIDATION_FAILED", "bot_presets_missing")


def test_open_records_the_pointer_and_prints_the_marker(
    fleet: SimpleNamespace,
) -> None:
    store = fleet.store
    pointer = "D:/work/o1"
    with as_human():
        opened = invoke(
            "bot open",
            {
                "bot": "impl-a",
                "task": fleet.o1,
                "workspace_path": pointer,
                "print_env": True,
            },
            store=store,
        )
    assert is_ok(opened), opened
    value = opened["value"]
    assert value["marker"] == {
        "schema": 1,
        "store": str(store.resolve()),
        "session": value["token"],
    }
    assert (store / "tasks" / fleet.o1).is_dir()

    with caller_identity(None, None, session=value["token"]):
        who = invoke("bot whoami", {}, store=store)
    assert is_ok(who), who
    identity = who["value"]
    assert identity["bot"] == "impl-a"
    assert identity["task"] == fleet.o1
    assert identity["workspace"] == "external"
    assert identity["pointer"] == pointer
    assert identity["store"] == str(store.resolve())
    assert identity["expires"] is not None


def test_a_none_bot_has_no_pointer_or_task_folder(fleet: SimpleNamespace) -> None:
    store = fleet.store
    with as_human():
        pointer = invoke(
            "bot open",
            {"bot": "chief", "task": fleet.o1, "workspace_path": "D:/work/o1"},
            store=store,
        )
        no_task = invoke(
            "bot open",
            {"bot": "impl-a", "workspace_path": "D:/work/o1"},
            store=store,
        )
        opened = invoke("bot open", {"bot": "chief", "task": fleet.o1}, store=store)

    assert refusal(pointer) == ("VALIDATION_FAILED", "workspace_pointer_unavailable")
    assert refusal(no_task) == ("VALIDATION_FAILED", "workspace_pointer_needs_task")
    assert is_ok(opened), opened
    assert not (store / "tasks" / fleet.o1).exists()


def test_journal_sugar_is_own_bot_only_and_write_workspace_only(
    fleet: SimpleNamespace,
) -> None:
    store = fleet.store
    written = as_seat(
        store,
        "impl-a",
        "bot journal add",
        {"title": "Lesson", "text": "Be careful"},
    )
    assert is_ok(written), written
    slug = written["value"]["slug"]
    assert written["value"]["path"] == f"bots/impl-a/journal/{slug}.md"

    shown = as_seat(store, "impl-a", "bot journal show", {"slug": slug})
    assert is_ok(shown), shown
    assert "Be careful" in shown["value"]["body"]
    listed = as_seat(store, "impl-a", "bot journal show", {})
    assert is_ok(listed), listed
    assert [item["slug"] for item in listed["value"]["items"]] == [slug]

    peer = as_seat(store, "impl-b", "bot journal show", {"slug": slug})
    assert refusal(peer) == ("NOT_FOUND", "journal_unknown")
    none = as_seat(store, "chief", "bot journal add", {"title": "Lesson", "text": "x"})
    assert refusal(none) == ("PERMISSION_DENIED", "write_out_of_reach")
    read_role = as_seat(
        store, "rev-a", "bot journal add", {"title": "Lesson", "text": "x"}
    )
    assert refusal(read_role) == ("PERMISSION_DENIED", "write_out_of_reach")
    with as_human():
        human = invoke(
            "bot journal add", {"title": "Lesson", "text": "x"}, store=store
        )
    assert refusal(human) == ("PERMISSION_DENIED", "journal_bot_only")


def test_handoff_sugar_writes_and_answers_an_open_handoff(
    fleet: SimpleNamespace,
) -> None:
    store = fleet.store
    first = as_seat(
        store, "lead-1", "bot handoff", {"bot": "impl-a", "text": "Fix the bug"}
    )
    assert is_ok(first), first
    slug = first["value"]["slug"]
    assert first["value"]["path"] == f"bots/impl-a/inbox/{slug}.md"
    seen = as_seat(store, "impl-a", "show", {"slug": slug})
    assert is_ok(seen), seen

    reply = as_seat(
        store,
        "lead-1",
        "bot handoff",
        {"bot": "impl-a", "text": "Thanks", "reply": slug},
    )
    assert is_ok(reply), reply
    with as_human():
        shown = invoke("show", {"slug": reply["value"]["slug"]}, store=store)
    assert shown["value"]["out"]["resolves"] == [slug]

    again = as_seat(
        store,
        "lead-1",
        "bot handoff",
        {"bot": "impl-a", "text": "Again", "reply": slug},
    )
    assert refusal(again) == ("CONFLICT", "handoff_already_resolved")
    unknown = as_seat(
        store,
        "lead-1",
        "bot handoff",
        {"bot": "impl-a", "text": "Ghost", "reply": "ghost"},
    )
    assert refusal(unknown) == ("NOT_FOUND", "reply_unknown")


def test_handoff_refuses_none_dead_and_non_master(fleet: SimpleNamespace) -> None:
    store = fleet.store
    none = as_seat(store, "lead-1", "bot handoff", {"bot": "chief", "text": "x"})
    dead = as_seat(store, "lead-1", "bot handoff", {"bot": "ghost", "text": "x"})
    peer = as_seat(store, "impl-b", "bot handoff", {"bot": "impl-a", "text": "x"})
    own_inbox = as_seat(store, "impl-a", "bot handoff", {"bot": "impl-a", "text": "x"})
    with as_human():
        dead_human = invoke("bot handoff", {"bot": "ghost", "text": "x"}, store=store)

    assert refusal(none) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert refusal(dead) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert refusal(peer) == ("PERMISSION_DENIED", "write_out_of_reach")
    assert refusal(own_inbox) == ("PERMISSION_DENIED", "handoff_denied")
    assert refusal(dead_human) == ("NOT_FOUND", "seat_unknown")


def test_bot_show_lists_assigned_items_and_live_task_sessions(
    fleet: SimpleNamespace,
) -> None:
    store = fleet.store
    with as_human():
        assigned = invoke(
            "link",
            {
                "src": fleet.o1,
                "rel": "owned_by",
                "dst": "impl-a",
                "expect": etag(store, fleet.o1),
            },
            store=store,
        )
        opened = invoke("bot open", {"bot": "impl-a", "task": fleet.o1}, store=store)
        card = invoke("bot show", {"bot": "impl-a"}, store=store)

    assert is_ok(assigned), assigned
    assert is_ok(opened), opened
    assert is_ok(card), card
    assert [item["slug"] for item in card["value"]["items"]] == [fleet.o1]
    assert [task["task"] for task in card["value"]["tasks"]] == [fleet.o1]


def test_close_task_ends_one_task_session_only(fleet: SimpleNamespace) -> None:
    store = fleet.store
    with as_human():
        extra = invoke(
            "add",
            {
                "preset": "story",
                "title": "Extra",
                "rel": [f"part_of={fleet.o1}"],
            },
            store=store,
        )
    assert is_ok(extra), extra
    extra_slug = extra["value"]["slug"]
    with as_human():
        first = invoke("bot open", {"bot": "impl-a", "task": fleet.o1}, store=store)
        second = invoke("bot open", {"bot": "impl-a", "task": extra_slug}, store=store)
    assert is_ok(first), first
    assert is_ok(second), second

    peer = as_seat(store, "impl-b", "bot close", {"bot": "impl-a", "task": fleet.o1})
    assert refusal(peer) == ("PERMISSION_DENIED", "close_denied")
    with as_human():
        closed = invoke("bot close", {"bot": "impl-a", "task": fleet.o1}, store=store)
    assert is_ok(closed), closed
    assert closed["value"]["closed"] == 1
    with as_human():
        card = invoke("bot show", {"bot": "impl-a"}, store=store)
    assert [task["task"] for task in card["value"]["tasks"]] == [extra_slug]

    own = as_seat(store, "impl-a", "bot close", {"bot": "impl-a", "task": extra_slug})
    assert is_ok(own), own
    with as_human():
        reopened = invoke("bot open", {"bot": "impl-a", "task": fleet.o1}, store=store)
    assert is_ok(reopened), reopened


def test_a_task_session_records_the_bot_and_pointer(
    fleet: SimpleNamespace, tmp_path: Path
) -> None:
    store = fleet.store
    run_git(store.parent, "init", "-b", "main")
    run_git(store.parent, "add", "-A")
    run_git(store.parent, "commit", "-m", "picture")
    with as_human():
        opened = invoke(
            "bot open",
            {
                "bot": "impl-a",
                "task": fleet.o1,
                "workspace_path": "D:/work/o1",
                "print_env": True,
            },
            store=store,
        )
    assert is_ok(opened), opened
    token = opened["value"]["token"]

    (store.parent / "src").mkdir(exist_ok=True)
    (store.parent / "src" / "app.py").write_text(
        "VALUE = 2\n", encoding="utf-8", newline="\n"
    )
    run_git(store.parent, "add", "src/app.py")
    run_git(store.parent, "commit", "-m", "change")
    tip = run_git(store.parent, "rev-parse", "HEAD").stdout.strip()

    with caller_identity(None, None, session=token):
        candidate = invoke(
            "candidate",
            {"item": fleet.o1, "commit": tip, "model": "model-a"},
            store=store,
        )
    assert is_ok(candidate), candidate
    [candidate_record] = records_of(store, "candidate.recorded")
    assert candidate_record["data"]["seat"] == "impl-a"
    assert candidate_record["data"]["pointer"] == "D:/work/o1"

    record_result_for_test(
        store, fleet.o1, session=token, commit=tip, model="model-a"
    )
    [result_record] = records_of(store, "result.recorded")
    assert result_record["data"]["seat"] == "impl-a"
    assert result_record["data"]["pointer"] == "D:/work/o1"

    notes = write_review_notes_for_test(store, fleet.o1, tmp_path.parent)
    token = open_test_session(store, "rev-a", task=fleet.o1, pointer="D:/work/o1")
    with caller_identity(None, None, session=token):
        review = invoke(
            "review",
            {
                "item": fleet.o1,
                "verdict": "approve",
                "commit": tip,
                "notes_file": str(notes),
                "model": "model-b",
            },
            store=store,
        )
    assert is_ok(review), review
    [review_record] = records_of(store, "review.verdict")
    assert review_record["data"]["reviewer_seat"] == "rev-a"
    assert review_record["data"]["pointer"] == "D:/work/o1"


def test_journal_replay_and_grant_replay_and_unknown_bot(fleet: SimpleNamespace) -> None:
    store = fleet.store
    first = as_seat(
        store,
        "impl-a",
        "bot journal add",
        {"title": "Lesson", "text": "one", "key": "journal-key"},
    )
    again = as_seat(
        store,
        "impl-a",
        "bot journal add",
        {"title": "Lesson", "text": "one", "key": "journal-key"},
    )
    assert is_ok(first), first
    assert is_ok(again), again
    assert again["value"]["path"] == first["value"]["path"]

    with as_human():
        listed = invoke("find", {"preset": "bot-memory"}, store=store)
        one = invoke(
            "bot grant",
            {
                "bot": "impl-x",
                "role": "implementer",
                "anchor": fleet.o1,
                "workspace": "external",
                "key": "grant-key",
            },
            store=store,
        )
        two = invoke(
            "bot grant",
            {
                "bot": "impl-x",
                "role": "implementer",
                "anchor": fleet.o1,
                "workspace": "external",
                "key": "grant-key",
            },
            store=store,
        )
        unknown = invoke("bot show", {"bot": "ghost"}, store=store)

    assert len(listed["value"]["items"]) == 1
    assert is_ok(one), one
    assert is_ok(two), two
    assert two["value"].get("replayed") is True
    assert refusal(unknown) == ("NOT_FOUND", "seat_unknown")
