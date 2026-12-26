"""Values shared by the handlers: presets, arguments, slugs and document bytes."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from importlib import resources
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

import yaml

from context_rail.core.util import dump_frontmatter, load_yaml, slugify
from context_rail.kernel import gates, rights
from context_rail.kernel.relations import endpoint_problem, reachable
from context_rail.model.cto import Profile, parse_profile
from context_rail.model.anchors import ANCHOR_PRIMITIVES, parse_aliases, parse_anchors
from context_rail.model.errors import ModelError
from context_rail.model.manifest import render_path
from context_rail.model.metadata import (
    prepare_fields,
    validate_engine_fields,
    validate_preset_fields,
)
from context_rail.model.pack import Pack, Preset, canonical_pack_name
from context_rail.model.primitives import BOT_PRESETS, MANAGED_KEYS, RELATIONS
from context_rail.store import query
from context_rail.store.doc import Doc, etag, parse_doc
from context_rail.store.index import Index
from context_rail.store.location import PathEscape, confine, worktree_git_dir
from context_rail.store.write import WriteRefused, resolve_unique

if TYPE_CHECKING:
    from context_rail.context.role_brief import SkillSource
    from context_rail.gateway.gateway import Context


def default_parent(
    ctx: Context,
    preset: Preset,
    relations: dict[str, list[str] | tuple[str, ...]],
) -> str | None:
    """The focus parent an ``add`` takes when the pack's model says so.

    The default applies to the unit and to presets sharing its workflow; a
    container or an unrelated preset (a risk, an asset, a render) stays
    unparented unless the caller passes ``--rel``. An explicit relation always
    wins, and a required hierarchy with no focus refuses rather than guesses.
    """
    if preset.primitive != "item" or preset.container is True:
        return None
    if relations.get("part_of"):
        return None
    model = ctx.model
    unit = model.operating.unit
    if unit is None:
        return None
    declared = ctx.pack.presets.get(unit)
    if declared is None:
        return None
    if preset.name != unit and preset.workflow != declared.workflow:
        return None
    from context_rail.context import operating

    try:
        resolved = operating.resolve_focus(ctx, model)
    except operating.OperatingError as error:
        raise WriteRefused(error.code, error.message, error.details) from None
    if resolved.focus is not None:
        return resolved.focus.slug
    required = any(level.required for level in model.operating.hierarchy)
    if required and model.operating.focus is not None:
        preset_name = model.operating.focus.preset
        raise WriteRefused(
            "NO_FOCUS",
            f"a {preset.name!r} needs a parent {preset_name!r}, and no focus matches",
            {
                "preset": preset.name,
                "hierarchy": preset_name,
                "rel": f"part_of=<{preset_name}>",
                "command": f"rail change add {preset.name} <title> --rel part_of=<{preset_name}>",
            },
        )
    return None


def validate_relation_targets(
    index: Index,
    source_slug: str,
    source_primitive: str | None,
    relations: dict[str, list[str] | tuple[str, ...]],
) -> None:
    """Refuse a typed edge whose endpoints are wrong or that closes a cycle."""
    edges = _part_of_edges(index)
    for relation, targets in relations.items():
        for target in targets:
            path = resolve_unique(index, target)
            row = index.conn.execute(
                "SELECT primitive FROM docs WHERE path = ?", (path,)
            ).fetchone()
            primitive = row[0] if row is not None else None
            problem = endpoint_problem(
                relation,
                source_primitive,
                primitive,
                source_slug=source_slug,
                target_slug=target,
            )
            if problem is not None:
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    problem,
                    {
                        "relation": relation,
                        "source": source_slug,
                        "target": target,
                        "source_primitive": source_primitive,
                        "target_primitive": primitive,
                    },
                )
            if relation == "part_of":
                edges.setdefault(source_slug, []).append(target)
                if reachable(edges, target, source_slug):
                    raise WriteRefused(
                        "CYCLE_DETECTED",
                        f"part_of from {source_slug!r} to {target!r} closes a cycle",
                        {
                            "relation": relation,
                            "source": source_slug,
                            "target": target,
                        },
                    )


def _part_of_edges(index: Index) -> dict[str, list[str]]:
    edges: dict[str, list[str]] = {}
    for source, target in index.conn.execute(
        "SELECT src, dst FROM relations WHERE rel = 'part_of'"
    ):
        edges.setdefault(source, []).append(target)
    return edges


def validate_field_values(fields: dict[str, Any]) -> None:
    """Refuse field values that the written document could not carry back.

    Both checks run before any bytes move: a non-boolean acceptance would leave
    a Check that no longer parses, and an uncompilable input glob would leave
    every read of its proof at ``unknown``.
    """
    try:
        validate_engine_fields(fields)
    except ModelError as exc:
        raise WriteRefused(exc.code, exc.message, exc.details) from None


def validate_preset_field_values(preset: Preset, fields: dict[str, Any]) -> None:
    """Refuse a declared field whose value is outside the preset's enum.

    Undeclared keys stay free text: a Check's ``acceptance`` and ``inputs`` are
    engine fields no pack declares, and teams add their own.
    """
    try:
        validate_preset_fields(preset, fields)
    except ModelError as exc:
        raise WriteRefused(exc.code, exc.message, exc.details) from None


def prepare_document_fields(preset: Preset, fields: dict[str, Any]) -> dict[str, Any]:
    """Merge preset defaults and enforce its metadata contract at the boundary."""
    try:
        return prepare_fields(preset, fields)
    except ModelError as exc:
        raise WriteRefused(exc.code, exc.message, exc.details) from None


def protected_change(
    context: Context,
    params: dict[str, Any],
    op: str,
    *,
    relation: str | None = None,
    paths: Sequence[str] = (),
) -> rights.ChangeFacts:
    """The technical facts of one generic write, from the documents involved.

    A slug that no document carries is left unprotected here; the handler owns
    the NOT_FOUND answer. Acceptance comes from what the write would leave on
    disk: the existing Check's value, or the value the new document receives.
    ``relation`` names the technical field a link changes; only ``depends_on``
    is a reversible decision in the document model today. ``paths`` names every
    other document the write rewrites, so a protected file cannot be reached
    through an unprotected one.
    """
    from context_rail.store.approval import is_acceptance_path, protected_paths

    if op == "add":
        return _add_facts(context, params)
    if op == "relocate":
        protected, acceptance, _targets = relocate_risk(context)
        return rights.ChangeFacts(
            method=op,
            protected=protected,
            acceptance=acceptance,
            decision_id=None,
            budget_increase=False,
        )
    rel = _resolved(context, params)
    acceptance = rel is not None and is_acceptance_path(context.index, rel)
    budget_increase = False
    rights_widening = False
    if op == "update":
        requested = _requested_fields(params.get("set"))
        acceptance = acceptance or requested.get("acceptance") is True
        if rel is not None:
            budget_increase = _budget_increase(context, rel, requested)
            rights_widening = _rights_widening(context, rel, requested)
    members = protected_paths(context)
    touched = rel is not None and rel in members
    moved_acceptance = any(is_acceptance_path(context.index, path) for path in paths)
    return rights.ChangeFacts(
        method=op,
        protected=touched or any(path in members for path in paths),
        acceptance=acceptance or moved_acceptance,
        decision_id="dependency" if relation == "depends_on" else None,
        budget_increase=budget_increase,
        rights_widening=rights_widening,
    )


def relocate_risk(context: Context) -> tuple[bool, bool, tuple[str, ...]]:
    """(protected, acceptance, moved acceptance Check slugs) for a relocate."""
    from context_rail.gateway.handlers.reshape import planned_moves
    from context_rail.store.approval import protected_paths

    moves = planned_moves(context, context.index)
    if not moves:
        return False, False, ()
    members = set(protected_paths(context))
    protected = any(source in members for source, _target in moves)
    slugs: list[str] = []
    for source, _target in moves:
        row = context.index.conn.execute(
            "SELECT slug FROM checks WHERE path = ? AND acceptance = 1", (source,)
        ).fetchone()
        if row is not None:
            slugs.append(row[0])
    targets = tuple(sorted(slugs))
    return protected or bool(targets), bool(targets), targets


def relocate_confirmation(context: Context) -> str | None:
    """The target a human's typed phrase must name before a relocate."""
    protected, _acceptance, targets = relocate_risk(context)
    if len(targets) == 1:
        return targets[0]
    return "relocate" if protected or targets else None


