"""Status proposals: an agent proposes status changes, a human applies them.

A proposal is a Record and never edits its target while it is pending. Applying
is a migration-style rewrite, not a workflow move: the human's approval is the
authority, so it runs no transition, gate or loop check, and the decision record
is its evidence.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from context_rail.gateway.confirmation import (
    confirmation_phrase,
    validate_confirmation,
)
from context_rail.gateway.handlers.common import read_doc
from context_rail.gateway.handlers.packs import rewrite_status
from context_rail.store import query
from context_rail.store.doc import etag
from context_rail.store.lock import store_lock
from context_rail.store.write import Op, WriteRefused, commit, replay, resolve_unique

if TYPE_CHECKING:
    from context_rail.gateway.gateway import Context

_APPLY_TARGET = "proposals"


def propose(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Record status changes for later approval; no target is changed."""
    pairs = _pairs(args.get("changes"))
    with store_lock(ctx.store):
        saved = replay(ctx.store, args.get("key"))
        if saved is not None:
            return {"proposal": saved.get("record"), "state": "proposed", "replayed": True}
        open_targets = query.open_status_targets(ctx.index)
        changes: list[dict[str, str]] = []
        named: set[str] = set()
        for slug, status in pairs:
            if slug in named:
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    f"{slug!r} is named twice in one proposal",
                    {"reason": "duplicate_target", "slug": slug},
                )
            named.add(slug)
            if slug in open_targets:
                raise WriteRefused(
                    "CONFLICT",
                    f"{slug!r} already has an open status proposal "
                    f"({open_targets[slug]!r}); reject it first",
                    {
                        "reason": "proposal_open",
                        "slug": slug,
                        "proposal": open_targets[slug],
                    },
                )
            rel = _resolve(ctx, slug)
            data, doc = read_doc(ctx.store, rel)
            if doc.primitive != "item":
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    f"{slug!r} is a {doc.primitive}; only an item has a workflow status",
                    {"reason": "not_an_item", "slug": slug},
                )
            workflow = ctx.pack.workflow_for(doc.preset or "")
            if status not in workflow.statuses:
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    f"{status!r} is not a status of the {workflow.name!r} workflow",
                    {
                        "reason": "unknown_status",
                        "slug": slug,
                        "status": status,
                        "statuses": sorted(workflow.statuses),
                    },
                )
            if doc.status == status:
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    f"{slug!r} is already {status!r}",
                    {"reason": "status_present", "slug": slug, "status": status},
                )
            changes.append(
                {
                    "slug": doc.slug,
                    "from": doc.status or "",
                    "to": status,
                    "etag": etag(data),
                }
            )
        reason = args.get("reason")
        saved = commit(
            ctx.store,
            ctx.manifest,
            [],
            {
                "kind": query.STATUS_PROPOSED,
                "about": [row["slug"] for row in changes],
                "data": {
                    "schema": 1,
                    "changes": changes,
                    **({"reason": reason} if reason else {}),
                },
            },
            actor=actor,
            key=args.get("key"),
            index=ctx.index,
        )
    return {"proposal": saved.get("record"), "state": "proposed", "changes": changes}


