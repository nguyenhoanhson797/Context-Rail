"""Effective references, gate snapshots and staleness for items and loops.

An item's effective references are its own ``references`` relations plus the
references of every loop it runs in. The map, the surface and the UI all read
this one projection; the gate evaluates the same states.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from context_rail.kernel import gates

if TYPE_CHECKING:
    from context_rail.gateway.gateway import Context

__all__ = [
    "effective_references",
    "effective_references_map",
    "latest_snapshot",
    "latest_snapshots",
    "staleness",
    "staleness_for",
    "reference_snapshot",
    "reference_summary",
    "requirements_for_item",
]


def _own_references(ctx: Context, slug: str) -> list[tuple[str, str]]:
    rows = ctx.index.conn.execute(
        "SELECT DISTINCT r.dst FROM relations r "
        "JOIN docs d ON d.path = r.src_path "
        "WHERE d.slug = ? AND d.broken = 0 AND r.rel = 'references' "
        "ORDER BY r.dst",
        (slug,),
    ).fetchall()
    return [(str(dst), "self") for (dst,) in rows]


def _loop_references(ctx: Context, slug: str) -> list[tuple[str, str]]:
    loops = ctx.index.conn.execute(
        "SELECT DISTINCT l.slug, l.path FROM relations r "
        "JOIN docs d ON d.path = r.src_path "
        "JOIN docs l ON l.slug = r.dst AND l.primitive = 'loop' AND l.broken = 0 "
        "WHERE d.slug = ? AND d.primitive = 'item' AND d.broken = 0 "
        "AND r.rel = 'runs_in' ORDER BY l.slug",
        (slug,),
    ).fetchall()
    found: list[tuple[str, str]] = []
    for loop_slug, _path in loops:
        rows = ctx.index.conn.execute(
            "SELECT DISTINCT r.dst FROM relations r "
            "JOIN docs d ON d.path = r.src_path "
            "WHERE d.slug = ? AND d.broken = 0 AND r.rel = 'references' "
            "ORDER BY r.dst",
            (loop_slug,),
        ).fetchall()
        found.extend((str(dst), str(loop_slug)) for (dst,) in rows)
    return found


def _resolve(ctx: Context, slug: str, origin: str) -> gates.ReferenceState:
    reach = getattr(ctx, "reach", None)
    rows = ctx.index.conn.execute(
        "SELECT slug, path, preset, status, category, etag, primitive "
        "FROM docs WHERE slug = ? AND broken = 0 ORDER BY path",
        (slug,),
    ).fetchall()
    if not rows:
        return gates.ReferenceState(
            slug=slug,
            readable=False,
            origin=origin,
            reasons=(f"referenced item {slug!r} does not exist",),
        )
    if len(rows) > 1:
        return gates.ReferenceState(
            slug=slug,
            readable=False,
            origin=origin,
            reasons=(f"referenced item {slug!r} is ambiguous",),
        )
    row_slug, path, preset, status, category, etag, primitive = rows[0]
    if primitive != "item":
        return gates.ReferenceState(
            slug=slug,
            preset=preset,
            status=status,
            category=category,
            readable=False,
            origin=origin,
            etag=etag,
            reasons=(f"referenced {slug!r} is a {primitive}, not an item",),
        )
    if reach is not None and not reach.can_read(row_slug, path=path, preset=preset):
        return gates.ReferenceState(
            slug=slug,
            preset=preset,
            status=status,
            category=category,
            readable=False,
            origin=origin,
            etag=etag,
            reasons=(f"referenced item {slug!r} is outside read reach",),
        )
    return gates.ReferenceState(
        slug=slug,
        preset=preset,
        status=status,
        category=category,
        readable=True,
        origin=origin,
        etag=etag,
    )


def effective_references(ctx: Context, slug: str) -> list[gates.ReferenceState]:
    """Own references plus the references of every loop ``slug`` runs in."""
    seen: set[str] = set()
    states: list[gates.ReferenceState] = []
    for target, origin in [*_own_references(ctx, slug), *_loop_references(ctx, slug)]:
        if target in seen:
            continue
        seen.add(target)
        states.append(_resolve(ctx, target, origin))
    return states


def _edge_map(ctx: Context) -> dict[str, list[tuple[str, str]]]:
    edges: dict[str, list[tuple[str, str]]] = {}
    for src, dst in ctx.index.conn.execute(
        "SELECT DISTINCT d.slug, r.dst FROM relations r "
        "JOIN docs d ON d.path = r.src_path "
        "WHERE d.primitive = 'item' AND d.broken = 0 AND r.rel = 'references' "
        "ORDER BY d.slug, r.dst"
    ):
        edges.setdefault(str(src), []).append((str(dst), "self"))
    for src, dst, loop_slug in ctx.index.conn.execute(
        "SELECT DISTINCT d.slug, r2.dst, l.slug FROM relations r "
        "JOIN docs d ON d.path = r.src_path "
        "AND d.primitive = 'item' AND d.broken = 0 "
        "JOIN docs l ON l.slug = r.dst AND l.primitive = 'loop' AND l.broken = 0 "
        "JOIN relations r2 ON r2.src_path = l.path AND r2.rel = 'references' "
        "WHERE r.rel = 'runs_in' ORDER BY d.slug, r2.dst, l.slug"
    ):
        edges.setdefault(str(src), []).append((str(dst), str(loop_slug)))
    return edges


def effective_references_map(
    ctx: Context, slugs: set[str] | None = None
) -> dict[str, list[gates.ReferenceState]]:
    """Bulk form of :func:`effective_references` for the map and UI snapshot."""
    edges = _edge_map(ctx)
    resolved: dict[str, gates.ReferenceState] = {}
    found: dict[str, list[gates.ReferenceState]] = {}
    for src, targets in edges.items():
        if slugs is not None and src not in slugs:
            continue
        seen: set[str] = set()
        states: list[gates.ReferenceState] = []
        for target, origin in targets:
            if target in seen:
                continue
            seen.add(target)
            base = resolved.get(target)
            if base is None:
                base = _resolve(ctx, target, origin)
                resolved[target] = base
            states.append(base if base.origin == origin else replace(base, origin=origin))
        found[src] = states
    return found


def latest_snapshots(ctx: Context) -> dict[str, list[dict[str, Any]]]:
    """The newest reference snapshot recorded for every item, in one query."""
    found: dict[str, list[dict[str, Any]]] = {}
    rows = ctx.index.conn.execute(
        "SELECT r.dst, f.value_json FROM docs d "
        "JOIN relations r ON r.src_path = d.path AND r.rel = 'about' "
        "JOIN fields k ON k.path = d.path AND k.key = 'kind' "
        "JOIN fields f ON f.path = d.path AND f.key = 'data' "
        "WHERE d.primitive = 'record' AND d.broken = 0 "
        "AND k.value_json = '\"status.changed\"' "
        "ORDER BY r.dst, d.record_at DESC, d.slug DESC, d.path ASC"
    ).fetchall()
    for slug, raw in rows:
        slug = str(slug)
        if slug in found:
            continue
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("references"), list):
            found[slug] = data["references"]
    return found


def staleness_for(
    snapshot: list[dict[str, Any]] | None,
    states: list[gates.ReferenceState],
) -> dict[str, Any]:
    """Compare one stored snapshot with the current referenced states."""
    if snapshot is None:
        return {"state": "unrecorded", "stale": False, "changes": []}
    by_slug = {state.slug: state for state in states}
    snapshot_by_slug: dict[str, dict[str, Any]] = {}
    for entry in snapshot:
        if isinstance(entry, dict) and isinstance(entry.get("slug"), str):
            snapshot_by_slug[entry["slug"]] = entry
    changes: list[dict[str, str]] = []
    for target, entry in snapshot_by_slug.items():
        state = by_slug.get(target)
        if state is None:
            changes.append({"slug": target, "reason": "removed"})
            continue
        if not state.readable:
            reason = state.reasons[0] if state.reasons else "unreadable"
            changes.append({"slug": target, "reason": reason})
            continue
        if entry.get("etag") and entry.get("etag") != state.etag:
            changes.append({"slug": target, "reason": "changed"})
            continue
        if entry.get("status") != state.status or entry.get("preset") != state.preset:
            changes.append({"slug": target, "reason": "status"})
    for target in by_slug:
        if target not in snapshot_by_slug:
            changes.append({"slug": target, "reason": "added"})
    return {
        "state": "stale" if changes else "fresh",
        "stale": bool(changes),
        "changes": changes,
    }


def reference_snapshot(ctx: Context, slug: str) -> list[dict[str, Any]]:
    """The snapshot recorded in ``status.changed`` data for the item."""
    entries: list[dict[str, Any]] = []
    for state in effective_references(ctx, slug):
        entry: dict[str, Any] = {
            "slug": state.slug,
            "preset": state.preset,
            "status": state.status,
            "category": state.category,
            "etag": state.etag,
            "origin": state.origin,
        }
        if state.etag is not None:
            entry["digest"] = state.etag
        entries.append(entry)
    return entries


def latest_snapshot(ctx: Context, slug: str) -> list[dict[str, Any]] | None:
    """The newest recorded reference snapshot, or None when none was recorded."""
    rows = ctx.index.conn.execute(
        "SELECT f.value_json FROM docs d "
        "JOIN relations r ON r.src_path = d.path AND r.rel = 'about' AND r.dst = ? "
        "JOIN fields k ON k.path = d.path AND k.key = 'kind' "
        "JOIN fields f ON f.path = d.path AND f.key = 'data' "
        "WHERE d.primitive = 'record' AND d.broken = 0 "
        "AND k.value_json = '\"status.changed\"' "
        "ORDER BY d.record_at DESC, d.slug DESC, d.path ASC",
        (slug,),
    ).fetchall()
    for (raw,) in rows:
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("references"), list):
            return data["references"]
    return None


def staleness(
    ctx: Context,
    slug: str,
    *,
    current: list[gates.ReferenceState] | None = None,
) -> dict[str, Any]:
    """Whether the last gate-passing snapshot still matches current references."""
    snapshot = latest_snapshot(ctx, slug)
    states = effective_references(ctx, slug) if current is None else current
    return staleness_for(snapshot, states)


def requirements_for_item(
    ctx: Context,
    workflow: Any,
    row: Any,
    *,
    current: list[gates.ReferenceState] | None = None,
) -> dict[str, Any]:
    """Reference requirement status for every gated status the workflow declares."""
    declared = [
        (target, rule.requires)
        for target, rule in workflow.quality.items()
        if rule.requires
    ]
    if not declared:
        return {"requirements": [], "needs": []}
    refs = effective_references(ctx, row.slug) if current is None else current
    entries: list[dict[str, Any]] = []
    for target, requirements in declared:
        reasons = gates.reference_reasons(requirements, refs)
        entries.append(
            {
                "status": target,
                "satisfied": not reasons,
                "reasons": list(reasons),
                "requirements": [
                    {
                        "preset": requirement.preset,
                        "states": list(requirement.states),
                        "category": requirement.category,
                    }
                    for requirement in requirements
                ],
            }
        )
    return {
        "requirements": entries,
        "needs": [entry for entry in entries if not entry["satisfied"]],
    }


def reference_summary(
    ctx: Context,
    slug: str,
    *,
    current: list[gates.ReferenceState] | None = None,
) -> dict[str, Any]:
    """References, snapshot staleness and requirement entries for one item."""
    states = effective_references(ctx, slug) if current is None else current
    return {
        "references": [_state_dict(state) for state in states],
        "staleness": staleness(ctx, slug, current=states),
    }


def _state_dict(state: gates.ReferenceState) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "slug": state.slug,
        "preset": state.preset,
        "status": state.status,
        "origin": state.origin,
        "readable": state.readable,
        "etag": state.etag,
    }
    if state.reasons:
        payload["reasons"] = list(state.reasons)
    return payload
