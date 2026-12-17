"""Document writes: add, update, move and link, each through one commit."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from context_rail.context import loops as loop_context
from context_rail.context.references import latest_snapshot, reference_snapshot
from context_rail.core.util import now_iso, slugify
from context_rail.gateway.confirmation import confirmation_phrase, validate_confirmation
from context_rail.gateway.human_gate import is_root_cto, warn_human_only
from context_rail.gateway.handlers.common import (
    alias_arguments,
    anchor_arguments,
    apply_tag_edits,
    compose_doc,
    default_parent,
    doc_frontmatter,
    document_version,
    load_body,
    parse_relations,
    parse_set_values,
    parse_tags,
    prepare_document_fields,
    preset_for,
    protected_change,
    read_doc,
    record_data,
    record_path_for,
    slug_of_path,
    template_body,
    unique_slug,
    validate_actor_write,
    validate_field_values,
    validate_relation_targets,
    versioned_change_record,
    versioned_kind,
)
from context_rail.kernel import gates, rights
from context_rail.kernel.lifecycle import category_of, check_transition
from context_rail.model.cto import SKILL_SCHEMA
from context_rail.model.pack import Preset
from context_rail.model.primitives import RELATIONS
from context_rail.store.doc import Doc, etag
from context_rail.store.index import Index
from context_rail.store.lock import store_lock
from context_rail.store.placement import (
    PlacementContext,
    PlacementError,
    PlacementRequest,
    expected_path,
    expected_paths,
    is_scoped_skill,
)
from context_rail.store.write import ABSENT, Op, WriteRefused, commit, replay, resolve_unique

if TYPE_CHECKING:
    from context_rail.gateway.gateway import Context


def add(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Create one document, or one record for a record preset."""
    preset = preset_for(ctx.pack, args["preset"])
    if preset.primitive == "policy":
        if is_root_cto(ctx):
            warn_human_only(ctx, "add", reason="policy_is_human_only")
        else:
            raise WriteRefused(
                "PERMISSION_DENIED",
                "a charter is created by onboarding, never by 'add'",
                {
                    "reason": "policy_is_human_only",
                    "preset": preset.name,
                    "command": "rail init --answers-file <file>",
                },
            )
    title = args["title"].strip()
    if not title:
        raise WriteRefused("VALIDATION_FAILED", "a document needs a title")
    relations = parse_relations(args["rel"])
    parent = default_parent(ctx, preset, relations)
    if parent is not None:
        relations.setdefault("part_of", []).append(parent)
    fields = parse_set_values(args["set"])
    for generated in ("title", "tags"):
        if generated in fields:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"{generated!r} comes from the add arguments, not --set",
                {"key": generated},
            )
    fields = prepare_document_fields(preset, fields)
    if preset.primitive == "loop":
        loop_context.check_recipe_field(ctx, fields)
    anchors = anchor_arguments(args.get("anchor"), preset.primitive)
    aliases = alias_arguments(args.get("alias"), preset.primitive)
    tags = parse_tags(args["tag"])
    key = args["key"]
    store = ctx.store
    with store_lock(store):
        index = ctx.index
        saved = replay(store, key)
        if saved is not None:
            return _response(store, index, saved)
        body = load_body(args["body_file"])
        if args.get("body_text") is not None:
            body = str(args["body_text"]).replace("\r\n", "\n")
        if preset.name == "skill" or preset.primitive == "actor":
            fields["version"] = _initial_version(fields.get("version"), preset.name)
        if preset.primitive == "actor":
            validate_actor_write(ctx, preset.name, fields, body or "")
        for targets in relations.values():
            for target in targets:
                resolve_unique(index, target)
        validate_relation_targets(index, slugify(title), preset.primitive, relations)
        if preset.primitive == "record":
            result = _add_record(
                ctx,
                index,
                preset,
                title,
                relations,
                fields,
                tags,
                body,
                key,
                actor,
                anchors,
                aliases,
            )
            return _response(store, index, result)
        slug = unique_slug(index, slugify(title))
        if preset.name == "skill":
            _skill_identity(fields, slug)
        if preset.primitive == "item" and preset.container is not True:
            loop_context.check_create_start(
                ctx,
                slug,
                preset.name,
                ctx.pack.workflow_for(preset.name).initial,
                relations.get("runs_in", ()),
            )
        stamp = now_iso()
        try:
            rel = expected_path(
                PlacementContext(
                    manifest=ctx.manifest,
                    pack=ctx.pack,
                    index=index,
                ),
                PlacementRequest(
                    primitive=preset.primitive,
                    preset=preset.name,
                    slug=slug,
                    created=stamp,
                    fields=fields,
                    relations=relations,
                    item=_about_item(relations),
                ),
            )
        except PlacementError as error:
            raise WriteRefused(
                error.write_code, error.message, error.details
            ) from None
        if (store / rel).exists():
            raise WriteRefused("CONFLICT", f"{rel!r} already exists", {"path": rel})
        if preset.primitive == "check" and fields.get("acceptance") is True:
            reason = validate_confirmation("approve", slug, args.get("confirm"))
            if reason is not None:
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    reason,
                    {
                        "slug": slug,
                        "confirm": confirmation_phrase("approve", slug),
                    },
                )
        front: dict[str, Any] = {
            "primitive": preset.primitive,
            "preset": preset.name,
            "title": title,
        }
        if preset.primitive in ("item", "loop"):
            front["status"] = ctx.pack.workflow_for(preset.name).initial
        front["tags"] = list(dict.fromkeys([*preset.tags, *tags]))
        front["created"] = stamp
        front["updated"] = stamp
        for name in RELATIONS:
            if name in relations:
                front[name] = [f"[[{target}]]" for target in relations[name]]
        front.update(fields)
        if anchors:
            front["anchors"] = anchors
        if aliases:
            front["aliases"] = aliases
        if body is None:
            body = template_body(store, ctx.pack, preset, title)
        result = commit(
            store,
            ctx.manifest,
            [Op(rel, compose_doc(front, body), ABSENT)],
            {"kind": "doc.created", "about": [slug], "data": {"path": rel}},
            actor=actor,
            key=key,
            index=index,
        )
    return _response(store, index, result)


