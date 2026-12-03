"""Rendered hosted workspaces: managed AGENTS.md and skill copies."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yaml

from context_rail.core.result import is_ok
from context_rail.gateway.execution import caller_identity
from context_rail.gateway.gateway import invoke
from helpers import as_human, approve_picture, open_test_session, refusal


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


def open_bot(store: Path, bot: str, task: str) -> dict[str, Any]:
    with as_human():
        result = invoke(
            "bot open",
            {"bot": bot, "task": task, "print_env": True},
            store=store,
        )
    assert is_ok(result), result
    return result["value"]


def add_skill(store: Path, name: str, description: str, body: str) -> str:
    body_file = store.parent / f"{name}-body.md"
    body_file.write_text(body, encoding="utf-8", newline="\n")
    with as_human():
        result = invoke(
            "add",
            {
                "preset": "skill",
                "title": name,
                "set": ["version=1", f"description={description}"],
                "body_file": str(body_file),
            },
            store=store,
        )
    assert is_ok(result), result
    return result["value"]["slug"]


def set_role_skills(store: Path, mapping: dict[str, list[str]]) -> None:
    path = store / "packs" / "scrum" / "pack.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    for role, skills in mapping.items():
        document["operating"]["roles"][role]["skills"] = skills
    path.write_text(
        yaml.safe_dump(document, sort_keys=False), encoding="utf-8", newline="\n"
    )
    with as_human():
        approved = approve_picture(store, actor=None)
    assert is_ok(approved), approved


def skill_etag(store: Path, slug: str) -> str:
    with as_human():
        shown = invoke("show", {"slug": slug}, store=store)
    assert is_ok(shown), shown
    return shown["value"]["doc"]["etag"]


def update_skill(store: Path, slug: str, body: str) -> None:
    etag = skill_etag(store, slug)
    body_file = store.parent / f"{slug}-update.md"
    body_file.write_text(body, encoding="utf-8", newline="\n")
    with as_human():
        updated = invoke(
            "update",
            {"slug": slug, "expect": etag, "body_file": str(body_file)},
            store=store,
        )
    assert is_ok(updated), updated


def test_a_hosted_task_open_renders_agents_and_skill_copies(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    add_skill(store, "lean", "Write the test first", "Start with a failing test.\n")
    set_role_skills(store, {"implementer": ["lean"]})
    grant(store, "impl-host", "implementer", role_store.o1, "hosted")
    with as_human():
        brief = invoke(
            "task brief",
            {"item": role_store.o1, "text": "Deliver login in small steps."},
            store=store,
        )
    assert is_ok(brief), brief

    opened = open_bot(store, "impl-host", role_store.o1)

    agents = store / "tasks" / role_store.o1 / "AGENTS.md"
    skill = store / "bots" / "impl-host" / "skills" / "lean" / "SKILL.md"
    assert agents.is_file()
    assert skill.is_file()
    text = agents.read_text(encoding="utf-8")
    assert (
        f"You are acting as: `impl-host` (`implementer` on `{role_store.o1}`) "
        f"on `{role_store.o1}`."
    ) in text
    assert "Deliver login in small steps." in text
    assert "rail task submit" in text
    assert "`lean`: Write the test first" in text
    assert "bots/impl-host/skills/lean/SKILL.md" in text
    skill_body = skill.read_text(encoding="utf-8")
    assert "name: lean" in skill_body
    assert "Write the test first" in skill_body
    assert "Start with a failing test." in skill_body
    assert set(opened["rendered"]["written"]) == {
        f"tasks/{role_store.o1}/AGENTS.md",
        "bots/impl-host/skills/lean/SKILL.md",
    }

    with as_human():
        refreshed = invoke("bot render", {"bot": "impl-host"}, store=store)
    assert is_ok(refreshed), refreshed
    assert refreshed["value"]["written"] == []
    assert refreshed["value"]["tasks"] == [role_store.o1]

    agents.write_text("# My notes\n\n" + text, encoding="utf-8", newline="\n")
    with as_human():
        kept = invoke("bot render", {"bot": "impl-host"}, store=store)
    assert is_ok(kept), kept
    assert agents.read_text(encoding="utf-8").startswith("# My notes\n")

    update_skill(store, "lean", "Start with a failing test, then make it pass.\n")
    with as_human():
        source_refresh = invoke("bot render", {"bot": "impl-host"}, store=store)
    assert is_ok(source_refresh), source_refresh
    assert "then make it pass" in skill.read_text(encoding="utf-8")


def test_an_edited_copy_is_reported_and_force_is_human_only(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    add_skill(store, "lean", "Write the test first", "Start with a failing test.\n")
    set_role_skills(store, {"implementer": ["lean"]})
    grant(store, "impl-host", "implementer", role_store.o1, "hosted")
    open_bot(store, "impl-host", role_store.o1)
    skill = store / "bots" / "impl-host" / "skills" / "lean" / "SKILL.md"
    rel = skill.relative_to(store).as_posix()
    text = skill.read_text(encoding="utf-8")
    skill.write_text(
        text.replace("Start with a failing test.", "A hand edit."),
        encoding="utf-8",
        newline="\n",
    )

    with as_human():
        refused = invoke("bot render", {"bot": "impl-host"}, store=store)
    assert refusal(refused)[0] == "CONFLICT"
    assert refused["error"]["details"]["refused"] == [rel]

    token = open_test_session(store, role_store.lead)
    with caller_identity(None, None, session=token):
        denied = invoke(
            "bot render", {"bot": "impl-host", "force": True}, store=store
        )
    assert refusal(denied)[0] == "PERMISSION_DENIED"

    with as_human():
        forced = invoke("bot render", {"bot": "impl-host", "force": True}, store=store)
    assert is_ok(forced), forced
    restored = skill.read_text(encoding="utf-8")
    assert "A hand edit." not in restored
    assert "Start with a failing test." in restored


def test_external_and_none_bots_render_nothing(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    grant(store, "impl-ext", "implementer", role_store.o1, "external")
    grant(store, "impl-none", "implementer", role_store.o2)
    with as_human():
        external = invoke("bot render", {"bot": "impl-ext"}, store=store)
        none = invoke("bot render", {"bot": "impl-none"}, store=store)
    assert refusal(external) == ("VALIDATION_FAILED", "bot_render_unavailable")
    assert refusal(none) == ("VALIDATION_FAILED", "bot_render_unavailable")

    with as_human():
        brief = invoke(
            "task brief", {"item": role_store.o1, "text": "External brief"}, store=store
        )
    assert is_ok(brief), brief
    open_bot(store, "impl-ext", role_store.o1)
    assert (store / "tasks" / role_store.o1 / "brief.md").is_file()
    assert not (store / "tasks" / role_store.o1 / "AGENTS.md").exists()
    assert not (store / "bots" / "impl-ext" / "skills").exists()


def test_each_hosted_bot_gets_only_its_roles_skills(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    add_skill(store, "lean", "Write the test first", "Test body.\n")
    add_skill(store, "audit", "Read the diff", "Audit body.\n")
    set_role_skills(store, {"implementer": ["lean"], "reviewer": ["audit"]})
    grant(store, "impl-host", "implementer", role_store.o1, "hosted")
    grant(store, "rev-host", "reviewer", role_store.o2, "hosted")

    with as_human():
        implemented = invoke("bot render", {"bot": "impl-host"}, store=store)
        reviewed = invoke("bot render", {"bot": "rev-host"}, store=store)
    assert is_ok(implemented), implemented
    assert is_ok(reviewed), reviewed
    assert (store / "bots" / "impl-host" / "skills" / "lean" / "SKILL.md").is_file()
    assert not (store / "bots" / "impl-host" / "skills" / "audit").exists()
    assert (store / "bots" / "rev-host" / "skills" / "audit" / "SKILL.md").is_file()
    assert not (store / "bots" / "rev-host" / "skills" / "lean").exists()
