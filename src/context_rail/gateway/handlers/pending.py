"""``rail pending``: the work a session did that the store does not hold yet."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from context_rail.store.write import WriteRefused

if TYPE_CHECKING:
    from context_rail.gateway.gateway import Context

__all__ = ["FORMATS", "pending"]

FORMATS = ("json", "hook")
_SCOPE_CAP = 50
_COMMIT_CAP = 20
_HANDOFF_HEAD = 10
_BODY = "--body-file <file>"
_SESSION_COMMAND = "rail bot open <bot> --print-env"


def pending(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Active tasks without a current result, unresolved candidates, unrecorded
    branch commits and open handoffs, each with the command that records it."""
    form = args.get("format") or "json"
    if form not in FORMATS:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"format must be one of {', '.join(FORMATS)}",
            {"reason": "unknown_format", "format": form, "allowed": list(FORMATS)},
        )
    identity = ctx.identity
    if identity.kind == "anonymous":
        raise WriteRefused(
            "PERMISSION_DENIED",
            f"pending needs a caller; open a bot session with `{_SESSION_COMMAND}`",
            {"reason": "session_required", "command": _SESSION_COMMAND},
        )
    ctx.index.sync()
    scope = _scope(ctx)
    git_state, commits = _branch_commits(ctx)
    entries: list[dict[str, Any]] = []
    for slug, category in scope:
        entries.extend(_task_entries(ctx, slug, category, in_git=git_state["available"]))
    active = [slug for slug, category in scope if category == "active"]
    owner = active[0] if len(active) == 1 else None
    for sha in commits:
        entries.append(
            {
                "kind": "commit",
                "item": owner,
                "commit": sha,
                "command": f"rail task submit {owner or '<item>'} --commit {sha[:12]} {_BODY}",
            }
        )
    handoffs = _handoffs(ctx)
    for handoff in handoffs:
        entries.append(
            {
                "kind": "handoff",
                "item": None,
                "handoff": handoff["slug"],
                "command": f"rail read show {handoff['slug']}",
            }
        )
    step = (
        {"command": entries[0]["command"], "why": _why(entries[0])}
        if entries
        else None
    )
    text = _render(entries, git_state)
    if form == "hook":
        return {"format": "hook", "text": text}
    return {
        "pending": entries,
        "git": git_state,
        "next_step": step,
        "done": not entries,
        "text": text,
    }


def _scope(ctx: Context) -> list[tuple[str, str | None]]:
    """The tasks this caller answers for: a seat's bound or assigned ones, else
    every active item in reach."""
    from context_rail.context import recipes
    from context_rail.gateway.handlers import tasks
    from context_rail.model.primitives import FINISHED_CATEGORIES

    rows = {row.slug: row for row in recipes.item_rows(ctx.index, ctx.pack, reach=ctx.reach)}
    identity = ctx.identity
    if ctx.role_mode and identity.kind == "seat" and identity.seat is not None:
        slugs = [identity.task] if identity.task else tasks._assigned(ctx, identity.name)
        chosen = [
            slug
            for slug in slugs
            if slug in rows and rows[slug].category not in FINISHED_CATEGORIES
        ]
    else:
        chosen = sorted(slug for slug, row in rows.items() if row.category == "active")
    return [(slug, rows[slug].category) for slug in chosen[:_SCOPE_CAP]]


def _task_entries(
    ctx: Context, slug: str, category: str | None, *, in_git: bool
) -> list[dict[str, Any]]:
    from context_rail.context.results import result_context
    from context_rail.store import query

    resolved = {
        row["candidate_commit"]
        for row in query.results_for_item(ctx.index, slug, limit=100)
        if row.get("candidate_commit")
    }
    entries = [
        {
            "kind": "candidate",
            "item": slug,
            "commit": candidate["commit"],
            "command": f"rail task submit {slug} --commit {candidate['commit'][:12]} {_BODY}",
        }
        for candidate in query.candidates_for(ctx.index, slug, limit=20)
        if candidate["commit"] not in resolved
    ]
    if entries or category != "active":
        return entries
    if result_context(ctx, slug, include_body=False)["current"]:
        return []
    commit = " --commit HEAD" if in_git else ""
    return [
        {
            "kind": "task",
            "item": slug,
            "command": f"rail task submit {slug}{commit} {_BODY}",
        }
    ]


def _branch_commits(ctx: Context) -> tuple[dict[str, Any], list[str]]:
    """Commits on this branch since it left the default branch that no candidate
    names, newest first; git is only read."""
    from context_rail.core.locate import worktree_git_dir
    from context_rail.runner import git

    located = worktree_git_dir(ctx.store)
    if located is None:
        return {"available": False, "reason": "the store is not inside a Git worktree"}, []
    root = located[1].resolve()
    head = git.resolve_commit(root, "HEAD")
    if head is None:
        return {"available": False, "reason": "the worktree has no commits"}, []
    branch = ctx.policy.default_branch if ctx.policy is not None else None
    tip = git.resolve_commit(root, branch) if branch else None
    fork = git.merge_base(root, head, tip) if tip is not None else None
    state: dict[str, Any] = {"available": True, "head": head, "base": fork}
    if fork is None or fork == head:
        return state, []
    listed = git.git(
        ["log", "--format=%H", f"-n{_COMMIT_CAP}", f"{fork}..{head}"],
        cwd=root,
        confine_to=root,
    )
    if listed["timed_out"] or listed["exit"] != 0:
        return {"available": False, "reason": "git log failed"}, []
    named = {
        sha
        for (sha,) in ctx.index.conn.execute("SELECT DISTINCT commit_sha FROM candidates")
    }
    return state, [
        sha for sha in listed["stdout"].split() if sha and sha not in named
    ]


def _handoffs(ctx: Context) -> list[dict[str, Any]]:
    from context_rail.gateway.handlers import tasks

    identity = ctx.identity
    if not (ctx.role_mode and identity.kind == "seat" and identity.seat is not None):
        return []
    found, _total = tasks._open_inbox(ctx, identity.name, identity.task, _HANDOFF_HEAD)
    return found


def _why(entry: dict[str, Any]) -> str:
    return {
        "candidate": "a recorded commit has no result yet",
        "task": "the task is active and has no current result",
        "commit": "a branch commit is not recorded for any task",
        "handoff": "an open handoff waits for a reply",
    }[entry["kind"]]


def _render(entries: list[dict[str, Any]], git_state: dict[str, Any]) -> str:
    if not entries:
        lines = ["Context Rail: nothing pending."]
    else:
        lines = [f"Context Rail: {len(entries)} pending before this session ends:"]
        lines += [f"- {_why(entry)}: {entry['command']}" for entry in entries]
    if not git_state["available"]:
        lines.append(f"(commits not checked: {git_state['reason']})")
    return "\n".join(lines)