def _about_item(relations: Mapping[str, Sequence[str]]) -> str | None:
    """The one item a record is about, for the ``{item.*}`` placement tokens."""
    about = relations.get("about") or ()
    return about[0] if len(about) == 1 else None


def _add_record(
    ctx: Context,
    index: Index,
    preset: Preset,
    title: str,
    relations: dict[str, list[str]],
    fields: dict[str, Any],
    tags: list[str],
    body: str | None,
    key: str | None,
    actor: str,
    anchors: Sequence[str] = (),
    aliases: Sequence[str] = (),
) -> dict[str, Any]:
    """One record-preset add: exactly one immutable record, no mutable document."""
    store = ctx.store
    fields = prepare_document_fields(preset, fields)
    try:
        preview = expected_path(
            PlacementContext(manifest=ctx.manifest, pack=ctx.pack, index=index),
            PlacementRequest(
                primitive="record",
                preset=preset.name,
                slug=slugify(title),
                kind=preset.name,
                record_id="0" * 26,
                at=now_iso(),
                fields=fields,
                relations=relations,
                item=_about_item(relations),
            ),
        )
    except PlacementError as error:
        raise WriteRefused(error.write_code, error.message, error.details) from None
    if not preview.lower().endswith(".md"):
        extra = sorted(name for name in relations if name != "about")
        if tags:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"the {preview!r} placement carries no tags; use a markdown record",
                {"preset": preset.name},
            )
        if body is not None:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"the {preview!r} placement carries no body",
                {"preset": preset.name},
            )
        if extra:
            raise WriteRefused(
                "VALIDATION_FAILED",
                "a JSON record carries only the about relation: " + ", ".join(extra),
                {"preset": preset.name},
            )
        if anchors:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"the {preview!r} placement cannot carry anchors; use a markdown record",
                {"preset": preset.name, "reason": "anchors_not_allowed"},
            )
        if aliases:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"the {preview!r} placement cannot carry aliases; use a markdown record",
                {"preset": preset.name, "reason": "aliases_not_allowed"},
            )
        request = {
            "preset": preset.name,
            "kind": preset.name,
            "about": relations.get("about", []),
            "data": {**fields, "title": title},
        }
    else:
        request = {
            "preset": preset.name,
            "kind": preset.name,
            "about": relations.get("about", []),
            "data": {},
            "title": title,
            "body": (
                body
                if body is not None
                else template_body(store, ctx.pack, preset, title)
            ),
            "slug": unique_slug(index, slugify(title)),
            "tags": list(dict.fromkeys([*preset.tags, *tags])),
            "fields": {
                **fields,
                **({"anchors": list(anchors)} if anchors else {}),
                **({"aliases": list(aliases)} if aliases else {}),
            },
            "relations": {
                name: targets
                for name, targets in relations.items()
                if name != "about"
            },
        }
    return commit(store, ctx.manifest, [], request, actor=actor, key=key, index=index)