def _add_facts(context: Context, params: dict[str, Any]) -> rights.ChangeFacts:
    preset = context.pack.presets.get(str(params.get("preset") or ""))
    fields = _requested_fields(params.get("set"))
    acceptance = (
        preset is not None
        and preset.primitive == "check"
        and fields.get("acceptance") is True
    )
    budget_increase = (
        preset is not None
        and preset.primitive == "actor"
        and ("budget" in fields or "budgets" in fields)
    )
    rights_widening = (
        not context.role_mode and preset is not None and preset.primitive == "actor"
    )
    primitive = preset.primitive if preset is not None else ""
    return rights.ChangeFacts(
        method="add",
        protected=primitive == "policy",
        acceptance=acceptance,
        decision_id=None,
        budget_increase=budget_increase,
        rights_widening=rights_widening,
    )


def _resolved(context: Context, params: dict[str, Any]) -> str | None:
    slug = params.get("slug") or params.get("src") or params.get("old")
    if not isinstance(slug, str) or not slug.strip():
        return None
    try:
        return resolve_unique(context.index, slug)
    except (LookupError, WriteRefused):
        return None


def _budget_increase(
    context: Context, rel: str, requested: dict[str, Any]
) -> bool:
    """True when a requested profile update raises any budget cap.

    Only applies to actor (profile) docs. ``None`` means unbounded: a
    smaller cap becoming ``None`` (or a larger value) is an increase;
    ``None`` becoming a value is a decrease (stricter). Comparison is
    value-wise on `attempts`, `seconds`, `tokens`, `credits` under
    `budgets`, and `max_chars`/`max_docs` under `budget`.
    """
    if not requested:
        return False
    has_budget_keys = "budgets" in requested or "budget" in requested
    if not has_budget_keys:
        return False
    row = context.index.conn.execute(
        "SELECT primitive FROM docs WHERE path = ?", (rel,)
    ).fetchone()
    if row is None or row[0] != "actor":
        return False
    stored: dict[str, Any] = {}
    for key, value in context.index.conn.execute(
        "SELECT key, value_json FROM fields WHERE path = ?", (rel,)
    ):
        stored[key] = value

    def _json(raw: str) -> Any:
        try:
            return json.loads(raw)
        except ValueError:
            return None

    def _increased(before: Any, after: Any) -> bool:
        if after is None and before is not None:
            return True
        if before is None or after is None:
            return False
        if isinstance(before, (int, float)) and isinstance(after, (int, float)):
            if isinstance(before, bool) or isinstance(after, bool):
                return False
            return after > before
        return False

    for group, caps in (
        ("budgets", ("attempts", "seconds", "tokens", "credits")),
        ("budget", ("max_chars", "max_docs")),
    ):
        if group not in requested:
            continue
        new_raw = requested.get(group)
        old_raw = stored.get(group)
        old_group = _json(old_raw) if isinstance(old_raw, str) else old_raw
        old_group = old_group if isinstance(old_group, dict) else {}
        # A partial `budgets` map is a real request: `parse_profile` fills the
        # omitted caps with None, so every old cap must be compared to it.
        new_group = new_raw if isinstance(new_raw, dict) else {}
        every_cap = caps if group == "budget" else (*caps, *sorted({*old_group, *new_group} - set(caps)))
        for cap in every_cap:
            if group == "budget" and cap not in new_group:
                continue
            after = new_group.get(cap) if cap in new_group else None
            if _increased(old_group.get(cap), after):
                return True
    return False


