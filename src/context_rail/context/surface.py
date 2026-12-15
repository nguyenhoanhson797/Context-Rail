"""Compile a pack into the bounded views an agent reads.

The surface is a projection, not a new source of truth: it reads the pack, the
manifest and the index, and never writes. Its four views answer what kinds of
work exist, where one item is, what the full definition is, and which verbs the
pack offers.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from context_rail.context import references as reference_context
from context_rail.context import results as result_context_mod
from context_rail.kernel import gates
from context_rail.kernel.lifecycle import category_of
from context_rail.model.roles import workflow_statuses
from context_rail.store import query

__all__ = [
    "CARD_CHARS",
    "CATALOG_CHARS",
    "EXPLAIN_CHARS",
    "VERBS_CHARS",
    "SurfaceError",
    "card",
    "catalog",
    "explain",
    "explain_workflow",
    "proof_for",
    "render_card",
    "render_workflows",
    "verbs",
    "why",
]

CATALOG_CHARS = 4000
CARD_CHARS = 1500
EXPLAIN_CHARS = 8000
VERBS_CHARS = 2000


class SurfaceError(Exception):
    """A surface request the pack cannot answer."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def catalog(
    context: Any,
    lead: bool = True,
    *,
    presets: frozenset[str] | None = None,
    item: str | None = None,
    limit: int = CATALOG_CHARS,
) -> dict[str, Any]:
    """Every document type the pack declares, with its workflow and use line.

    A lead sees the whole catalog. A worker sees only the type of the item it
    was given; a seat passes the presets its role names and sees only those, so
    a narrow order never exposes the rest of the project.
    """
    pack = context.pack
    names = list(pack.presets)
    if presets is not None:
        names = [name for name in names if name in presets]
    elif not lead:
        if item is None:
            return {"items": [], "omitted": 0}
        doc = _document(context, item)
        preset = pack.presets.get(doc["preset"] or "")
        if preset is None:
            raise SurfaceError(
                "VALIDATION_FAILED",
                f"unknown preset {doc['preset']!r}",
                {"slug": item},
            )
        names = [preset.name]
    compiled_model = _compiled(context)
    compiled_results = getattr(compiled_model, "results", {}) or {}
    entries: list[dict[str, Any]] = []
    used = 0
    for name in names:
        preset = pack.presets[name]
        entry: dict[str, Any] = {
            "name": preset.name,
            "primitive": preset.primitive,
            "use_when": _use_when(preset),
            "workflow": preset.workflow,
            "container": preset.container,
            "states": list(workflow_statuses(pack.workflow(preset.workflow))),
        }
        wf_results = compiled_results.get(preset.workflow)
        if wf_results is not None and preset.primitive == "item":
            entry["results"] = _surface_results_summary(wf_results)
        size = len(json.dumps(entry, sort_keys=True))
        if used + size > limit and entries:
            break
        entries.append(entry)
        used += size
    return {"items": entries, "omitted": len(names) - len(entries)}


def card(context: Any, slug: str, *, limit: int = CARD_CHARS) -> dict[str, Any]:
    """One item's workflow, current state, next states and proof bar."""
    pack = context.pack
    doc = _document(context, slug)
    preset = pack.presets.get(doc["preset"] or "")
    if preset is None:
        raise SurfaceError(
            "VALIDATION_FAILED",
            f"unknown preset {doc['preset']!r}",
            {"slug": slug},
        )
    workflow = pack.workflow_for(preset.name)
    status = doc["status"] or ""
    next_states = sorted(workflow.transitions.get(status, ()))
    gate = _gate(context, workflow, doc, status)
    proof = _proof(context, workflow, doc, status, gate)
    payload: dict[str, Any] = {
        "slug": doc["slug"],
        "title": doc["title"] or doc["slug"],
        "preset": preset.name,
        "workflow": workflow.name,
        "state": status,
        "next": next_states,
        "states": sorted(workflow_statuses(workflow)),
        "container": preset.container,
        "gate": gate,
        "proof": proof,
        "command": _command(doc["slug"], next_states),
    }
    if preset.primitive == "item":
        states = reference_context.effective_references(context, doc["slug"])
        summary = reference_context.reference_summary(
            context, doc["slug"], current=states
        )
        payload["references"] = summary["references"]
        payload["staleness"] = summary["staleness"]
        payload["reference_requirements"] = [
            entry
            for entry in reference_context.requirements_for_item(
                context, workflow, _item_row(context, doc["slug"]), current=states
            )["requirements"]
            if entry["requirements"]
        ]
    compiled_model = _compiled(context)
    wf_results = (getattr(compiled_model, "results", {}) or {}).get(workflow.name)
    if wf_results is not None:
        payload["results"] = _surface_results_summary(wf_results)
    payload.update(_operating_card(context, preset.name, doc["slug"]))
    return _bounded(payload, limit)