def planned_placement_moves(
    ctx: Context, params: Mapping[str, Any], op: str
) -> list[str]:
    """Source paths of descendants an ``update`` or ``link`` would relocate."""
    slug_key = "src" if op == "link" else "slug"
    raw_slug = params.get(slug_key)
    if not isinstance(raw_slug, str) or not raw_slug.strip():
        return []
    try:
        rel = resolve_unique(ctx.index, raw_slug.strip())
        _data, doc = read_doc(ctx.store, rel)
    except (LookupError, WriteRefused, OSError):
        return []
    preset = ctx.pack.presets.get(doc.preset or "")
    if preset is None:
        return []
    fields = dict(doc.fields)
    relations = dict(doc.relations)
    if op == "update":
        try:
            values = parse_set_values(params.get("set") or [])
            fields = prepare_document_fields(preset, {**fields, **values})
        except WriteRefused:
            return []
    elif op == "link":
        name = params.get("rel")
        dst = params.get("dst")
        if not isinstance(name, str) or not isinstance(dst, str) or not dst.strip():
            return []
        targets = list(relations.get(name, ()))
        if params.get("replace"):
            targets = [dst]
        elif params.get("remove"):
            if dst in targets:
                targets.remove(dst)
        elif dst not in targets:
            targets.append(dst)
        if targets:
            relations[name] = tuple(targets)
        else:
            relations.pop(name, None)
    try:
        target = expected_path(
            PlacementContext(manifest=ctx.manifest, pack=ctx.pack, index=ctx.index),
            PlacementRequest(
                primitive=preset.primitive,
                preset=preset.name,
                slug=doc.slug,
                created=doc.created,
                fields=fields,
                relations=relations,
            ),
            allow_existing=True,
        )
    except PlacementError:
        return []
    if target == rel:
        return []
    found, _errors = expected_paths(
        ctx.index, ctx.manifest, ctx.pack, overrides={doc.slug: target}
    )
    current = {
        slug: path
        for slug, path in ctx.index.conn.execute(
            "SELECT slug, path FROM docs WHERE broken = 0 ORDER BY path"
        )
    }
    moved: list[str] = []
    for slug, path in found.items():
        if slug == doc.slug:
            continue
        source = current.get(slug)
        if source is None or source == path or is_scoped_skill(source):
            continue
        moved.append(source)
    return moved


def _placement_ops(
    ctx: Context,
    index: Index,
    preset: Preset,
    doc: Doc,
    rel: str,
    actual: str,
    after: bytes,
    fields: dict[str, Any],
    relations: dict[str, tuple[str, ...]],
) -> tuple[list[Op], str, bool, list[dict[str, str]]]:
    """The edited bytes and every descendant move, or one op when unchanged."""
    try:
        target = expected_path(
            PlacementContext(manifest=ctx.manifest, pack=ctx.pack, index=index),
            PlacementRequest(
                primitive=preset.primitive,
                preset=preset.name,
                slug=doc.slug,
                created=doc.created,
                fields=fields,
                relations=relations,
            ),
            allow_existing=True,
        )
    except PlacementError as error:
        raise WriteRefused(error.write_code, error.message, error.details) from None
    if target == rel:
        return [Op(rel, after, actual)], rel, False, []
    store = ctx.store
    moves = [{"from": rel, "to": target}]
    found, _errors = expected_paths(
        index,
        ctx.manifest,
        ctx.pack,
        overrides={doc.slug: target},
    )
    current = {
        slug: path
        for slug, path in index.conn.execute(
            "SELECT slug, path FROM docs WHERE broken = 0 ORDER BY path"
        )
    }
    ops = [Op(target, after, ABSENT), Op(rel, None, actual)]
    records = False
    for slug, path in found.items():
        if slug == doc.slug:
            continue
        source = current.get(slug)
        if source is None or source == path or is_scoped_skill(source):
            continue
        _check_descendant_reach(ctx, slug, source)
        data = (store / source).read_bytes()
        ops.append(Op(source, None, etag(data)))
        ops.append(Op(path, data, ABSENT))
        moves.append({"from": source, "to": path})
        records = records or source.startswith("records/")
    return ops, target, records, moves


