"""Context attached to the items that touched some code.

Attachments are what the map already shows for an item: notes, checks and titled
records that point at it. Here they are found from code instead of from an item:
the items whose candidates touched a file, then what is attached to them. Reach
is applied to the items and to the documents; nothing here reads a pack, a
preset or a tag.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import TYPE_CHECKING, Any

from context_rail.store import query

if TYPE_CHECKING:
    from context_rail.gateway.gateway import Context

__all__ = [
    "LINES_SHOWN",
    "attached_to_code",
    "context_for_code",
    "reach_filter",
    "rules_for_code",
    "readable",
    "render_attached",
]

LINES_SHOWN = 8
_ITEMS = 20
_FETCH = 60
_OWN = 200


def reach_filter(ctx: Context) -> Callable[[str, str, str | None], bool] | None:
    """The caller's read reach as ``visible(slug, path, preset)``, or None for all."""
    reach = ctx.reach
    if reach is None:
        return None
    return lambda slug, path, preset: reach.can_read(slug, path=path, preset=preset)


def readable(ctx: Context, slug: str) -> bool:
    """Whether the caller may read the document ``slug``."""
    reach = ctx.reach
    if reach is None:
        return True
    row = ctx.index.conn.execute(
        "SELECT path, preset FROM docs WHERE slug = ? LIMIT 1", (slug,)
    ).fetchone()
    return row is not None and reach.can_read(slug, path=row[0], preset=row[1])


def attached_to_code(
    ctx: Context,
    files: Iterable[str],
    *,
    globs: Iterable[str] = (),
    item: str | None = None,
) -> list[dict[str, Any]]:
    """Attachments of the items that touched ``files`` or ``globs``, newest first.

    ``item`` is the work in hand: it is not a source, and what is attached to it
    is left out because the brief's own context section already covers that.
    Each row adds ``file``, the path its item touched.
    """
    touching = [
        (slug, file)
        for slug, file in query.items_touching(
            ctx.index,
            files,
            globs=globs,
            exclude_items=() if item is None else (item,),
            limit=_ITEMS,
        )
        if readable(ctx, slug)
    ]
    if not touching:
        return []
    own = (
        set()
        if item is None
        else {
            row["slug"]
            for row in query.attachments_of(ctx.index, [item], limit=_OWN)
        }
    )
    file_of = dict(touching)
    rows = query.attachments_of(
        ctx.index,
        list(file_of),
        exclude=own,
        limit=_FETCH,
        visible=reach_filter(ctx),
    )
    return [{**row, "file": file_of[row["via"]]} for row in rows]


def rules_for_code(
    ctx: Context,
    files: Iterable[str],
    *,
    symbols: Iterable[str] = (),
    item: str | None = None,
) -> list[dict[str, Any]]:
    """Live notes and records anchored to ``files``, newest first.

    A rule attached to the work in hand is left out: the brief's own context
    already shows it. Each row names the ``anchor`` that matched.
    """
    own = (
        set()
        if item is None
        else {row["slug"] for row in query.attachments_of(ctx.index, [item], limit=_OWN)}
    )
    visible = reach_filter(ctx)
    rows = query.anchored(
        ctx.index,
        files=files,
        symbols=symbols,
        primitives=("note", "record"),
        limit=_FETCH,
    )
    return [
        {**row, "via": None}
        for row in rows
        if row["slug"] not in own
        and (visible is None or visible(row["slug"], row["path"], row["preset"]))
    ]


def context_for_code(
    ctx: Context,
    files: Iterable[str],
    *,
    globs: Iterable[str] = (),
    symbols: Iterable[str] = (),
    item: str | None = None,
) -> list[dict[str, Any]]:
    """Rules anchored to the code first, then what is attached to the items that
    touched it; one row per document, in one list for one cap."""
    paths = list(dict.fromkeys(files))
    rows = rules_for_code(ctx, paths, symbols=symbols, item=item)
    seen = {row["slug"] for row in rows}
    rows += [
        row
        for row in attached_to_code(ctx, paths, globs=globs, item=item)
        if row["slug"] not in seen
    ]
    return rows


def render_attached(rows: Sequence[dict[str, Any]], *, shown: int = LINES_SHOWN) -> str:
    """One line per row, then how many more ``rail why <path>`` lists. An
    anchored rule reads ``[anchored <anchor>]``; the rest say which item they came via."""
    lines = [
        f"- [anchored {row['anchor']}] {row['slug']} {row['title']}"
        if row.get("anchor")
        else f"- {row['slug']} {row['title']} (via {row['via']}, touched {row['file']})"
        for row in rows[:shown]
    ]
    if len(rows) > shown:
        lines.append(f"+{len(rows) - shown} more: rail why {rows[shown]['file']}")
    return "\n".join(lines)
