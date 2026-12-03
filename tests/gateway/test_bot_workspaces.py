"""Bot workspaces: scoped reads and writes, grant ordering and task sessions."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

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
from helpers import as_human, approve_picture, open_test_session, refusal

BOT_MAP = {
    "bot-profile": "bots/{bot}/profile.md",
    "bot-memory": "bots/{bot}/journal/{slug}.md",
    "bot-handoff": "bots/{bot}/inbox/{slug}.md",
}
TASK_MAP = {
    "bot-brief": "tasks/{about.slug}/brief.md",
    "bot-memory": "tasks/{about.slug}/memory/{slug}.md",
    "bot-handoff": "tasks/{about.slug}/handoffs/{slug}.md",
}
BOT_PRESETS = {
    "bot-profile": "actor",
    "bot-brief": "note",
    "bot-handoff": "note",
    "bot-memory": "note",
}
PROFILE_FIELDS = [
    "schema=1",
    "budget={max_chars: 12000, max_docs: 20}",
    "skills=[]",
    "budgets={attempts: 2, seconds: 3600, tokens: null, credits: null}",
]


@pytest.fixture
def bot_store(role_store: SimpleNamespace) -> SimpleNamespace:
    """The role store, with the bot presets and both placement maps adopted."""
    store = role_store.store
    pack_path = store / "packs" / "scrum" / "pack.yaml"
    document = yaml.safe_load(pack_path.read_text(encoding="utf-8"))
    for name, primitive in BOT_PRESETS.items():
        document["presets"][name] = {"primitive": primitive, "tags": []}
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


@pytest.fixture
def fleet(bot_store: SimpleNamespace, tmp_path: Path) -> SimpleNamespace:
    """One live bot of each workspace shape, plus the store's master."""
    store = bot_store.store
    grant(store, "impl-a", "implementer", bot_store.o1, "external")
    grant(store, "impl-b", "implementer", bot_store.o2, "external")
    grant(store, "rev-a", "reviewer", bot_store.o1, "external")
    grant(store, "chief", "sprint-lead", bot_store.orders, "none")
    profile(store, "impl-b", tmp_path)
    return bot_store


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


def profile(store: Path, bot: str, tmp_path: Path) -> None:
    body = tmp_path / f"{bot}-prompt.md"
    body.write_text(f"# {bot}\n\nWork the task.\n", encoding="utf-8", newline="\n")
    with as_human():
        added = invoke(
            "add",
            {
                "preset": "bot-profile",
                "title": bot,
                "set": [f"bot={bot}", *PROFILE_FIELDS],
                "body_file": str(body),
                "confirm": f"APPROVE {bot}",
            },
            store=store,
        )
    assert is_ok(added), added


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
    assert is_ok(memory), memory


def _live_seats(store: Path) -> dict[str, Any]:
    index = Index.open(store, load_pack("scrum", store))
    try:
        index.sync()
        return query.live_seats(index)
    finally:
        index.close()