def _check_descendant_reach(ctx: Context, slug: str, source: str) -> None:
    """Refuse to move a descendant the caller may not write.

    A placement change moves the whole subtree, so authorization has to cover
    every document the commit relocates, not only the one the caller named.
    """
    reach = ctx.reach
    if reach is None:
        return
    row = ctx.index.conn.execute(
        "SELECT preset FROM docs WHERE slug = ? AND path = ?", (slug, source)
    ).fetchone()
    if row is None or not reach.can_write(slug, path=source, preset=row[0]):
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"{slug!r} would move outside the bot's write reach",
            {"reason": "move_outside_reach", "slug": slug, "path": source},
        )


def update(
    ctx: Context,
    args: dict[str, Any],
    actor: str,
    *,
    engine_fields: Mapping[str, Any] | None = None,
    extra_records: Sequence[dict[str, Any]] = (),
) -> dict[str, Any]:
    """Change fields, tags or body; never status, identity or a record.

    ``engine_fields`` lets a lifecycle handler change one engine-owned field in
    the same guarded write; callers on the generic surface cannot reach it.
    ``extra_records`` are written in the same commit as the change.
    """
    values = parse_set_values(args["set"])
    if engine_fields:
        values.update(engine_fields)
    edits = args["tag"]
    if "tags" in values and edits:
        raise WriteRefused(
            "VALIDATION_FAILED", "use --tag or --set tags, not both", {"key": "tags"}
        )
    expect = args["expect"]
    key = args["key"]
    store = ctx.store
    with store_lock(store):
        index = ctx.index
        saved = replay(store, key)
        if saved is not None:
            return _response(store, index, saved)
        body = load_body(args["body_file"])
        if args.get("body_text") is not None:
            body = str(args["body_text"]).replace("\r\n", "\n")
        rel = resolve_unique(index, args["slug"])
        data, doc = read_doc(store, rel)
        preset = ctx.pack.presets.get(doc.preset or "")
        merged = {**doc.fields, **values}
        if preset is not None:
            if preset.primitive == "loop" and "recipe" in values:
                loop_context.check_recipe_change(ctx, doc, values)
            merged = prepare_document_fields(preset, merged)
        else:
            validate_field_values(values)
        if doc.primitive == "record":
            raise WriteRefused("INVALID_STATE", "records are immutable", {"path": rel})
        if doc.primitive is None:
            raise WriteRefused(
                "VALIDATION_FAILED", f"{rel!r} has no primitive", {"path": rel}
            )
        if args.get("anchor") and args.get("no_anchors"):
            raise WriteRefused(
                "VALIDATION_FAILED",
                "pass --anchor to replace the anchors or --no-anchors to remove them, not both",
                {"reason": "anchor_conflict"},
            )
        new_anchors = anchor_arguments(args.get("anchor"), doc.primitive)
        if args.get("alias") and args.get("no_aliases"):
            raise WriteRefused(
                "VALIDATION_FAILED",
                "pass --alias to replace the aliases or --no-aliases to remove them, not both",
                {"reason": "alias_flags_conflict"},
            )
        new_aliases = alias_arguments(args.get("alias"), doc.primitive)
        versioned = versioned_kind(doc, rel)
        actual = etag(data)
        if actual != expect:
            raise WriteRefused(
                "CONFLICT",
                f"{rel!r} is at etag {actual}, not {expect}",
                {"path": rel, "expected": expect, "actual": actual},
            )
        if versioned == "skill":
            _refuse_skill_identity_change(values, doc)
        if versioned is not None and "version" in values:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"{rel!r} carries a managed version; a change increments it once",
                {"path": rel},
            )
        front = doc_frontmatter(doc)
        changed = False
        for name, value in merged.items():
            if front.get(name) != value:
                front[name] = value
                changed = True
        if args.get("no_anchors"):
            if "anchors" in front:
                del front["anchors"]
                changed = True
        elif new_anchors and front.get("anchors") != new_anchors:
            front["anchors"] = new_anchors
            changed = True
        if args.get("no_aliases"):
            if "aliases" in front:
                del front["aliases"]
                changed = True
        elif new_aliases and front.get("aliases") != new_aliases:
            front["aliases"] = new_aliases
            changed = True
        tags = apply_tag_edits(list(doc.tags), edits)
        if tags != list(doc.tags):
            front["tags"] = tags
            changed = True
        new_body = doc.body if body is None else body
        if new_body != doc.body:
            changed = True
        if not changed:
            raise WriteRefused(
                "VALIDATION_FAILED", "the update changes nothing", {"path": rel}
            )
        if versioned == "skill":
            _check_skill_payload(front, doc.slug)
        if preset is not None and preset.primitive == "actor":
            validate_actor_write(ctx, preset.name, merged, new_body)
        before_version: int | None = None
        if versioned is not None:
            before_version = document_version(front, rel)
            front["version"] = before_version + 1
        front["updated"] = now_iso()
        after = compose_doc(front, new_body)
        record = None
        if versioned is not None:
            record = versioned_change_record(
                kind=versioned,
                rel=rel,
                before_version=before_version,
                after_version=front["version"],
                before_text=data.decode("utf-8"),
                after_text=after.decode("utf-8"),
                before_etag=actual,
                after_etag=etag(after),
                slug=doc.slug,
            )
        if preset is None:
            ops = [Op(rel, after, actual)]
            records = False
            target = rel
            moves: list[dict[str, str]] = []
        else:
            ops, target, records, moves = _placement_ops(
                ctx,
                index,
                preset,
                doc,
                rel,
                actual,
                after,
                merged,
                doc.relations,
            )
        extra = (
            [_relocation_record(ctx, doc, moves)] if moves else []
        )
        result = commit(
            store,
            ctx.manifest,
            ops,
            record
            or {
                "kind": "doc.updated",
                "about": [doc.slug],
                "data": {"path": target},
            },
            actor=actor,
            key=key,
            index=index,
            extra_records=(*extra, *extra_records),
            allow_record_relocation=records,
        )
    return _response(store, index, result)


