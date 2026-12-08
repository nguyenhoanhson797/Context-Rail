"""Scope drift: the files a candidate changed outside the area its item allows.

The allowed area is the item's own anchors, the area predicted from its text and
its anchors at the candidate's base snapshot (with the callers of that area and
the tests that reach it) and the input globs of its checks. It is computed when
read, never stored, and only reported: nothing here refuses work.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from context_rail.context import code_area
from context_rail.model.codegraph import tests_reaching
from context_rail.store import query
from context_rail.store.codegraph import has_snapshot, open_graph

if TYPE_CHECKING:
    from context_rail.gateway.gateway import Context

__all__ = ["NOT_ASSESSED", "scope_line", "scope_view"]

NOT_ASSESSED = "not assessed"
_TESTS_FOUND = 200


def scope_view(ctx: Context, item: str, candidate: dict[str, Any]) -> dict[str, Any]:
    """``state`` is ``inside``, ``outside`` or ``not assessed``; ``files`` lists
    at most :data:`code_area.OUTSIDE_SHOWN` stray files and ``more`` counts the rest."""
    changed = list((candidate.get("data") or {}).get("files_changed") or ())
    reach = getattr(ctx, "reach", None)
    if reach is not None:
        changed = [path for path in changed if reach.can_read_code(path)]
    anchors = query.item_anchors(ctx.index, item)
    checks = query.check_states(ctx.index, item)
    globs = sorted({glob for row in checks for glob in row["inputs"]})
    allowed_files = [anchor["file"] for anchor in anchors if anchor["file"]]
    allowed_globs = [*globs, *(anchor["pattern"] for anchor in anchors if anchor["pattern"])]
    allowed_files += _predicted_files(ctx, item, candidate, anchors, globs)
    if not allowed_files and not allowed_globs:
        return {"state": NOT_ASSESSED, "files": [], "more": 0}
    outside = code_area.outside_area(
        changed, allowed_files=allowed_files, allowed_globs=allowed_globs
    )
    shown = code_area.OUTSIDE_SHOWN
    return {
        "state": "outside" if outside else "inside",
        "files": outside[:shown],
        "more": max(len(outside) - shown, 0),
    }


def scope_line(view: dict[str, Any]) -> str:
    """The one line a review brief's evidence section carries."""
    if view["state"] == NOT_ASSESSED:
        return "scope: not assessed (no code area is predicted or anchored for this item)"
    if view["state"] == "inside":
        return "scope: every changed file is inside the expected code area"
    count = len(view["files"]) + view["more"]
    more = f" (+{view['more']} more)" if view["more"] else ""
    return (
        f"scope: {count} changed {'file' if count == 1 else 'files'} outside the "
        f"expected code area: {', '.join(view['files'])}{more} (the result should say why)"
    )


def _predicted_files(
    ctx: Context,
    item: str,
    candidate: dict[str, Any],
    anchors: list[dict[str, Any]],
    globs: list[str],
) -> list[str]:
    """Files of the predicted seeds, their callers and the tests that reach them."""
    if code_area.configured_graph(ctx) == "none":
        return []
    store = Path(ctx.store)
    base = candidate.get("base")
    if not isinstance(base, str) or not has_snapshot(store, base):
        return []
    graph = open_graph(store, base)
    if graph is None:
        return []
    shown = query.show(ctx.index, item)
    text = f"{shown['doc'].get('title') or item}\n{shown['body']}"
    with graph:
        area = code_area.predict_area(
            graph,
            text=text,
            globs=globs,
            anchor_seeds=code_area.anchor_seed_ids(
                graph, [*anchors, *code_area.alias_anchors(ctx, text, item=item)]
            ),
        )
        files = list(code_area.area_files(graph, area))
        targets = list(area.entries())
        for node_id in area.seeds:
            node = graph.node(node_id)
            if node is not None and node.kind == "file":
                targets += [inner.id for inner in graph.by_file(node_id) if inner.kind != "file"]
        for node_id in tests_reaching(graph, targets, limit=_TESTS_FOUND):
            node = graph.node(node_id)
            if node is not None:
                files.append(node.file)
    return files
