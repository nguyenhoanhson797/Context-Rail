"""The doctor's integrity checks over the index, plus the JSON record digests.

Each issue is ``{"severity", "code", "path", "message", "fix"}``; ``fix`` names
the command that resolves it when one exists. Issues are sorted by
``(path, code)`` and the returned list is capped at :data:`ISSUE_CAP`, while
``counts`` always reports every issue found.

Unreadable documents suppress the checks that would need their fields, so one
broken file reports one problem instead of a cascade. An unparseable charter
reports ``policy_invalid`` alone: the approval and gate checks read the policy,
and none of them may guess at what an invalid policy means. Records are
historical bytes: their relations may name slugs that no longer exist, so
``broken_relation`` applies to mutable documents only. Reading store content is
confined to what a check cannot get from the index: JSON record digests, the
charter fields, actor profiles, the packs policy and the generated adapter
files.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from context_rail.model.errors import ModelError
from context_rail.model.manifest import Manifest
from context_rail.model.pack import Pack, Preset
from context_rail.model.primitives import FINISHED_CATEGORIES, PRIMITIVES
from context_rail.model.seats import HUMAN, SEAT_GRANTED
from context_rail.store.placement import (
    PlacementError,
    expected_paths,
    is_scoped_skill,
)
from context_rail.doctor import stage2
from context_rail.store.doc import (
    BAD_ENCODING,
    INVALID_ALIASES,
    INVALID_ANCHORS,
    PARSE_ERROR,
    UNKNOWN_RELATION,
    parse_doc,
    record_digest,
    record_frontmatter,
)
from context_rail.store.index import INVALID_PAYLOAD, Index
from context_rail.store.location import local_dir
from context_rail.store.sessions import iter_sessions

__all__ = ["ISSUE_CAP", "SEVERITIES", "gate_report", "run_doctor"]

ISSUE_CAP = 100

SEVERITIES: dict[str, str] = {
    PARSE_ERROR: "error",
    BAD_ENCODING: "error",
    "unknown_primitive": "error",
    "missing_title": "error",
    "unknown_status": "error",
    "duplicate_slug": "error",
    "broken_relation": "error",
    UNKNOWN_RELATION: "error",
    INVALID_ANCHORS: "error",
    INVALID_ALIASES: "error",
    "anchor_unresolved": "warning",
    "anchor_unchecked": "warning",
    "alias_conflict": "warning",
    "record_tampered": "error",
    "intent_pending": "error",
    "approval_missing": "error",
    "approval_mismatch": "error",
    "approval_unsigned": "warning",
    "policy_invalid": "error",
    "daemon_stale": "warning",
    "store_untracked": "warning",
    "check_invalid": "error",
    "check_stale": "warning",
    "check_unknown": "warning",
    "check_untracked": "warning",
    "review_invalid": "error",
    "report_untriaged": "warning",
    "budget_exceeded": "warning",
    "effort_unreported": "warning",
    "profile_invalid": "error",
    "profile_skill_missing": "warning",
    "adapter_modified": "warning",
    "gate_bypassed": "error",
    "placement_mismatch": "warning",
    "placement_unresolved": "error",
    "placement_ambiguous": "error",
    "placement_cycle": "error",
    "placement_invalid": "error",
    "placement_historical": "warning",
    "required_field_missing": "error",
    "required_field_invalid": "error",
    "record_metadata_missing": "warning",
    "record_metadata_invalid": "warning",
    "container_unset": "warning",
    "container_inconsistent": "warning",
    "quality_gate_unknown": "error",
    "quality_legacy": "warning",
    "constitution_drift": "warning",
    "relation_type": "warning",
    "protected_file_moved": "warning",
    "unknown_preset": "warning",
    "preset_field_hint": "warning",
    "focus_missing": "warning",
    "focus_ambiguous": "warning",
    "orphan_unit": "warning",
    "empty_container": "warning",
    "hierarchy_placement": "error",
    "surface_invalid": "warning",
    "progress_invalid": "error",
    "execution_failed": "warning",
    "execution_missing": "warning",
    "seat_role_unknown": "error",
    "seat_anchor_missing": "error",
    "role_skill_missing": "warning",
    "session_stale": "warning",
    "master_missing": "error",
    "hosted_workspace_stale": "warning",
    "bot_artifact_unexpected": "warning",
    "session_seat_revoked": "warning",
    "marker_tracked": "warning",
    "loop_recipe_unknown": "error",
    "loop_gate_unknown": "error",
    "loop_step_preset_unknown": "warning",
    "loop_member_missing": "error",
    "task_two_loops": "error",
}

SEVERITIES.update(stage2.SEVERITY)

_REPAIR = "rail ops repair"
_APPROVE = (
    'rail approve charter --confirm "APPROVE charter" --confirmer <you>; '
    'after a pack change, also rail approve pack:<name> --confirm "APPROVE pack:<name>"'
)
_RELOCATE = "rail change repath"
_TRIAGE = "rail work triage"
_EFFORT_FIX = (
    "state at least one known numeric usage counter in the result body's leading "
    "block (for example usage: {tokens: 12}), or duration_s; an all-unknown map "
    "is still reported as unreported. Then record the result again"
)
_CHARTER = "charter.md"
_BROKEN = frozenset({PARSE_ERROR, BAD_ENCODING})
_FRESHNESS_CODES = {
    "stale": "check_stale",
    "unknown": "check_unknown",
    "untracked": "check_untracked",
}


@dataclass(frozen=True)
class _Row:
    """One indexed document, with its recorded parser problems."""

    path: str
    slug: str
    primitive: str | None
    preset: str | None
    title: str | None
    status: str | None
    category: str | None
    problems: tuple[str, ...]


def run_doctor(store: Path, manifest: Manifest, pack: Pack, ix: Index) -> dict[str, Any]:
    """Every issue this store has, sorted by ``(path, code)`` and counted whole."""
    store = Path(store)
    context = _context(store, manifest, pack, ix)
    rows = _rows(ix)
    slugs = _slugs(rows)
    relations = _relations(ix)
    fields = _fields(ix)
    known = set(slugs)
    expected, placement_errors = expected_paths(ix, manifest, pack)
    by_slug = {row.slug: row for row in rows}
    categories = {row.slug: row.category for row in rows}
    children: dict[str, set[str]] = {}
    by_path = {row.path: row.slug for row in rows}
    for src_path, dst in ix.conn.execute(
        "SELECT src_path, dst FROM relations WHERE rel = 'part_of'"
    ):
        source = by_path.get(src_path)
        if source is not None and source != dst:
            children.setdefault(dst, set()).add(source)
    errors_by_slug = {
        by_slug[error.details["slug"]].slug: error
        for error in placement_errors
        if error.details.get("slug") in by_slug
    }

    issues: list[dict[str, Any]] = []
    for row in rows:
        issues.extend(
            _doc_issues(
                store,
                manifest,
                pack,
                row,
                known,
                relations,
                fields,
                expected.get(row.slug),
                errors_by_slug.get(row.slug),
                children,
                categories,
            )
        )
    issues.extend(_duplicate_issues(slugs))
    issues.extend(_relation_type_issues(rows, relations))
    issues.extend(_intent_issues(store))
    issues.extend(_daemon_issues(store))
    issues.extend(_tracking_issues(store, manifest))
    policy_issues, policy = _policy(context)
    issues.extend(policy_issues)
    if policy is not None:
        if getattr(policy, "mode", "full") != "solo":
            issues.extend(_approval_issues(context))
        issues.extend(_constitution_issues(context))
        issues.extend(_protected_moved_issues(context, policy))
        issues.extend(_gate_issues(context, policy))
        issues.extend(_quality_gate_issues(pack, policy))
        issues.extend(_quality_legacy_issues(rows, pack, policy))
    elif not policy_issues:
        issues.extend(_gate_issues(context, None))
    issues.extend(_check_issues(context, ix))
    issues.extend(_review_issues(ix, policy))
    issues.extend(_budget_issues(ix, policy))
    issues.extend(_effort_issues(context, ix))
    issues.extend(_report_issues(ix))
    issues.extend(
        _operating_issues(store, manifest, pack, rows, relations, children, ix)
    )
    issues.extend(_loop_issues(pack, rows, fields, policy, ix))
    issues.extend(_anchor_issues(store, ix))
    issues.extend(_alias_conflict_issues(ix))
    issues.extend(_profile_issues(context, rows))
    issues.extend(_seat_issues(store, pack, ix))
    issues.extend(_bot_workspace_issues(store, pack, ix))
    issues.extend(_adapter_issues(store, ix))
    issues.extend(stage2.issues(store, manifest, pack, ix))
    issues.sort(key=lambda issue: (issue["path"], issue["code"]))

    counts = {"error": 0, "warning": 0, "info": 0}
    for issue in issues:
        counts[issue["severity"]] += 1
    return {"issues": issues[:ISSUE_CAP], "counts": counts}


def gate_report(
    store: Path, manifest: Manifest, pack: Pack, ix: Index
) -> list[dict[str, Any]]:
    """Every closed Item's current gate decision, bounded and read from the index."""
    context = _context(Path(store), manifest, pack, ix)
    policy_issues, policy = _policy(context)
    if policy_issues:
        return []
    return [_gate_row(context, policy, slug, path) for path, slug in _closed_items(ix)]