def _initial_version(value: Any, preset: str) -> int:
    """The first version a skill or profile carries: one unless stated."""
    if value is None:
        return 1
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"a {preset} version must be a positive integer",
            {"preset": preset, "version": value},
        )
    return value


def _skill_identity(fields: dict[str, Any], slug: str) -> None:
    """Pin a skill's name to its file stem and validate its payload strictly.

    The pinned skill schema refuses a missing description or an unknown tool,
    so a skill that would wedge ``adapters sync`` is refused at write time
    rather than after it is stored.
    """
    supplied = fields.get("name")
    if supplied is not None and supplied != slug:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"a skill's name must equal its file stem {slug!r}",
            {"name": supplied, "slug": slug},
        )
    schema = fields.setdefault("schema", SKILL_SCHEMA)
    if schema != SKILL_SCHEMA:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"a skill carries schema {SKILL_SCHEMA}",
            {"schema": schema},
        )
    fields["name"] = slug
    _check_skill_payload(fields, slug)


def _check_skill_payload(front: dict[str, Any], slug: str) -> None:
    """Refuse a skill frontmatter the pinned schema cannot carry back."""
    description = front.get("description")
    if not isinstance(description, str) or not description.strip():
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"skill {slug!r} needs a non-empty description",
            {"slug": slug, "key": "description"},
        )
    if "allowed_tools" not in front:
        return
    tools = front["allowed_tools"]
    if not isinstance(tools, (list, tuple)) or not all(
        isinstance(tool, str) for tool in tools
    ):
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"skill {slug!r} allowed_tools must be a list of tool ids",
            {"slug": slug, "key": "allowed_tools"},
        )


def _refuse_skill_identity_change(values: dict[str, Any], doc: Doc) -> None:
    """Refuse a skill edit that would separate its name from its file."""
    if "name" in values and values["name"] != doc.slug:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"a skill's name must equal its file stem {doc.slug!r}",
            {"name": values["name"], "slug": doc.slug},
        )
    if "schema" in values and values["schema"] != SKILL_SCHEMA:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"a skill carries schema {SKILL_SCHEMA}",
            {"schema": values["schema"]},
        )