def _rights_widening(
    context: Context, rel: str, requested: dict[str, Any]
) -> bool:
    """True when an Actor update adds a method the document did not hold."""
    row = context.index.conn.execute(
        "SELECT preset FROM docs WHERE path = ?", (rel,)
    ).fetchone()
    preset = context.pack.presets.get(row[0]) if row is not None else None
    if preset is None or preset.primitive != "actor":
        return False
    stored: dict[str, Any] = {}
    for key, value in context.index.conn.execute(
        "SELECT key, value_json FROM fields WHERE path = ?", (rel,)
    ):
        try:
            stored[key] = json.loads(value)
        except (TypeError, ValueError):
            stored[key] = None
    for key in ("allowed_methods",):
        if key not in requested:
            continue
        before = stored.get(key)
        after = requested.get(key)
        before_set = set(before) if isinstance(before, list) else set()
        after_set = set(after) if isinstance(after, list) else set()
        if not after_set <= before_set:
            return True
    return False


def validate_actor_write(
    ctx: Context, preset: str, fields: dict[str, Any], body: str
) -> None:
    """Refuse an Actor document the parser cannot read, before anything is written."""
    declared = ctx.pack.presets.get(preset)
    if declared is None or declared.primitive != "actor":
        return
    try:
        parse_profile(dict(fields), body=body, role_mode=ctx.role_mode)
    except ModelError as exc:
        raise WriteRefused(exc.code, exc.message, exc.details) from None


def read_refusal(ctx: Context, slug: str, *, path: str | None = None) -> WriteRefused | None:
    """Why a direct read of ``slug`` is outside the caller's reach, or None."""
    if ctx.reach is None:
        return None
    if path is None:
        row = ctx.index.conn.execute(
            "SELECT path, preset FROM docs WHERE slug = ? ORDER BY path LIMIT 1",
            (slug,),
        ).fetchone()
    else:
        row = ctx.index.conn.execute(
            "SELECT path, preset FROM docs WHERE slug = ? AND path = ?",
            (slug, path),
        ).fetchone()
    if row is None:
        from context_rail.gateway.role_guard import reach_hint

        return WriteRefused(
            "PERMISSION_DENIED",
            f"{slug!r} is outside the bot's read reach",
            {
                "reason": "out_of_reach",
                "reach_hint": reach_hint(ctx.reach, ctx.identity.name),
            },
        )
    return read_row_refusal(ctx, slug, path=row[0], preset=row[1])