def proof_for(context: Any, slug: str, status: str) -> dict[str, Any]:
    """What the gate on ``status`` asks of one item: its checks, review and human."""
    doc = _document(context, slug)
    workflow = context.pack.workflow_for(doc["preset"] or "")
    return _proof(context, workflow, doc, status, _gate(context, workflow, doc, status))


def explain(
    context: Any, name: str, *, limit: int = EXPLAIN_CHARS
) -> dict[str, Any]:
    """The full definition of one preset or workflow."""
    pack = context.pack
    compiled_model = _compiled(context)
    compiled_results = getattr(compiled_model, "results", {}) or {}
    preset = pack.presets.get(name)
    if preset is not None:
        workflow = pack.workflow(preset.workflow)
        payload: dict[str, Any] = {
            "kind": "preset",
            "name": preset.name,
            "primitive": preset.primitive,
            "workflow": workflow.name,
            "container": preset.container,
            "tags": list(preset.tags),
            "fields": {key: list(values) for key, values in preset.fields.items()},
            "required": list(preset.required),
            "defaults": dict(preset.defaults),
            "states": list(workflow_statuses(workflow)),
        }
        wf_results = compiled_results.get(workflow.name)
        if wf_results is not None and preset.primitive == "item":
            payload["results"] = _surface_results_full(wf_results)
        payload.update(_operating_note(context, preset.name))
        return _bounded(payload, limit)
    workflow = pack.workflows.get(name)
    if workflow is not None:
        return explain_workflow(context, name, limit=limit)
    action = pack.actions.get(name)
    if action is not None:
        return _bounded(
            {
                "kind": "action",
                "name": action.name,
                "on": action.on,
                "from": list(action.from_states),
                "tool": action.tool,
                "args": dict(action.args),
                "use_when": action.use_when,
                "version": action.version,
            },
            limit,
        )
    raise SurfaceError(
        "NOT_FOUND",
        f"{name!r} is neither a preset nor a workflow",
        {"name": name},
    )


def explain_workflow(
    context: Any, name: str, *, limit: int = EXPLAIN_CHARS
) -> dict[str, Any]:
    """One workflow by name, even when a preset shares that name."""
    workflow = context.pack.workflows.get(name)
    if workflow is None:
        raise SurfaceError(
            "NOT_FOUND", f"no workflow {name!r}", {"name": name}
        )
    payload = {
        "kind": "workflow",
        "name": workflow.name,
        "initial": workflow.initial,
        "states": list(workflow_statuses(workflow)),
        "transitions": {
            source: list(targets)
            for source, targets in workflow.transitions.items()
        },
        "quality": {
            status: {
                "gate": rule.gate,
                "checks": list(rule.checks),
                **(
                    {"requires": _requirement_dicts(rule.requires)}
                    if rule.requires
                    else {}
                ),
            }
            for status, rule in workflow.quality.items()
        },
    }
    compiled_model = _compiled(context)
    wf_results = (getattr(compiled_model, "results", {}) or {}).get(workflow.name)
    if wf_results is not None:
        payload["results"] = _surface_results_full(wf_results)
    payload.update(_operating_note(context, name))
    return _bounded(payload, limit)


def render_card(card: Mapping[str, Any], *, limit: int = CARD_CHARS) -> str:
    """One card as the short block a work order carries."""
    proof = card.get("proof") or {}
    checks = ", ".join(proof.get("checks") or ()) or "(none)"
    lines = [
        f"workflow: {card['workflow']}",
        f"state: {card['state']}",
        f"next: {', '.join(card.get('next') or ()) or '(none)'}",
        f"gate: {card.get('gate')}",
        f"proof: checks {checks}"
        + (", acceptance" if proof.get("acceptance") else "")
        + (", review" if proof.get("review") else "")
        + (", human" if proof.get("human") else "")
        + (f", children {proof['children']}" if proof.get("children") else "")
        + (
            ", references "
            + ("ok" if proof.get("references_ok") else "not satisfied")
            if proof.get("requires")
            else ""
        ),
        f"command: {card.get('command')}",
    ]
    focus = card.get("focus")
    if isinstance(focus, Mapping):
        lines.insert(0, f"focus: {focus.get('title') or focus.get('slug')}")
    actions = card.get("actions") or ()
    if actions:
        lines.append("actions: " + ", ".join(actions))
    text = "\n".join(lines)
    return text if len(text) <= limit else text[: limit - 12] + "\n[truncated]"


