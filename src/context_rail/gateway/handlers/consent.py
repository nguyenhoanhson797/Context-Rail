"""Record one human's explicit consent for an item, in the human's own words.

The record proves who recorded it and what was said; it cannot prove who spoke.
That is why the text is kept verbatim and the agent that called is named as the
signer, while the human who gave it is named as the party it was given for.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from context_rail.context import loops
from context_rail.gateway.handlers.common import record_data, signing_channel
from context_rail.model.consent import (
    CONSENT_KIND,
    CONSENT_SCHEMA,
    CONSENT_TEXT_LIMIT,
)
from context_rail.store import query
from context_rail.store.approval import semantic_hash
from context_rail.store.doc import etag as etag_of
from context_rail.store.lock import store_lock
from context_rail.store.results import select_result
from context_rail.store.write import (
    WriteRefused,
    commit,
    replay,
    resolve_unique,
)

if TYPE_CHECKING:
    from context_rail.gateway.gateway import Context

__all__ = ["consent"]


def consent(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Record the human's words for the item version they saw."""
    item = (args.get("item") or "").strip()
    if not item:
        raise WriteRefused(
            "VALIDATION_FAILED", "a consent needs an item", {"argument": "item"}
        )
    on_behalf_of = (args.get("on_behalf_of") or "").strip()
    if not on_behalf_of:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "a consent needs the human it was given by",
            {"argument": "on_behalf_of"},
        )
    text = (args.get("text") or "").strip()
    if not text:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "a consent needs the human's own words",
            {"argument": "text"},
        )
    if len(text) > CONSENT_TEXT_LIMIT:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"the consent text must be at most {CONSENT_TEXT_LIMIT} characters",
            {"argument": "text"},
        )
    expect = (args.get("expect") or "").strip()
    if not expect:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "a consent needs the item etag the human saw",
            {"argument": "expect"},
        )
    step_name = (args.get("step") or "").strip()
    result_ids = _result_ids(args.get("result"))

    store = ctx.store
    with store_lock(store):
        index = ctx.index
        index.sync()
        if args.get("key") is not None:
            saved = replay(store, args["key"])
            if saved is not None:
                record = saved.get("record")
                return _summary(record_data(index, record), record)
        path = resolve_unique(index, item)
        row = index.conn.execute(
            "SELECT slug, primitive FROM docs WHERE path = ?",
            (path,),
        ).fetchone()
        if row is None:
            raise WriteRefused("NOT_FOUND", f"no item {item!r}", {"item": item})
        slug, primitive = row
        binding: dict[str, str] = {}
        after_work = False
        if primitive == "loop":
            if not step_name:
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    "a loop consent needs the human step it approves",
                    {"reason": "step_required", "argument": "step", "loop": slug},
                )
            binding, after_work = _loop_step_binding(ctx, slug, step_name)
        elif primitive != "item":
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"{item!r} is a {primitive}, not an item",
                {"item": item, "primitive": primitive},
            )
        elif step_name:
            raise WriteRefused(
                "VALIDATION_FAILED",
                "a step binding is only valid when the consent names a loop",
                {"reason": "step_on_item", "argument": "step", "item": slug},
            )
        if primitive != "loop" and result_ids:
            raise WriteRefused(
                "VALIDATION_FAILED",
                "a result approval belongs to a loop's human step",
                {"reason": "result_on_item", "argument": "result", "item": slug},
            )
        results = (
            _approved_results(ctx, slug, result_ids, after_work)
            if primitive == "loop"
            else []
        )
        raw = (Path(store) / path).read_bytes()
        etag = etag_of(raw)
        if etag != expect:
            raise WriteRefused(
                "CONFLICT",
                f"{item!r} is at {etag}, not {expect}; show it again before recording consent",
                {"expected": expect, "actual": etag},
            )
        digest = semantic_hash(raw, format="markdown")
        signer_kind = "human" if ctx.identity.human else "agent"
        data = {
            "schema": CONSENT_SCHEMA,
            "item": slug,
            "item_etag": etag,
            "item_digest": digest,
            "text": text,
            "on_behalf_of": on_behalf_of,
            "signer": actor,
            "signer_kind": signer_kind,
            "channel": signing_channel(),
            **binding,
            **({"results": results} if results else {}),
        }
        result = commit(
            store,
            ctx.manifest,
            [],
            {
                "preset": "event",
                "kind": CONSENT_KIND,
                "about": [slug],
                "data": data,
            },
            actor=actor,
            key=args.get("key"),
            index=index,
            reserved_kinds=frozenset({CONSENT_KIND}),
        )
    return _summary(data, result.get("record"))


