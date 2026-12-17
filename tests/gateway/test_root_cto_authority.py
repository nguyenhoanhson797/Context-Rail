"""The live master seat (root CTO) runs the operator surface with warnings."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from context_rail.core.result import is_ok
from context_rail.core.util import dump_frontmatter, load_yaml
from context_rail.gateway.execution import caller_identity
from context_rail.gateway.gateway import invoke
from context_rail.gateway.human_gate import is_root_cto
from context_rail.store.doc import etag
from helpers import (
    as_human,
    approve_picture,
    edit_roles,
    open_test_session,
    refusal,
    run_cli,
)


def as_root(store: Path, seat: str, tool: str, args: dict[str, Any]) -> dict[str, Any]:
    token = open_test_session(store, seat)
    with caller_identity(None, None, session=token):
        return invoke(tool, args, store=store)


def _human_only_warning(result: dict[str, Any], tool: str, *, attested: bool = False) -> None:
    assert is_ok(result), result
    warnings = result.get("warnings") or []
    assert any(
        entry["code"] == "human_only"
        and entry["tool"] == tool
        and entry["attested"] is attested
        for entry in warnings
    ), warnings


def _edit_charter(store: Path, change: Any) -> None:
    path = store / "charter.md"
    text = path.read_text(encoding="utf-8")
    end = text.find("\n---\n", 4)
    fields = load_yaml(text[4:end])
    change(fields)
    path.write_text(
        "---\n" + dump_frontmatter(fields) + "---\n" + text[end + 5 :],
        encoding="utf-8",
        newline="\n",
    )


def test_the_root_cto_runs_operator_commands_with_warnings(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    lead = role_store.lead

    created = as_root(store, lead, "pack create", {"name": "cto-draft"})
    _human_only_warning(created, "pack create")
    assert "attestation" not in created["value"]

    current = etag((store / "rail.yaml").read_bytes())
    use = as_root(
        store,
        lead,
        "pack use",
        {
            "name": "scrum",
            "expect": current,
            "dry_run": True,
            "confirm": "USE PACK scrum",
        },
    )
    _human_only_warning(use, "pack use")

    sync = as_root(store, lead, "adapters sync", {"dry_run": True})
    _human_only_warning(sync, "adapters sync")

    forced = as_root(
        store,
        lead,
        "adapters sync",
        {
            "dry_run": True,
            "force": True,
            "confirm": "FORCE ADAPTERS adapters",
        },
    )
    _human_only_warning(forced, "adapters sync")

    charter = store / "charter.md"
    delegated = as_root(
        store,
        lead,
        "delegate",
        {
            "to": "deputy",
            "action": ["ops adapters render"],
            "confirm": "DELEGATE deputy",
            "expect": etag(charter.read_bytes()),
        },
    )
    _human_only_warning(delegated, "delegate")

    enabled = as_root(
        store,
        lead,
        "bot enable",
        {"bot": "cta-worker", "role": "implementer", "anchor": role_store.o1},
    )
    _human_only_warning(enabled, "bot enable")
    assert enabled["value"]["enabled"] is True
    assert enabled["value"]["profile_actor"] == "bots/cta-worker/profile.md"

    granted = as_root(
        store,
        lead,
        "bot grant",
        {
            "bot": "cta-granted",
            "role": "implementer",
            "anchor": role_store.o1,
            "workspace": "hosted",
        },
    )
    _human_only_warning(granted, "bot grant")
    assert granted["value"]["granted_by"] == lead


def test_root_cto_force_render_and_close_all_warn(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    lead = role_store.lead
    granted = as_root(
        store,
        lead,
        "bot grant",
        {
            "bot": "render-host",
            "role": "implementer",
            "anchor": role_store.o1,
            "workspace": "hosted",
        },
    )
    assert is_ok(granted), granted
    opened = as_root(
        store,
        lead,
        "bot open",
        {"bot": "render-host", "task": role_store.o1},
    )
    assert is_ok(opened), opened

    rendered = as_root(
        store, lead, "bot render", {"bot": "render-host", "force": True}
    )
    _human_only_warning(rendered, "bot render")
    assert rendered["warnings"][0]["code"] == "human_only"
    closed = as_root(store, lead, "bot close", {"all": True})
    _human_only_warning(closed, "bot close")
    assert closed["warnings"][0]["tool"] == "bot close"


def test_a_worker_and_an_anonymous_caller_cannot_run_human_only_ops(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    worker = as_root(store, role_store.orders_seat, "pack create", {"name": "nope"})
    assert refusal(worker) == ("PERMISSION_DENIED", "ops_human_only")
    anonymous = invoke("pack create", {"name": "nope"}, store=store)
    assert refusal(anonymous) == ("SESSION_REQUIRED", "session_required")


def test_root_cto_cannot_edit_a_record_directly(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    with as_human():
        added = invoke(
            "add", {"preset": "event", "title": "Immutable Audit"}, store=store
        )
    assert is_ok(added), added
    record = added["value"]["record"]
    path = next(
        path
        for path in (store / "records").rglob(f"{record}.json")
        if path.is_file()
    )
    before = path.read_bytes()
    refused = as_root(
        store,
        role_store.lead,
        "update",
        {"slug": record, "expect": etag(before), "set": ["x=1"]},
    )
    assert refusal(refused)[0] in ("INVALID_STATE", "PERMISSION_DENIED")
    assert path.read_bytes() == before


def test_root_cto_attestation_records_the_real_actor_and_marks_it_unverified(
    role_store: SimpleNamespace,
    tmp_path: Path,
) -> None:
    store = role_store.store
    lead = role_store.lead

    created = as_root(
        store,
        lead,
        "pack create",
        {
            "name": "attested-draft",
            "approved_by": "Ada",
            "user_approval": "Go ahead and draft a copy of the pack.",
        },
    )
    _human_only_warning(created, "pack create", attested=True)
    evidence = created["value"]["attestation"]
    assert evidence["approved_by"] == "Ada"
    assert evidence["text"] == "Go ahead and draft a copy of the pack."
    assert evidence["recorded_by"] == lead
    assert evidence["channel"] == "chat"
    assert evidence["verified"] is False
    record = json.loads(
        next(
            path
            for path in (store / "records").rglob("*.json")
            if json.loads(path.read_text(encoding="utf-8")).get("kind")
            == "pack.created"
        ).read_text(encoding="utf-8")
    )
    assert record["data"]["attestation"]["recorded_by"] == lead
    assert record["data"]["attestation"]["verified"] is False

    missing = as_root(
        store, lead, "pack create", {"name": "half", "approved_by": "Ada"}
    )
    assert refusal(missing) == ("VALIDATION_FAILED", "attestation_incomplete")


def test_root_cto_approves_under_a_human_signature_charter_with_warning(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    lead = role_store.lead
    _edit_charter(store, lambda fields: fields.update({"approval": {"agents": False}}))
    with as_human():
        approved = approve_picture(store, actor=None)
    assert is_ok(approved), approved

    with as_human():
        shown = invoke("show", {"slug": "charter"}, store=store)
    assert is_ok(shown), shown
    digest = shown["value"]["approval"]["snapshot_digest"]
    args = {
        "target": "charter",
        "confirm": "APPROVE charter",
        "confirmer": "Ada",
        "expect": digest,
    }
    result = as_root(store, lead, "approve", args)
    _human_only_warning(result, "approve")
    assert result["value"]["signer"] == lead
    assert result["value"]["signer_kind"] == "agent"
    assert "attestation" not in result["value"]
    with as_human():
        after = invoke("show", {"slug": "charter"}, store=store)["value"]
    assert after["approval"]["state"] == "approved"
    assert after["approval"]["signer"] == lead
    assert after["approval"]["signer_kind"] == "agent"

    attested = as_root(
        store,
        lead,
        "approve",
        {
            **args,
            "confirmer": "Ada",
            "user_approval": "Accept the charter exactly as it is now.",
        },
    )
    _human_only_warning(attested, "approve", attested=True)
    assert attested["value"]["signer"] == lead
    assert attested["value"]["signer_kind"] == "agent"
    evidence = attested["value"]["attestation"]
    assert evidence["approved_by"] == "Ada"
    assert evidence["recorded_by"] == lead
    assert evidence["channel"] == "chat"
    assert evidence["verified"] is False
    with as_human():
        after = invoke("show", {"slug": "charter"}, store=store)["value"]
    assert after["approval"]["state"] == "approved"
    assert after["approval"]["attestation"]["recorded_by"] == lead


def test_a_worker_under_a_human_signature_charter_is_still_refused(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    _edit_charter(store, lambda fields: fields.update({"approval": {"agents": False}}))
    with as_human():
        approved = approve_picture(store, actor=None)
    assert is_ok(approved), approved

    with as_human():
        shown = invoke("show", {"slug": "charter"}, store=store)
    result = as_root(
        store,
        role_store.orders_seat,
        "approve",
        {
            "target": "charter",
            "confirm": "APPROVE charter",
            "confirmer": "Ada",
            "expect": shown["value"]["approval"]["snapshot_digest"],
        },
    )
    assert refusal(result) == ("PERMISSION_DENIED", "not_lead")


def test_root_cto_cannot_grant_a_human_only_role_even_attested(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store

    def change(roles: dict[str, Any]) -> None:
        roles["human-lead"] = {
            "anchor": "project",
            "reach": {"read": ["project"], "write": ["project"]},
            "can": {"grant": []},
            "human": True,
            "workspace": "none",
        }
        roles["lead"]["can"]["grant"].append("human-lead")

    edit_roles(store, change)
    args = {
        "bot": "human-2",
        "role": "human-lead",
        "anchor": "project",
        "approved_by": "Ada",
        "user_approval": "Let the root CTO grant the human role.",
    }
    refused = as_root(store, role_store.lead, "bot grant", args)
    assert refusal(refused) == ("PERMISSION_DENIED", "human_role_requires_human")
    assert "human-only" in refused["error"]["message"]


def test_root_cto_cli_warning_keeps_exit_zero(role_store: SimpleNamespace) -> None:
    store = role_store.store
    token = open_test_session(store, role_store.lead)
    proc = run_cli(
        store.parent,
        "ops",
        "adapters",
        "render",
        "--dry-run",
        store=store,
        env={"RAIL_SESSION": token},
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    payload = json.loads(proc.stdout)
    assert payload["ok"] is True
    assert payload["warnings"][0]["code"] == "human_only"
    assert "warning: human_only" in proc.stderr


def test_root_cto_is_not_the_role_name_alone(role_store: SimpleNamespace) -> None:
    from context_rail.gateway.gateway import Context
    from context_rail.gateway.identity import resolve_identity
    from context_rail.model.manifest import load_manifest
    from context_rail.model.pack import load_pack

    store = role_store.store
    manifest = load_manifest(store)
    pack = load_pack(manifest.pack, store)
    context = Context(store=store, manifest=manifest, pack=pack, actor="human")
    try:
        with as_human():
            context.identity = resolve_identity(
                context, actor=None, session=None, tty=True
            )
            assert is_root_cto(context) is False
        token = open_test_session(store, role_store.orders_seat)
        with caller_identity(None, None, session=token):
            context.identity = resolve_identity(
                context, actor=None, session=token, tty=False
            )
            assert is_root_cto(context) is False
    finally:
        context.close()
