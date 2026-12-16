"""The ``mcp serve`` handler: refuse a nested transport, then run stdio."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from context_rail.gateway.execution import EXPLICIT_ACTOR, SERVING, caller_session
from context_rail.store.write import WriteRefused

if TYPE_CHECKING:  # imported lazily by the gateway only when mcp serve runs
    from context_rail.gateway.gateway import Context


def serve(ctx: Context, args: dict[str, Any], actor: str) -> None:
    """Serve one MCP stdio connection, never inside a live connection."""
    if SERVING.get():
        raise WriteRefused(
            "INVALID_STATE",
            "an MCP connection is already serving",
            {"reason": "transport_already_serving"},
        )
    from context_rail.gateway.tools import LISTINGS

    surface = args.get("surface") or args.get("audience") or None
    if surface is not None and surface not in LISTINGS:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"surface must be one of {', '.join(LISTINGS)}",
            {
                "reason": "unknown_surface",
                "surface": surface,
                "allowed": list(LISTINGS),
            },
        )
    from context_rail.gateway.mcp_server import run_stdio

    run_stdio(
        ctx.store, EXPLICIT_ACTOR.get(), session=caller_session(), surface=surface
    )
    return None
