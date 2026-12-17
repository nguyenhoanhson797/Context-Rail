"""Rendered hosted workspaces: managed AGENTS.md and skill copies."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yaml

from context_rail.core.result import is_ok
from context_rail.gateway.execution import caller_identity
from context_rail.gateway.gateway import invoke
from helpers import as_human, approve_picture, edit_roles, open_test_session, refusal


def grant(
    store: Path,
    bot: str,
    role: str,
    anchor: str,
    workspace: str | None = None,
    profile: str | None = None,
) -> dict[str, Any]:
    args: dict[str, Any] = {"bot": bot, "role": role, "anchor": anchor}
    if workspace is not None:
        args["workspace"] = workspace
    if profile is not None:
        args["profile"] = profile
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


def test_a_hosted_grant_renders_agents_and_skill_copies(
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

    agents = store / "bots" / "impl-host" / "AGENTS.md"
    skill = store / "bots" / "impl-host" / "skills" / "lean" / "SKILL.md"
    assert agents.is_file()
    assert skill.is_file()
    assert not (store / "tasks" / role_store.o1 / "AGENTS.md").exists()
    text = agents.read_text(encoding="utf-8")
    assert "`impl-host`" in text
    assert "`implementer`" in text
    assert role_store.o1 in text
    assert "rail start" in text
    assert "rail task" in text
    assert "rail task submit --body-file" in text
    assert "rail task review --notes-file" in text
    assert "rail pending" in text
    assert "store Item" in text and "draft" in text
    assert "`skills/lean/SKILL.md`" in text
    assert "bots/impl-host/skills" not in text
    assert "Deliver login in small steps." not in text
    assert f"tasks/{role_store.o1}" not in text
    assert "CONTEXT.md" not in text
    payload = text[text.index("# Context Rail") :]
    assert len(payload.splitlines()) <= 40
    assert len(payload) <= 2500
    skill_body = skill.read_text(encoding="utf-8")
    assert "name: lean" in skill_body
    assert "Write the test first" in skill_body
    assert "Start with a failing test." in skill_body

    context = store / "tasks" / role_store.o1 / "CONTEXT.md"
    assert not context.exists()
    opened = open_bot(store, "impl-host", role_store.o1)
    assert opened["rendered"]["written"] == [f"tasks/{role_store.o1}/CONTEXT.md"]
    assert opened["rendered"]["tasks"] == [role_store.o1]
    assert context.is_file()
    assert not (store / "tasks" / role_store.o1 / "AGENTS.md").exists()
    context_text = context.read_text(encoding="utf-8")
    assert "Deliver login in small steps." in context_text
    assert "impl-host" not in context_text
    assert "skills/" not in context_text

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

    add_skill(store, "review", "Review the diff", "Read the diff.\n")
    set_role_skills(store, {"implementer": ["lean", "review"]})
    with as_human():
        role_refresh = invoke("bot render", {"bot": "impl-host"}, store=store)
    assert is_ok(role_refresh), role_refresh
    assert "`skills/review/SKILL.md`" in agents.read_text(encoding="utf-8")
    assert (
        store / "bots" / "impl-host" / "skills" / "review" / "SKILL.md"
    ).is_file()


def test_a_profile_pinned_skill_is_rendered_indexed_and_copied(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    add_skill(store, "lean", "Write the test first", "Start with a failing test.\n")

    def allow_profile(roles: dict[str, Any]) -> None:
        can = roles["implementer"]["can"]
        can["verify"] = list(roles["lead"]["can"]["verify"])
        can["actions"] = list(roles["lead"]["can"]["actions"])

    edit_roles(store, allow_profile)
    set_role_skills(store, {"implementer": ["lean"]})
    grant(
        store,
        "impl-pin",
        "implementer",
        role_store.o1,
        "hosted",
        profile="implementer",
    )
    grant(store, "impl-plain", "implementer", role_store.o2, "hosted")

    agents = store / "bots" / "impl-pin" / "AGENTS.md"
    pinned = store / "bots" / "impl-pin" / "skills" / "lean-testing" / "SKILL.md"
    lean = store / "bots" / "impl-pin" / "skills" / "lean" / "SKILL.md"
    assert agents.is_file()
    assert pinned.is_file()
    assert lean.is_file()
    text = agents.read_text(encoding="utf-8")
    assert "`skills/lean-testing/SKILL.md`" in text
    assert "`skills/lean/SKILL.md`" in text
    assert not (store / "bots" / "impl-plain" / "skills" / "lean-testing").exists()
    payload = text[text.index("# Context Rail") :]
    assert len(payload.splitlines()) <= 40
    assert len(payload) <= 2500

    with as_human():
        shown = invoke("show", {"slug": "impl-pin"}, store=store)
    assert is_ok(shown), shown
    assert shown["value"]["doc"]["fields"]["skills"] == [
        "workspace/profiles/implementer/skills/lean-testing.md",
        "workspace/skills/lean.md",
    ]
    with as_human():
        packet = invoke(
            "bot packet", {"bot": "impl-pin", "task": role_store.o1}, store=store
        )
    assert is_ok(packet), packet
    assert [pin["identity"] for pin in packet["value"]["skills"]] == [
        "workspace/profiles/implementer/skills/lean-testing.md",
        "workspace/skills/lean.md",
    ]


def test_a_missing_profile_skill_refuses_a_hosted_grant(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store

    def allow_profile(roles: dict[str, Any]) -> None:
        can = roles["implementer"]["can"]
        can["verify"] = list(roles["lead"]["can"]["verify"])
        can["actions"] = list(roles["lead"]["can"]["actions"])

    edit_roles(store, allow_profile)
    (store / "workspace" / "profiles" / "implementer" / "skills" / "lean-testing.md").unlink()

    with as_human():
        refused = invoke(
            "bot grant",
            {
                "bot": "impl-missing",
                "role": "implementer",
                "anchor": role_store.o1,
                "workspace": "hosted",
                "profile": "implementer",
            },
            store=store,
        )
    assert refusal(refused) == ("VALIDATION_FAILED", "profile_skill_missing")
    assert not (store / "bots" / "impl-missing").exists()


def test_editing_the_managed_agents_payload_conflicts_without_force(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    add_skill(store, "lean", "Write the test first", "Test body.\n")
    set_role_skills(store, {"implementer": ["lean"]})
    grant(store, "impl-host", "implementer", role_store.o1, "hosted")
    agents = store / "bots" / "impl-host" / "AGENTS.md"
    rel = agents.relative_to(store).as_posix()
    edited = agents.read_text(encoding="utf-8").replace(
        "rail start", "rail start --edited"
    )
    agents.write_text(edited, encoding="utf-8", newline="\n")

    with as_human():
        refused = invoke("bot render", {"bot": "impl-host"}, store=store)
    assert refusal(refused) == ("CONFLICT", None)
    assert refused["error"]["details"]["refused"] == [rel]

    token = open_test_session(store, "impl-host")
    with caller_identity(None, None, session=token):
        denied = invoke("bot render", {"bot": "impl-host", "force": True}, store=store)
    assert refusal(denied)[0] == "PERMISSION_DENIED"

    with as_human():
        forced = invoke("bot render", {"bot": "impl-host", "force": True}, store=store)
    assert is_ok(forced), forced
    assert "rail start --edited" not in agents.read_text(encoding="utf-8")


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

    token = open_test_session(store, "impl-host")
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
    assert not (store / "bots" / "impl-ext" / "AGENTS.md").exists()
    assert not (store / "bots" / "impl-ext" / "skills").exists()
    assert not (store / "bots" / "impl-none" / "AGENTS.md").exists()
    assert not (store / "bots" / "impl-none" / "skills").exists()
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
    assert not (store / "tasks" / role_store.o1 / "CONTEXT.md").exists()
    assert not (store / "bots" / "impl-ext" / "skills").exists()
    assert not (store / "bots" / "impl-ext" / "AGENTS.md").exists()


def test_hosted_context_renders_refreshes_and_conflicts(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    grant(store, "impl-ctx", "implementer", role_store.o1, "hosted")
    with as_human():
        brief = invoke(
            "task brief",
            {"item": role_store.o1, "text": "First brief."},
            store=store,
        )
    assert is_ok(brief), brief
    open_bot(store, "impl-ctx", role_store.o1)
    context = store / "tasks" / role_store.o1 / "CONTEXT.md"
    rel = context.relative_to(store).as_posix()
    assert "First brief." in context.read_text(encoding="utf-8")
    text = context.read_text(encoding="utf-8")
    context.write_text("# Human notes\n\n" + text, encoding="utf-8", newline="\n")

    with as_human():
        updated = invoke(
            "task brief",
            {"item": role_store.o1, "text": "Second brief."},
            store=store,
        )
    assert is_ok(updated), updated
    with as_human():
        refreshed = invoke("bot render", {"bot": "impl-ctx"}, store=store)
    assert is_ok(refreshed), refreshed
    assert refreshed["value"]["written"] == [rel]
    rendered = context.read_text(encoding="utf-8")
    assert rendered.startswith("# Human notes\n")
    assert "Second brief." in rendered

    context.write_text(
        rendered.replace("Second brief.", "Tampered brief."),
        encoding="utf-8",
        newline="\n",
    )
    with as_human():
        refused = invoke("bot render", {"bot": "impl-ctx"}, store=store)
    assert refusal(refused) == ("CONFLICT", None)
    assert refused["error"]["details"]["refused"] == [rel]

    token = open_test_session(store, "impl-ctx")
    with caller_identity(None, None, session=token):
        denied = invoke("bot render", {"bot": "impl-ctx", "force": True}, store=store)
    assert refusal(denied)[0] == "PERMISSION_DENIED"

    with as_human():
        forced = invoke("bot render", {"bot": "impl-ctx", "force": True}, store=store)
    assert is_ok(forced), forced
    restored = context.read_text(encoding="utf-8")
    assert "Tampered brief." not in restored
    assert "Second brief." in restored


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