def _context(store: Path, manifest: Manifest, pack: Pack, ix: Index) -> Any:
    """The read-only slice of a gateway context the doctor's checks need."""
    from context_rail.model.cache import cached_project
    from context_rail.model.compiler import _placement
    from context_rail.model.presentation import load_presentation

    try:
        presentation = load_presentation(pack.name, Path(store), pack)
        model = cached_project(pack, presentation, placement=_placement(manifest))
    except ModelError:
        model = None
    return SimpleNamespace(
        store=Path(store),
        manifest=manifest,
        pack=pack,
        index=ix,
        model=model,
        role_mode=bool(pack.operating and pack.operating.roles),
    )


def _protected_moved_issues(context: Any, policy: Any) -> list[dict[str, Any]]:
    """A relocated document still listed by its old protected path."""
    protected = set(policy.protected_files)
    from context_rail.store import query

    issues: list[dict[str, Any]] = []
    rows = context.index.conn.execute(
        "SELECT d.path FROM docs d JOIN fields k ON k.path = d.path "
        "AND k.key = 'kind' WHERE k.value_json = ? "
        "ORDER BY d.record_at DESC LIMIT 50",
        ('"doc.relocated"',),
    ).fetchall()
    for (path,) in rows:
        data = query.record_data(context.index, path)
        for move in data.get("moves") or ():
            if not isinstance(move, dict):
                continue
            source, target = move.get("from"), move.get("to")
            if source in protected and target not in protected:
                issues.append(
                    _issue(
                        "protected_file_moved",
                        str(target),
                        f"the protected path {source!r} moved to {target!r}; "
                        "a human must update the charter",
                    )
                )
    return issues


def _constitution_issues(context: Any) -> list[dict[str, Any]]:
    """Protected paths whose newest scoped approval no longer matches."""
    from context_rail.store import query
    from context_rail.store.approval import constitution_state

    records = query.approval_records(context.index)
    scoped = any(
        isinstance(record.get("data"), dict)
        and (record["data"].get("scope") or "charter") != "charter"
        for record in records
    )
    if not scoped:
        return []
    state = constitution_state(context)
    if state["state"] != "mismatch":
        return []
    return [
        _issue(
            "constitution_drift",
            row["path"],
            f"the protected path is {row['state']} since its newest approval",
            fix=_APPROVE,
        )
        for row in state["drift"]
    ]


def _quality_gate_issues(pack: Pack, policy: Any) -> list[dict[str, Any]]:
    """Every workflow rule that names a gate the charter does not declare."""
    from context_rail.model.policy import quality_problems

    return [
        _issue("quality_gate_unknown", "pack.yaml", message)
        for message in quality_problems(pack, policy)
    ]


def _quality_legacy_issues(
    rows: list[_Row], pack: Pack, policy: Any
) -> list[dict[str, Any]]:
    """A done gate still chosen by the legacy scope-slug rule, not the workflow."""
    scope = set(policy.project.get("scope") or ())
    issues: list[dict[str, Any]] = []
    for row in rows:
        if row.primitive != "item" or row.preset not in pack.presets:
            continue
        if row.slug not in scope or row.category != "done":
            continue
        workflow = pack.workflow_for(row.preset)
        if not workflow.quality or workflow.gate_for(row.status or "") is not None:
            continue
        issues.append(
            _issue(
                "quality_legacy",
                row.path,
                "the done gate still comes from the scope-slug rule; give the "
                f"{workflow.name!r} workflow a quality rule for {row.status!r}",
            )
        )
    return issues


_ANCHORS_SHOWN = 5


def _anchor_issues(store: Path, ix: Index) -> list[dict[str, Any]]:
    """Live anchors whose code is gone, and one note when some cannot be checked.

    A path is checked against the snapshot and the worktree; a symbol or a glob
    only against a snapshot of the current HEAD, because an older one cannot
    tell a renamed symbol from one added since.
    """
    from contextlib import nullcontext

    from context_rail.core.locate import worktree_git_dir
    from context_rail.store import query
    from context_rail.store.codegraph import freshness, open_graph
    from context_rail.store.location import StoreLocationError

    rows = ix.conn.execute(
        "SELECT a.path, a.slug, a.form, a.file, a.symbol, a.pattern, a.text "
        "FROM anchors a JOIN docs d ON d.path = a.path WHERE d.broken = 0 "
        "ORDER BY a.path, a.text"
    ).fetchall()
    if not rows:
        return []
    live = query.live_rule_slugs(ix, {row[1] for row in rows})
    rows = [row for row in rows if row[1] in live]
    if not rows:
        return []
    graph = None
    current = False
    try:
        state = freshness(store)
        if state["graph"] is not None:
            graph = open_graph(store, state["graph"])
            current = graph is not None and state["state"] == "fresh"
    except StoreLocationError:
        graph = None
    located = worktree_git_dir(store)
    worktree = None if located is None else located[1]
    missing: dict[str, tuple[str, list[str]]] = {}
    unchecked = 0
    with graph if graph is not None else nullcontext():
        for path, slug, form, file, symbol, pattern, text in rows:
            found = _anchor_found(form, file, symbol, pattern, graph, current, worktree)
            if found is None:
                unchecked += 1
            elif not found:
                missing.setdefault(path, (slug, []))[1].append(text)
    issues = []
    for path, (slug, texts) in missing.items():
        shown = ", ".join(texts[:_ANCHORS_SHOWN])
        more = len(texts) - _ANCHORS_SHOWN
        issues.append(
            _issue(
                "anchor_unresolved",
                path,
                f"{path!r} is anchored to code that is no longer there: {shown}"
                + (f" (+{more} more)" if more > 0 else ""),
                f"rail update {slug} --anchor <path> ... (or --no-anchors)",
                {"anchors": texts},
            )
        )
    if unchecked:
        issues.append(
            _issue(
                "anchor_unchecked",
                "rail.yaml",
                f"{unchecked} anchors could not be checked: symbols and globs need a "
                "code graph snapshot of the current HEAD, paths need a worktree",
                "rail ops codegraph refresh",
                {"unchecked": unchecked},
            )
        )
    return issues


def _alias_conflict_issues(ix: Index) -> list[dict[str, Any]]:
    """One warning per phrase that two live documents both claim as an alias."""
    from context_rail.store import query

    rows = ix.conn.execute(
        "SELECT a.phrase, a.slug, a.path FROM aliases a JOIN docs d ON d.path = a.path "
        "WHERE d.broken = 0 AND a.phrase IN ("
        "SELECT phrase FROM aliases GROUP BY phrase HAVING COUNT(DISTINCT slug) > 1) "
        "ORDER BY a.phrase, a.slug, a.path"
    ).fetchall()
    if not rows:
        return []
    live = query.live_rule_slugs(ix, {row[1] for row in rows})
    claimed: dict[str, dict[str, str]] = {}
    for phrase, slug, path in rows:
        if slug in live:
            claimed.setdefault(phrase, {}).setdefault(slug, path)
    return [
        _issue(
            "alias_conflict",
            next(iter(owners.values())),
            f"{phrase!r} is an alias of {len(owners)} documents: {', '.join(owners)}",
            "keep it on one: rail update <slug> --alias ... (or --no-aliases)",
            {"phrase": phrase, "slugs": list(owners)},
        )
        for phrase, owners in claimed.items()
        if len(owners) > 1
    ]