def proposals(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """The open status proposals waiting for a human."""
    limit = args.get("limit")
    rows, total = query.status_proposals(ctx.index, 20 if limit is None else limit)
    return {"proposals": rows, "total": total}


def apply(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Apply every selected open proposal in one recorded batch."""
    with store_lock(ctx.store):
        saved = replay(ctx.store, args.get("key"))
        if saved is not None:
            return {"record": saved.get("record"), "state": "applied", "replayed": True}
        selected = _selected(ctx, args)
        if not args.get("dry_run"):
            reason = validate_confirmation("apply", _APPLY_TARGET, args.get("confirm"))
            if reason is not None:
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    reason,
                    {
                        "target": _APPLY_TARGET,
                        "confirm": confirmation_phrase("apply", _APPLY_TARGET),
                    },
                )
        ops: list[Op] = []
        applied: list[dict[str, str]] = []
        stale: list[dict[str, Any]] = []
        seen: dict[str, str] = {}
        for proposal in selected:
            for change in proposal["changes"]:
                slug, before, after = change["slug"], change["from"], change["to"]
                if slug in seen:
                    raise WriteRefused(
                        "CONFLICT",
                        f"{slug!r} is named by more than one selected proposal",
                        {
                            "reason": "duplicate_target",
                            "slug": slug,
                            "proposals": [seen[slug], proposal["record"]],
                        },
                    )
                seen[slug] = proposal["record"]
                rel = _resolve(ctx, slug)
                data, doc = read_doc(ctx.store, rel)
                mark = etag(data)
                workflow = ctx.pack.workflow_for(doc.preset or "")
                if (
                    doc.status != before
                    or mark != change["etag"]
                    or after not in workflow.statuses
                ):
                    stale.append(
                        {
                            "slug": slug,
                            "proposal": proposal["record"],
                            "expected": {"from": before, "etag": change["etag"]},
                            "actual": {"from": doc.status, "etag": mark},
                        }
                    )
                    continue
                ops.append(Op(rel, rewrite_status(data, after), mark))
                applied.append({"slug": slug, "from": before, "to": after})
        if stale:
            raise WriteRefused(
                "CONFLICT",
                "some proposed changes are stale; reject them and propose again",
                {
                    "reason": "stale_proposals",
                    "stale": stale,
                    "command": "rail ops reject <proposal> --reason stale",
                },
            )
        ids = [proposal["record"] for proposal in selected]
        value = {
            "proposals": ids,
            "applied": applied,
            "dry_run": bool(args.get("dry_run")),
        }
        if args.get("dry_run"):
            return value
        saved = commit(
            ctx.store,
            ctx.manifest,
            ops,
            {
                "kind": query.STATUS_APPLIED,
                "about": [row["slug"] for row in applied],
                "data": {"schema": 1, "resolves": ids, "applied": applied},
            },
            actor=actor,
            key=args.get("key"),
            index=ctx.index,
        )
    return {**value, "record": saved.get("record")}


def reject(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Close proposals without touching their targets."""
    names = _names(args.get("proposal"))
    with store_lock(ctx.store):
        saved = replay(ctx.store, args.get("key"))
        if saved is not None:
            return {"record": saved.get("record"), "state": "rejected", "replayed": True}
        selected = [_open(ctx, name) for name in names]
        reason = args.get("reason")
        saved = commit(
            ctx.store,
            ctx.manifest,
            [],
            {
                "kind": query.STATUS_REJECTED,
                "about": [
                    change["slug"] for row in selected for change in row["changes"]
                ],
                "data": {
                    "schema": 1,
                    "resolves": [row["record"] for row in selected],
                    **({"reason": reason} if reason else {}),
                },
            },
            actor=actor,
            key=args.get("key"),
            index=ctx.index,
        )
    return {
        "proposals": [row["record"] for row in selected],
        "state": "rejected",
        "record": saved.get("record"),
    }


def _pairs(raw: Any) -> list[tuple[str, str]]:
    """The ``slug=status`` arguments, refusing a malformed one."""
    entries = raw if isinstance(raw, (list, tuple)) else [raw]
    pairs: list[tuple[str, str]] = []
    for entry in entries:
        slug, separator, status = str(entry or "").partition("=")
        slug, status = slug.strip(), status.strip()
        if not separator or not slug or not status:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"{entry!r} is not a slug=status pair",
                {"reason": "malformed_change", "change": entry},
            )
        pairs.append((slug, status))
    if not pairs:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "name at least one slug=status change",
            {"reason": "no_changes"},
        )
    return pairs


def _names(raw: Any) -> list[str]:
    entries = raw if isinstance(raw, (list, tuple)) else [raw]
    names = list(dict.fromkeys(str(entry).strip() for entry in entries if str(entry or "").strip()))
    if not names:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "name at least one proposal",
            {"reason": "no_proposals"},
        )
    return names


def _resolve(ctx: Context, slug: str) -> str:
    try:
        return resolve_unique(ctx.index, slug)
    except LookupError:
        raise WriteRefused(
            "NOT_FOUND",
            f"no document is named {slug!r}",
            {"reason": "target_unknown", "slug": slug},
        ) from None


def _open(ctx: Context, name: str) -> dict[str, Any]:
    found = query.status_proposal(ctx.index, name)
    if found is None:
        raise WriteRefused(
            "NOT_FOUND",
            f"no status proposal is named {name!r}",
            {"reason": "proposal_unknown", "proposal": name},
        )
    if found["decided_by"] is not None:
        raise WriteRefused(
            "INVALID_STATE",
            f"{name!r} was already decided by {found['decided_by']!r}",
            {
                "reason": "proposal_decided",
                "proposal": name,
                "decided_by": found["decided_by"],
            },
        )
    return found


def _selected(ctx: Context, args: dict[str, Any]) -> list[dict[str, Any]]:
    """The open proposals a call names, or every open one with ``--all``."""
    names = _names(args.get("proposal")) if args.get("proposal") else []
    if not names and not args.get("all"):
        raise WriteRefused(
            "VALIDATION_FAILED",
            "name at least one proposal or pass --all",
            {"reason": "no_proposals"},
        )
    selected: dict[str, dict[str, Any]] = {}
    if args.get("all"):
        for row in query.open_status_proposals(ctx.index):
            selected[row["record"]] = row
    for name in names:
        row = _open(ctx, name)
        selected[row["record"]] = row
    return list(selected.values())