def render_workflows(context: Any, *, limit: int = 2000) -> str:
    """The workflow shapes a CTO order needs, without a single item's card."""
    lines: list[str] = []
    for name in sorted(context.pack.workflows):
        workflow = context.pack.workflows[name]
        gates = ", ".join(
            f"{status}->{rule.gate}"
            for status, rule in sorted(workflow.quality.items())
        ) or "(done uses item_done)"
        lines.append(
            f"{name}: {workflow.initial} -> "
            f"{', '.join(sorted(workflow_statuses(workflow)))}; gates {gates}"
        )
    text = "\n".join(lines)
    return text if len(text) <= limit else text[: limit - 12] + "\n[truncated]"


def why(context: Any, slug: str, *, limit: int = CARD_CHARS) -> dict[str, Any]:
    """The missing proof for one item, or the reach of one file or symbol."""
    from context_rail.context import code_targets, recipes
    from context_rail.gateway.handlers.proofs import completion_facts
    from context_rail.kernel import structure

    if code_targets.looks_like_code_target(slug):
        return code_targets.code_view(context, slug, limit=limit)
    view = card(context, slug, limit=limit)
    rows = query.check_states(context.index, slug)
    missing = [row["slug"] for row in rows if not row.get("passed")]
    blocked = structure.blocked(
        recipes.item_rows(context.index, context.pack)
    ).get(view["slug"])
    target_state = (view.get("next") or [view["state"]])[0]
    facts = completion_facts(
        context,
        view["slug"],
        target_state,
        workflow_name=view["workflow"],
        assessment=True,
    )
    payload: dict[str, Any] = {
        "slug": view["slug"],
        "workflow": view["workflow"],
        "state": view["state"],
        "gate": view["gate"],
        "proof": view["proof"],
        "missing": missing,
        "blocked": blocked,
        "command": None if blocked else view["command"],
    }
    if facts.result_required or facts.result is not None:
        payload["result"] = {
            "required": facts.result_required,
            "record": None if facts.result is None else facts.result.record,
            "current": False if facts.result is None else facts.result.current,
            "completed": False if facts.result is None else facts.result.completed,
            "reasons": [] if facts.result is None else list(facts.result.reasons),
        }
    summary = reference_context.reference_summary(context, view["slug"])
    payload["references"] = summary["references"]
    payload["staleness"] = summary["staleness"]
    if facts.requirements:
        reference_reasons = list(
            gates.reference_reasons(facts.requirements, facts.references)
        )
        payload["reference_gate"] = {
            "target": target_state,
            "requirements": _requirement_dicts(facts.requirements),
            "satisfied": not reference_reasons,
            "reasons": reference_reasons,
        }
    return payload


def verbs(context: Any) -> dict[str, Any]:
    """The pack's declarative actions, once actions are declared."""
    actions = getattr(context.pack, "actions", {}) or {}
    entries = [
        {
            "name": action.name,
            "on": action.on,
            "from": list(action.from_states),
            "use_when": action.use_when,
        }
        for action in actions.values()
    ]
    payload = {"items": entries, "omitted": 0}
    return _bounded(payload, VERBS_CHARS)


def _compiled(context: Any) -> Any:
    model = getattr(context, "model", None)
    if model is not None:
        return model
    from context_rail.model.compiler import compile_project

    return compile_project(context.pack, context.pack.operating)


def _operating_card(context: Any, preset: str, slug: str) -> dict[str, Any]:
    from context_rail.context import operating

    model = _compiled(context)
    row = operating.item_row(context, slug)
    actions = (
        ()
        if row is None
        else operating.applicable_actions(context, model, row, context.identity.name)
    )
    policy = model.operating.focus
    return {
        "preset_label": operating.label(model, preset),
        "unit": model.operating.unit,
        "focus": operating.focus_membership(context, model, slug),
        "actions": list(actions),
        "operating": {
            "role": operating.role_for(model, preset),
            "hierarchy": [level.preset for level in model.operating.hierarchy],
            "focus": None if policy is None else policy.preset,
        },
    }


def _operating_note(context: Any, name: str) -> dict[str, Any]:
    from context_rail.context import operating

    model = _compiled(context)
    policy = model.operating.focus
    return {
        "operating": {
            "role": operating.role_for(model, name),
            "unit": model.operating.unit,
            "hierarchy": [level.preset for level in model.operating.hierarchy],
            "queue": list(model.operating.queue.presets),
            "progress": list(model.operating.progress.of),
            "focus": None if policy is None else policy.preset,
        }
    }


