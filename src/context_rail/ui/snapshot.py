"""The legacy-shaped project snapshot, rebuilt from the pack and the index.

The React UI (copied from context-rail-link) renders one snapshot document:
tasks, phases, scope items, decisions, risks, questions and the cursor. This
module keeps that contract and adds the facts the new engine knows: the pack,
each item's workflow, the pack-wide status categories and the workflow quality
rules. Nothing here writes, runs a command or hashes a source tree.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from context_rail.kernel import structure
from context_rail.model.pack import Pack

__all__ = ["build", "item_snapshot"]

_DECISION = "decision"
_RISK = "risk"
_QUESTION = "question"
_MILESTONE = "milestone"
_CORE = ("goal", "vision", "scope", "wont", "charter", "convention")


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def _doc_rows(index: Any) -> list[tuple[Any, ...]]:
    return index.conn.execute(
        "SELECT path, slug, primitive, preset, workflow, title, status, category, "
        "created, updated, etag FROM docs WHERE broken = 0 "
        "ORDER BY updated DESC, slug ASC, path ASC"
    ).fetchall()


def _fields(index: Any) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for path, key, value in index.conn.execute(
        "SELECT path, key, value_json FROM fields ORDER BY path, rowid"
    ):
        found.setdefault(path, {})[key] = json.loads(value)
    return found


def _relations(index: Any) -> dict[str, dict[str, list[str]]]:
    found: dict[str, dict[str, list[str]]] = {}
    for src, rel, dst in index.conn.execute(
        "SELECT src_path, rel, dst FROM relations ORDER BY src_path, rel, dst"
    ):
        found.setdefault(src, {}).setdefault(rel, []).append(dst)
    return found


def _container(pack: Pack, preset: str | None, slug: str, parents: set[str]) -> bool:
    declared = pack.presets.get(preset or "")
    if declared is not None and declared.container is not None:
        return declared.container
    return slug in parents


def _priority(preset: Any) -> bool:
    return "priority" in (preset.fields if preset is not None else {})


def _states(pack: Pack, workflow: str | None, status: str | None) -> list[str]:
    """The current state plus the transitions the workflow allows from it."""
    definition = pack.workflows.get(workflow or "default") or pack.workflow("default")
    moves = definition.transitions.get(status or "", ())
    return list(dict.fromkeys([status, *moves])) if status else list(moves)


def _workflows(pack: Pack) -> list[dict[str, Any]]:
    from context_rail.model.roles import workflow_statuses

    out: list[dict[str, Any]] = []
    for name in sorted(pack.workflows):
        workflow = pack.workflows[name]
        out.append(
            {
                "name": name,
                "initial": workflow.initial,
                "states": list(workflow_statuses(workflow)),
                "transitions": {
                    state: list(targets)
                    for state, targets in workflow.transitions.items()
                },
                "quality": {
                    state: {
                        "gate": rule.gate,
                        "checks": list(rule.checks),
                        **(
                            {
                                "requires": [
                                    {
                                        "preset": requirement.preset,
                                        "states": list(requirement.states),
                                        "category": requirement.category,
                                    }
                                    for requirement in rule.requires
                                ]
                            }
                            if rule.requires
                            else {}
                        ),
                    }
                    for state, rule in workflow.quality.items()
                },
                "presets": sorted(
                    preset.name
                    for preset in pack.presets.values()
                    if preset.workflow == name
                ),
            }
        )
    return out


def _actions(pack: Pack) -> list[dict[str, Any]]:
    """The pack's declarative verbs, with the preconditions the UI must show."""
    return [
        {
            "name": action.name,
            "on": action.on,
            "from": list(action.from_states),
            "requires": {
                "children": action.requires.children,
                "check": action.requires.check,
                "review": action.requires.review,
                "field": action.requires.field,
                "consent": action.requires.consent,
            },
            "tool": action.tool,
            "args": dict(action.args),
            "use_when": action.use_when,
            "version": action.version,
        }
        for action in sorted(pack.actions.values(), key=lambda entry: entry.name)
    ]