def _result_ids(raw: Any) -> list[str]:
    """The result record ids a consent names, in caller order."""
    if raw is None:
        return []
    values = [raw] if isinstance(raw, str) else raw
    if not isinstance(values, (list, tuple)):
        raise WriteRefused(
            "VALIDATION_FAILED",
            "result must be a record id or a list of them",
            {"argument": "result"},
        )
    return [text for value in values if (text := str(value).strip())]


def _approved_results(
    ctx: Context, loop: str, ids: list[str], after_work: bool
) -> list[dict[str, str]]:
    """The current completed result each task contributes to a post-work consent."""
    if not after_work:
        if ids:
            raise WriteRefused(
                "VALIDATION_FAILED",
                "only a human step after work approves a result record",
                {"reason": "result_before_work", "loop": loop},
            )
        return []
    tasks = {person["slug"] for person in loops.members(ctx, loop)}
    if not ids:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "a human step after work needs the result record(s) it approves",
            {"reason": "result_required", "loop": loop},
        )
    approved: dict[str, dict[str, str]] = {}
    for record_id in ids:
        row = query.result_by_record(ctx.index, record_id)
        if row is None:
            raise WriteRefused(
                "NOT_FOUND",
                f"no result record {record_id!r}",
                {"reason": "result_unknown", "argument": "result", "record": record_id},
            )
        task = str(row.get("item") or "")
        if task not in tasks:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"result {record_id!r} belongs to {task!r}, not to loop {loop!r}",
                {
                    "reason": "result_outside_loop",
                    "record": record_id,
                    "task": task,
                    "loop": loop,
                },
            )
        selection = select_result(ctx, task)
        record = selection.record
        if (
            record is None
            or not selection.current
            or not selection.completed
            or str(record.get("record_id")) != record_id
        ):
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"result {record_id!r} is not the current completed result for "
                f"{task!r}; re-read before approving",
                {"reason": "result_not_current", "record": record_id, "task": task},
            )
        digest = str(row.get("body_hash") or "")
        if task in approved:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"the approval names {task!r} more than once",
                {"reason": "result_repeated", "task": task},
            )
        approved[task] = {"task": task, "record": record_id, "digest": digest}
    missing = sorted(tasks - set(approved))
    if missing:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "the approval does not name a current result for: " + ", ".join(missing),
            {"reason": "result_missing", "tasks": missing, "loop": loop},
        )
    return [approved[task] for task in sorted(approved)]


def _loop_step_binding(
    ctx: Context, loop: str, step: str
) -> tuple[dict[str, str], bool]:
    """Bind the consent to the loop's current human step; say whether work is behind it."""
    row = loops.loop_row(ctx, loop)
    if row.category != "active":
        raise WriteRefused(
            "INVALID_STATE",
            f"loop {loop!r} is not live; a human step's consent is recorded while it runs",
            {"reason": "loop_not_live", "loop": loop},
        )
    recipe = loops.require_recipe(ctx, row.recipe)
    if row.step < 1 or row.step > len(recipe.steps):
        raise WriteRefused(
            "INVALID_STATE",
            f"loop {loop!r} is not on a step that can be consented",
            {"reason": "loop_step_invalid", "loop": loop},
        )
    declared = recipe.steps[row.step - 1]
    if declared.kind != "human" or declared.name != step:
        raise WriteRefused(
            "INVALID_STATE",
            f"loop {loop!r} is on step {row.step} ({declared.kind}); "
            f"it is not human step {step!r}",
            {
                "reason": "step_not_current",
                "loop": loop,
                "step": {"index": row.step, "kind": declared.kind, "name": declared.name},
                "requested": step,
            },
        )
    return {"loop": loop, "step": step}, row.step - 1 > recipe.work_index


def _summary(data: dict[str, Any], record: Any = None) -> dict[str, Any]:
    return {
        "consent": record or data.get("id"),
        "item": data.get("item"),
        "item_etag": data.get("item_etag"),
        "item_digest": data.get("item_digest"),
        "on_behalf_of": data.get("on_behalf_of"),
        "signer": data.get("signer"),
        "signer_kind": data.get("signer_kind"),
        "channel": data.get("channel"),
        "text": data.get("text"),
        "loop": data.get("loop"),
        "step": data.get("step"),
        "results": data.get("results"),
    }