def move(
    ctx: Context,
    args: dict[str, Any],
    actor: str,
    *,
    engine_fields: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Move an item or loop to another status, after the etag and before the lifecycle."""
    target = args["status"]
    resolution = args["resolution"]
    expect = args["expect"]
    key = args["key"]
    store = ctx.store
    with store_lock(store):
        index = ctx.index
        saved = replay(store, key)
        if saved is not None:
            response = _response(store, index, saved)
            status = record_data(index, saved.get("record")).get("to")
            return {**response, "status": status}
        rel = resolve_unique(index, args["slug"])
        data, doc = read_doc(store, rel)
        if doc.primitive == "record":
            raise WriteRefused("INVALID_STATE", "records are immutable", {"path": rel})
        if doc.primitive not in ("item", "loop"):
            raise WriteRefused(
                "VALIDATION_FAILED", f"{rel!r} is not an item or a loop", {"path": rel}
            )
        actual = etag(data)
        if actual != expect:
            raise WriteRefused(
                "CONFLICT",
                f"{rel!r} is at etag {actual}, not {expect}",
                {"path": rel, "expected": expect, "actual": actual},
            )
        workflow = ctx.pack.workflow_for(doc.preset or "")
        reason = check_transition(workflow, doc.status or "", target)
        if reason is not None:
            raise WriteRefused("VALIDATION_FAILED", reason, {"path": rel})
        if resolution is not None and not resolution.strip():
            raise WriteRefused(
                "VALIDATION_FAILED", "a resolution must be non-empty text", {"path": rel}
            )
        if doc.primitive == "loop":
            loop_context.check_loop_move(
                ctx, doc, target, starting=bool(engine_fields)
            )
        else:
            loop_context.check_task_start(
                ctx,
                doc.slug,
                doc.preset or "",
                target,
                category_of(ctx.pack, doc.status or ""),
            )
            loop_context.check_task_done(ctx, doc.slug, doc.preset or "", target)
            _require_gate(ctx, doc, target, actor)
        front = doc_frontmatter(doc)
        front["status"] = target
        if resolution is not None:
            front["resolution"] = resolution
        if engine_fields:
            front.update(engine_fields)
        front["updated"] = now_iso()
        from_category = category_of(ctx.pack, doc.status or "")
        to_category = category_of(ctx.pack, target)
        data_record: dict[str, Any] = {
            "from": doc.status,
            "to": target,
            "from_category": from_category,
            "to_category": to_category,
            "resolution": resolution,
            "workflow": workflow.name,
        }
        if engine_fields:
            data_record["fields"] = dict(engine_fields)
        if doc.primitive in ("item", "loop"):
            snapshot = reference_snapshot(ctx, doc.slug)
            if snapshot or latest_snapshot(ctx, doc.slug) is not None:
                data_record["references"] = snapshot
        result = commit(
            store,
            ctx.manifest,
            [Op(rel, compose_doc(front, doc.body), actual)],
            {
                "kind": "status.changed",
                "about": [doc.slug],
                "data": data_record,
            },
            actor=actor,
            key=key,
            index=index,
        )
    return {**_response(store, index, result), "status": target}


def link(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Add or remove one relation on a mutable document."""
    name = args["rel"]
    if name not in RELATIONS:
        raise WriteRefused(
            "VALIDATION_FAILED", f"unknown relation {name!r}", {"rel": name}
        )
    dst = args["dst"]
    remove = bool(args["remove"])
    replace = bool(args.get("replace"))
    if replace and remove:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "--replace and --remove cannot be combined",
            {"rel": name, "dst": dst},
        )
    expect = args["expect"]
    key = args["key"]
    store = ctx.store
    with store_lock(store):
        index = ctx.index
        saved = replay(store, key)
        if saved is not None:
            return {
                **_response(store, index, saved),
                "rel": name,
                "dst": dst,
                "removed": remove,
            }
        rel = resolve_unique(index, args["src"])
        data, doc = read_doc(store, rel)
        if doc.primitive == "record":
            raise WriteRefused("INVALID_STATE", "records are immutable", {"path": rel})
        actual = etag(data)
        if actual != expect:
            raise WriteRefused(
                "CONFLICT",
                f"{rel!r} is at etag {actual}, not {expect}",
                {"path": rel, "expected": expect, "actual": actual},
            )
        resolve_unique(index, dst)
        if name == "runs_in":
            target = index.conn.execute(
                "SELECT primitive FROM docs WHERE slug = ? ORDER BY path LIMIT 1",
                (dst,),
            ).fetchone()
            if target is not None and target[0] == "loop":
                loop_context.check_membership(ctx, doc.slug, dst, remove=remove)
        if name == "owned_by" and not remove:
            from context_rail.gateway.role_guard import check_assignment

            check_assignment(ctx, doc.slug, dst)
        before = list(doc.relations.get(name, ()))
        if not remove:
            validate_relation_targets(
                index,
                doc.slug,
                doc.primitive,
                {name: [dst] if replace else [*before, dst]},
            )
        targets = list(before)
        replaced = [target for target in before if target != dst] if replace else []
        if replace:
            if before == [dst]:
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    f"{dst!r} is already the only {name!r} target",
                    {"path": rel, "rel": name, "dst": dst},
                )
            targets = [dst]
        elif remove:
            if dst not in targets:
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    f"{dst!r} is not linked by {name!r}",
                    {"path": rel, "rel": name, "dst": dst},
                )
            targets.remove(dst)
        else:
            if dst in targets:
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    f"{dst!r} is already linked by {name!r}",
                    {"path": rel, "rel": name, "dst": dst},
                )
            targets.append(dst)
        front = doc_frontmatter(doc)
        if targets:
            front[name] = [f"[[{target}]]" for target in targets]
        else:
            front.pop(name, None)
        versioned = versioned_kind(doc, rel)
        before_version: int | None = None
        if versioned is not None:
            before_version = document_version(front, rel)
            front["version"] = before_version + 1
        front["updated"] = now_iso()
        after = compose_doc(front, doc.body)
        decision = _decision_record(
            ctx,
            args,
            doc,
            before=_relation_values(before),
            after=_relation_values(targets),
        )
        extra: list[dict[str, Any]] = []
        if versioned is not None:
            extra.append(
                versioned_change_record(
                    kind=versioned,
                    rel=rel,
                    before_version=before_version,
                    after_version=front["version"],
                    before_text=data.decode("utf-8"),
                    after_text=after.decode("utf-8"),
                    before_etag=actual,
                    after_etag=etag(after),
                    slug=doc.slug,
                )
            )
        if decision is not None:
            extra.append(decision)
        preset = ctx.pack.presets.get(doc.preset or "")
        relations_after = dict(doc.relations)
        if targets:
            relations_after[name] = tuple(targets)
        else:
            relations_after.pop(name, None)
        if preset is None:
            ops = [Op(rel, after, actual)]
            records = False
            target_path = rel
            moves: list[dict[str, str]] = []
        else:
            ops, target_path, records, moves = _placement_ops(
                ctx,
                index,
                preset,
                doc,
                rel,
                actual,
                after,
                doc.fields,
                relations_after,
            )
        if moves:
            extra.append(_relocation_record(ctx, doc, moves))
        result = commit(
            store,
            ctx.manifest,
            ops,
            {
                "kind": "relation.changed",
                "about": [doc.slug],
                "data": {
                    "rel": name,
                    "dst": dst,
                    "removed": remove,
                    **({"replaced": replaced} if replace else {}),
                },
            },
            actor=actor,
            key=key,
            index=index,
            extra_records=tuple(extra),
            allow_record_relocation=records,
        )
    return {
        **_response(store, index, result),
        "rel": name,
        "dst": dst,
        "removed": remove,
    }


