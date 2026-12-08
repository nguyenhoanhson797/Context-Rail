"""Alias proposals: anyone who can read a document proposes a phrase for it, and
someone who can write it accepts or rejects the phrase.

A proposal is a record and never edits the target. An accept edits the target's
``aliases`` and writes the record that resolves the proposal in one commit, so
the project's vocabulary never grows by a silent edit.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from context_rail.gateway.handlers import docs as docs_handler
from context_rail.gateway.handlers.common import alias_arguments, read_doc
from context_rail.store import query
from context_rail.store.doc import etag
from context_rail.store.lock import store_lock
from context_rail.store.write import WriteRefused, commit, resolve_unique

if TYPE_CHECKING:
    from context_rail.gateway.gateway import Context

_ALIAS_PRIMITIVES = ("item", "note")


def propose(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Record a phrase someone used for ``slug``; the target is not changed."""
    slug = str(args["slug"]).strip()
    with store_lock(ctx.store):
        path, primitive = _target(ctx, slug)
        phrase = alias_arguments([args["phrase"]], primitive)[0]
        _data, doc = read_doc(ctx.store, path)
        if phrase in doc.aliases:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"{slug!r} already has the alias {phrase!r}",
                {"reason": "alias_present", "slug": slug, "phrase": phrase},
            )
        open_rows, _total = query.alias_proposals(ctx.index, 1, target=slug, phrase=phrase)
        if open_rows:
            return _answer(open_rows[0]["record"], phrase, slug, "proposed", existing=True)
        saved = commit(
            ctx.store,
            ctx.manifest,
            [],
            {
                "kind": query.ALIAS_PROPOSED,
                "about": [slug],
                "data": {"schema": 1, "phrase": phrase, "target": slug},
            },
            actor=actor,
            key=args.get("key"),
            index=ctx.index,
        )
    return _answer(saved.get("record"), phrase, slug, "proposed")


def accept(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Add the proposed phrase to the target's aliases and resolve the proposal."""
    with store_lock(ctx.store):
        proposal = open_proposal(ctx, args["record"])
        slug, phrase = proposal["target"], proposal["phrase"]
        path, _primitive = _target(ctx, slug)
        data, doc = read_doc(ctx.store, path)
        if phrase in doc.aliases:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"{slug!r} already has the alias {phrase!r}; reject the proposal to close it",
                {"reason": "alias_present", "slug": slug, "phrase": phrase},
            )
        changed = docs_handler.update(
            ctx,
            {
                "slug": slug,
                "expect": etag(data),
                "set": [],
                "tag": [],
                "body_file": None,
                "body_text": None,
                "alias": [*doc.aliases, phrase],
                "confirm": None,
                "key": args.get("key"),
            },
            actor,
            extra_records=(_decision(query.ALIAS_ACCEPTED, proposal),),
        )
    return {**changed, "proposal": proposal["record"], "alias": phrase, "state": "accepted"}


def reject(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Close the proposal without changing the target."""
    with store_lock(ctx.store):
        proposal = open_proposal(ctx, args["record"])
        reason = args.get("reason")
        saved = commit(
            ctx.store,
            ctx.manifest,
            [],
            _decision(query.ALIAS_REJECTED, proposal, reason=reason),
            actor=actor,
            key=args.get("key"),
            index=ctx.index,
        )
    return _answer(
        proposal["record"], proposal["phrase"], proposal["target"], "rejected",
        decision=saved.get("record"),
    )


def open_proposal(ctx: Context, record: Any) -> dict[str, Any]:
    """The proposal ``record`` names, refused when it is unknown or already decided."""
    found = query.alias_proposal(ctx.index, str(record or "").strip())
    if found is None:
        raise WriteRefused(
            "NOT_FOUND",
            f"no alias proposal is named {record!r}",
            {"reason": "proposal_unknown", "record": record},
        )
    if found["decided_by"] is not None:
        raise WriteRefused(
            "INVALID_STATE",
            f"{found['record']!r} was already decided by {found['decided_by']!r}",
            {"reason": "proposal_decided", "record": found["record"], "decided_by": found["decided_by"]},
        )
    if not isinstance(found["phrase"], str) or not isinstance(found["target"], str):
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"{found['record']!r} does not name a phrase and a target",
            {"reason": "proposal_malformed", "record": found["record"]},
        )
    return found


def decision_target(ctx: Context, params: dict[str, Any]) -> str | None:
    """The slug an accept would edit, or None when the proposal is not open."""
    found = query.alias_proposal(ctx.index, str(params.get("record") or "").strip())
    if found is None or found["decided_by"] is not None:
        return None
    target = found["target"]
    return target if isinstance(target, str) else None


def accept_decision(ctx: Context, params: dict[str, Any]) -> str:
    """The decision class an accept needs: the class an update of its target needs.

    A protected target stays human-only, so a proposal is no way around it.
    """
    from context_rail.gateway.handlers.common import protected_change
    from context_rail.kernel import rights

    target = decision_target(ctx, params)
    if target is None or ctx.policy is None:
        return "cto-alone"
    facts = protected_change(ctx, {"slug": target, "set": []}, "update")
    return rights.decision_class("update", facts, ctx.policy)


def _target(ctx: Context, slug: str) -> tuple[str, str]:
    """The path and primitive of the document an alias belongs to."""
    try:
        path = resolve_unique(ctx.index, slug)
    except LookupError:
        raise WriteRefused(
            "NOT_FOUND",
            f"no document is named {slug!r}",
            {"reason": "alias_target_unknown", "slug": slug},
        ) from None
    row = ctx.index.conn.execute(
        "SELECT primitive FROM docs WHERE path = ?", (path,)
    ).fetchone()
    primitive = row[0] if row is not None else None
    if primitive not in _ALIAS_PRIMITIVES:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"{slug!r} is a {primitive or 'document without a primitive'}; "
            "only an item or a note takes an alias after it was written",
            {"reason": "alias_target_not_allowed", "slug": slug, "primitive": primitive},
        )
    return path, primitive


def _decision(kind: str, proposal: dict[str, Any], *, reason: Any = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "schema": 1,
        "phrase": proposal["phrase"],
        "target": proposal["target"],
        "resolves": [proposal["record"]],
    }
    if isinstance(reason, str) and reason.strip():
        data["reason"] = reason.strip()
    return {"kind": kind, "about": [proposal["target"]], "data": data}


def _answer(
    record: Any, phrase: str, slug: str, state: str, **extra: Any
) -> dict[str, Any]:
    return {"record": record, "phrase": phrase, "target": slug, "state": state, **extra}
