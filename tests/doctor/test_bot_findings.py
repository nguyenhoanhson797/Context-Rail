"""Doctor findings for bot workspaces and the schema 4 adoption."""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import yaml

from context_rail.core.result import is_ok
from context_rail.doctor.checks import SEVERITIES
from context_rail.gateway.gateway import invoke
from context_rail.store.sessions import open_session
from helpers import as_human, approve_picture, run_git

BOT_CODES = {
    "master_missing": "error",
    "hosted_workspace_stale": "warning",
    "bot_artifact_unexpected": "warning",
    "session_seat_revoked": "warning",
    "marker_tracked": "warning",
}


def doctor(store: Path) -> dict[str, Any]:
    with as_human():
        result = invoke("doctor", {}, store=store, actor=None)
    assert is_ok(result), result
    return result["value"]


def issues(store: Path, code: str) -> list[dict[str, Any]]:
    return [issue for issue in doctor(store)["issues"] if issue["code"] == code]


def rewrite_pack(store: Path, mutate: Callable[[dict[str, Any]], None]) -> None:
    path = store / "packs" / "scrum" / "pack.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    mutate(document)
    path.write_text(
        yaml.safe_dump(document, sort_keys=False), encoding="utf-8", newline="\n"
    )
    with as_human():
        approved = approve_picture(store, actor=None)
    assert is_ok(approved), approved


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


def revoke(store: Path, bot: str) -> None:
    with as_human():
        result = invoke("bot revoke", {"bot": bot}, store=store)
    assert is_ok(result), result


def open_task(store: Path, bot: str, task: str) -> None:
    with as_human():
        result = invoke("bot open", {"bot": bot, "task": task}, store=store)
    assert is_ok(result), result


def test_a_role_mode_bot_profile_is_valid(role_store: SimpleNamespace) -> None:
    grant(role_store.store, "impl-none", "implementer", role_store.o2)

    assert issues(role_store.store, "profile_invalid") == []


def test_master_missing_is_an_error(role_store: SimpleNamespace) -> None:
    revoke(role_store.store, role_store.lead)

    found = issues(role_store.store, "master_missing")

    assert found
    assert found[0]["severity"] == "error"
    assert found[0]["details"]["master"] == "lead"
    assert "master role 'lead'" in found[0]["message"]
    assert found[0]["fix"]


def _no_workspaces(document: dict[str, Any]) -> None:
    for role in document["operating"]["roles"].values():
        role["workspace"] = "none"


def test_an_all_none_store_has_no_master_finding(role_store: SimpleNamespace) -> None:
    rewrite_pack(role_store.store, _no_workspaces)
    revoke(role_store.store, role_store.lead)

    assert issues(role_store.store, "master_missing") == []


def test_a_hosted_workspace_older_than_its_pack_is_stale(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    grant(store, "impl-host", "implementer", role_store.o1, "hosted")
    open_task(store, "impl-host", role_store.o1)
    agents = store / "tasks" / role_store.o1 / "AGENTS.md"
    assert agents.is_file()

    future = time.time() + 30
    os.utime(store / "packs" / "scrum" / "pack.yaml", (future, future))

    found = issues(store, "hosted_workspace_stale")

    assert found
    assert found[0]["severity"] == "warning"
    assert found[0]["details"]["bot"] == "impl-host"
    assert found[0]["details"]["artifacts"] == [
        f"tasks/{role_store.o1}/AGENTS.md"
    ]
    assert found[0]["fix"] == "rail bot render impl-host"


def test_external_and_none_bots_with_rendered_artifacts_are_flagged(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    grant(store, "impl-ext", "implementer", role_store.o1, "external")
    grant(store, "impl-none", "implementer", role_store.o2)
    for bot in ("impl-ext", "impl-none"):
        skill = store / "bots" / bot / "skills" / "lean" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("name: lean\n", encoding="utf-8", newline="\n")

    found = issues(store, "bot_artifact_unexpected")

    assert {issue["details"]["bot"] for issue in found} == {"impl-ext", "impl-none"}
    assert {issue["details"]["workspace"] for issue in found} == {"external", "none"}
    assert all(issue["severity"] == "warning" for issue in found)
    assert all(issue["fix"] for issue in found)


def test_a_task_session_for_a_revoked_bot_is_flagged(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    grant(store, "impl-gone", "implementer", role_store.o1, "external")
    revoke(store, "impl-gone")
    open_session(store, "impl-gone", task=role_store.o1)

    found = issues(store, "session_seat_revoked")

    assert found
    assert found[0]["severity"] == "warning"
    assert found[0]["details"] == {"seat": "impl-gone", "task": role_store.o1}
    assert "rail bot close impl-gone" in found[0]["fix"]


def test_a_tracked_in_store_marker_is_flagged(role_store: SimpleNamespace) -> None:
    store = role_store.store
    run_git(store, "init", "-b", "main")
    (store / ".rail-workspace.json").write_text(
        '{"schema": 1, "store": "x", "session": "y"}', encoding="utf-8"
    )
    run_git(store, "add", "-f", ".rail-workspace.json")

    found = issues(store, "marker_tracked")

    assert found
    assert found[0]["severity"] == "warning"
    assert found[0]["path"] == ".rail-workspace.json"
    assert found[0]["fix"] == "git rm --cached .rail-workspace.json"


def test_a_workspace_role_without_its_presets_is_a_pack_error(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    copied = store / "packs" / "broken-roles"
    shutil.copytree(store / "packs" / "scrum", copied)
    pack_path = copied / "pack.yaml"
    document = yaml.safe_load(pack_path.read_text(encoding="utf-8"))
    document["name"] = "broken-roles"
    del document["presets"]["bot-brief"]
    pack_path.write_text(
        yaml.safe_dump(document, sort_keys=False), encoding="utf-8", newline="\n"
    )

    with as_human():
        validated = invoke(
            "pack validate", {"name": "broken-roles"}, store=store, actor=None
        )
    found = doctor(store)

    assert validated["value"]["valid"] is False
    assert "bot-brief" in str(validated["value"])
    assert not (
        {issue["code"] for issue in found["issues"]}
        & {"role_workspace_presets_missing", "bot_presets_missing"}
    )

    manifest_path = store / "rail.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    manifest["pack"] = "broken-roles"
    manifest.pop("bot")
    manifest.pop("task")
    manifest_path.write_text(
        yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8", newline="\n"
    )
    with as_human():
        refused = invoke("doctor", {}, store=store, actor=None)
    assert refused["ok"] is False
    assert "bot-brief" in refused["error"]["message"]


def test_every_bot_code_is_in_severities() -> None:
    for code, severity in BOT_CODES.items():
        assert SEVERITIES[code] == severity
