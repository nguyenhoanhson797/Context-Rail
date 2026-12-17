"""``rail start``: the one read a session begins with."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from context_rail.store.write import WriteRefused

if TYPE_CHECKING:
    from context_rail.gateway.gateway import Context

__all__ = ["FORMATS", "start"]

FORMATS = ("json", "hook")
DEFAULT_CHARS = 4000
_CHARS = (500, 16000)
_BRIEF_SECTIONS = ("objective", "constraints", "conventions")
_TODAY_HEAD = 5
_PENDING_HEAD = 3
_OVERVIEW_LIMIT = 10
_SESSION_COMMAND = "rail bot open <bot> --print-env"


def start(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Who the caller is, what it works on, the brief's head and the next command."""
    max_chars = _max_chars(args.get("max_chars"))
    form = args.get("format") or "json"
    if form not in FORMATS:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"format must be one of {', '.join(FORMATS)}",
            {"reason": "unknown_format", "format": form, "allowed": list(FORMATS)},
        )
    identity = ctx.identity
    if ctx.role_mode and identity.kind == "seat" and identity.seat is not None:
        from context_rail.gateway.handlers.workspace import is_master_role

        if identity.role is not None and is_master_role(ctx, identity.role.name):
            value = _overview_start(ctx, max_chars)
        else:
            value = _bot_start(ctx, max_chars)
    elif identity.kind == "anonymous":
        raise WriteRefused(
            "PERMISSION_DENIED",
            "start needs a caller; open a bot session with "
            f"`{_SESSION_COMMAND}`",
            {"reason": "session_required", "command": _SESSION_COMMAND},
        )
    else:
        value = _overview_start(ctx, max_chars)
    value["text"] = _clip(value["text"], max_chars)
    if form == "hook":
        return {"format": "hook", "text": value["text"]}
    return value


def _bot_start(ctx: Context, max_chars: int) -> dict[str, Any]:
    from context_rail.gateway.handlers import tasks

    identity = ctx.identity
    seat = identity.seat
    today = tasks.today(ctx, {"limit": _TODAY_HEAD}, ctx.actor)
    slug = identity.task or next(
        (entry["slug"] for entry in today["tasks"]), None
    )
    task = tasks.task(ctx, {"item": slug}, ctx.actor) if slug is not None else None
    brief = _brief_head(ctx, slug, max_chars) if slug is not None else {}
    step = _task_step(ctx, slug) if slug is not None else {
        "command": "rail next",
        "why": "no task is bound or assigned to this bot",
    }
    who = {
        "bot": seat.seat,
        "role": seat.role,
        "anchor": seat.anchor,
        "task": identity.task,
    }
    others = [entry for entry in today["tasks"] if entry["slug"] != slug]
    unrecorded = _pending_head(ctx)
    lines = [f"Context Rail: bot {seat.seat} ({seat.role})"]
    if task is not None:
        lines.append(f"Task: {task['slug']} \"{task['title']}\" [{task['state']}]")
        if task.get("blocked"):
            lines.append(f"Blocked: {task['blocked']}")
    else:
        lines.append("Task: none bound or assigned")
    lines.append(f"Next: {step['command']}  ({step['why']})")
    for name in _BRIEF_SECTIONS:
        if brief.get(name):
            lines.append(f"\n## {name}\n{brief[name]}")
    if others:
        lines.append(
            "\nAlso assigned: "
            + ", ".join(f"{entry['slug']} ({entry['state']})" for entry in others)
        )
    if unrecorded:
        lines.append(
            "Pending: " + "; ".join(entry["command"] for entry in unrecorded)
        )
    if today["handoffs"]:
        lines.append(
            "Open handoffs: "
            + ", ".join(f"{entry['slug']} \"{entry['title']}\"" for entry in today["handoffs"])
        )
    context = None
    if slug is not None:
        from context_rail.gateway.handlers.workspace import task_context_view

        head = "\n\n## Context\n"
        remaining = max(max_chars - len("\n".join(lines)) - len(head), 0)
        context = task_context_view(ctx, slug, limit=remaining)
        if context["text"]:
            lines.append(f"\n## Context\n{context['text']}")
    return {
        "view": "bot",
        "identity": who,
        "task": task,
        "brief": brief,
        "context": context,
        "today": {
            "tasks": others,
            "handoffs": today["handoffs"],
            "omitted": today["omitted"],
        },
        "pending": unrecorded,
        "next_step": step,
        "text": "\n".join(lines),
    }


def _overview_start(ctx: Context, max_chars: int) -> dict[str, Any]:
    from context_rail.gateway.handlers import cto

    overview = cto.brief(
        ctx, {"max_chars": max_chars, "item_limit": _OVERVIEW_LIMIT}, ctx.actor
    )
    step = {"command": "rail next", "why": "the queue's next executable items"}
    head = f"Context Rail: {ctx.identity.name}\nNext: {step['command']}  ({step['why']})"
    return {
        "view": "overview",
        "identity": {"kind": ctx.identity.kind, "name": ctx.identity.name},
        "overview": {
            "state": overview.get("state"),
            "omitted": overview.get("omitted"),
        },
        "next_step": step,
        "text": head + "\n\n" + overview["text"],
    }


def _pending_head(ctx: Context) -> list[dict[str, Any]]:
    from context_rail.gateway.handlers import pending

    listed = pending.pending(ctx, {}, ctx.actor)["pending"]
    return [entry for entry in listed if entry["kind"] != "handoff"][:_PENDING_HEAD]


def _brief_head(ctx: Context, slug: str, max_chars: int) -> dict[str, str]:
    from context_rail.gateway.handlers import briefs

    brief = briefs.brief(ctx, {"item": slug, "max_chars": max_chars}, ctx.actor)
    sections = brief.get("sections") or {}
    share = max(max_chars // (len(_BRIEF_SECTIONS) + 1), 100)
    return {
        name: _clip(sections[name], share)
        for name in _BRIEF_SECTIONS
        if isinstance(sections.get(name), str) and sections[name].strip()
    }


def _task_step(ctx: Context, slug: str) -> dict[str, str]:
    from context_rail.context.next_step import next_step

    step = next_step(ctx, slug, "start")
    if step is None:
        return {
            "command": "rail pending",
            "why": "the task is finished; check nothing is left unrecorded",
        }
    return step


def _max_chars(value: Any) -> int:
    if value is None:
        return DEFAULT_CHARS
    low, high = _CHARS
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"max_chars must be a number from {low} to {high}",
            {"param": "max_chars"},
        )
    return value


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: max(limit - 1, 0)].rstrip() + "…"