def _anchor_found(
    form: str,
    file: str | None,
    symbol: str | None,
    pattern: str | None,
    graph: Any,
    current: bool,
    worktree: Path | None,
) -> bool | None:
    """Whether the code an anchor names exists; None when it cannot be told."""
    from context_rail.model.codegraph import resolve
    from context_rail.model.fields import glob_regex

    if form == "path":
        name = file or ""
        if graph is not None and resolve(graph, name):
            return True
        if worktree is not None:
            return (worktree / name).exists()
        return False if current else None
    if not current:
        return None
    if form == "symbol":
        return bool(resolve(graph, f"{file}:{symbol}"))
    matcher = glob_regex(pattern or "")
    if any(matcher.match(name) for name in graph.files()):
        return True
    # The graph lists source files only: a glob over docs or config still
    # stands while the directory it starts from does.
    literal = (pattern or "").split("*", 1)[0].split("?", 1)[0].split("[", 1)[0]
    folder = literal.rsplit("/", 1)[0] if "/" in literal else ""
    return worktree is not None and bool(folder) and (worktree / folder).is_dir()


def _loop_issues(
    pack: Pack,
    rows: list[_Row],
    fields: dict[str, dict[str, Any]],
    policy: Any,
    ix: Index,
) -> list[dict[str, Any]]:
    """Live loops whose recipe, gates, evidence presets or members no longer hold."""
    loops = {
        row.slug: row
        for row in rows
        if row.primitive == "loop" and row.category == "active"
    }
    if not loops:
        return []
    known = {row.slug for row in rows}
    by_slug = {row.slug: row for row in rows}
    issues: list[dict[str, Any]] = []
    recipes = getattr(getattr(pack, "operating", None), "recipes", {}) or {}
    for slug, row in sorted(loops.items()):
        data = fields.get(row.path, {})
        name = data.get("recipe")
        recipe = recipes.get(name) if isinstance(name, str) else None
        if recipe is None:
            issues.append(
                _issue(
                    "loop_recipe_unknown",
                    row.path,
                    f"live loop {slug!r} names recipe {name!r}, which the pack "
                    "does not declare",
                    fix=_APPROVE,
                )
            )
            continue
        for index, step in enumerate(recipe.steps, 1):
            if step.gate and (policy is None or step.gate not in policy.gates):
                issues.append(
                    _issue(
                        "loop_gate_unknown",
                        row.path,
                        f"live loop {slug!r} step {index} names gate {step.gate!r}, "
                        "which the charter does not declare",
                        fix=_APPROVE,
                    )
                )
            if step.preset and step.preset not in pack.presets:
                issues.append(
                    _issue(
                        "loop_step_preset_unknown",
                        row.path,
                        f"live loop {slug!r} step {index} records preset "
                        f"{step.preset!r}, which the pack does not declare",
                        fix=_APPROVE,
                    )
                )
    live: dict[str, list[str]] = {}
    for src, dst in ix.conn.execute(
        "SELECT src, dst FROM relations WHERE rel = 'runs_in' ORDER BY src, dst"
    ):
        if dst not in loops:
            continue
        if src not in known:
            issues.append(
                _issue(
                    "loop_member_missing",
                    loops[dst].path,
                    f"live loop {dst!r} lists task {src!r}, which the store no "
                    "longer holds",
                    details={"loop": dst, "task": src},
                )
            )
            continue
        live.setdefault(src, []).append(dst)
    for task, names in sorted(live.items()):
        if len(names) < 2:
            continue
        path = by_slug[task].path
        issues.append(
            _issue(
                "task_two_loops",
                path,
                f"task {task!r} runs in {len(names)} live loops: "
                + ", ".join(names),
                details={"task": task, "loops": names},
            )
        )
    return issues


def _policy(context: Any) -> tuple[list[dict[str, Any]], Any]:
    """The charter's validated meaning, or the one issue that replaces it."""
    from context_rail.model.policy import parse_charter
    from context_rail.store.approval import charter_document

    try:
        found = charter_document(context)
    except ModelError as error:
        return [
            _issue(
                "policy_invalid",
                _CHARTER,
                f"the charter cannot be read: {error.message}",
                fix=_APPROVE,
            )
        ], None
    if found is None:
        return [], None
    path, fields = found
    try:
        return [], parse_charter(fields)
    except ModelError as error:
        return [
            _issue(
                "policy_invalid",
                path,
                f"the charter is invalid: {error.message}",
                fix=_APPROVE,
            )
        ], None


def _rows(ix: Index) -> list[_Row]:
    return [
        _Row(
            path=path,
            slug=slug,
            primitive=primitive,
            preset=preset,
            title=title,
            status=status,
            category=category,
            problems=tuple(json.loads(problems)),
        )
        for path, slug, primitive, preset, title, status, category, problems in ix.conn.execute(
            "SELECT path, slug, primitive, preset, title, status, category, problems "
            "FROM docs ORDER BY path"
        )
    ]


def _slugs(rows: list[_Row]) -> dict[str, list[str]]:
    """Every slug with the sorted paths that carry it."""
    found: dict[str, list[str]] = {}
    for row in rows:
        found.setdefault(row.slug, []).append(row.path)
    return {slug: sorted(paths) for slug, paths in found.items()}


def _relations(ix: Index) -> dict[str, list[tuple[str, str]]]:
    found: dict[str, list[tuple[str, str]]] = {}
    for src_path, rel, dst in ix.conn.execute(
        "SELECT src_path, rel, dst FROM relations ORDER BY src_path, rel, dst"
    ):
        found.setdefault(src_path, []).append((rel, dst))
    return found


def _fields(ix: Index) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for path, key, value_json in ix.conn.execute(
        "SELECT path, key, value_json FROM fields ORDER BY path, rowid"
    ):
        found.setdefault(path, {})[key] = json.loads(value_json)
    return found


def _doc_issues(
    store: Path,
    manifest: Manifest,
    pack: Pack,
    row: _Row,
    known: set[str],
    relations: dict[str, list[tuple[str, str]]],
    fields: dict[str, dict[str, Any]],
    expected: str | None,
    placement_error: PlacementError | None,
    children: dict[str, set[str]],
    categories: dict[str, str | None],
) -> list[dict[str, Any]]:
    """The issues one document has; a broken document stops at its problem.

    A Check carries no title: it is identified by its slug, its preset and the
    Item it verifies, and its body is the pack template.
    """
    for problem in row.problems:
        if problem in _BROKEN:
            return [
                _issue(
                    problem,
                    row.path,
                    f"{row.path!r} cannot be read: {problem.replace('_', ' ')}",
                )
            ]

    issues: list[dict[str, Any]] = []
    if UNKNOWN_RELATION in row.problems:
        issues.append(
            _issue(
                UNKNOWN_RELATION,
                row.path,
                f"{row.path!r} declares a relation-shaped field that is not a relation",
            )
        )

    if INVALID_ANCHORS in row.problems:
        issues.append(
            _issue(
                INVALID_ANCHORS,
                row.path,
                f"{row.path!r} has anchors that are not 1 to 20 distinct paths, "
                "path:Symbol or globs inside the repository, or sits on a document "
                "that cannot carry them",
                "rail update <slug> --anchor <path> ... (or --no-anchors)",
            )
        )

    if INVALID_ALIASES in row.problems:
        issues.append(
            _issue(
                INVALID_ALIASES,
                row.path,
                f"{row.path!r} has aliases that are not 1 to 12 distinct phrases of 1 to "
                "6 words, or sits on a document that cannot carry them",
                "rail change update <slug> --alias <phrase> ... (or --no-aliases)",
            )
        )

    primitive_known = row.primitive in PRIMITIVES
    if not primitive_known:
        issues.append(
            _issue(
                "unknown_primitive",
                row.path,
                f"primitive {row.primitive!r} is not one of {', '.join(PRIMITIVES)}",
            )
        )

    preset = pack.presets.get(row.preset) if row.preset else None
    if preset is None:
        issues.append(
            _issue(
                "unknown_preset",
                row.path,
                f"preset {row.preset!r} is not declared by the {pack.name} pack",
            )
        )

    if primitive_known and row.primitive == "record":
        if _tampered(store, row.path):
            issues.append(
                _issue(
                    "record_tampered",
                    row.path,
                    f"{row.path!r} holds bytes that do not match its digest",
                )
            )
        if INVALID_PAYLOAD in row.problems:
            issues.append(_invalid_payload(row))
            return issues
        issues.extend(_placement(row, expected, placement_error))
        if preset is not None:
            issues.extend(_metadata_issues(row, preset, fields))
        return issues

    if primitive_known and INVALID_PAYLOAD in row.problems:
        issues.append(_invalid_payload(row))

    if primitive_known:
        if not row.title and row.primitive != "check":
            issues.append(_issue("missing_title", row.path, "the document has no title"))
        if row.primitive == "item" and row.status not in pack.statuses:
            issues.append(
                _issue(
                    "unknown_status",
                    row.path,
                    f"status {row.status!r} is not in the pack's statuses",
                )
            )
        issues.extend(_broken_relations(row, known, relations))
        issues.extend(_placement(row, expected, placement_error))

    if preset is not None:
        issues.extend(_field_hints(row, preset, fields))
        issues.extend(_metadata_issues(row, preset, fields))
        issues.extend(_container_issues(row, preset, children, categories))
    return issues