def _relocation_record(
    ctx: Context, doc: Doc, moves: list[dict[str, str]]
) -> dict[str, Any]:
    """The one audit record for a move, naming every old and new path once."""
    workflow = "default"
    preset = ctx.pack.presets.get(doc.preset or "")
    if preset is not None:
        workflow = preset.workflow
    return {
        "kind": "doc.relocated",
        "about": [doc.slug],
        "data": {
            "schema": 1,
            "workflow": workflow,
            "moves": sorted(moves, key=lambda row: row["from"]),
        },
    }


def _relation_values(targets: Any) -> list[str]:
    """The canonical sorted, de-duplicated values of one technical field."""
    return sorted({target for target in targets if isinstance(target, str)})


def _decision_record(
    ctx: Context,
    args: dict[str, Any],
    doc: Doc,
    *,
    before: list[str],
    after: list[str],
) -> dict[str, Any] | None:
    """The decision Record a reversible relation change appends, if any.

    The class comes from the same facts the gateway authorized, so the handler
    never decides it: a protected document stays human-only and owes no CTO
    decision, and only a class the policy names cto-reversible produces one.
    """
    name = args["rel"]
    policy = ctx.policy
    if policy is None:
        return None
    facts = protected_change(ctx, args, "link", relation=name)
    if facts.decision_id is None:
        return None
    if rights.decision_class("link", facts, policy) != "cto-reversible":
        return None
    dst = args["dst"]
    reason = args["reason"]
    return {
        "preset": "decision",
        "kind": "decision.made",
        "about": [doc.slug],
        "slug": unique_slug(ctx.index, f"{facts.decision_id}-{dst}"),
        "title": f"Dependency on {dst}",
        "body": reason or "",
        "data": {
            "schema": 1,
            "decision_class": "cto-reversible",
            "reason": reason,
            "before": {name: before},
            "after": {name: after},
        },
    }


