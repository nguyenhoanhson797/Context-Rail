"""Import a project-picture skill export: a picture or a work-plan bundle.

Both files are validated against the active store's pack before anything is
written. A work-plan lands all its documents and one import record in a single
commit; duplicate slugs, unknown presets, malformed fields, bad relation
endpoints, part_of cycles and placement collisions refuse the whole file.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from context_rail.context import loops as loop_context
from context_rail.core.util import now_iso, slugify
from context_rail.gateway.handlers.common import (
    compose_doc,
    default_parent,
    parse_tags,
    prepare_document_fields,
    template_body,
)
from context_rail.gateway.handlers.docs import _initial_version, _skill_identity
from context_rail.gateway.handlers.onboarding import (
    _check_supplied_charter,
    _prepare,
    picture_ops,
    read_answers,
)
from context_rail.kernel.relations import endpoint_problem, reachable
from context_rail.model.fields import mapping, no_unknown, require, schema_version, string
from context_rail.model.policy import parse_answers
from context_rail.model.primitives import MANAGED_KEYS, RELATIONS
from context_rail.store.placement import (
    PlacementContext,
    PlacementError,
    PlacementRequest,
    expected_path,
)
from context_rail.store.write import ABSENT, Op, WriteRefused, commit, replay, resolve_unique

if TYPE_CHECKING:
    from context_rail.gateway.gateway import Context

__all__ = ["import_file"]

_WORK_PLAN_KEYS = ("schema", "pack", "documents")
_DOCUMENT_KEYS = ("ref", "preset", "title", "body", "fields", "tags", "relations")
_ALLOWED_PRIMITIVES = ("item", "note", "check", "loop")
_RESERVED_FIELD_KEYS = frozenset((*MANAGED_KEYS, *RELATIONS, "title", "tags", "anchors", "aliases"))


def import_file(
    ctx: Context, args: dict[str, Any], actor: str
) -> dict[str, Any]:
    """Import one skill-exported JSON file into the active store."""
    key = args.get("key")
    if key is not None:
        saved = replay(ctx.store, key)
        if saved is not None:
            return _replayed(ctx, saved)
    payload = read_answers(Path(args["file"]))
    dry_run = bool(args.get("dry_run"))
    if "documents" in payload:
        return _import_work_plan(ctx, payload, actor, dry_run=dry_run, key=key)
    return _import_picture(ctx, payload, actor, dry_run=dry_run, key=key)


def _import_picture(
    ctx: Context,
    payload: dict[str, Any],
    actor: str,
    *,
    dry_run: bool,
    key: str | None,
) -> dict[str, Any]:
    project_root = ctx.store.parent
    prepared = _prepare(payload, project_root, context=ctx)
    parsed = parse_answers(prepared)
    if parsed["pack"] != ctx.pack.name:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"the picture names pack {parsed['pack']!r}, not {ctx.pack.name!r}",
            {"key": "pack", "expected": ctx.pack.name, "actual": parsed["pack"]},
        )
    ops, info = picture_ops(
        ctx,
        parsed,
        pack_name=ctx.pack.name,
        draft=True,
        include_workspace=False,
    )
    _check_supplied_charter(payload, info)
    conflicts = sorted(
        op.path
        for op in ops
        if op.expect == ABSENT and (ctx.store / op.path).exists()
    )
    if conflicts:
        raise WriteRefused(
            "CONFLICT",
            "the store already has a picture; import a work plan or use a new store",
            {"paths": conflicts},
        )
    approval = "skipped" if parsed["charter"].mode == "solo" else "missing"
    if dry_run:
        return {
            "kind": "picture",
            "pack": ctx.pack.name,
            "dry_run": True,
            "written": [op.path for op in ops],
            "picture": info["picture"],
            "charter": info["charter"],
            "approval": approval,
        }
    record = info["record"]
    record["data"].update({"import_kind": "picture", "pack": ctx.pack.name})
    result = commit(
        ctx.store,
        ctx.manifest,
        ops,
        record,
        actor=actor,
        key=key,
        index=ctx.index,
    )
    return {
        "kind": "picture",
        "pack": ctx.pack.name,
        "store": str(ctx.store),
        "dry_run": False,
        "written": result["written"],
        "record": result["record"],
        "picture": info["picture"],
        "charter": info["charter"],
        "approval": approval,
    }


def _import_work_plan(
    ctx: Context,
    payload: dict[str, Any],
    actor: str,
    *,
    dry_run: bool,
    key: str | None,
) -> dict[str, Any]:
    parsed = _parse_work_plan(payload)
    if parsed["pack"] != ctx.pack.name:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"the work plan names pack {parsed['pack']!r}, not {ctx.pack.name!r}",
            {"key": "pack", "expected": ctx.pack.name, "actual": parsed["pack"]},
        )
    plans = _plan_documents(ctx, parsed["documents"])
    documents = [
        {
            "ref": plan["ref"],
            "slug": plan["slug"],
            "preset": plan["preset"],
            "path": plan["path"],
        }
        for plan in plans
    ]
    if dry_run:
        return {
            "kind": "work-plan",
            "pack": ctx.pack.name,
            "dry_run": True,
            "documents": documents,
            "written": [plan["path"] for plan in plans],
        }
    ops = [Op(plan["path"], plan["data"], ABSENT) for plan in plans]
    record = {
        "kind": "documents.imported",
        "about": [plan["slug"] for plan in plans],
        "data": {
            "schema": 1,
            "import_kind": "work-plan",
            "pack": ctx.pack.name,
            "documents": documents,
        },
    }
    result = commit(
        ctx.store,
        ctx.manifest,
        ops,
        record,
        actor=actor,
        key=key,
        index=ctx.index,
    )
    return {
        "kind": "work-plan",
        "pack": ctx.pack.name,
        "store": str(ctx.store),
        "dry_run": False,
        "documents": documents,
        "written": result["written"],
        "record": result["record"],
    }


def _parse_work_plan(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        data = mapping(payload, "work plan")
        schema_version(data, 1, "work plan")
        no_unknown(data, _WORK_PLAN_KEYS, "work plan")
        require(data, ("pack", "documents"), "work plan")
        pack = string(data["pack"], "work plan.pack")
        raw_documents = data["documents"]
        if not isinstance(raw_documents, list):
            raise WriteRefused(
                "VALIDATION_FAILED",
                "work plan.documents must be a list",
                {"key": "work plan.documents"},
            )
        if not raw_documents:
            raise WriteRefused(
                "VALIDATION_FAILED",
                "work plan.documents must not be empty",
                {"key": "work plan.documents"},
            )
        documents: list[dict[str, Any]] = []
        refs: set[str] = set()
        for index, raw in enumerate(raw_documents):
            where = f"work plan.documents[{index}]"
            entry = mapping(raw, where)
            no_unknown(entry, _DOCUMENT_KEYS, where)
            require(entry, ("ref", "preset", "title"), where)
            ref = string(entry["ref"], f"{where}.ref")
            if ref in refs:
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    f"work plan repeats document ref {ref!r}",
                    {"key": f"{where}.ref", "ref": ref},
                )
            refs.add(ref)
            preset = string(entry["preset"], f"{where}.preset")
            title = string(entry["title"], f"{where}.title").strip()
            body = entry.get("body")
            if body is not None and not isinstance(body, str):
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    f"{where}.body must be a string",
                    {"key": f"{where}.body", "ref": ref},
                )
            fields = mapping(entry.get("fields", {}), f"{where}.fields")
            raw_tags = entry.get("tags", [])
            if not isinstance(raw_tags, list) or not all(
                isinstance(tag, str) for tag in raw_tags
            ):
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    f"{where}.tags must be a list of strings",
                    {"key": f"{where}.tags", "ref": ref},
                )
            raw_relations = mapping(entry.get("relations", {}), f"{where}.relations")
            relations: dict[str, list[str]] = {}
            for name, targets in raw_relations.items():
                if name not in RELATIONS:
                    raise WriteRefused(
                        "VALIDATION_FAILED",
                        f"unknown relation {name!r}",
                        {"relation": name, "ref": ref},
                    )
                if not isinstance(targets, list) or not targets:
                    raise WriteRefused(
                        "VALIDATION_FAILED",
                        f"{where}.relations.{name} must be a non-empty list of refs or slugs",
                        {"relation": name, "ref": ref},
                    )
                for target in targets:
                    if not isinstance(target, str) or not target.strip():
                        raise WriteRefused(
                            "VALIDATION_FAILED",
                            f"{where}.relations.{name} targets must be non-empty strings",
                            {"relation": name, "ref": ref},
                        )
                relations[name] = list(targets)
            documents.append(
                {
                    "ref": ref,
                    "preset": preset,
                    "title": title,
                    "body": body,
                    "fields": dict(fields),
                    "tags": list(raw_tags),
                    "relations": relations,
                }
            )
        return {"pack": pack, "documents": documents}
    except WriteRefused:
        raise
    except Exception as exc:
        if hasattr(exc, "code") and hasattr(exc, "message"):
            raise WriteRefused(
                exc.code, exc.message, getattr(exc, "details", None)
            ) from None
        raise


def _plan_documents(
    ctx: Context, documents: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    index = ctx.index
    stamp = now_iso()
    batch_slugs: dict[str, str] = {}
    used_slugs: dict[str, str] = {}
    plans: list[dict[str, Any]] = []
    for document in documents:
        ref = document["ref"]
        preset = ctx.pack.presets.get(document["preset"])
        if preset is None:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"work plan document {ref!r} uses unknown preset {document['preset']!r}",
                {"ref": ref, "preset": document["preset"]},
            )
        if preset.primitive not in _ALLOWED_PRIMITIVES:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"work plan cannot import preset {preset.name!r} of primitive {preset.primitive!r}",
                {"ref": ref, "preset": preset.name, "primitive": preset.primitive},
            )
        raw_fields = document["fields"]
        bad = sorted(set(raw_fields) & _RESERVED_FIELD_KEYS)
        if bad:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"work plan document {ref!r} may not set field(s): " + ", ".join(bad),
                {"ref": ref, "fields": bad},
            )
        fields = prepare_document_fields(preset, raw_fields)
        if preset.name == "skill":
            fields["version"] = _initial_version(fields.get("version"), preset.name)
        if preset.primitive == "loop":
            loop_context.check_recipe_field(ctx, fields)
        if preset.primitive == "check" and fields.get("acceptance") is True:
            raise WriteRefused(
                "VALIDATION_FAILED",
                "an acceptance Check is a human-only write; acceptance Checks are not importable",
                {"ref": ref, "preset": preset.name, "reason": "acceptance_check_human_only"},
            )
        slug = slugify(document["title"])
        if slug in used_slugs:
            raise WriteRefused(
                "CONFLICT",
                f"work plan documents {used_slugs[slug]!r} and {ref!r} resolve to the same slug {slug!r}",
                {"ref": ref, "other_ref": used_slugs[slug], "slug": slug},
            )
        existing = index.conn.execute(
            "SELECT 1 FROM docs WHERE slug = ? LIMIT 1", (slug,)
        ).fetchone()
        if existing is not None:
            raise WriteRefused(
                "CONFLICT",
                f"work plan document {ref!r} title resolves to slug {slug!r}, which already exists",
                {"ref": ref, "slug": slug},
            )
        tags = parse_tags(document["tags"])
        if preset.name == "skill":
            _skill_identity(fields, slug)
        used_slugs[slug] = ref
        batch_slugs[ref] = slug
        plans.append(
            {
                "ref": ref,
                "slug": slug,
                "preset": preset.name,
                "preset_obj": preset,
                "title": document["title"],
                "body": document["body"],
                "fields": fields,
                "tags": tags,
                "raw_relations": document["relations"],
            }
        )

    existing_primitives: dict[str, str] = {}
    edges: dict[str, list[str]] = {}
    for source, target in index.conn.execute(
        "SELECT src, dst FROM relations WHERE rel = 'part_of'"
    ):
        edges.setdefault(source, []).append(target)

    def resolve_target(ref: str, relation: str, target: str) -> tuple[str, str]:
        if target in batch_slugs:
            slug = batch_slugs[target]
            plan = next(item for item in plans if item["ref"] == target)
            return slug, plan["preset_obj"].primitive
        try:
            path = resolve_unique(index, target)
        except LookupError:
            raise WriteRefused(
                "NOT_FOUND",
                f"relation {relation!r} on {ref!r} names {target!r}, "
                "which is neither a ref in this file nor a store slug",
                {"ref": ref, "relation": relation, "target": target},
            ) from None
        row = index.conn.execute(
            "SELECT slug, primitive FROM docs WHERE path = ?", (path,)
        ).fetchone()
        if row is None:
            raise WriteRefused(
                "NOT_FOUND",
                f"relation {relation!r} on {ref!r} names {target!r}, which is not indexed",
                {"ref": ref, "relation": relation, "target": target},
            )
        existing_primitives[row[0]] = row[1]
        return row[0], row[1]

    for plan in plans:
        relations: dict[str, list[str]] = {}
        for relation, targets in plan["raw_relations"].items():
            resolved: list[str] = []
            for target in targets:
                resolved.append(resolve_target(plan["ref"], relation, target)[0])
            relations[relation] = resolved
        parent = default_parent(ctx, plan["preset_obj"], relations)
        if parent is not None:
            relations.setdefault("part_of", [])
            if parent not in relations["part_of"]:
                relations["part_of"].append(parent)
        plan["relations"] = relations

        primitive = plan["preset_obj"].primitive
        for relation, targets in relations.items():
            for target in targets:
                target_plan = next(
                    (item for item in plans if item["slug"] == target), None
                )
                if target_plan is not None:
                    target_primitive = target_plan["preset_obj"].primitive
                else:
                    target_primitive = existing_primitives.get(target)
                    if target_primitive is None:
                        path = resolve_unique(index, target)
                        row = index.conn.execute(
                            "SELECT primitive FROM docs WHERE path = ?", (path,)
                        ).fetchone()
                        target_primitive = row[0] if row is not None else None
                problem = endpoint_problem(
                    relation,
                    primitive,
                    target_primitive,
                    source_slug=plan["slug"],
                    target_slug=target,
                    source_container=plan["preset_obj"].container is True,
                )
                if problem is not None:
                    raise WriteRefused(
                        "VALIDATION_FAILED",
                        problem,
                        {
                            "ref": plan["ref"],
                            "relation": relation,
                            "source": plan["slug"],
                            "target": target,
                            "source_primitive": primitive,
                            "target_primitive": target_primitive,
                        },
                    )
                if relation == "part_of":
                    edges.setdefault(plan["slug"], []).append(target)

    for plan in plans:
        for target in plan["relations"].get("part_of", []):
            if target == plan["slug"] or reachable(edges, target, plan["slug"]):
                raise WriteRefused(
                    "CYCLE_DETECTED",
                    f"part_of from {plan['slug']!r} to {target!r} closes a cycle",
                    {
                        "ref": plan["ref"],
                        "relation": "part_of",
                        "source": plan["slug"],
                        "target": target,
                    },
                )

    planned_paths: dict[str, str] = {}
    for plan in plans:
        preset = plan["preset_obj"]
        if preset.primitive == "item" and preset.container is not True:
            loop_context.check_create_start(
                ctx,
                plan["slug"],
                preset.name,
                ctx.pack.workflow_for(preset.name).initial,
                plan["relations"].get("runs_in", ()),
            )
        try:
            path = expected_path(
                PlacementContext(
                    manifest=ctx.manifest,
                    pack=ctx.pack,
                    index=index,
                ),
                PlacementRequest(
                    primitive=preset.primitive,
                    preset=preset.name,
                    slug=plan["slug"],
                    created=stamp,
                    fields=plan["fields"],
                    relations=plan["relations"],
                    item=_about_item(plan["relations"]),
                ),
            )
        except PlacementError as error:
            raise WriteRefused(
                error.write_code, error.message, {"ref": plan["ref"], **error.details}
            ) from None
        if path in planned_paths:
            raise WriteRefused(
                "CONFLICT",
                f"work plan documents {planned_paths[path]!r} and {plan['ref']!r} "
                f"both place at {path!r}",
                {"ref": plan["ref"], "other_ref": planned_paths[path], "path": path},
            )
        if (ctx.store / path).exists():
            raise WriteRefused(
                "CONFLICT",
                f"{path!r} already exists",
                {"path": path, "ref": plan["ref"]},
            )
        planned_paths[path] = plan["ref"]
        front: dict[str, Any] = {
            "primitive": preset.primitive,
            "preset": preset.name,
            "title": plan["title"],
        }
        if preset.primitive in ("item", "loop"):
            front["status"] = ctx.pack.workflow_for(preset.name).initial
        front["tags"] = list(dict.fromkeys([*preset.tags, *plan["tags"]]))
        front["created"] = stamp
        front["updated"] = stamp
        for name in RELATIONS:
            if name in plan["relations"]:
                front[name] = [f"[[{target}]]" for target in plan["relations"][name]]
        front.update(plan["fields"])
        body = plan["body"]
        if body is None:
            body = template_body(ctx.store, ctx.pack, preset, plan["title"])
        else:
            body = body.replace("\r\n", "\n").replace("\r", "\n")
        plan["path"] = path
        plan["data"] = compose_doc(front, body)
    return plans


def _about_item(relations: dict[str, list[str]]) -> str | None:
    about = relations.get("about") or ()
    return about[0] if len(about) == 1 else None


def _replayed(ctx: Context, saved: dict[str, Any]) -> dict[str, Any]:
    data = _record_data(ctx.store, saved.get("record"))
    kind = data.get("import_kind") or ("work-plan" if "documents" in data else "picture")
    value: dict[str, Any] = {
        "kind": kind,
        "pack": data.get("pack") or ctx.pack.name,
        "store": str(ctx.store),
        "dry_run": False,
        "written": list(saved.get("written") or []),
        "record": saved.get("record"),
    }
    if "documents" in data:
        value["documents"] = data["documents"]
    if "picture" in data:
        value["picture"] = data["picture"]
        value["charter"] = data.get("charter", "charter")
        value["approval"] = data.get("approval", "missing")
    return value


def _record_data(store: Path, record_id: Any) -> dict[str, Any]:
    if not isinstance(record_id, str) or not record_id:
        return {}
    for path in sorted((Path(store) / "records").rglob(f"{record_id}.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        data = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(data, dict):
            return data
    return {}