def _container_issues(
    row: _Row,
    preset: Preset,
    children: dict[str, set[str]],
    categories: dict[str, str | None],
) -> list[dict[str, Any]]:
    """A container declaration the document needs, or contradicts."""
    if row.primitive != "item":
        return []
    mine = children.get(row.slug) or set()
    if preset.container is None:
        if not mine:
            return []
        return [
            _issue(
                "container_unset",
                row.path,
                f"preset {preset.name!r} has children but declares no container; "
                "set container: true or false in the pack",
            )
        ]
    if preset.container and row.category in FINISHED_CATEGORIES:
        open_children = sorted(
            child
            for child in mine
            if categories.get(child) not in FINISHED_CATEGORIES
        )
        if open_children:
            return [
                _issue(
                    "container_inconsistent",
                    row.path,
                    "the container is finished while child item(s) are open: "
                    + ", ".join(open_children),
                )
            ]
    return []


def _metadata_issues(
    row: _Row, preset: Preset, fields: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """Required and enum metadata the document does not satisfy."""
    if is_scoped_skill(row.path):
        return []
    values = fields.get(row.path, {})
    if row.primitive == "record" and isinstance(values.get("data"), dict):
        values = {**values["data"], **values}
    record = row.primitive == "record"
    missing_code = "record_metadata_missing" if record else "required_field_missing"
    invalid_code = "record_metadata_invalid" if record else "required_field_invalid"
    issues: list[dict[str, Any]] = []
    for name in preset.required:
        value = values.get(name, preset.defaults.get(name))
        if value is None or value == "" or value == [] or value == {}:
            issues.append(
                _issue(
                    missing_code,
                    row.path,
                    f"field {name!r} is required by preset {preset.name!r}",
                    fix=(
                        None
                        if record
                        else f"rail change update {row.slug} --set {name}=<value> --expect <etag>"
                    ),
                )
            )
    for name, allowed in preset.fields.items():
        if name not in preset.required or name not in values:
            continue
        if values[name] not in allowed:
            issues.append(
                _issue(
                    invalid_code,
                    row.path,
                    f"field {name!r} must be one of: " + ", ".join(allowed),
                    fix=(
                        None
                        if record
                        else f"rail change update {row.slug} --set {name}=<value> --expect <etag>"
                    ),
                )
            )
    return issues


def _invalid_payload(row: _Row) -> dict[str, Any]:
    """A document whose typed payload the index refused to project gets one code.

    A Check or an Actor profile carries a validated spec, so its own defect code
    names it; any other record kind is reported with the primitive's code so a
    malformed payload is never silently indexed as sound.
    """
    if row.primitive == "check":
        return _issue(
            "check_invalid",
            row.path,
            f"{row.path!r} carries a Check spec that does not validate",
            fix=f"rail check declare {row.slug} --spec-file <file> --expect <etag>",
        )
    if row.primitive == "actor":
        return _issue(
            "profile_invalid",
            row.path,
            f"{row.path!r} carries a profile that does not validate; "
            "an older profile may need rail ops upgrade",
        )
    return _issue(
        "policy_invalid" if row.primitive == "policy" else "record_tampered",
        row.path,
        f"{row.path!r} carries a typed payload that does not validate",
    )


def _broken_relations(
    row: _Row, known: set[str], relations: dict[str, list[tuple[str, str]]]
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for rel, dst in relations.get(row.path, ()):
        if not dst or dst in known:
            continue
        issues.append(
            _issue(
                "broken_relation",
                row.path,
                f"{rel} names {dst!r}, which no document has",
            )
        )
    return issues


def _placement_fix(error: PlacementError) -> str | None:
    """The repair a placement issue can name, or None when it cannot."""
    if error.code != "placement_ambiguous":
        return None
    paths = error.details.get("paths")
    if not isinstance(paths, list) or not paths:
        return None
    return (
        "rename or remove one of: "
        + ", ".join(str(path) for path in paths)
        + "; rail ops reindex"
    )


def _placement(
    row: _Row,
    expected: str | None,
    error: PlacementError | None,
) -> list[dict[str, Any]]:
    """A path that the resolver cannot render, or renders somewhere else."""
    if row.preset is None or row.primitive is None:
        return []
    if is_scoped_skill(row.path):
        return []
    if error is not None:
        return [
            _issue(
                error.code,
                row.path,
                error.message,
                fix=_placement_fix(error),
                details=error.details or None,
            )
        ]
    if expected is None or expected == row.path:
        return []
    return [
        _issue(
            "placement_mismatch",
            row.path,
            f"placement renders {expected!r}",
            fix=_RELOCATE,
        )
    ]


def _field_hints(
    row: _Row, preset: Preset, fields: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """Values outside a preset's declared enum, reported as hints, not refusals."""
    values = fields.get(row.path, {})
    issues: list[dict[str, Any]] = []
    for name, allowed in preset.fields.items():
        value = values.get(name)
        if value is None:
            continue
        candidates = value if isinstance(value, list) else [value]
        if all(isinstance(item, str) and item in allowed for item in candidates):
            continue
        issues.append(
            _issue(
                "preset_field_hint",
                row.path,
                f"{name}={value!r} is outside {', '.join(allowed)}",
            )
        )
    return issues


def _tampered(store: Path, path: str) -> bool:
    """True when a record's declared digest does not cover what it declares.

    A markdown record's body is prose the human may edit, so only its
    frontmatter is covered; a JSON record is covered whole.
    """
    lowered = path.lower()
    try:
        data = (store / path).read_bytes()
    except OSError:
        return False
    if lowered.endswith(".json"):
        try:
            payload = json.loads(data.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError):
            return False
        if not isinstance(payload, dict):
            return False
        return payload.get("digest") != record_digest(payload)
    if not lowered.endswith(".md"):
        return False
    parsed = record_frontmatter(data)
    if not parsed:
        return False
    front = dict(parsed)
    declared = front.pop("digest", None)
    if declared is None:
        return False
    try:
        if declared == record_digest(front):
            return False
        text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
        _head, sep, body = text.partition("\n---\n")
        if sep and _legacy_markdown_digest_matches(front, body, declared):
            return False
    except TypeError:
        return True
    return True


_LEGACY_PAYLOAD_KEYS = ("id", "primitive", "preset", "kind", "at", "actor", "about", "data")


def _legacy_markdown_digest_matches(
    front: dict[str, Any], body: str, declared: str
) -> bool:
    """Whether ``declared`` matches the pre-frontmatter digest format.

    Before frontmatter digests, markdown records digested ``{**payload, 'body': body}``
    and verified nothing else. Accept that digest only when no extra frontmatter
    keys beyond standard presentation fields were tampered onto the payload, or
    when the core payload fields themselves match the digest.
    """
    if any(key not in front for key in _LEGACY_PAYLOAD_KEYS):
        return False
    # In the legacy writer, ``title`` and ``fields`` were written to frontmatter
    # outside ``payload`` unless JSON-style; for ``_add_record`` markdown records,
    # ``payload["data"]`` was ``{}`` while ``title`` lived in frontmatter.
    legacy = {key: front[key] for key in _LEGACY_PAYLOAD_KEYS}
    legacy["body"] = body
    if declared != record_digest(legacy):
        return False
    # Legacy digests did not cover presentation keys like ``title`` directly when
    # ``data`` was empty; still reject obvious missing/non-string title edits if
    # ``data`` carried a title that disagrees with frontmatter.
    data = front.get("data")
    if isinstance(data, dict) and "title" in data and front.get("title") != data["title"]:
        return False
    return True


def _relation_type_issues(
    rows: list[_Row], relations: dict[str, list[tuple[str, str]]]
) -> list[dict[str, Any]]:
    """Typed edges whose endpoints do not match, reported as legacy warnings."""
    from context_rail.kernel.relations import endpoint_problem

    by_path = {row.path: row for row in rows}
    primitive = {row.slug: row.primitive for row in rows}
    issues: list[dict[str, Any]] = []
    for path, edges in relations.items():
        source = by_path.get(path)
        if source is None or source.primitive is None:
            continue
        for relation, target in edges:
            if target not in primitive:
                continue
            problem = endpoint_problem(
                relation,
                source.primitive,
                primitive.get(target),
                source_slug=source.slug,
                target_slug=target,
            )
            if problem is not None:
                issues.append(
                    _issue("relation_type", path, problem)
                )
    return issues


def _duplicate_issues(slugs: dict[str, list[str]]) -> list[dict[str, Any]]:
    """One issue per shared slug, at its first path, naming every path.

    Scoped Actor skill copies (``workspace/cto/skills`` and
    ``workspace/profiles/<role>/skills``) intentionally share the shipped
    skill's slug; only the shared workspace source can collide.
    """
    issues: list[dict[str, Any]] = []
    for slug, paths in sorted(slugs.items()):
        sources = [path for path in paths if not is_scoped_skill(path)]
        if len(sources) <= 1:
            continue
        issues.append(
            _issue(
                "duplicate_slug",
                sources[0],
                f"slug {slug!r} is used by {len(sources)} documents: "
                + ", ".join(sources),
            )
        )
    return issues


def _intent_issues(store: Path) -> list[dict[str, Any]]:
    """One issue per interrupted write waiting in the local intents folder."""
    folder = local_dir(store) / "intents"
    if not folder.is_dir():
        return []
    return [
        _issue(
            "intent_pending",
            f"intents/{path.name}",
            f"an interrupted write left {path} behind",
            fix=_REPAIR,
        )
        for path in sorted(folder.iterdir())
        if path.is_file()
    ]


def _daemon_issues(store: Path) -> list[dict[str, Any]]:
    """A stale daemon descriptor: safe to clear, never a second write path."""
    try:
        from context_rail.gateway.daemon import daemon_alive, daemon_endpoint
    except ImportError:
        return []
    endpoint = daemon_endpoint(store)
    if endpoint is None or not endpoint.is_file():
        return []
    if daemon_alive(store):
        return []
    return [
        _issue(
            "daemon_stale",
            str(endpoint),
            "a daemon descriptor remains but its process is gone",
            fix=_REPAIR,
        )
    ]


def _tracking_issues(store: Path, manifest: Manifest) -> list[dict[str, Any]]:
    """One warning when a store inside git has no tracked store file."""
    from context_rail.store.git_index import read_index
    from context_rail.store.location import (
        StoreLocationError,
        owns_path,
        store_prefixes,
        worktree_git_dir,
    )

    try:
        found = worktree_git_dir(Path(store))
    except (OSError, StoreLocationError):
        return []
    if found is None:
        return []
    git_dir, root = found
    snapshot = read_index(git_dir, root)
    if snapshot.unknown is not None and snapshot.unknown != "index_missing":
        return []
    prefixes = store_prefixes(Path(store), root, manifest)
    if any(owns_path(path, prefixes) for path in snapshot.entries):
        return []
    return [
        _issue(
            "store_untracked",
            "rail.yaml",
            "the store is inside a git checkout but no store file is tracked; "
            "commit it so the audit trail survives",
            fix='git add <store> && git commit -m "add the context-rail store"',
        )
    ]


def _approval_issues(context: Any) -> list[dict[str, Any]]:
    """One issue when the picture has no approval, or differs from it."""
    from context_rail.store.approval import approval_state, charter_document

    found = charter_document(context)
    if found is None:
        return []
    path, _ = found
    state = approval_state(context, "charter")
    if state["state"] == "approved":
        return []
    if state["state"] == "missing":
        return [
            _issue(
                "approval_missing",
                path,
                "the picture has no approval",
                fix=_APPROVE,
            )
        ]
    return [
        _issue(
            "approval_mismatch",
            path,
            _approval_message(state.get("changed")),
            fix=_APPROVE,
            details={"changed": state.get("changed") or {}},
        )
    ]


def _approval_message(changed: Any) -> str:
    message = "the protected picture changed since it was approved"
    if not isinstance(changed, dict):
        return message
    paths = sorted(
        {
            str(path)
            for group in changed.values()
            if isinstance(group, list)
            for path in group
        }
    )
    if not paths:
        return message
    shown = ", ".join(paths[:5])
    if len(paths) > 5:
        shown += f" (+{len(paths) - 5} more)"
    return f"{message}: {shown}"


def _closed_items(ix: Index) -> list[tuple[str, str]]:
    """The ``(path, slug)`` of every Item whose category is ``done``."""
    return [
        (path, slug)
        for path, slug in ix.conn.execute(
            "SELECT path, slug FROM docs WHERE primitive = 'item' AND broken = 0 "
            "AND category = 'done' ORDER BY path"
        )
    ]


def _gate_issues(context: Any, policy: Any) -> list[dict[str, Any]]:
    """One ``gate_bypassed`` per done Item whose current gate is closed.

    The gate reads the same indexed proofs a move to done reads, so a hand edit
    that skipped the gate is reported instead of accepted as done.
    """
    issues: list[dict[str, Any]] = []
    for path, slug in _closed_items(context.index):
        row = _gate_row(context, policy, slug, path)
        if row["allowed"]:
            continue
        issues.append(
            _issue(
                "gate_bypassed",
                path,
                f"{slug!r} is done and its {row['gate']} gate is not satisfied: "
                + "; ".join(row["reasons"]),
            )
        )
    return issues


def _gate_row(context: Any, policy: Any, slug: str, path: str) -> dict[str, Any]:
    """One Item's gate decision, read from indexed checks, review and producer result."""
    from context_rail.gateway.handlers.proofs import completion_facts
    from context_rail.kernel import gates as gate_rules

    status_row = context.index.conn.execute(
        "SELECT status, workflow FROM docs WHERE path = ?",
        (path,),
    ).fetchone()
    status = status_row[0] if status_row is not None else None
    wf_name = (status_row[1] or "default") if status_row is not None else "default"
    workflow = context.pack.workflows.get(wf_name)
    gate_name = workflow.gate_for(status) if workflow is not None and status else None
    if gate_name is None:
        gate_name = (
            "scope_done"
            if policy is not None and slug in policy.project.get("scope", ())
            else "item_done"
        )

    facts = completion_facts(
        context,
        slug,
        status or "",
        workflow_name=wf_name,
        assessment=True,
    )

    if policy is None:
        if not facts.result_required:
            return {
                "item": slug,
                "path": path,
                "gate": gate_name,
                "allowed": True,
                "reasons": [],
            }
        allowed = bool(
            facts.result is not None
            and facts.result.record
            and facts.result.current
            and facts.result.completed
        )
        reasons = (
            []
            if allowed
            else (
                list(facts.result.reasons)
                if facts.result is not None and facts.result.reasons
                else ["no current completed producer result was recorded"]
            )
        )
        return {
            "item": slug,
            "path": path,
            "gate": gate_name,
            "allowed": allowed,
            "reasons": reasons,
        }

    decision = gate_rules.evaluate_gate(
        policy,
        gate_name,
        slug,
        facts.checks,
        facts.review,
        _human_fact(context.index, slug, context.pack),
        facts.candidate,
        result_required=facts.result_required,
        result=facts.result,
    )
    reasons = list(decision.reasons)
    if facts.missing:
        reasons.append("required check(s) are not declared: " + ", ".join(facts.missing))
    return {
        "item": slug,
        "path": path,
        "gate": gate_name,
        "allowed": decision.allowed and not facts.missing,
        "reasons": reasons,
    }


#: The Record kinds that carry a verdict a human may cast by hand.
_VERDICT_KINDS = frozenset({"check.verdict", "review.verdict"})


def _human_fact(ix: Index, slug: str, pack: Pack) -> bool:
    """Whether a human's own Record closed ``slug``: a verdict or the done move.

    The Index keeps every Record's ``about`` edge and its projected ``kind``,
    ``actor`` and ``data`` fields, so this reads no store file.
    """
    rows = ix.conn.execute(
        """
        SELECT kind.value_json, actor.value_json, data.value_json
        FROM relations r
        JOIN fields kind ON kind.path = r.src_path AND kind.key = 'kind'
        JOIN fields actor ON actor.path = r.src_path AND actor.key = 'actor'
        LEFT JOIN fields data ON data.path = r.src_path AND data.key = 'data'
        WHERE r.rel = 'about' AND r.dst = ?
        """,
        (slug,),
    ).fetchall()
    for kind_json, actor_json, data_json in rows:
        try:
            kind = json.loads(kind_json)
            actor = json.loads(actor_json)
            payload = json.loads(data_json) if data_json is not None else None
        except ValueError:
            continue
        if actor != HUMAN:
            continue
        if kind in _VERDICT_KINDS:
            return True
        if kind == "status.changed" and _closed_to(payload, pack):
            return True
    return False


def _closed_to(payload: object, pack: Pack) -> bool:
    """Whether a ``status.changed`` payload moved a document into ``done``."""
    if not isinstance(payload, dict):
        return False
    target = payload.get("to")
    return isinstance(target, str) and pack.statuses.get(target) == "done"


def _check_issues(context: Any, ix: Index) -> list[dict[str, Any]]:
    """Stale and unknown freshness for every Check with a stored verdict."""
    from context_rail.gateway.handlers.checks import freshness_of
    from context_rail.store import query

    issues: list[dict[str, Any]] = []
    for row in query.check_states(ix):
        if row["verdict"] is None:
            continue
        if row.get("mode") == "environment":
            continue
        owner = row.get("item")
        if isinstance(owner, str) and owner:
            status = ix.conn.execute(
                "SELECT category FROM docs WHERE slug = ? AND primitive = 'item' AND broken = 0 LIMIT 1",
                (owner,),
            ).fetchone()
            if status is not None and status[0] == "done":
                continue
        state = freshness_of(context, row)
        code = _FRESHNESS_CODES.get(state)
        if code is None:
            continue
        found = ix.conn.execute(
            "SELECT path FROM checks WHERE slug = ? ORDER BY path LIMIT 1", (row["slug"],)
        ).fetchone()
        path = found[0] if found is not None else f"checks/{row['slug']}.md"
        issues.append(
            _issue(
                code,
                path,
                f"check {row['slug']!r} is {state!r}: its last verdict no longer "
                "describes the declared inputs",
                fix=f"rail check run {row['slug']}",
            )
        )
    return issues


def _review_issues(ix: Index, policy: Any) -> list[dict[str, Any]]:
    """One issue per review whose reviewer is not separated from its implementer.

    The separation rule is the charter's, so a review the review handler
    accepted under ``reviewer_different_model: false`` is not re-judged here.
    """
    from context_rail.kernel.rights import review_separation

    different_model = False if policy is None else policy.reviewer_different_model
    issues: list[dict[str, Any]] = []
    for path, record_id, data_json in ix.conn.execute(
        "SELECT r.path, r.record_id, r.data_json FROM reviews r JOIN docs d "
        "ON d.path = r.path ORDER BY r.path"
    ):
        try:
            data = json.loads(data_json)
        except ValueError:
            continue
        reason = review_separation(
            str(data.get("implementer_actor") or ""),
            str(data.get("reviewer_actor") or ""),
            str(data.get("implementer_model") or ""),
            str(data.get("reviewer_model") or ""),
            different_model,
        )
        if reason is None:
            continue
        issues.append(
            _issue("review_invalid", path, f"review {record_id!r} is not separated: {reason}")
        )
    return issues


def _profile_issues(context: Any, rows: list[_Row]) -> list[dict[str, Any]]:
    """One issue per Actor profile whose stored fields do not validate."""
    from context_rail.model.cto import parse_profile

    role_mode = bool(getattr(context, "role_mode", False))
    skill_paths = {row.path for row in rows if row.preset == "skill"}
    issues: list[dict[str, Any]] = []
    for row in rows:
        if row.primitive != "actor" or row.problems:
            continue
        path = row.path
        try:
            doc = parse_doc(path, (Path(context.store) / path).read_bytes())
        except (OSError, UnicodeDecodeError):
            continue
        try:
            profile = parse_profile(dict(doc.fields), body=doc.body, role_mode=role_mode)
        except ModelError as error:
            issues.append(
                _issue(
                    "profile_invalid",
                    path,
                    f"{path!r} is not a valid profile: {error.message}",
                )
            )
            continue
        for pin in profile.skills:
            if pin not in skill_paths:
                issues.append(
                    _issue(
                        "profile_skill_missing",
                        path,
                        f"{path!r} pins skill note {pin!r}, which the store does not have",
                        fix=f"run rail ops upgrade, or add the skill note {pin}",
                        details={"profile": path, "skill": pin},
                    )
                )
    return issues


def _budget_issues(ix: Index, policy: Any) -> list[dict[str, Any]]:
    """One warning per unfinished item whose candidates exceed a charter cap."""
    from context_rail.context.budget import items_over_budget

    issues: list[dict[str, Any]] = []
    for slug, state in items_over_budget(ix, policy).items():
        row = ix.conn.execute(
            "SELECT path FROM docs WHERE slug = ? AND primitive = 'item' LIMIT 1", (slug,)
        ).fetchone()
        issues.append(
            _issue(
                "budget_exceeded",
                row[0] if row is not None else slug,
                f"item {slug} is over its budget: " + "; ".join(state.reasons),
                "raise the charter budget with the human, or split or drop the item",
                {"item": slug, "reasons": list(state.reasons), "unknown": state.unknown},
            )
        )
    return issues


def _effort_issues(context: Any, ix: Index) -> list[dict[str, Any]]:
    """One warning per current completed result that reports no effort at all.

    Silence is visible, never a refusal: an agent whose harness exposes no
    counters states ``unknown`` and still finishes. A finished item is silent
    history, not a current problem: its result is immutable, so the warning
    could only be answered by superseding the proof that closed it.
    """
    from context_rail.store.results import historical_result_exempt, select_result

    items = ix.conn.execute(
        "SELECT DISTINCT r.item, (SELECT category FROM docs d WHERE d.slug = r.item "
        "AND d.primitive = 'item' AND d.broken = 0 ORDER BY d.path LIMIT 1) "
        "FROM results r WHERE r.valid = 1 AND r.item IS NOT NULL "
        "AND r.outcome = 'completed' ORDER BY r.item"
    ).fetchall()
    issues: list[dict[str, Any]] = []
    for item, category in items:
        if category in FINISHED_CATEGORIES:
            continue
        selection = select_result(context, item)
        record = selection.record
        if record is None or not selection.current or not selection.completed:
            continue
        if historical_result_exempt(context, item):
            continue
        usage = (record.get("data") or {}).get("usage")
        if isinstance(usage, dict) and any(
            isinstance(value, (int, float)) and not isinstance(value, bool)
            for value in usage.values()
        ):
            continue
        issues.append(
            _issue(
                "effort_unreported",
                str(record.get("path") or item),
                f"result {record.get('record_id')!r} for {item} reports no effort",
                _EFFORT_FIX,
                {"item": item, "result": record.get("record_id")},
            )
        )
    return issues


def _report_issues(ix: Index) -> list[dict[str, Any]]:
    """One issue per nonempty report triage never saw."""
    issues: list[dict[str, Any]] = []
    for path, record_id in ix.conn.execute(
        "SELECT p.path, p.record_id FROM reports p WHERE p.\"nothing\" = 0 AND NOT EXISTS "
        "(SELECT 1 FROM triaged_reports t WHERE t.report_id = p.record_id) "
        "ORDER BY p.path"
    ):
        issues.append(
            _issue(
                "report_untriaged",
                path,
                f"report {record_id!r} has not been triaged",
                fix=_TRIAGE,
            )
        )
    return issues


def _seat_issues(store: Path, pack: Pack, ix: Index) -> list[dict[str, Any]]:
    """Broken live seats, missing role skills and expired session files.

    Only a store that declares roles has seats to check; a legacy store must not
    gain a warning it can never act on.
    """
    from context_rail.store import query

    roles = getattr(pack.operating, "roles", None)
    if not roles:
        return []
    issues: list[dict[str, Any]] = []
    live = query.live_seats(ix)
    for name, seat in sorted(live.items()):
        path = _seat_path(ix, name)
        role = roles.get(seat.role)
        if role is None:
            issues.append(
                _issue(
                    "seat_role_unknown",
                    path,
                    f"bot {name!r} names role {seat.role!r}, which the pack no longer declares",
                    fix=f"rail bot revoke {name} (or grant a role the pack declares)",
                    details={"seat": name, "role": seat.role},
                )
            )
            continue
        if seat.anchor != "project":
            row = ix.conn.execute(
                "SELECT 1 FROM docs WHERE slug = ? LIMIT 1", (seat.anchor,)
            ).fetchone()
            if row is None:
                issues.append(
                    _issue(
                        "seat_anchor_missing",
                        path,
                        f"bot {name!r} is anchored to {seat.anchor!r}, which is not in the store",
                        fix=f"restore {seat.anchor} or rail bot revoke {name}",
                        details={"seat": name, "anchor": seat.anchor},
                    )
                )
    for role in roles.values():
        for skill in role.skills:
            row = ix.conn.execute(
                "SELECT preset FROM docs WHERE slug = ? LIMIT 1", (skill,)
            ).fetchone()
            if row is None or row[0] != "skill":
                issues.append(
                    _issue(
                        "role_skill_missing",
                        f"packs/{pack.name}/pack.yaml",
                        f"role {role.name!r} pins missing skill note {skill!r}",
                        fix=f"add the skill note {skill} or remove it from role {role.name}",
                        details={"role": role.name, "skill": skill},
                    )
                )
    moment = time.time()
    for path, session in iter_sessions(store):
        if session.expires is not None and moment >= session.expires:
            issues.append(
                _issue(
                    "session_stale",
                    str(path),
                    f"the session for bot {session.seat!r} expired and remains",
                    fix=f"rail bot close {session.seat}",
                    details={"seat": session.seat, "expires": session.expires},
                )
            )
    return issues


def _seat_path(ix: Index, seat: str) -> str:
    """The store-relative path of the newest grant record for ``seat``."""
    from context_rail.model.seats import GRANT_KINDS

    row = ix.conn.execute(
        "SELECT path FROM seats WHERE seat = ? AND kind IN (?, ?) "
        "ORDER BY at DESC, record_id DESC LIMIT 1",
        (seat, *GRANT_KINDS),
    ).fetchone()
    return row[0] if row is not None else f"records/{seat}.json"


def _bot_workspace_issues(
    store: Path, pack: Pack, ix: Index
) -> list[dict[str, Any]]:
    """Bot workspace health: the master, rendered copies, sessions and markers."""
    from context_rail.model.roles import has_workspace, master_role
    from context_rail.store import query

    roles = getattr(pack.operating, "roles", None)
    if not roles:
        return []
    live = query.live_seats(ix)
    issues: list[dict[str, Any]] = []
    master = master_role(roles)
    if (
        has_workspace(roles)
        and master is not None
        and not any(seat.role == master.name for seat in live.values())
    ):
        issues.append(
            _issue(
                "master_missing",
                f"packs/{pack.name}/pack.yaml",
                f"the pack declares read/write workspace roles but no live bot holds "
                f"the master role {master.name!r}",
                fix=f"rail bot grant <master> --role {master.name} --anchor project",
                details={"master": master.name},
            )
        )
    pack_mtime = _file_mtime(Path(store) / "packs" / pack.name / "pack.yaml")
    for name, seat in sorted(live.items()):
        artifacts = _rendered_artifacts(store, name)
        if seat.workspace == "hosted":
            stale = sorted(
                rel
                for rel in artifacts
                if _file_mtime(Path(store) / rel) is not None
                and pack_mtime is not None
                and _file_mtime(Path(store) / rel) < pack_mtime
            )
            if stale:
                issues.append(
                    _issue(
                        "hosted_workspace_stale",
                        stale[0],
                        f"the rendered workspace for hosted bot {name!r} is older "
                        "than its role's current pack",
                        fix=f"rail bot render {name}",
                        details={"bot": name, "artifacts": stale[:5]},
                    )
                )
        elif seat.workspace in ("external", "none") and artifacts:
            issues.append(
                _issue(
                    "bot_artifact_unexpected",
                    artifacts[0],
                    f"bot {name!r} has workspace {seat.workspace!r} but holds rendered "
                    "artifacts only a hosted bot may have",
                    fix=f"remove the rendered files, or grant the bot --workspace hosted",
                    details={
                        "bot": name,
                        "workspace": seat.workspace,
                        "artifacts": artifacts[:5],
                    },
                )
            )
    moment = time.time()
    for path, session in iter_sessions(store):
        if session.task is None:
            continue
        if session.expires is not None and moment >= session.expires:
            continue
        if session.seat in live:
            continue
        issues.append(
            _issue(
                "session_seat_revoked",
                str(path),
                f"the task session for bot {session.seat!r} on {session.task!r} "
                "belongs to a bot that is no longer live",
                fix=f"rail bot close {session.seat} --task {session.task}",
                details={"seat": session.seat, "task": session.task},
            )
        )
    issues.extend(_tracked_marker_issues(store))
    return issues


def _rendered_artifacts(store: Path, bot: str) -> list[str]:
    """Every rendered artifact under the bot folder or an open task's folder."""
    found: list[str] = []
    skills = Path(store) / "bots" / bot / "skills"
    if skills.is_dir():
        for path in skills.rglob("*"):
            if path.is_file():
                found.append(path.relative_to(store).as_posix())
    moment = time.time()
    for _, session in iter_sessions(store):
        if session.seat != bot or session.task is None:
            continue
        if session.expires is not None and moment >= session.expires:
            continue
        rel = f"tasks/{session.task}/AGENTS.md"
        if (Path(store) / rel).is_file():
            found.append(rel)
    return sorted(set(found))


def _file_mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def _tracked_marker_issues(store: Path) -> list[dict[str, Any]]:
    """One warning per tracked in-store ``.rail-workspace.json``."""
    from context_rail.store.git_index import read_index
    from context_rail.store.location import (
        MARKER_NAME,
        StoreLocationError,
        worktree_git_dir,
    )

    try:
        found = worktree_git_dir(Path(store))
    except (OSError, StoreLocationError):
        return []
    if found is None:
        return []
    git_dir, root = found
    snapshot = read_index(git_dir, root)
    if snapshot.unknown is not None and snapshot.unknown != "index_missing":
        return []
    try:
        prefix = Path(store).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return []
    if prefix == ".":
        prefix = ""
    issues: list[dict[str, Any]] = []
    for entry in sorted(snapshot.entries):
        if entry.rsplit("/", 1)[-1] != MARKER_NAME:
            continue
        if prefix and not (entry == prefix or entry.startswith(prefix + "/")):
            continue
        rel = entry[len(prefix) + 1 :] if prefix else entry
        issues.append(
            _issue(
                "marker_tracked",
                rel,
                f"the workspace marker {rel!r} is tracked by git; it is harness "
                "state, not store content",
                fix=f"git rm --cached {entry}",
                details={"path": entry},
            )
        )
    return issues


def _adapter_issues(store: Path, ix: Index) -> list[dict[str, Any]]:
    """One issue per generated adapter file whose owned payload no longer matches.

    Only the payloads the latest ``adapters.synced`` Record declares are hashed;
    source trees are never read for drift, and nothing regenerates or launches.
    """
    from context_rail.store import adapters
    from context_rail.store.location import PathEscape

    record = _latest_record(store, "adapters.synced", ix)
    if record is None:
        return []
    data = record.get("data")
    digests = data.get("payload_digests") if isinstance(data, dict) else None
    if not isinstance(digests, dict):
        return []
    root = adapters.project_root(store)
    issues: list[dict[str, Any]] = []
    for rel, expected in sorted(digests.items()):
        if not isinstance(rel, str) or not isinstance(expected, str):
            continue
        try:
            path = adapters.resolve_adapter(root, adapters.ADAPTER_PREFIX + rel)
        except PathEscape:
            issues.append(_issue("adapter_modified", rel, f"{rel!r} is not a confined adapter path"))
            continue
        if not path.is_file():
            issues.append(_issue("adapter_modified", rel, f"{rel!r} is missing"))
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            issues.append(_issue("adapter_modified", rel, f"{rel!r} cannot be read as UTF-8"))
            continue
        state = adapters.read_managed(text)
        if state is None:
            issues.append(
                _issue("adapter_modified", rel, f"{rel!r} no longer carries paired ownership markers")
            )
            continue
        payload, digest = state
        if digest != expected or adapters.payload_digest(payload) != digest:
            issues.append(_issue("adapter_modified", rel, f"{rel!r} changed outside rail"))
    return issues


def _latest_record(store: Path, kind: str, ix: Index) -> dict[str, Any] | None:
    """The newest Record of ``kind`` by indexed record time, then slug."""
    rows = ix.conn.execute(
        "SELECT path FROM docs WHERE primitive = 'record' "
        "AND record_at IS NOT NULL ORDER BY record_at DESC, slug DESC"
    ).fetchall()
    for (path,) in rows:
        try:
            data = (Path(store) / path).read_bytes()
        except OSError:
            continue
        doc = parse_doc(path, data)
        if doc.fields.get("kind") == kind:
            return dict(doc.fields)
    return None


def _operating_issues(
    store: Path,
    manifest: Manifest,
    pack: Pack,
    rows: list[_Row],
    relations: dict[str, list[tuple[str, str]]],
    children: dict[str, set[str]],
    ix: Index,
) -> list[dict[str, Any]]:
    """Store-level facts about the compiled operating model.

    The compiler already refuses a broken pack, so an invalid operating block
    never reaches this function; a bad ``surface.yaml`` is reported here and
    does not stop the focus checks.
    """
    from context_rail.model.compiler import compile_project
    from context_rail.model.errors import ModelError
    from context_rail.model.manifest import render_path
    from context_rail.model.presentation import load_presentation

    issues: list[dict[str, Any]] = []
    presentation = None
    try:
        presentation = load_presentation(pack.name, store, pack)
    except ModelError as error:
        issues.append(
            _issue(
                "surface_invalid",
                f"packs/{pack.name}/surface.yaml",
                error.message,
                f"fix packs/{pack.name}/surface.yaml",
            )
        )
    model = compile_project(pack, pack.operating, presentation)
    operating = model.operating
    slug_by_path = {row.path: row.slug for row in rows}
    by_slug = {row.slug: row for row in rows}
    parents: dict[str, list[str]] = {}
    for path, edges in relations.items():
        source = slug_by_path.get(path)
        if source is None:
            continue
        for rel, dst in edges:
            if rel == "part_of":
                parents.setdefault(source, []).append(dst)

    policy = operating.focus
    if policy is not None and policy.resolve != "none":
        candidates = [
            row
            for row in rows
            if row.preset == policy.preset and row.category == policy.category
        ]
        path = f"items/{policy.preset}"
        has_open_work = any(
            row.category not in (None, "done", "dropped") for row in rows
        )
        if not candidates and has_open_work:
            issues.append(
                _issue(
                    "focus_missing",
                    path,
                    f"no {policy.preset!r} is in the {policy.category!r} category",
                    "rail next --all, or start one with the pack's start action",
                )
            )
        elif len(candidates) > 1:
            names = ", ".join(sorted(row.slug for row in candidates))
            issues.append(
                _issue(
                    "focus_ambiguous",
                    path,
                    f"{len(candidates)} {policy.preset!r} containers are "
                    f"{policy.category!r}: {names}",
                    "rail next --into <id>, or finish one container",
                )
            )

    required = [
        level.preset for level in operating.hierarchy if level.required
    ]
    unit = operating.unit
    if unit is not None and required:
        for row in rows:
            if row.preset != unit or row.category in FINISHED_CATEGORIES:
                continue
            if not _ancestor_of_any(row.slug, parents, by_slug, set(required)):
                issues.append(
                    _issue(
                        "orphan_unit",
                        row.path,
                        f"{row.slug!r} has no parent "
                        f"{' or '.join(sorted(required))!r}",
                        f"rail change link {row.slug} part_of <container> "
                        "--expect <etag> --reason <why>",
                    )
                )

    if unit is not None:
        required_levels = [
            level.preset for level in operating.hierarchy if level.required
        ]
        hierarchy_presets = {level.preset for level in operating.hierarchy}
        for level in operating.hierarchy:
            if level.preset not in required_levels:
                continue
            for row in rows:
                if row.preset != level.preset:
                    continue
                if not _has_descendant(
                    row.slug, children, by_slug, hierarchy_presets
                ):
                    issues.append(
                        _issue(
                            "empty_container",
                            row.path,
                            f"{row.slug!r} has no {unit!r} beneath it",
                            f"add a {unit}, or drop the empty container",
                        )
                    )

    for position, level in enumerate(operating.hierarchy):
        try:
            render_path(
                manifest,
                primitive="item",
                preset=level.preset,
                slug="probe",
            )
        except ModelError as error:
            issues.append(
                _issue(
                    "hierarchy_placement",
                    f"packs/{pack.name}/pack.yaml",
                    f"hierarchy preset {level.preset!r} has no placement: "
                    f"{error.message}",
                    "rail change repath, or fix rail.yaml",
                )
            )
            continue
        if position == 0:
            template = manifest.preset_placement.get(
                level.preset
            ) or manifest.placement.get("item", "")
            if any(
                token in template
                for token in ("{part_of}", "{nearest:", "{root:", "{about}")
            ):
                issues.append(
                    _issue(
                        "hierarchy_placement",
                        f"packs/{pack.name}/pack.yaml",
                        f"the outermost hierarchy preset {level.preset!r} "
                        "needs a parent in its placement",
                        "give the outermost container a root placement",
                    )
                )

    progress = operating.progress
    if not progress.of:
        issues.append(
            _issue(
                "progress_invalid",
                f"packs/{pack.name}/pack.yaml",
                "operating.progress declares no population",
                "add operating.progress.of",
            )
        )
    else:
        for preset in progress.of:
            workflow = pack.workflow_for(preset)
            states = progress.complete.presets.get(
                preset, progress.complete.states
            )
            for state in states:
                if state not in workflow.transitions or workflow.statuses.get(
                    state
                ) != "done":
                    issues.append(
                        _issue(
                            "progress_invalid",
                            f"packs/{pack.name}/pack.yaml",
                            f"completion state {state!r} is not a done-category "
                            f"state of the {workflow.name!r} workflow",
                            "fix operating.progress.complete",
                        )
                    )
    issues.extend(_execution_issues(ix, operating, rows))
    return issues


def _execution_issues(
    ix: Index, operating: Any, rows: list[_Row]
) -> list[dict[str, Any]]:
    """A completion whose declared execution never succeeded, or last failed."""
    actions = operating.execution_actions
    if not actions:
        return []
    from context_rail.store import query

    issues: list[dict[str, Any]] = []
    for row in rows:
        if row.category != "done":
            continue
        latest = query.execution_latest(
            ix, actions=actions, targets=(row.slug,)
        )
        by_action = {entry["action"]: entry for entry in latest}
        for action in actions:
            found = by_action.get(action)
            if found is None:
                issues.append(
                    _issue(
                        "execution_missing",
                        row.path,
                        f"{row.slug!r} is complete but {action!r} has no run",
                        f"run {action!r}, or record why it is not needed",
                    )
                )
            elif found["state"] == "failed":
                issues.append(
                    _issue(
                        "execution_failed",
                        row.path,
                        f"the latest {action!r} run on {row.slug!r} failed",
                        "inspect the run in rail read show, then re-run it",
                    )
                )
    return issues


def _ancestor_of_any(
    slug: str,
    parents: dict[str, list[str]],
    by_slug: dict[str, _Row],
    presets: set[str],
) -> bool:
    seen: set[str] = set()
    queue = list(parents.get(slug, ()))
    while queue:
        current = queue.pop(0)
        if current in seen:
            continue
        seen.add(current)
        row = by_slug.get(current)
        if row is not None and row.preset in presets:
            return True
        queue.extend(parents.get(current, ()))
    return False


def _has_descendant(
    slug: str,
    children: dict[str, set[str]],
    by_slug: dict[str, _Row],
    hierarchy_presets: set[str],
) -> bool:
    seen: set[str] = set()
    queue = list(children.get(slug, ()))
    while queue:
        current = queue.pop(0)
        if current in seen:
            continue
        seen.add(current)
        row = by_slug.get(current)
        if (
            row is not None
            and row.primitive == "item"
            and row.preset not in hierarchy_presets
        ):
            return True
        queue.extend(children.get(current, ()))
    return False


def _issue(
    code: str,
    path: str,
    message: str,
    fix: str | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    issue = {
        "severity": SEVERITIES[code],
        "code": code,
        "path": path,
        "message": message,
        "fix": fix,
    }
    if details is not None:
        issue["details"] = details
    return issue
