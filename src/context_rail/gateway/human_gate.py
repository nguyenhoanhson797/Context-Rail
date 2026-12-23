"""The one decision for human-only gates: allow, warn or refuse.

The root CTO is the project's master agent: the live seat holding the pack's
derived master role, or the named ``cto`` actor in a store without roles. It
runs the full operator surface with a warning instead of a refusal; every other
non-human caller keeps the human, attested, delegated and worker rules exactly
as before.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from context_rail.model.roles import master_role

if TYPE_CHECKING:
    from context_rail.gateway.gateway import Context

__all__ = [
    "ALLOW",
    "REFUSE",
    "WARN",
    "allow_or_warn",
    "decision",
    "is_root_cto",
    "warn_human_only",
]

ALLOW = "allow"
WARN = "warn"
REFUSE = "refuse"


def is_root_cto(context: Any) -> bool:
    """Whether the caller is the project's master agent.

    In role mode that is the live seat holding the derived master role; in a
    store without roles it is the named ``cto`` actor at the project root.
    """
    if context is None:
        return False
    identity = getattr(context, "identity", None)
    if identity is None or getattr(identity, "view_as", None) is not None:
        return False
    if not getattr(context, "role_mode", False):
        return (
            getattr(identity, "kind", None) == "legacy"
            and getattr(identity, "name", None) == "cto"
        )
    if getattr(identity, "kind", None) != "seat":
        return False
    if getattr(identity, "seat", None) is None:
        return False
    role = getattr(identity, "role", None)
    if role is None:
        return False
    pack = getattr(context, "pack", None)
    operating = getattr(pack, "operating", None)
    roles = getattr(operating, "roles", None)
    if not roles:
        return False
    master = master_role(roles)
    return master is not None and role.name == master.name


def decision(
    context: Any,
    *,
    human: bool = False,
    attested: bool = False,
    delegated: bool = False,
) -> str:
    """Allow a proven lane, warn the root CTO, refuse everyone else."""
    if human or attested or delegated:
        return ALLOW
    if is_root_cto(context):
        return WARN
    return REFUSE


def allow_or_warn(
    context: Any,
    tool_name: str,
    *,
    reason: str,
    human: bool = False,
    attested: bool = False,
    delegated: bool = False,
) -> bool:
    """Whether the call may continue; the root CTO's use leaves a warning."""
    verdict = decision(
        context, human=human, attested=attested, delegated=delegated
    )
    if verdict == WARN:
        warn_human_only(context, tool_name, reason=reason)
    return verdict != REFUSE


def warn_human_only(
    context: Any, tool_name: str, *, reason: str = "human_only"
) -> None:
    """Append one deduplicated warning for the root CTO's human-only action."""
    if context is None:
        return
    warnings = getattr(context, "warnings", None)
    if warnings is None:
        warnings = []
        try:
            context.warnings = warnings
        except (AttributeError, TypeError):
            return
    for entry in warnings:
        if entry.get("code") == "human_only" and entry.get("tool") == tool_name:
            return
    identity = getattr(context, "identity", None)
    attested = getattr(context, "attestation", None) is not None
    warnings.append(
        {
            "code": "human_only",
            "tool": tool_name,
            "reason": reason,
            "attested": attested,
            "actor": getattr(identity, "name", None),
        }
    )
