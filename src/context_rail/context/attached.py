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

__all__ = ["LINES_SHOWN", "attached_to_code", "reach_filter", "readable", "render_attached"]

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


def render_attached(rows: Sequence[dict[str, Any]], *, shown: int = LINES_SHOWN) -> str:
    """One line per attachment, then how many more ``rail why <path>`` lists."""
    lines = [
        f"- {row['slug']} {row['title']} (via {row['via']}, touched {row['file']})"
        for row in rows[:shown]
    ]
    if len(rows) > shown:
        lines.append(f"+{len(rows) - shown} more: rail why {rows[shown]['file']}")
    return "\n".join(lines)
