"""The live-seat fold: grants and revokes in time order, with lineage cascade."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from context_rail.model.seats import GRANT_KINDS, HUMAN, SeatEvent

__all__ = ["LiveSeat", "fold"]


@dataclass(frozen=True)
class LiveSeat:
    """One seat that is live after every record has been applied."""

    seat: str
    role: str
    anchor: str
    profile: str | None
    granted_by: str
    granted_at: str
    workspace: str = "none"


def fold(events: Sequence[SeatEvent]) -> dict[str, LiveSeat]:
    """The live seats after ``events``, applied in ``(at, record_id)`` order.

    A grant of a name that is already live changes nothing, and so does a grant
    whose granter is neither the human nor a live seat — unless the grant
    carries the human's attested chat approval, recorded unverified in the
    grant itself. A revoke removes the seat and every seat granted through it.
    """
    live: dict[str, LiveSeat] = {}
    for event in sorted(events, key=lambda item: (item.at, item.record_id)):
        if event.kind in GRANT_KINDS:
            if event.role is None or event.anchor is None or event.seat in live:
                continue
            if event.by != HUMAN and event.by not in live and not event.attested:
                continue
            live[event.seat] = LiveSeat(
                event.seat,
                event.role,
                event.anchor,
                event.profile,
                event.by,
                event.at,
                event.workspace,
            )
        elif event.seat in live:
            for name in _lineage(live, event.seat):
                del live[name]
    return live


def _lineage(live: dict[str, LiveSeat], root: str) -> list[str]:
    found = [root]
    for name in found:
        found.extend(
            seat.seat
            for seat in live.values()
            if seat.granted_by == name and seat.seat not in found
        )
    return found