def slug_or_alias(
    ctx: Context, text: str, *, primitives: Sequence[str] | None = None
) -> tuple[str, str | None]:
    """The slug ``text`` names, and the alias phrase that found it, if any.

    A slug always wins. Otherwise ``text`` is a phrase: one readable document
    holding it as an alias resolves, several are refused with their candidates,
    and none is NOT_FOUND with the command that teaches the project the phrase.
    """
    name = text.strip()
    if ctx.index.conn.execute("SELECT 1 FROM docs WHERE slug = ? LIMIT 1", (name,)).fetchone():
        return name, None
    from context_rail.context.attached import readable

    found: dict[str, dict[str, Any]] = {}
    for row in query.alias_matches(ctx.index, name):
        if (primitives is None or row["primitive"] in primitives) and readable(ctx, row["slug"]):
            found.setdefault(row["slug"], row)
    if len(found) == 1:
        (slug, row), = found.items()
        return slug, row["phrase"]
    if found:
        raise WriteRefused(
            "CONFLICT",
            f"{name!r} is an alias of {len(found)} documents; name one of them",
            {
                "reason": "alias_ambiguous",
                "candidates": [
                    {"slug": slug, "phrase": row["phrase"], "title": row["title"]}
                    for slug, row in found.items()
                ],
            },
        )
    details: dict[str, Any] = {"reason": "not_found"}
    try:
        parse_aliases([name])
    except ModelError:
        pass
    else:
        details["hint"] = f'once you find it: rail alias propose "{name}" <slug>'
    raise WriteRefused("NOT_FOUND", f"nothing is named {name!r}", details)


def read_row_refusal(
    ctx: Context, slug: str, *, path: str, preset: str | None
) -> WriteRefused | None:
    """Why an indexed document row is outside the caller's reach, or None.

    A bot workspace and a task workspace are read through their own scope: a
    bot reads its own folder and the task folders of tasks in its reach, even
    though those paths are not under its graph reach. The caller passes the
    row it already has, so a list never re-reads the index per document.
    """
    from context_rail.gateway.role_guard import reach_hint, scoped_document

    reach = ctx.reach
    if reach is None:
        return None
    if reach.can_read(slug, path=path, preset=preset):
        return None
    scope = scoped_document(ctx, path=path, preset=preset)
    if scope is not None and scope.kind == "bot":
        if scope.bot == ctx.identity.name:
            return None
        return WriteRefused(
            "PERMISSION_DENIED",
            f"bot {scope.bot!r} is outside the bot's read reach",
            {
                "reason": "read_out_of_reach",
                "bot": scope.bot,
                "reach_hint": reach_hint(reach, ctx.identity.name),
            },
        )
    if scope is not None and scope.kind == "task":
        task_row = ctx.index.conn.execute(
            "SELECT path, preset FROM docs WHERE slug = ? ORDER BY path LIMIT 1",
            (scope.task,),
        ).fetchone()
        if task_row is not None and reach.can_read(
            scope.task, path=task_row[0], preset=task_row[1]
        ):
            return None
        return WriteRefused(
            "PERMISSION_DENIED",
            f"task {scope.task!r} is outside the bot's read reach",
            {
                "reason": "read_out_of_reach",
                "task": scope.task,
                "reach_hint": reach_hint(reach, ctx.identity.name),
            },
        )
    return WriteRefused(
        "PERMISSION_DENIED",
        f"{slug!r} is outside the bot's read reach",
        {"reason": "out_of_reach", "reach_hint": reach_hint(reach, ctx.identity.name)},
    )


def _requested_fields(values: Any) -> dict[str, Any]:
    """The frontmatter values a ``--set`` list requests, read without refusing."""
    fields: dict[str, Any] = {}
    for raw in values or ():
        if not isinstance(raw, str):
            continue
        key, separator, text = raw.partition("=")
        if not separator or not key.strip():
            continue
        try:
            fields[key.strip()] = load_yaml(text)
        except yaml.YAMLError:
            continue
    return fields


def preset_for(pack: Pack, name: str) -> Preset:
    """The declared preset, refusing an undeclared name before any path renders."""
    preset = pack.presets.get(name)
    if preset is None:
        raise WriteRefused(
            "VALIDATION_FAILED", f"unknown preset {name!r}", {"preset": name}
        )
    return preset


def parse_relations(values: list[str]) -> dict[str, list[str]]:
    """``["part_of=auth"]`` becomes ``{"part_of": ["auth"]}``."""
    relations: dict[str, list[str]] = {}
    for raw in values:
        name, separator, slug = raw.partition("=")
        name = name.strip()
        slug = slug.strip()
        if not separator or not name or not slug:
            raise WriteRefused("VALIDATION_FAILED", f"{raw!r} is not REL=SLUG")
        if name not in RELATIONS:
            raise WriteRefused(
                "VALIDATION_FAILED", f"unknown relation {name!r}", {"rel": name}
            )
        relations.setdefault(name, []).append(slug)
    return relations