def _document(context: Any, slug: str) -> dict[str, Any]:
    rows = context.index.conn.execute(
        "SELECT slug, preset, title, status, path FROM docs "
        "WHERE slug = ? ORDER BY path",
        (slug,),
    ).fetchall()
    if not rows:
        raise SurfaceError("NOT_FOUND", f"no item {slug!r}", {"slug": slug})
    if len(rows) > 1:
        raise SurfaceError(
            "CONFLICT", f"{slug!r} names more than one document", {"slug": slug}
        )
    row = rows[0]
    return {
        "slug": row[0],
        "preset": row[1],
        "title": row[2],
        "status": row[3],
        "path": row[4],
    }


def _gate(context: Any, workflow: Any, doc: Mapping[str, Any], status: str) -> str:
    rule = workflow.gate_for(status)
    if rule is not None:
        return rule
    if category_of(context.pack, status) != "done":
        return "none"
    policy = context.policy
    if policy is None:
        return "none"
    if doc["slug"] in (policy.project.get("scope") or ()):
        return "scope_done"
    return "item_done"


def _proof(
    context: Any,
    workflow: Any,
    doc: Mapping[str, Any],
    status: str,
    gate: str,
) -> dict[str, Any]:
    policy = context.policy
    rule = policy.gates.get(gate) if policy is not None else None
    selected = workflow.checks_for(status)
    rows = query.check_states(context.index, doc["slug"])
    names = (
        list(selected)
        if selected is not None
        else [row["slug"] for row in rows]
    )
    proof: dict[str, Any] = {
        "gate": gate,
        "checks": names,
        "acceptance": bool(rule and rule.require_acceptance),
        "review": bool(rule and rule.require_review),
        "human": bool(rule and rule.require_human),
        "children": "done or dropped" if _is_container(context, doc) else None,
    }
    requirements = workflow.requires_for(status)
    if requirements:
        references = reference_context.effective_references(context, doc["slug"])
        reasons = gates.reference_reasons(requirements, references)
        proof["requires"] = _requirement_dicts(requirements)
        proof["references_ok"] = not reasons
        proof["reference_reasons"] = list(reasons)
    return proof


def _requirement_dicts(requirements: Sequence[Any]) -> list[dict[str, Any]]:
    return [
        {
            "preset": requirement.preset,
            "states": list(requirement.states),
            "category": requirement.category,
        }
        for requirement in requirements
    ]


def _item_row(context: Any, slug: str) -> Any:
    from context_rail.context import operating

    row = operating.item_row(context, slug)
    if row is None:
        row = type(
            "ItemRow",
            (),
            {"slug": slug, "status": None},
        )()
    return row


def _is_container(context: Any, doc: Mapping[str, Any]) -> bool:
    preset = context.pack.presets.get(doc["preset"] or "")
    return bool(preset is not None and preset.container)


def _command(slug: str, next_states: Sequence[str]) -> str:
    if not next_states:
        return f"rail read show {slug}"
    return f"rail change move {slug} {next_states[0]} --expect <etag>"


def _use_when(preset: Any) -> str:
    if preset.container:
        return f"group work under a {preset.name}"
    if preset.primitive == "item":
        return f"file or work on a {preset.name}"
    return f"record a {preset.name}"


def _surface_results_summary(wf_results: Any) -> dict[str, Any]:
    return {
        "produce": {
            "preset": wf_results.produce.preset,
            "sections": list(wf_results.produce.sections),
            "required": list(wf_results.produce.required),
            "defaults": dict(wf_results.produce.defaults),
        },
        "review": {
            "preset": wf_results.review.preset,
            "sections": list(wf_results.review.sections),
            "required": list(wf_results.review.required),
            "defaults": dict(wf_results.review.defaults),
        },
    }


def _surface_results_full(wf_results: Any) -> dict[str, Any]:
    return {
        "produce": result_context_mod.compiled_artifact_dict(wf_results.produce),
        "review": result_context_mod.compiled_artifact_dict(wf_results.review),
    }


def _bounded(payload: dict[str, Any], limit: int) -> dict[str, Any]:
    """Trim list fields until the JSON fits, and name what was left out."""
    if len(json.dumps(payload, sort_keys=True)) <= limit:
        payload.setdefault("omitted", 0)
        return payload
    omitted = 0
    for key in list(payload):
        value = payload[key]
        if not isinstance(value, list):
            continue
        while value and len(json.dumps(payload, sort_keys=True)) > limit:
            value.pop()
            omitted += 1
    payload["omitted"] = omitted
    return payload