def _response(store: Path, index: Index, result: dict[str, Any]) -> dict[str, Any]:
    """The response a write returns, rebuilt from saved paths on a replay."""
    written = result.get("written") or []
    path = written[0] if written else record_path_for(index, result.get("record"))
    etag_value = None
    if path is not None:
        try:
            etag_value = etag((store / path).read_bytes())
        except FileNotFoundError:
            etag_value = None
    return {
        "slug": slug_of_path(path) if path else result.get("record"),
        "path": path,
        "etag": etag_value,
        "record": result.get("record"),
    }


def _require_gate(ctx: Context, doc: Doc, target: str, actor: str) -> None:
    """Refuse a move the workflow's gate, or the done/result requirement, does not allow."""
    from context_rail.gateway.handlers.proofs import completion_facts

    policy = ctx.policy
    workflow = ctx.pack.workflow_for(doc.preset or "")
    target_category = category_of(ctx.pack, target)
    results_map = getattr(ctx.model, "results", {}) or {}
    contract_enabled = workflow.name in results_map

    if policy is None:
        if target_category != "done" or not contract_enabled:
            return
        facts = completion_facts(
            ctx,
            doc.slug,
            target,
            workflow_name=workflow.name,
            assessment=False,
        )
        reference_reasons = list(
            gates.reference_reasons(facts.requirements, facts.references)
        )
        if (
            facts.result is not None
            and facts.result.record
            and facts.result.current
            and facts.result.completed
            and not reference_reasons
        ):
            return
        reasons = (
            list(facts.result.reasons)
            if facts.result is not None and facts.result.reasons
            else []
        )
        if not (
            facts.result is not None
            and facts.result.record
            and facts.result.current
            and facts.result.completed
        ):
            reasons.extend(["no current completed producer result was recorded"])
        reasons.extend(reference_reasons)
        raise WriteRefused(
            "BUSINESS_RULE_VIOLATED",
            "the completion result contract is not satisfied",
            {
                "gate": "item_done",
                "path": doc.path,
                "candidate": facts.candidate,
                "missing": ["result"],
                "reasons": reasons,
                "command": f"rail work result {doc.slug} --body-file <file>",
            },
        )

    name = workflow.gate_for(target)
    if name is None:
        if target_category != "done":
            return
        name = (
            "scope_done"
            if doc.slug in policy.project.get("scope", ())
            else "item_done"
        )
    facts = completion_facts(
        ctx,
        doc.slug,
        target,
        workflow_name=workflow.name,
        assessment=False,
    )
    decision = gates.evaluate_gate(
        policy,
        name,
        doc.slug,
        facts.checks,
        facts.review,
        ctx.identity.human,
        facts.candidate,
        result_required=facts.result_required and target_category == "done",
        result=facts.result,
        requirements=facts.requirements,
        references=facts.references,
    )
    if decision.allowed and not facts.missing:
        return
    reasons = list(decision.reasons)
    if facts.missing:
        reasons.append("required check(s) are not declared: " + ", ".join(facts.missing))
    raise WriteRefused(
        "BUSINESS_RULE_VIOLATED",
        f"the {name} gate is not satisfied",
        {
            "gate": name,
            "path": doc.path,
            "candidate": facts.candidate,
            "missing": [*facts.missing, *facts.stale],
            "reasons": reasons,
            "command": _gate_command(
                doc.slug,
                list(facts.missing),
                none_declared=not facts.checks and not facts.missing,
            ),
        },
    )


def _gate_command(
    slug: str, missing: list[str], *, none_declared: bool = False
) -> str:
    """The one command that produces the proof a gate named as missing."""
    if missing:
        return (
            f"rail check declare {missing[0]} --target {slug} "
            f"--spec-file <file> --expect absent"
        )
    if none_declared:
        return (
            f"rail check declare {slug}-check --target {slug} "
            f"--spec-file <file> --expect absent"
        )
    return f"rail check run {slug}"