def parse_relation_filters(values: Sequence[str] | str | None) -> tuple[tuple[str, str, str], ...]:
    """``["in:part_of=auth"]`` becomes ``(("in", "part_of", "auth"),)``.

    A bare ``REL=SLUG`` means the matched document points at ``SLUG`` through
    ``REL``; ``out:REL=SLUG`` says the same explicitly, and ``in:REL=SLUG``
    matches documents that ``SLUG`` points at through ``REL``. Every supplied
    filter must match.
    """
    if values is None:
        return ()
    entries = (values,) if isinstance(values, str) else tuple(values)
    parsed: list[tuple[str, str, str]] = []
    for value in entries:
        if not isinstance(value, str):
            raise WriteRefused(
                "VALIDATION_FAILED", f"{value!r} is not a relation filter", {"rel": value}
            )
        left, separator, slug = value.partition("=")
        left, slug = left.strip(), slug.strip()
        direction = "out"
        if left.startswith("in:"):
            direction, left = "in", left[3:].strip()
        elif left.startswith("out:"):
            direction, left = "out", left[4:].strip()
        if not separator or not left or not slug:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"{value!r} is not [in:|out:]REL=SLUG",
                {"rel": value},
            )
        if left not in RELATIONS:
            raise WriteRefused(
                "VALIDATION_FAILED", f"unknown relation {left!r}", {"rel": left}
            )
        parsed.append((direction, left, slug))
    return tuple(parsed)


def parse_set_values(values: list[str]) -> dict[str, Any]:
    """``["estimate=3"]`` becomes ``{"estimate": 3}`` through the safe loader."""
    fields: dict[str, Any] = {}
    for raw in values:
        key, separator, text = raw.partition("=")
        key = key.strip()
        if not separator or not key:
            raise WriteRefused("VALIDATION_FAILED", f"{raw!r} is not KEY=VALUE")
        if key in MANAGED_KEYS:
            raise WriteRefused(
                "VALIDATION_FAILED", f"{key!r} is managed by the engine", {"key": key}
            )
        if key in RELATIONS:
            raise WriteRefused(
                "VALIDATION_FAILED", f"{key!r} is a relation; use --rel", {"key": key}
            )
        if key == "anchors":
            raise WriteRefused(
                "VALIDATION_FAILED",
                "anchors are checked on the way in; use --anchor <path> (repeat), "
                "or --no-anchors to remove them",
                {"key": key, "reason": "use_anchor"},
            )
        if key == "aliases":
            raise WriteRefused(
                "VALIDATION_FAILED",
                "aliases are normalized on the way in; use --alias <phrase> (repeat), "
                "or --no-aliases to remove them",
                {"key": key, "reason": "use_alias"},
            )
        try:
            fields[key] = load_yaml(text)
        except yaml.YAMLError:
            raise WriteRefused(
                "VALIDATION_FAILED", f"cannot read the value of {key!r}", {"key": key}
            ) from None
    return fields


def parse_tags(values: list[str]) -> list[str]:
    """Plain tags for a new document."""
    tags: list[str] = []
    for raw in values:
        name = raw.strip()
        if not name or name[0] in "+-":
            raise WriteRefused(
                "VALIDATION_FAILED", f"{raw!r} is not a tag name", {"tag": raw}
            )
        tags.append(name)
    return tags


def apply_tag_edits(current: list[str], edits: list[str]) -> list[str]:
    """Apply ``+TAG`` / ``-TAG`` edits in order."""
    tags = list(current)
    for raw in edits:
        if len(raw) < 2 or raw[0] not in "+-":
            raise WriteRefused(
                "VALIDATION_FAILED", f"{raw!r} is not +TAG or -TAG", {"tag": raw}
            )
        name = raw[1:].strip()
        if not name:
            raise WriteRefused(
                "VALIDATION_FAILED", f"{raw!r} is not +TAG or -TAG", {"tag": raw}
            )
        if raw[0] == "+":
            if name not in tags:
                tags.append(name)
        elif name in tags:
            tags.remove(name)
        else:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"{name!r} is not a tag on this document",
                {"tag": name},
            )
    return tags


def unique_slug(index: Index, base: str) -> str:
    """``base``, else ``base-2``, ``base-3``… until no document carries it."""
    stem = slugify(base)
    candidate = stem
    suffix = 1
    while index.conn.execute(
        "SELECT 1 FROM docs WHERE slug = ? LIMIT 1", (candidate,)
    ).fetchone():
        suffix += 1
        candidate = f"{stem}-{suffix}"
    return candidate


#: A body, notes or report file argument of ``-`` reads standard input.
STDIN = "-"
STDIN_MAX_BYTES = 262144


def read_stdin(param: str, *, limit: int = STDIN_MAX_BYTES) -> bytes:
    """Standard input up to ``limit`` bytes; a terminal, an MCP channel or more is refused."""
    import sys

    from context_rail.gateway.execution import SERVING

    if SERVING.get():
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"{param} '-' reads standard input, which is the MCP channel here; pass a file",
            {"param": param, "reason": "stdin_unavailable"},
        )
    stream = sys.stdin
    buffer = getattr(stream, "buffer", None)
    if stream is None or buffer is None or stream.isatty():
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"{param} '-' needs piped input, and none is attached",
            {"param": param, "reason": "stdin_unavailable"},
        )
    data = buffer.read(limit + 1)
    if len(data) > limit:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"standard input for {param} exceeds {limit} bytes",
            {"param": param, "limit": limit, "reason": "stdin_too_large"},
        )
    return data


