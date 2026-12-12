"""Seat records: who holds which role where, as immutable engine-owned records.

A seat is "actor X holds role R on anchor A". Grants and revokes are records
with their own schema, like runs; the live seat table is their fold. The record
kind, not a data key, tells a grant from a revoke.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from context_rail.model.attestation import parse_attestation
from context_rail.model.fields import (
    mapping,
    no_unknown,
    refuse,
    require,
    schema_version,
    string,
)
from context_rail.model.roles import GRANT_MODES, MAX_NAME_LENGTH, is_name

__all__ = [
    "BOT_GRANTED",
    "BOT_REVOKED",
    "GRANT_KEYS",
    "HUMAN",
    "LEGACY_SEAT_GRANTED",
    "LEGACY_SEAT_REVOKED",
    "REVOKE_KEYS",
    "SEAT_GRANTED",
    "SEAT_KINDS",
    "SEAT_REVOKED",
    "SEAT_SCHEMA",
    "SeatEvent",
    "parse_seat_event",
]

SEAT_SCHEMA = 1
#: New records say ``bot.*``; the reader also accepts the ``seat.*`` spellings
#: an older store's records keep, and no record is rewritten.
BOT_GRANTED = "bot.granted"
BOT_REVOKED = "bot.revoked"
LEGACY_SEAT_GRANTED = "seat.granted"
LEGACY_SEAT_REVOKED = "seat.revoked"
SEAT_GRANTED = BOT_GRANTED
SEAT_REVOKED = BOT_REVOKED
SEAT_KINDS = (BOT_GRANTED, BOT_REVOKED, LEGACY_SEAT_GRANTED, LEGACY_SEAT_REVOKED)
GRANT_KINDS = (BOT_GRANTED, LEGACY_SEAT_GRANTED)
GRANT_KEYS = (
    "schema",
    "seat",
    "role",
    "anchor",
    "profile",
    "granted_by",
    "workspace",
    "attestation",
)
REVOKE_KEYS = ("schema", "seat", "revoked_by")
#: The granter name of a verified human. It is never a seat name.
HUMAN = "human"
_WHAT = "bot record"
_GRANT_MODES = tuple(
    dict.fromkeys(mode for modes in GRANT_MODES.values() for mode in modes)
)


@dataclass(frozen=True)
class SeatEvent:
    """One grant or revoke. ``by`` is the granter or the revoker."""

    kind: str
    seat: str
    role: str | None
    anchor: str | None
    profile: str | None
    by: str
    at: str
    record_id: str
    workspace: str = "none"
    #: The granter acted on the human's attested chat approval, so the fold
    #: counts the grant even though the granter is neither human nor a seat.
    attested: bool = False


def parse_seat_event(
    kind: str, data: dict[str, Any], *, at: str, record_id: str
) -> SeatEvent:
    """Validate one seat record's payload, refusing unknown or missing keys."""
    if kind not in SEAT_KINDS:
        refuse(f"unknown seat kind {kind!r}")
    payload = mapping(data, _WHAT)
    schema_version(payload, SEAT_SCHEMA, _WHAT)
    granted = kind in GRANT_KINDS
    no_unknown(payload, GRANT_KEYS if granted else REVOKE_KEYS, _WHAT)
    require(
        payload,
        ("seat", "role", "anchor", "granted_by") if granted else ("seat", "revoked_by"),
        _WHAT,
    )
    seat = _seat_name(payload["seat"])
    if not granted:
        return SeatEvent(
            kind,
            seat,
            None,
            None,
            None,
            _by(payload["revoked_by"], "revoked_by"),
            at,
            record_id,
        )
    role = string(payload["role"], f"{_WHAT}.role")
    if not is_name(role):
        refuse(f"{_WHAT}.role {role!r} is not a valid role name")
    profile = payload.get("profile")
    if profile is not None:
        profile = string(profile, f"{_WHAT}.profile")
    attested = "attestation" in payload
    if attested:
        parse_attestation(payload["attestation"])
    return SeatEvent(
        kind,
        seat,
        role,
        string(payload["anchor"], f"{_WHAT}.anchor"),
        profile,
        _by(payload["granted_by"], "granted_by"),
        at,
        record_id,
        _workspace(payload.get("workspace", "none")),
        attested,
    )


def _workspace(value: Any) -> str:
    if not isinstance(value, str) or value not in _GRANT_MODES:
        refuse(
            f"{_WHAT}.workspace must be one of: " + ", ".join(_GRANT_MODES)
        )
    return value


def _seat_name(value: Any) -> str:
    name = string(value, f"{_WHAT}.seat")
    if name == HUMAN or not is_name(name):
        refuse(
            f"{_WHAT}.seat {name!r} is not a valid bot name; "
            f"use a lowercase slug of at most {MAX_NAME_LENGTH} characters"
        )
    return name


def _by(value: Any, key: str) -> str:
    name = string(value, f"{_WHAT}.{key}")
    if name != HUMAN and not is_name(name):
        refuse(f"{_WHAT}.{key} {name!r} must be {HUMAN!r} or a bot name")
    return name