def _presets(pack: Pack) -> list[dict[str, Any]]:
    return [
        {
            "name": preset.name,
            "primitive": preset.primitive,
            "workflow": preset.workflow,
            "container": preset.container,
            "fields": {key: list(values) for key, values in preset.fields.items()},
            "required": list(preset.required),
        }
        for preset in pack.presets.values()
    ]


def _core_docs(
    pack: Pack, docs: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    wanted = [
        name
        for name in _CORE
        if name in pack.presets and pack.presets[name].primitive != "item"
    ]
    return [doc for doc in docs if doc["preset"] in wanted]


def _project(context: Any, docs: list[dict[str, Any]], counts: dict[str, int]) -> dict[str, Any]:
    from context_rail.store.approval import approval_state

    state = approval_state(context, "charter")
    goal = next((doc for doc in docs if doc["preset"] == "goal"), None)
    labels = (
        ("not_started", "not started"),
        ("active", "in motion"),
        ("blocked", "blocked"),
        ("done", "done"),
        ("dropped", "dropped"),
    )
    summary = " · ".join(
        f"{counts[key]} {label}" for key, label in labels if counts.get(key)
    ) or "No items yet"
    name = Path(context.store).name
    if name == "context-rail":
        name = Path(context.store).parent.name
    return {
        "name": name,
        "goal_slug": goal["id"] if goal else None,
        "store_root": str(Path(context.store).absolute()),
        "pack": context.pack.name,
        "state": state.get("state"),
        "approval": {
            "state": state.get("state"),
            "snapshot_digest": state.get("snapshot_digest"),
            "signer": state.get("signer"),
            "signer_kind": state.get("signer_kind"),
            "confirmer": state.get("confirmer"),
            "at": state.get("at"),
            "latest_record": state.get("latest_record"),
        },
        "current_phase": None,
        "status_summary": summary,
        "goal": goal["title"] if goal else None,
        "ambiguous_doc_ids": [],
    }


def build(context: Any) -> dict[str, Any]:
    """One pack-aware snapshot document for the React shell."""
    index = context.index
    pack = context.pack
    model = getattr(context, "model", None)
    if model is None:
        from context_rail.model.compiler import compile_project

        model = compile_project(pack, pack.operating)
    fields = _fields(index)
    relations = _relations(index)
    rows = _doc_rows(index)
    reach = getattr(context, "reach", None)
    if reach is not None:
        rows = [row for row in rows if reach.can_read(row[1], path=row[0], preset=row[3])]
    readable_slugs = {row[1] for row in rows}
    if reach is not None:
        relations = {
            path: {
                rel_name: [dst for dst in dsts if dst in readable_slugs]
                for rel_name, dsts in by_rel.items()
                if any(dst in readable_slugs for dst in dsts)
            }
            for path, by_rel in relations.items()
        }
    parents = {
        dst
        for by_rel in relations.values()
        for dst in by_rel.get("part_of", ())
    }
    container_by_slug = {
        slug: _container(pack, preset, slug, parents)
        for _path, slug, _primitive, preset, _workflow, _title, _status, _category, _created, _updated, _etag in rows
    }
    docs: list[dict[str, Any]] = []
    for (
        path,
        slug,
        primitive,
        preset,
        workflow,
        title,
        status,
        category,
        created,
        updated,
        etag,
    ) in rows:
        values = fields.get(path, {})
        item_container = container_by_slug[slug]
        part_of = relations.get(path, {}).get("part_of", [])
        phase = next(
            (parent for parent in part_of if container_by_slug.get(parent)),
            part_of[0] if part_of else None,
        )
        doc = {
            "id": slug,
            "title": title or slug,
            "type": preset or primitive,
            "preset": preset,
            "primitive": primitive,
            "workflow": workflow,
            "status": status,
            "category": category,
            "path": path,
            "created": created,
            "updated": updated,
            "container": item_container,
            "phase": phase,
            "etag": etag,
            "fields": values,
            "relations": relations.get(path, {}),
            "priority": values.get("priority"),
            "states": _states(pack, workflow, status),
        }
        for key, value in values.items():
            doc.setdefault(key, value)
        docs.append(doc)

    from context_rail.context import references as reference_context

    item_slugs = {doc["id"] for doc in docs if doc["primitive"] == "item"}
    states_by_item = reference_context.effective_references_map(context, item_slugs)
    snapshots = reference_context.latest_snapshots(context)
    for doc in docs:
        if doc["primitive"] != "item":
            continue
        states = states_by_item.get(doc["id"], [])
        doc["reference_states"] = [
            {
                "slug": state.slug,
                "preset": state.preset,
                "status": state.status,
                "origin": state.origin,
                "readable": state.readable,
                "etag": state.etag,
                **({"reasons": list(state.reasons)} if state.reasons else {}),
            }
            for state in states
        ]
        doc["staleness"] = reference_context.staleness_for(
            snapshots.get(doc["id"]), states
        )
        workflow = pack.workflows.get(doc["workflow"] or "default")
        if workflow is not None:
            doc["gate_requirements"] = reference_context.requirements_for_item(
                context,
                workflow,
                SimpleNamespace(slug=doc["id"], status=doc["status"]),
                current=states,
            )["requirements"]

    by_preset: dict[str, list[dict[str, Any]]] = {}
    for doc in docs:
        by_preset.setdefault(doc["preset"] or "", []).append(doc)

    items = [doc for doc in docs if doc["primitive"] == "item"]
    phases = [
        doc
        for doc in items
        if doc["container"] and not _priority(pack.presets.get(doc["preset"] or ""))
    ]
    tasks = [doc for doc in items if not doc["container"]]
    children: dict[str, list[dict[str, Any]]] = {}
    for task in tasks:
        if task["phase"]:
            children.setdefault(task["phase"], []).append(task)
    for phase in phases:
        kids = children.get(phase["id"], [])
        categories = {kid["category"] for kid in kids}
        phase["children"] = len(kids)
        phase["state"] = (
            "done"
            if kids and categories <= {"done", "dropped"}
            else "active"
            if categories & {"active", "blocked"}
            else "planned"
        )
        phase["description"] = (
            phase["fields"].get("description")
            or phase["fields"].get("summary")
            or ""
        )
    scope_items = [
        doc
        for doc in items
        if _priority(pack.presets.get(doc["preset"] or ""))
    ]
    if not scope_items and "scope" in pack.presets:
        scope_items = by_preset.get("scope", [])

    counts: dict[str, int] = {}
    for doc in tasks:
        name = doc["category"] or "unknown"
        counts[name] = counts.get(name, 0) + 1

    def titles(predicate: Any) -> str:
        found = [doc["title"] for doc in tasks if predicate(doc)]
        return " · ".join(found[:8])

    cursor = {
        "in_progress": titles(lambda doc: doc["category"] == "active"),
        "blocked": titles(lambda doc: doc["category"] == "blocked"),
        "next": " · ".join(
            doc["title"] for doc in tasks if doc["category"] in ("not_started", "active")
        )[:400],
        "completed": titles(lambda doc: doc["category"] == "done"),
        "updated": _now(),
    }

    results_map = {
        wf_name: compiled.as_dict()
        for wf_name, compiled in sorted((getattr(model, "results", {}) or {}).items())
    }

    payload: dict[str, Any] = {
        "snapshot_version": 1,
        "schema": 4,
        "pack": pack.name,
        "project": _project(context, docs, counts),
        "operating": _operating(context, model),
        "digests": {
            "semantic": model.semantic_digest,
            "presentation": model.presentation_digest,
            "full": model.full_digest,
        },
        "statuses": list(pack.statuses),
        "status_categories": dict(pack.statuses),
        "workflows": _workflows(pack),
        "presets": _presets(pack),
        "core_docs": _core_docs(pack, docs),
        "actors": [doc for doc in docs if doc["primitive"] == "actor"],
        "skills": by_preset.get("skill", []),
        "charter": next((doc for doc in by_preset.get("charter", [])), None),
        "tasks": tasks,
        "phases": phases,
        "milestones": by_preset.get(_MILESTONE, []),
        "scope_items": scope_items,
        "decisions": by_preset.get(_DECISION, []),
        "records": [doc for doc in docs if doc["primitive"] == "record"],
        "risks": by_preset.get(_RISK, []),
        "questions": by_preset.get(_QUESTION, []),
        "cursor": cursor,
        "claims": [],
        "counts": counts,
    }
    if results_map:
        payload["results"] = results_map
    return payload


_QUEUE_CAP = 200


def _operating(context: Any, model: Any) -> dict[str, Any]:
    """The compiled model's working structure, resolved once for this request."""
    from context_rail.context import operating

    unit = operating.resolve_unit(context, model)
    try:
        focus = operating.resolve_focus(context, model).as_dict()
    except operating.OperatingError as error:
        focus = {
            "state": "ambiguous" if error.code == "AMBIGUOUS_FOCUS" else "invalid",
            "focus": None,
            "candidates": error.details.get("candidates", []),
            "resolved_by": "refused",
            "error": error.code,
        }
    try:
        view = operating.resolve_queue(context, model, context.actor)
        queue = {
            "items": [item.as_dict() for item in view.items[:_QUEUE_CAP]],
            "omitted": max(len(view.items) - _QUEUE_CAP, 0),
            "scope": view.scope,
        }
    except operating.OperatingError as error:
        queue = {"items": [], "omitted": 0, "scope": "project", "error": error.code}
    progress = operating.resolve_progress(context, model).as_dict()
    children = list(progress.get("children") or ())
    progress["children"] = children[:_QUEUE_CAP]
    progress["omitted"] = int(progress.get("omitted") or 0) + max(
        len(children) - _QUEUE_CAP, 0
    )
    from context_rail.model.presentation import canvas_as_dict

    presentation = model.presentation
    queue_policy = model.operating.queue
    focus_policy = model.operating.focus
    return {
        "unit": None if unit is None else unit.as_dict(),
        "hierarchy": [
            {
                "preset": level.preset,
                "order": level.order,
                "required": level.required,
                "label": operating.label(model, level.preset, plural=True),
            }
            for level in model.operating.hierarchy
        ],
        "focus": focus,
        "focus_policy": None
        if focus_policy is None
        else {
            "preset": focus_policy.preset,
            "category": focus_policy.category,
            "resolve": focus_policy.resolve,
            "order": focus_policy.order,
        },
        "queue": queue,
        "queue_policy": {
            "presets": list(queue_policy.presets),
            "require": queue_policy.require,
            "focus": queue_policy.focus,
        },
        "execution": {"actions": list(model.operating.execution_actions)},
        "actions": _actions(context.pack),
        "progress": progress,
        "labels": {
            name: {"one": value.one, "many": value.many}
            for name, value in presentation.labels.items()
        },
        "screens": [
            {
                "id": screen.id,
                "kind": screen.kind,
                "title": screen.title,
                "preset": screen.preset,
                "presets": list(screen.presets),
                "group_by": screen.group_by,
            }
            for screen in presentation.screens
        ],
        "fields": {
            role: list(values) for role, values in presentation.fields.items()
        },
        "icons": dict(presentation.icons),
        "colors": dict(presentation.colors),
        "canvas": canvas_as_dict(presentation.canvas),
    }


def item_snapshot(context: Any, slug: str) -> dict[str, Any] | None:
    """One item in the snapshot's shape, for the document drawer."""
    snapshot = build(context)
    for doc in snapshot["tasks"] + snapshot["phases"]:
        if doc["id"] == slug:
            return doc
    return None