def read_stdin_text(param: str, *, limit: int = STDIN_MAX_BYTES) -> str:
    """Standard input as UTF-8 text, with a leading BOM removed."""
    try:
        return read_stdin(param, limit=limit).decode("utf-8-sig")
    except UnicodeDecodeError:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"standard input for {param} is not valid UTF-8",
            {"param": param, "reason": "not_utf8"},
        ) from None


def load_body(body_file: str | None) -> str | None:
    """The text of ``--body-file``, with CRLF normalized; None when unset."""
    if body_file is None:
        return None
    if body_file == STDIN:
        return read_stdin_text("body_file").replace("\r\n", "\n").replace("\r", "\n")
    path = Path(body_file)
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise WriteRefused(
            "NOT_FOUND", f"body file {str(path)!r} does not exist", {"path": str(path)}
        ) from None
    except OSError as exc:
        raise WriteRefused(
            "VALIDATION_FAILED", f"cannot read body file {str(path)!r}", {"path": str(path)}
        ) from exc
    try:
        return data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError:
        raise WriteRefused(
            "VALIDATION_FAILED", f"body file {str(path)!r} is not UTF-8", {"path": str(path)}
        ) from None


def template_body(store: Path, pack: Pack, preset: Preset, title: str) -> str:
    """The preset's body template with ``{title}`` filled in."""
    template = preset.template.replace("{primitive}", preset.primitive)
    canonical = canonical_pack_name(pack.name)
    for name in dict.fromkeys((pack.name, canonical)):
        local = confine(Path(store) / "packs" / name, template)
        if local.is_file():
            return _rendered(_read_template(local, template), title)
    builtin = resources.files("context_rail").joinpath(
        "packs", canonical, *PurePosixPath(template).parts
    )
    if builtin.is_file():
        return _rendered(_read_template(builtin, template), title)
    raise WriteRefused(
        "VALIDATION_FAILED",
        f"pack {pack.name!r} ships no {template!r} template",
        {"pack": pack.name, "template": template},
    )


def _read_template(source: Any, template: str) -> str:
    try:
        return source.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"the pack template {template!r} is not UTF-8",
            {"template": template},
        ) from None


def _rendered(text: str, title: str) -> str:
    return text.replace("\r\n", "\n").replace("{title}", title)


def doc_frontmatter(doc: Doc) -> dict[str, Any]:
    """The writable frontmatter of a parsed document, in a stable order."""
    front: dict[str, Any] = {"primitive": doc.primitive, "preset": doc.preset}
    if doc.title is not None:
        front["title"] = doc.title
    if doc.status is not None:
        front["status"] = doc.status
    front["tags"] = list(doc.tags)
    if doc.created is not None:
        front["created"] = doc.created
    if doc.updated is not None:
        front["updated"] = doc.updated
    for name in RELATIONS:
        targets = doc.relations.get(name)
        if targets:
            front[name] = [f"[[{target}]]" for target in targets]
    front.update(doc.fields)
    if doc.anchors:
        front["anchors"] = [anchor.text for anchor in doc.anchors]
    if doc.aliases:
        front["aliases"] = list(doc.aliases)
    return front


def anchor_arguments(values: Any, primitive: str | None) -> list[str]:
    """The ``--anchor`` strings, validated for ``primitive``; empty when none."""
    texts = [] if values is None else list(values)
    if not texts:
        return []
    if primitive not in ANCHOR_PRIMITIVES:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "only an item, a note or a record can have anchors",
            {"reason": "anchors_not_allowed", "primitive": primitive},
        )
    try:
        return [anchor.text for anchor in parse_anchors(texts)]
    except ModelError as exc:
        raise WriteRefused(
            exc.code, exc.message, {**(exc.details or {}), "reason": "invalid_anchors"}
        ) from None


def alias_arguments(values: Any, primitive: str | None) -> list[str]:
    """The ``--alias`` phrases, normalized for ``primitive``; empty when none."""
    texts = [] if values is None else list(values)
    if not texts:
        return []
    if primitive not in ANCHOR_PRIMITIVES:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "only an item, a note or a record can have aliases",
            {"reason": "aliases_not_allowed", "primitive": primitive},
        )
    try:
        return list(parse_aliases(texts))
    except ModelError as exc:
        raise WriteRefused(
            exc.code, exc.message, {**(exc.details or {}), "reason": "invalid_aliases"}
        ) from None


def compose_doc(front: dict[str, Any], body: str) -> bytes:
    """Frontmatter plus body as store bytes."""
    return ("---\n" + dump_frontmatter(front) + "---\n" + body).encode("utf-8")


def read_doc(store: Path, rel: str) -> tuple[bytes, Doc]:
    """A document's bytes and parse; a vanished file is a document lookup miss."""
    try:
        data = (store / rel).read_bytes()
    except FileNotFoundError:
        raise LookupError("not_found") from None
    return data, parse_doc(rel, data)


def slug_of_path(rel: str) -> str:
    """The slug a store path carries (``profile.md`` takes its folder's name)."""
    leaf = PurePosixPath(rel)
    if leaf.name == "profile.md":
        return leaf.parent.name or leaf.stem
    return leaf.stem


#: The versioned document kinds and the Record kinds their changes append.
VERSIONED_KINDS = {"skill": "skill.changed", "profile": "profile.changed"}


def is_skill_path(rel: str) -> bool:
    """Whether a note lives under a skills folder and is therefore a skill."""
    parts = PurePosixPath(rel).parts
    return len(parts) > 2 and parts[0] == "workspace" and "skills" in parts[:-1]


def versioned_kind(doc: Doc, rel: str) -> str | None:
    """Which versioned kind one document is, or None for an ordinary document."""
    if doc.primitive == "actor":
        return "profile"
    if doc.preset == "skill":
        return "skill"
    if doc.primitive == "note" and is_skill_path(rel):
        return "skill"
    return None


def document_version(front: dict[str, Any], rel: str) -> int:
    """The positive integer version a versioned document carries."""
    version = front.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"{rel!r} has no positive integer version to increment",
            {"path": rel, "version": version},
        )
    return version


def versioned_change_record(
    *,
    kind: str,
    rel: str,
    slug: str,
    before_version: int,
    after_version: int,
    before_text: str,
    after_text: str,
    before_etag: str,
    after_etag: str,
    reason: str | None = None,
) -> dict[str, Any]:
    """One versioned change Record carrying both complete documents."""
    return {
        "kind": VERSIONED_KINDS[kind],
        "about": [slug],
        "data": {
            "schema": 1,
            "target_class": kind,
            "target": rel,
            "before": before_version,
            "after": after_version,
            "before_etag": before_etag,
            "after_etag": after_etag,
            "before_text": before_text,
            "after_text": after_text,
            "before_digest": hashlib.sha256(before_text.encode("utf-8")).hexdigest(),
            "after_digest": hashlib.sha256(after_text.encode("utf-8")).hexdigest(),
            "reason": reason,
            "reports": [],
            "restored_from_version": None,
        },
    }


def check_gate_state(
    context: Context, row: dict[str, Any], *, worktree: Path | None = None
) -> gates.CheckState:
    """One indexed Check as a gate reads it, with freshness read from files."""
    from context_rail.gateway.handlers.checks import freshness_of

    return gates.CheckState(
        slug=str(row["slug"]),
        passed=bool(row["passed"]),
        freshness=freshness_of(context, row, worktree=worktree),
        candidate=row["candidate_commit"],
        acceptance=bool(row["acceptance"]),
        requires_candidate=row["mode"] in ("cmd", "exists"),
    )


def review_gate_state(
    review: dict[str, Any] | None,
    *,
    current: bool = True,
    reasons: Sequence[str] = (),
) -> gates.ReviewState | None:
    """The newest review of one Item as a gate reads it, or None."""
    if review is None:
        return None
    data = review.get("data") or {}
    raw_candidate = review.get("candidate_commit")
    candidate = str(raw_candidate) if isinstance(raw_candidate, str) and raw_candidate else None
    raw_result = review.get("result_record")
    result_record = str(raw_result) if isinstance(raw_result, str) and raw_result else None
    raw_hash = review.get("result_body_hash")
    result_body_hash = str(raw_hash) if isinstance(raw_hash, str) and raw_hash else None
    return gates.ReviewState(
        verdict=str(review.get("verdict") or ""),
        candidate=candidate,
        reviewer=str(review.get("reviewer") or ""),
        model=str(data.get("reviewer_model") or "") or None,
        implementer=str(data.get("implementer_actor") or "") or None,
        implementer_model=str(data.get("implementer_model") or "") or None,
        result_record=result_record,
        result_body_hash=result_body_hash,
        current=current,
        reasons=tuple(reasons),
    )


def gate_candidate(
    index: Index,
    slug: str,
    review: gates.ReviewState | None,
    states: list[gates.CheckState],
) -> str | None:
    """The commit a gate binds its proofs to for one Item.

    The newest recorded candidate wins, so a review of an older commit cannot
    stand in for later work; a review is then judged against that commit. With
    no candidate the review's commit, then the commit a Check was proven
    against, names the work the gate judged.
    """
    latest = query.latest_candidate(index, slug)
    if latest is not None:
        return str(latest["commit"])
    if review is not None and review.candidate:
        return review.candidate
    return next((state.candidate for state in states if state.candidate), None)


def signing_channel() -> str:
    """How a signing call arrived: a person's terminal, the UI, or an agent."""
    from context_rail.gateway.execution import HAS_TTY, HUMAN_CHANNEL

    if HUMAN_CHANNEL.get():
        return "ui"
    if HAS_TTY.get():
        return "terminal"
    return "agent"


def record_path_for(index: Index, record_id: str | None) -> str | None:
    """The path of a JSON record whose slug is its id."""
    if not isinstance(record_id, str) or not record_id:
        return None
    row = index.conn.execute(
        "SELECT path FROM docs WHERE slug = ? AND primitive = 'record' ORDER BY path LIMIT 1",
        (record_id,),
    ).fetchone()
    return row[0] if row is not None else None


def record_data(index: Index, record_id: Any) -> dict[str, Any]:
    """The ``data`` a record carries, read from the index rather than live state."""
    if not isinstance(record_id, str) or not record_id:
        return {}
    row = index.conn.execute(
        "SELECT f.value_json FROM fields f JOIN docs d ON d.path = f.path "
        "WHERE f.key = 'data' AND d.slug = ? AND d.primitive = 'record' "
        "ORDER BY d.path LIMIT 1",
        (record_id,),
    ).fetchone()
    if row is None:
        return {}
    try:
        value = json.loads(row[0])
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def profile_document(context: Context, name: str) -> tuple[str, str, Profile]:
    """The store's own copy of one Actor profile, its etag and its parse.

    Profiles are store documents, so a brief reads the copy the project
    materialised at onboarding: the shipped profile is never a silent stand-in
    for a store that lacks one.
    """
    candidates: list[tuple[str, bytes, Doc]] = []
    for preset in context.pack.presets.values():
        if preset.primitive != "actor":
            continue
        if (
            preset.name in context.manifest.bot_placement
            or preset.name in context.manifest.task_placement
            or preset.name in BOT_PRESETS
        ):
            continue
        try:
            rel = render_path(
                context.manifest, primitive="actor", preset=preset.name, slug=name
            )
        except ModelError:
            continue
        path = Path(context.store) / rel
        if not path.is_file():
            continue
        data = path.read_bytes()
        doc = parse_doc(rel, data)
        if doc.slug == name:
            candidates.append((rel, data, doc))
    if not candidates:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"unknown profile {name!r}; onboarding ships the {name} profile",
            {"profile": name},
        )
    if len(candidates) > 1:
        raise WriteRefused(
            "CONFLICT",
            f"{name!r} names more than one profile",
            {"paths": sorted(rel for rel, _data, _doc in candidates)},
        )
    rel, data, doc = candidates[0]
    try:
        profile = parse_profile(doc.fields, body=doc.body, role_mode=context.role_mode)
    except ModelError as error:
        raise WriteRefused(error.code, error.message) from None
    return rel, etag(data), profile


def skill_pins(context: Context, profile: Profile) -> list[dict[str, Any]]:
    """Pin every selected skill's source path, version and etag.

    A profile may name a scoped copy; when the store ships only the shared
    source for the same slug, that source is the document the pin describes.
    """
    return [_pin(context, *_skill_source(context, declared)) for declared in profile.skills]


def skill_pins_for(context: Context, declared: Sequence[str]) -> list[dict[str, Any]]:
    """Pin the store's skill notes named by slugs, refusing a missing one."""
    pins: list[dict[str, Any]] = []
    for slug in declared:
        row = context.index.conn.execute(
            "SELECT path FROM docs WHERE slug = ? AND preset = 'skill' "
            "AND broken = 0 ORDER BY path LIMIT 1",
            (slug,),
        ).fetchone()
        if row is None:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"the role names a missing skill note {slug!r}",
                {"skill": slug},
            )
        rel = row[0]
        pins.append(_pin(context, rel, (Path(context.store) / rel).read_bytes()))
    return pins


def skill_pin_for_effective(context: Context, source: SkillSource) -> dict[str, Any]:
    """Pin one effective skill source, refusing a missing or unversioned skill."""
    if source.declared is not None:
        return _pin(context, *_skill_source(context, source.declared))
    return skill_pins_for(context, [source.slug or source.name])[0]


def effective_skill_pins_for(
    context: Context, role_name: str, profile_name: str | None
) -> list[dict[str, Any]]:
    """Pin every effective skill: profile pins first, then the role's skills."""
    from context_rail.context.role_brief import effective_skill_pins

    return [
        skill_pin_for_effective(context, source)
        for source in effective_skill_pins(context, role_name, profile_name)
    ]


def _pin(context: Context, rel: str, data: bytes) -> dict[str, Any]:
    doc = parse_doc(rel, data)
    version = doc.fields.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version <= 0:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"skill {rel!r} carries no positive version",
            {"skill": rel},
        )
    return {"identity": rel, "version": version, "etag": etag(data)}


def _skill_source(context: Context, declared: str) -> tuple[str, bytes]:
    found = _read_confined(context.store, declared)
    if found is not None:
        return declared, found
    raise WriteRefused(
        "VALIDATION_FAILED",
        f"the profile names a missing skill {declared!r}",
        {"skill": declared},
    )


def _read_confined(store: Path, rel: str) -> bytes | None:
    try:
        path = confine(store, rel)
    except PathEscape:
        return None
    return path.read_bytes() if path.is_file() else None


def checkout(ctx: Context, *, action: str) -> tuple[Path, Path]:
    """``(worktree root, git dir)`` of the canonical store, or a refusal."""
    located = worktree_git_dir(ctx.store)
    if located is None:
        raise WriteRefused(
            "INTEGRATION_FAILURE",
            f"{action} needs the canonical store inside a Git worktree",
            {"store": str(ctx.store)},
        )
    return located[1].resolve(), located[0]
