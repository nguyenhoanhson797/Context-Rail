"""The one tool table: every surface (CLI, MCP, UI) is generated from it.

This module is pure data. The CLI imports it at startup, so it must not import
YAML, SQLite or any handler; handlers are ``"module:function"`` strings that are
imported only when a tool is invoked.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NamedTuple

from context_rail.core.defaults import DEFAULT_PACK
from context_rail.core.tool_names import (
    ALIAS_DEFAULTS,
    ALIAS_SUMMARIES,
    ALIASES,
    GROUP_SUMMARIES,
    LEGACY_GROUPS,
    LEGACY_TO_SURFACE,
    REMOVED_COMMANDS,
    REMOVED_FLAGS,
    VISIBLE_ALIASES,
    VISIBLE_PATHS,
    canonical_tool,
    removed_message,
)

__all__ = [
    "AUDIENCES",
    "LISTINGS",
    "SURFACES",
    "GROUP_SUMMARIES",
    "LEGACY_GROUPS",
    "LEGACY_TO_SURFACE",
    "REMOVED_COMMANDS",
    "REMOVED_FLAGS",
    "SURFACE_TOOLS",
    "TOOLS",
    "VISIBLE_PATHS",
    "Param",
    "Tool",
    "canonical_tool",
    "daemon_eligible",
    "listed_names",
    "removed_message",
    "reserved_bot_names",
]


class Param(NamedTuple):
    """One declared argument. ``type`` is ``str``, ``int`` or ``bool``."""

    name: str
    type: str
    required: bool = False
    default: Any = None
    help: str = ""
    positional: bool = False
    repeat: bool = False
    #: Names a location the caller may give relative to its own directory.
    path: bool = False


#: Who a tool is declared for, smallest first; each listing includes the ones before it.
SURFACES: tuple[str, ...] = ("agent", "lead", "operator")
#: Compatibility alias for the former name of the tool tiers.
AUDIENCES: tuple[str, ...] = SURFACES
#: The listings ``mcp serve`` offers: a surface's tools, or the full table.
LISTINGS: tuple[str, ...] = ("agent", "lead", "full")


class Tool(NamedTuple):
    """One command: its permission, its decision class, its handler."""

    name: str
    summary: str
    permission: str
    params: tuple[Param, ...]
    handler: str
    #: The smallest surface the tool belongs to: ``agent`` tools are in every
    #: listing, ``lead`` adds to them and ``operator`` is the full table only.
    surface: str
    decision: str = "cto-alone"
    hidden: bool = False
    #: A long-lived daemon may serve this tool. Default-deny: a tool is flagged
    #: only after its handler is shown to read nothing of the caller's
    #: environment or working directory and to run no process.
    daemon: bool = False
    #: The param naming the item a successful call acted on (the session's task
    #: when absent); the gateway answers it with the item's ``next_step``.
    step_item: str | None = None


def listed_names(listing: str) -> frozenset[str]:
    """The canonical tool names one listing shows; an unknown listing is refused."""
    if listing not in LISTINGS:
        raise ValueError(f"unknown listing {listing!r}")
    if listing == "full":
        return frozenset(tool.name for tool in TOOLS)
    reach = SURFACES[: SURFACES.index(listing) + 1]
    return frozenset(tool.name for tool in TOOLS if tool.surface in reach)


def daemon_eligible(tool: Tool, supplied: Mapping[str, Any]) -> bool:
    """Whether a daemon may serve this call: a flagged tool with no path argument.

    A daemon's working directory is not the caller's, so a call that names a
    file or folder runs in the caller's own process instead.
    """
    if not tool.daemon:
        return False
    return not any(
        param.path and supplied.get(param.name) is not None for param in tool.params
    )


TOOLS: tuple[Tool, ...] = (
    Tool(
        name="init",
        summary="Reconcile a project to an onboarded store, or enter one picture source.",
        permission="write",
        params=(
            Param("dir", "str", help="project directory (default: the current one)", path=True),
            Param("pack", "str", help="pack name (default: the store's pack, then vibe)"),
            Param(
                "code_graph",
                "str",
                help="code graph provider: builtin, graphify, gitnexus or none",
            ),
            Param("root", "str", default="context-rail", help="store folder inside the project", path=True),
            Param("interview", "bool", help="ask the picture questions in a terminal"),
            Param("answers_file", "str", help="JSON answers written by the human (schema 1: goal, vision, scope, wont, charter, pack)", path=True),
            Param("draft_file", "str", help="JSON picture proposed by the CTO (same shape as answers)", path=True),
            Param("confirm", "str", help="the typed phrase APPROVE charter"),
            Param("confirmer", "str", help="name recorded on an approval"),
            Param("scaffold", "bool", help="write only the skeleton, as before"),
            Param("no_approve", "bool", help="leave approval for a later run"),
            Param("no_git_drivers", "bool", help="skip installing git merge drivers"),
            Param("dry_run", "bool", help="print the stage plan without writing (the picture file is not read)"),
            Param("harness", "str", repeat=True, help="adapter target name; repeat for more"),
            Param("solo", "bool", help="bind one human as the project owner; the approval gates are skipped"),
            Param("key", "str", help="idempotency key"),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.onboarding:init",
        surface="operator",
    ),
    Tool(
        name="import",
        summary="Validate and import a skill-exported picture or work-plan JSON bundle.",
        permission="write",
        params=(
            Param("file", "str", required=True, positional=True, help="JSON file exported by the project-picture skill", path=True),
            Param("dry_run", "bool", help="validate the file and print the planned slugs without writing"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.importing:import_file",
        surface="operator",
    ),
    Tool(
        name="migrate",
        summary="Import a v1/v2 legacy store into a fresh v3 store in one commit.",
        permission="write",
        params=(
            Param("source", "str", required=True, help="v1 or v2 legacy store folder", path=True),
            Param("dir", "str", required=True, help="project directory for the new store", path=True),
            Param("root", "str", default="context-rail", help="store folder inside the project", path=True),
            Param("pack", "str", default=DEFAULT_PACK, help="pack name"),
            Param("dry_run", "bool", default=False, help="plan without writing"),
            Param("key", "str", help="idempotency key"),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.migrate:migrate",
        surface="operator",
    ),
    Tool(
        name="upgrade",
        summary="Rewrite an older store in place, then bring unedited shipped profiles and skills up to date.",
        permission="write",
        params=(
            Param("dry_run", "bool", default=False, help="list the rewrites without writing"),
            Param(
                "all",
                "bool",
                help="upgrade every store under --root, or the current project",
            ),
            Param(
                "root",
                "str",
                help="the folder --all scans (default: the current project)",
                path=True,
            ),
            Param("text", "bool", help="also print the plain summary to stderr"),
            Param("confirm", "str", help="the typed phrase UPGRADE store"),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.upgrade:upgrade",
        surface="operator",
    ),
    Tool(
        name="approve",
        summary="Record an approval and its signer.",
        permission="write",
        params=(
            Param("target", "str", required=True, positional=True, help="charter, a protected slug or pack:<name>"),
            Param("confirm", "str", required=True, help="the typed phrase APPROVE <target>"),
            Param("confirmer", "str", required=True, help="the human the approval names"),
            Param(
                "user_approval",
                "str",
                help="the human's approval or faithful summary from chat, when an agent records it",
            ),
            Param("expect", "str", help="the snapshot_digest the signer saw"),
            Param("scope", "str", help="charter, constitution, manifest, pack, checks or workflow:<name>"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.onboarding:approve",
        surface="lead",
        decision="cto-alone",
    ),
    Tool(
        name="consent",
        summary="Record the human's explicit consent for one item or a loop's human step, in their own words.",
        permission="write",
        params=(
            Param(
                "item",
                "str",
                required=True,
                positional=True,
                help="the item, or the loop whose human step, the human approved",
            ),
            Param(
                "on_behalf_of",
                "str",
                required=True,
                help="the human who gave the consent",
            ),
            Param("text", "str", required=True, help="the human's exact words"),
            Param(
                "expect",
                "str",
                required=True,
                help="the item etag the human saw",
            ),
            Param(
                "step",
                "str",
                help="the human step's declared name when the consent names a loop",
            ),
            Param(
                "result",
                "str",
                repeat=True,
                help="a current result record the human approves; required after work",
            ),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.consent:consent",
        surface="operator",
        decision="cto-alone",
    ),
    Tool(
        name="delegate",
        summary="Set or remove the charter's delegation of named operational actions.",
        permission="write",
        params=(
            Param(
                "to",
                "str",
                required=True,
                positional=True,
                help="the lead bot or actor the charter names",
            ),
            Param(
                "action",
                "str",
                repeat=True,
                help="a delegable action id; repeat to narrow the delegation (omit for all operational actions)",
            ),
            Param("remove", "bool", help="remove the delegation instead of setting it"),
            Param("confirm", "str", required=True, help="the typed phrase DELEGATE <to>"),
            Param("expect", "str", required=True, help="current charter.md etag"),
            Param("key", "str", help="idempotency key"),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.delegation:delegate",
        surface="operator",
    ),
    Tool(
        name="check",
        summary="Create or edit a Check.",
        permission="write",
        params=(
            Param(
                "slug",
                "str",
                required=True,
                positional=True,
                help="check slug; a new check named exactly like its Item gets a -check suffix",
            ),
            Param("target", "str", help="the Item slug this check verifies"),
            Param("spec_file", "str", required=True, help="strict JSON check spec", path=True),
            Param("confirm", "str", help="the typed phrase APPROVE <slug>"),
            Param("expect", "str", help="the current etag, or 'absent' when creating"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.checks:check",
        surface="lead",
    ),
    Tool(
        name="check list",
        summary="List Checks and their Items.",
        permission="read",
        params=(
            Param("status", "str", help="check status"),
            Param("text", "str", help="full-text query"),
            Param("tag", "str", repeat=True, help="tag filter"),
            Param("limit", "int", default=20, help="rows (1-100)"),
        ),
        handler="context_rail.gateway.handlers.views:check_list",
        surface="lead",
        daemon=True,
    ),
    Tool(
        name="verify",
        summary="Run a check, or every executable check an Item declares, and record verdicts.",
        permission="write",
        params=(
            Param("target", "str", required=True, positional=True, help="check or Item slug"),
            Param("worktree", "str", help="the project checkout or a git worktree of it", path=True),
            Param("verdict", "str", help="pass or fail, for a human check"),
            Param("evidence", "str", repeat=True, help="evidence Record id"),
            Param("confirm", "str", help="the typed phrase PASS or FAIL <check>"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.checks:verify",
        surface="agent",
        step_item="target",
    ),
    Tool(
        name="brief",
        summary="Read the context an agent needs to work an Item: objective, checks, scope and how to record results.",
        permission="read",
        params=(
            Param("item", "str", positional=True, help="leaf Item slug; defaults to the session's task"),
            Param("role", "str", help="implementer or reviewer; with roles, a pack role"),
            Param("commit", "str", help="the candidate a reviewer judges: a sha, a branch or HEAD"),
            Param("max_chars", "int", help="character budget (100-32000); only lowers the default"),
        ),
        handler="context_rail.gateway.handlers.briefs:brief",
        surface="agent",
        step_item="item",
    ),
    Tool(
        name="start",
        summary="Begin a session: who you are, your task, its brief head and the next command.",
        permission="read",
        params=(
            Param("max_chars", "int", help="text budget, 500 to 16000 (default 4000)"),
            Param("format", "str", default="json", help="json, or hook for plain text"),
        ),
        handler="context_rail.gateway.handlers.start:start",
        surface="agent",
    ),
    Tool(
        name="pending",
        summary="Work not recorded yet: active tasks without a result, unresolved candidates, branch commits and open handoffs.",
        permission="read",
        params=(
            Param("format", "str", default="json", help="json, or hook for plain text"),
        ),
        handler="context_rail.gateway.handlers.pending:pending",
        surface="agent",
    ),
    Tool(
        name="result",
        summary=(
            "Record one workflow-shaped Markdown result for an Item. Effort is "
            "stated in the body's leading block (duration_s, usage, model, harness)."
        ),
        permission="write",
        params=(
            Param("item", "str", positional=True, help="the Item the result is about; defaults to the session's task"),
            Param(
                "body_file",
                "str",
                required=True,
                help=(
                    "Markdown body file outside the store; it may open with a "
                    "leading --- effort block (duration_s, usage, model, harness)"
                ),
                path=True,
            ),
            Param("commit", "str", help="recorded candidate commit SHA or unambiguous prefix for code work"),
            Param("outcome", "str", default="completed", help="completed, partial, blocked or failed"),
            Param("set", "str", repeat=True, help="artifact metadata field as KEY=VALUE; effort is not settable here"),
            Param("model", "str", help="the model that produced it (free text)"),
            Param("harness", "str", help="the tool that produced it (free text)"),
            Param("verify", "bool", default=False, help="run the item's declared checks after recording"),
            Param("worktree", "str", help="the project checkout the checks run in", path=True),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.results:record_result",
        surface="operator",
        step_item="item",
    ),
    Tool(
        name="candidate",
        summary="Record a commit any tool produced for an Item, with its changed files and usage.",
        permission="write",
        params=(
            Param("item", "str", positional=True, help="leaf Item slug; defaults to the session's task"),
            Param("commit", "str", required=True, help="the commit: a sha, a branch or HEAD"),
            Param("base", "str", help="the commit the work started from (default: where it left the default branch)"),
            Param("profile", "str", help="the profile document the work followed"),
            Param("model", "str", help="the model that produced it (free text)"),
            Param("harness", "str", help="the tool that produced it (free text)"),
            Param("usage", "str", repeat=True, help="a usage counter as NAME=NUMBER or NAME=unknown"),
            Param("duration", "str", help="seconds the work took"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.candidates:record_candidate",
        surface="operator",
        step_item="item",
    ),
    Tool(
        name="review",
        summary="Record a review verdict.",
        permission="write",
        params=(
            Param("item", "str", positional=True, help="leaf Item slug; defaults to the session's task"),
            Param(
                "commit",
                "str",
                help="candidate sha/prefix in the index; legacy review: sha, branch or HEAD",
            ),
            Param("result", "str", help="specific producer result record id"),
            Param("verdict", "str", required=True, help="approve or reject"),
            Param("notes_file", "str", help="review notes", path=True),
            Param("set", "str", repeat=True, help="artifact metadata field as KEY=VALUE"),
            Param("model", "str", help="the model that reviewed it (free text)"),
            Param("harness", "str", help="the tool that reviewed it (free text)"),
            Param("close", "bool", default=False, help="on approve, also close it"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.reviews:record_review",
        surface="lead",
        step_item="item",
    ),
    Tool(
        name="report",
        summary="File one structured report about an Item, optionally bound to a recorded candidate.",
        permission="write",
        params=(
            Param("item", "str", positional=True, help="the Item the report is about"),
            Param("candidate", "str", help="a recorded candidate of the Item: a sha, a branch or HEAD"),
            Param("report_file", "str", required=True, help="strict JSON report file", path=True),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.reports:report",
        surface="agent",
        step_item="item",
    ),
    Tool(
        name="execution record",
        summary="Record one attempt of a declared execution action, such as a render, on its target.",
        permission="write",
        params=(
            Param("target", "str", required=True, positional=True, help="the Item the action ran on"),
            Param("action", "str", required=True, help="a declared execution action"),
            Param("state", "str", required=True, help="running, succeeded, failed or cancelled"),
            Param("output", "str", repeat=True, help="a file or URL the attempt produced"),
            Param("error", "str", help="why the attempt failed or was cancelled"),
            Param("runner_digest", "str", help="a digest naming the runner that did the work"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.executions:record",
        surface="operator",
    ),
    Tool(
        name="triage",
        summary="Cluster reports into fixes, proposals, engine issues or acknowledgements.",
        permission="write",
        params=(
            Param("limit", "int", default=100, help="reports to consider (1-1000)"),
            Param("report", "str", help="consider exactly one report id"),
            Param(
                "acknowledge",
                "bool",
                help="acknowledge the selected report even below the threshold",
            ),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.reports:triage",
        surface="operator",
    ),
    Tool(
        name="do",
        summary="Run one declarative pack action with the caller's permissions.",
        permission="write",
        params=(
            Param("action", "str", required=True, positional=True, help="action name"),
            Param("item", "str", help="the item the action works on"),
            Param("etag", "str", help="the item's current etag, when the action moves it"),
            Param("set", "str", repeat=True, help="action parameter as NAME=VALUE"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.actions:do",
        surface="operator",
    ),
    Tool(
        name="cto brief",
        summary="Assemble the bounded CTO brief from the indexed project state.",
        permission="read",
        params=(
            Param("max_chars", "int", default=12000, help="character budget (100-32000)"),
            Param("item_limit", "int", default=20, help="entries per section (1-100)"),
        ),
        handler="context_rail.gateway.handlers.cto:brief",
        surface="lead",
        daemon=True,
    ),
    Tool(
        name="digest",
        summary="Summarize activity, waits, reversible decisions, stuck and too-long items.",
        permission="read",
        params=(
            Param("since", "str", help="UTC timestamp: activity from then on"),
            Param("limit", "int", default=20, help="rows per list (1-100)"),
            Param("max_chars", "int", default=12000, help="summary budget (100-32000)"),
        ),
        handler="context_rail.gateway.handlers.views:digest",
        surface="lead",
        daemon=True,
    ),
    Tool(
        name="ledger",
        summary="List recorded candidates with usage and verdicts; unknown counters stay apart.",
        permission="read",
        params=(
            Param("item", "str", help="Item slug"),
            Param("profile", "str", help="profile name"),
            Param("since", "str", help="UTC timestamp: candidates recorded from then on"),
            Param("limit", "int", default=20, help="rows (1-100)"),
        ),
        handler="context_rail.gateway.handlers.views:ledger",
        surface="operator",
        daemon=True,
    ),
    Tool(
        name="adapters sync",
        summary="Write the managed instruction block and one skill file per skill Note.",
        permission="write",
        params=(
            Param("dry_run", "bool", help="report the targets without writing them"),
            Param("force", "bool", help="replace a hand-edited block"),
            Param("confirm", "str", help="the typed phrase FORCE ADAPTERS adapters"),
            Param("harness", "str", repeat=True, help="adapter target name; repeat for more"),
            Param("hooks", "bool", help="also write the target's session hooks the first time"),
            Param("delegation", "bool", help="also write the target's delegation assets the first time"),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.adapters:sync",
        surface="operator",
    ),
    Tool(
        name="pack list",
        summary="List installed packs with their origin and the one active pack.",
        permission="read",
        params=(),
        handler="context_rail.gateway.handlers.packs:pack_list",
        surface="operator",
    ),
    Tool(
        name="pack show",
        summary="Show one pack's resources, origin, etag and approval.",
        permission="read",
        params=(Param("name", "str", required=True, help="pack name"),),
        handler="context_rail.gateway.handlers.packs:pack_show",
        surface="operator",
    ),
    Tool(
        name="pack validate",
        summary="Report whether one pack is complete and valid, never refusing.",
        permission="read",
        params=(Param("name", "str", required=True, help="pack name"),),
        handler="context_rail.gateway.handlers.packs:pack_validate",
        surface="operator",
    ),
    Tool(
        name="pack create",
        summary="Copy a pack into an unselected draft without changing rail.yaml.",
        permission="write",
        params=(
            Param("name", "str", required=True, help="new pack name"),
            Param("from", "str", default=DEFAULT_PACK, help="pack to copy", path=True),
            Param(
                "roles",
                "bool",
                default=False,
                help="add starter roles and operating version 2",
            ),
            Param("key", "str", help="idempotency key"),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.packs:pack_create",
        surface="operator",
    ),
    Tool(
        name="pack use",
        summary="Switch the selected pack in one approval-guarded commit.",
        permission="write",
        params=(
            Param("name", "str", required=True, help="pack to select"),
            Param("expect", "str", required=True, help="current rail.yaml etag"),
            Param("map", "str", repeat=True, help="status map entry as OLD=NEW"),
            Param("dry_run", "bool", default=False, help="plan without writing"),
            Param("confirm", "str", help="the typed phrase USE PACK <name>"),
            Param("key", "str", help="idempotency key"),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.packs:pack_use",
        surface="operator",
    ),
    Tool(
        name="proposals",
        summary="List the open status proposals waiting for a human.",
        permission="read",
        params=(Param("limit", "int", default=20, help="how many to show"),),
        handler="context_rail.gateway.handlers.proposals:proposals",
        surface="operator",
    ),
    Tool(
        name="apply",
        summary="Apply selected open status proposals in one recorded batch.",
        permission="write",
        params=(
            Param("proposal", "str", repeat=True, positional=True, help="proposal record id"),
            Param("all", "bool", default=False, help="apply every open proposal"),
            Param("dry_run", "bool", default=False, help="plan without writing"),
            Param("confirm", "str", help="the typed phrase APPLY proposals"),
            Param("key", "str", help="idempotency key"),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.proposals:apply",
        surface="operator",
    ),
    Tool(
        name="reject",
        summary="Close status proposals without changing their targets.",
        permission="write",
        params=(
            Param("proposal", "str", required=True, repeat=True, positional=True, help="proposal record id"),
            Param("reason", "str", help="why the proposals are rejected"),
            Param("key", "str", help="idempotency key"),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.proposals:reject",
        surface="operator",
    ),
    Tool(
        name="measure versions",
        summary="Compare two versions of a skill or profile from indexed run facts.",
        permission="read",
        params=(
            Param("target_class", "str", required=True, help="skill or profile"),
            Param("target", "str", required=True, help="skill path or profile name"),
            Param("before", "int", required=True, help="the older version"),
            Param("after", "int", required=True, help="the newer version"),
            Param("since", "str", help="UTC timestamp: candidates from then on"),
            Param("until", "str", help="UTC timestamp: candidates until then"),
        ),
        handler="context_rail.gateway.handlers.measure:measure_versions",
        surface="operator",
    ),
    Tool(
        name="measure fix",
        summary="Report whether a resolved fix's reports recurred after its boundary.",
        permission="read",
        params=(
            Param("item", "str", required=True, help="the fix Item slug"),
            Param("until", "str", help="UTC timestamp: reports until then"),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.measure:measure_fix",
        surface="operator",
    ),
    Tool(
        name="measure usage",
        summary="Roll up recorded effort by item, model, harness, role, profile or skill.",
        permission="read",
        params=(
            Param("group_by", "str", required=True, help="item, model, harness, role, profile or skill"),
            Param("item", "str", help="Item slug: only its attempts"),
            Param("since", "str", help="UTC timestamp: attempts from then on"),
            Param("until", "str", help="UTC timestamp: attempts until then"),
            Param("limit", "int", default=20, help="rows (1-100)"),
        ),
        handler="context_rail.gateway.handlers.measure:measure_usage",
        surface="operator",
    ),
    Tool(
        name="measure calls",
        summary="Summarize how callers used the tool table from the local call log.",
        permission="read",
        params=(
            Param("since", "str", help="UTC timestamp: calls from then on"),
            Param("until", "str", help="UTC timestamp: calls until then"),
            Param("limit", "int", default=20, help="tool rows (1-100)"),
        ),
        handler="context_rail.gateway.handlers.measure:measure_calls",
        surface="operator",
    ),
    Tool(
        name="rollback",
        summary="Restore a retained skill or profile version into a new version.",
        permission="write",
        params=(
            Param("target_class", "str", required=True, help="skill or profile"),
            Param("target", "str", required=True, help="workspace-relative target"),
            Param("version", "int", required=True, help="version to restore"),
            Param("expect", "str", required=True, help="the current etag"),
            Param("key", "str", help="idempotency key"),
            Param("confirm", "str", help="the typed phrase APPROVE <slug>"),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.versions:rollback",
        surface="operator",
        decision="cto-alone",
    ),
    Tool(
        name="mcp serve",
        summary="Serve the tool table over one MCP stdio connection.",
        permission="read",
        params=(
            Param(
                "surface",
                "str",
                help="tools to list: agent, lead or full (default: agent for a bot, lead otherwise); unlisted tools stay callable",
            ),
            Param(
                "audience",
                "str",
                help="legacy alias for --surface",
            ),
        ),
        handler="context_rail.gateway.handlers.mcp:serve",
        surface="operator",
    ),
    Tool(
        name="ui serve",
        summary="Serve the loopback UI over HTTP for this store.",
        permission="read",
        params=(Param("port", "int", default=0, help="port to bind (default: choose one)"),),
        handler="context_rail.gateway.handlers.ui:serve",
        surface="operator",
    ),
    Tool(
        name="serve daemon",
        summary="Run the warm daemon for this store, which commands start on their own, or stop it.",
        permission="read",
        params=(
            Param("port", "int", default=0, help="port to bind on 127.0.0.1 (default: choose one)"),
            Param("idle", "int", help="seconds without a request before it exits (default 600, or RAIL_DAEMON_IDLE_S)"),
            Param("stop", "bool", help="stop the daemon that is running for this store"),
        ),
        handler="context_rail.gateway.handlers.daemon:serve",
        surface="operator",
    ),
    Tool(
        name="sync driver",
        summary="Merge one scratch file for Git without touching the live store.",
        permission="write",
        params=(
            Param("kind", "str", required=True, positional=True, help="doc, record or config"),
            Param("base", "str", required=True, positional=True, help="the merge base file"),
            Param("ours", "str", required=True, positional=True, help="the file Git writes %A into"),
            Param("theirs", "str", required=True, positional=True, help="the incoming file"),
            Param("path", "str", required=True, positional=True, help="the store-relative path", path=True),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.sync:sync_driver",
        surface="operator",
        decision="cto-alone",
    ),
    Tool(
        name="sync",
        summary="Integrate and publish store-only clone changes, or install drivers.",
        permission="write",
        params=(
            Param("install", "bool", help="write .gitattributes and clone-local drivers"),
            Param("remote", "str", help="remote name (default: the upstream)"),
            Param("branch", "str", help="branch name (default: the upstream)"),
            Param("key", "str", help="idempotency key"),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.sync:sync",
        surface="operator",
        decision="cto-alone",
    ),
    Tool(
        name="add",
        summary="Create a document.",
        permission="write",
        params=(
            Param("preset", "str", required=True, positional=True, help="preset name"),
            Param("title", "str", required=True, positional=True, help="document title"),
            Param("rel", "str", repeat=True, help="relation as REL=SLUG"),
            Param("tag", "str", repeat=True, help="tag to add"),
            Param("set", "str", repeat=True, help="frontmatter field as KEY=VALUE"),
            Param("body_file", "str", help="file whose text becomes the body", path=True),
            Param(
                "anchor",
                "str",
                repeat=True,
                help="path, path:Symbol or glob",
            ),
            Param(
                "alias",
                "str",
                repeat=True,
            ),
            Param("confirm", "str", help="the typed phrase APPROVE <slug>"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.docs:add",
        surface="lead",
        daemon=True,
    ),
    Tool(
        name="update",
        summary="Edit a document.",
        permission="write",
        params=(
            Param("slug", "str", required=True, positional=True, help="document slug"),
            Param("expect", "str", required=True, help="current etag"),
            Param("set", "str", repeat=True, help="frontmatter field as KEY=VALUE"),
            Param("tag", "str", repeat=True, help="tag edit as +TAG or -TAG"),
            Param("body_file", "str", help="file whose text replaces the body", path=True),
            Param(
                "anchor",
                "str",
                repeat=True,
                help="anchor (repeat); replaces the list",
            ),
            Param("no_anchors", "bool", default=False, help="clear anchors"),
            Param(
                "alias",
                "str",
                repeat=True,
            ),
            Param("no_aliases", "bool", default=False, help="clear aliases"),
            Param("confirm", "str", help="the typed phrase APPROVE <slug>"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.docs:update",
        surface="lead",
        daemon=True,
    ),
    Tool(
        name="move",
        summary="Move an item.",
        permission="write",
        params=(
            Param("slug", "str", required=True, positional=True, help="item slug"),
            Param("status", "str", required=True, positional=True, help="target status"),
            Param("expect", "str", required=True, help="current etag"),
            Param("resolution", "str", help="how the item was resolved"),
            Param("confirm", "str", help="the typed phrase APPROVE <slug>"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.docs:move",
        surface="lead",
        daemon=True,
    ),
    Tool(
        name="propose",
        summary="Propose status changes for a human to apply in one batch; no item changes yet.",
        permission="write",
        params=(
            Param("changes", "str", required=True, repeat=True, positional=True, help="slug=status pair; repeat for a batch"),
            Param("reason", "str", help="why the statuses should change"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.proposals:propose",
        surface="operator",
    ),
    Tool(
        name="link",
        summary="Link or unlink a relation.",
        permission="write",
        params=(
            Param("src", "str", required=True, positional=True, help="source slug"),
            Param("rel", "str", required=True, positional=True, help="relation name"),
            Param("dst", "str", required=True, positional=True, help="target slug"),
            Param("expect", "str", required=True, help="current source etag"),
            Param("remove", "bool", help="remove the relation instead of adding it"),
            Param(
                "replace",
                "bool",
                help="make dst the only target: part_of moves the whole branch",
            ),
            Param("reason", "str", help="why this reversible decision was made"),
            Param("confirm", "str", help="the typed phrase APPROVE <slug>"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.docs:link",
        surface="lead",
        daemon=True,
    ),
    Tool(
        name="rename",
        summary="Rename a document's slug and retarget every link to it.",
        permission="write",
        params=(
            Param("old", "str", required=True, positional=True, help="current slug"),
            Param("new", "str", required=True, positional=True, help="new slug"),
            Param("confirm", "str", help="the typed phrase APPROVE <slug>"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.reshape:rename",
        surface="operator",
    ),
    Tool(
        name="relocate",
        summary="Move every document to the path its placement renders now.",
        permission="write",
        params=(
            Param("dry_run", "bool", help="report the moves without applying them"),
            Param("confirm", "str", help="the typed phrase APPROVE <slug>"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.reshape:relocate",
        surface="operator",
    ),
    Tool(
        name="find",
        summary="List documents matching every supplied filter.",
        permission="read",
        params=(
            Param("primitive", "str", help="primitive name"),
            Param("preset", "str", help="preset name"),
            Param("tag", "str", repeat=True, help="required tag"),
            Param("status", "str", help="status name"),
            Param("category", "str", help="category name"),
            Param("text", "str", help="full-text query"),
            Param("rel", "str", repeat=True, help="relation filter as [in:|out:]REL=SLUG; repeat for more"),
            Param("limit", "int", default=50, help="page size (1-100)"),
            Param("offset", "int", default=0, help="rows to skip before the page (0 or more)"),
        ),
        handler="context_rail.gateway.handlers.views:find",
        surface="agent",
        daemon=True,
    ),
    Tool(
        name="show",
        summary="Show one document with its relations, body and workflow card.",
        permission="read",
        params=(
            Param("slug", "str", required=True, positional=True, help="document slug"),
            Param("path", "str", help="document path, to disambiguate a shared slug", path=True),
            Param("body_chars", "int", default=4000, help="body characters to return"),
        ),
        handler="context_rail.gateway.handlers.views:show",
        surface="agent",
        daemon=True,
    ),
    Tool(
        name="types",
        summary="What kinds of work this pack declares, compiled for an agent.",
        permission="read",
        params=(
            Param("item", "str", help="scope a worker catalog to one item"),
            Param("limit", "int", default=4000, help="character budget"),
        ),
        handler="context_rail.gateway.handlers.surface:types",
        surface="lead",
        daemon=True,
    ),
    Tool(
        name="next",
        summary="The executable queue, or one worker's next card.",
        permission="read",
        params=(
            Param("item", "str", help="the item a worker is working on"),
            Param("all", "bool", help="every item preset, ignoring the queue scope"),
            Param("into", "str", help="a container to use as the focus for this call"),
            Param("focus_only", "bool", help="only items inside the focus"),
            Param("brief", "bool", help="the queue and blockers without cards or item detail"),
        ),
        handler="context_rail.gateway.handlers.surface:next",
        surface="agent",
        daemon=True,
    ),
    Tool(
        name="today",
        summary=(
            "The bot's delta: assigned tasks in queue order, spawn commands and open handoffs."
        ),
        permission="read",
        params=(Param("limit", "int", help="tasks to list (default 10)"),),
        handler="context_rail.gateway.handlers.tasks:today",
        surface="lead",
        daemon=True,
    ),
    Tool(
        name="task",
        summary=(
            "One task's delta: state, evidence, next command and pointers to its "
            "brief, memory and open handoffs."
        ),
        permission="read",
        params=(
            Param("item", "str", positional=True, help="the task; defaults to the session's task"),
            Param("limit", "int", help="memory and handoff pointers to list"),
        ),
        handler="context_rail.gateway.handlers.tasks:task",
        surface="agent",
        step_item="item",
        daemon=True,
    ),
    Tool(
        name="task start",
        summary="Perform the first active-category move of the task.",
        permission="write",
        params=(
            Param("item", "str", positional=True, help="the task; defaults to the session's task"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.tasks:task_start",
        surface="agent",
        step_item="item",
    ),
    Tool(
        name="task submit",
        summary=(
            "Record the task's result, and its candidate too when the commit has "
            "no recorded candidate yet, in one commit."
        ),
        permission="write",
        params=(
            Param("item", "str", positional=True, help="the task; defaults to the session's task"),
            Param("commit", "str", help="the commit: a sha, a branch or HEAD"),
            Param("body_file", "str", required=True, path=True, help="the result body file"),
            Param("outcome", "str", default="completed", help="completed, partial, blocked or failed"),
            Param("set", "str", repeat=True, help="artifact metadata field as KEY=VALUE"),
            Param("base", "str", help="the commit the work started from"),
            Param("usage", "str", repeat=True, help="a usage counter as NAME=NUMBER or NAME=unknown"),
            Param("duration", "str", help="seconds the work took"),
            Param("model", "str", help="the model that produced the work"),
            Param("harness", "str", help="the tool that produced the work"),
            Param("verify", "bool", default=False, help="run the task's declared checks after submitting"),
            Param("worktree", "str", help="the project checkout the checks run in", path=True),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.tasks:task_submit",
        surface="agent",
        step_item="item",
    ),
    Tool(
        name="task review",
        summary="Record the reviewer's verdict on the task with the existing separation rules.",
        permission="write",
        params=(
            Param("item", "str", positional=True, help="the task; defaults to the session's task"),
            Param("commit", "str", help="the candidate commit"),
            Param("result", "str", help="a specific producer result record id"),
            Param("verdict", "str", required=True, help="approve or reject"),
            Param("notes_file", "str", path=True, help="markdown review notes"),
            Param("set", "str", repeat=True, help="artifact metadata field as KEY=VALUE"),
            Param("model", "str", help="the model that reviewed the work"),
            Param("harness", "str", help="the tool that reviewed the work"),
            Param("close", "bool", default=False, help="on approve, also close it"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.tasks:task_review",
        surface="agent",
        step_item="item",
    ),
    Tool(
        name="task block",
        summary="Block the task when its workflow has a blocked status, and write a handoff.",
        permission="write",
        params=(
            Param("item", "str", positional=True, help="the task; defaults to the session's task"),
            Param("reason", "str", required=True, help="why the task cannot proceed"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.tasks:task_block",
        surface="agent",
        step_item="item",
    ),
    Tool(
        name="task note",
        summary="Write one work-memory note about the task.",
        permission="write",
        params=(
            Param("item", "str", positional=True, help="the task; defaults to the session's task"),
            Param("title", "str", required=True, help="the note title"),
            Param("text", "str", required=True, help="the note body"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.tasks:task_note",
        surface="agent",
        step_item="item",
    ),
    Tool(
        name="task brief",
        summary="Write or refresh the task brief; the master or the human only.",
        permission="write",
        params=(
            Param("item", "str", positional=True, help="the task"),
            Param("text", "str", help="the brief body"),
            Param("body_file", "str", path=True, help="a file whose text becomes the brief"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.tasks:task_brief",
        surface="lead",
    ),
    Tool(
        name="task assign",
        summary="Assign the task to a live bot with the existing owned_by relation.",
        permission="write",
        params=(
            Param("item", "str", positional=True, help="the task"),
            Param("bot", "str", required=True, help="the live bot to assign"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.tasks:task_assign",
        surface="lead",
    ),
    Tool(
        name="task handoff",
        summary="Write a durable task handoff; --reply answers an open one.",
        permission="write",
        params=(
            Param("item", "str", positional=True, help="the task; defaults to the session's task"),
            Param("text", "str", required=True, help="the handoff body"),
            Param("reply", "str", help="an open task handoff this note answers"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.tasks:task_handoff",
        surface="lead",
    ),
    Tool(
        name="loop new",
        summary="Create a draft loop.",
        permission="write",
        params=(
            Param("preset", "str", required=True, positional=True, help="loop preset name"),
            Param("title", "str", positional=True, help="loop title (default: the preset name)"),
            Param("recipe", "str", required=True, help="recipe name from the pack catalog"),
            Param("set", "str", repeat=True, help="frontmatter field as KEY=VALUE"),
            Param("tag", "str", repeat=True, help="tag to add"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.loops:loop_new",
        surface="lead",
    ),
    Tool(
        name="loop start",
        summary="Start a draft loop and enter its first step.",
        permission="write",
        params=(
            Param("loop", "str", required=True, positional=True, help="loop slug"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.loops:loop_start",
        surface="lead",
    ),
    Tool(
        name="loop advance",
        summary="Advance the loop when every task carries the current step's evidence.",
        permission="write",
        params=(
            Param("loop", "str", required=True, positional=True, help="loop slug"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.loops:loop_advance",
        surface="lead",
    ),
    Tool(
        name="loop done",
        summary="Close a live loop once every recipe step is met.",
        permission="write",
        params=(
            Param("loop", "str", required=True, positional=True, help="loop slug"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.loops:loop_done",
        surface="lead",
    ),
    Tool(
        name="loop drop",
        summary="Drop a draft or blocked loop and free its tasks.",
        permission="write",
        params=(
            Param("loop", "str", required=True, positional=True, help="loop slug"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.loops:loop_drop",
        surface="lead",
    ),
    Tool(
        name="loop add",
        summary="Add a task to a draft loop with the runs_in relation.",
        permission="write",
        params=(
            Param("loop", "str", required=True, positional=True, help="loop slug"),
            Param("task", "str", required=True, positional=True, help="task slug"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.loops:loop_add",
        surface="lead",
    ),
    Tool(
        name="loop remove",
        summary="Remove a task from a draft loop.",
        permission="write",
        params=(
            Param("loop", "str", required=True, positional=True, help="loop slug"),
            Param("task", "str", required=True, positional=True, help="task slug"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.loops:loop_remove",
        surface="lead",
    ),
    Tool(
        name="loop show",
        summary="A loop's state, current step and each task's evidence state.",
        permission="read",
        params=(
            Param("loop", "str", required=True, positional=True, help="loop slug"),
            Param("limit", "int", default=20, help="tasks to list (1-100)"),
        ),
        handler="context_rail.gateway.handlers.loops:loop_show",
        surface="lead",
        daemon=True,
    ),
    Tool(
        name="model",
        summary="The compiled operating model, its focus and its digests.",
        permission="read",
        params=(),
        handler="context_rail.gateway.handlers.surface:model",
        surface="lead",
        daemon=True,
    ),
    Tool(
        name="explain",
        summary="The full definition of a preset, workflow or action.",
        permission="read",
        params=(
            Param("name", "str", required=True, positional=True, help="preset, workflow or action"),
            Param("limit", "int", default=8000, help="character budget"),
        ),
        handler="context_rail.gateway.handlers.surface:explain",
        surface="lead",
        daemon=True,
    ),
    Tool(
        name="why",
        summary="The proof an item still needs, and the command that produces it.",
        permission="read",
        params=(
            Param("slug", "str", required=True, positional=True, help="item slug"),
        ),
        handler="context_rail.gateway.handlers.surface:why",
        surface="agent",
        daemon=True,
    ),
    Tool(
        name="map",
        summary="The project map: where we are, the work tree, one branch, a search or what moved.",
        permission="read",
        params=(
            Param("item", "str", positional=True, help="center the map on this item's branch"),
            Param("depth", "int", help="levels to unfold below the root or the item (0-12)"),
            Param("find", "str", help="words every matching title or slug holds"),
            Param("since", "str", help="UTC timestamp: mark and list what changed from then on"),
            Param("max_chars", "int", default=6000, help="character budget (200-32000)"),
        ),
        handler="context_rail.gateway.handlers.surface:map",
        surface="agent",
        daemon=True,
    ),
    Tool(
        name="loops",
        summary="Every live loop as one lane: recipe, current step, owner and its tasks.",
        permission="read",
        params=(
            Param("loop", "str", positional=True, help="show only this loop"),
            Param("max_chars", "int", default=6000, help="character budget (200-32000)"),
        ),
        handler="context_rail.gateway.handlers.surface:loops",
        surface="lead",
        daemon=True,
    ),
    Tool(
        name="status",
        summary="Counts, executable items, blockers and stuck items.",
        permission="read",
        params=(),
        handler="context_rail.gateway.handlers.views:status",
        surface="lead",
        daemon=True,
    ),
    Tool(
        name="reindex",
        summary="Sync or rebuild the store index and report what changed.",
        permission="read",
        params=(Param("full", "bool", help="rebuild from scratch"),),
        handler="context_rail.gateway.handlers.maintenance:reindex",
        surface="operator",
    ),
    Tool(
        name="doctor",
        summary="Report store integrity issues.",
        permission="read",
        params=(),
        handler="context_rail.gateway.handlers.doctor:doctor",
        surface="operator",
    ),
    Tool(
        name="doctor repair",
        summary="Roll interrupted store writes forward and apply the safe doctor fixes.",
        permission="write",
        params=(Param("dry_run", "bool", help="report the fixes without applying them"),),
        handler="context_rail.gateway.handlers.doctor:doctor_repair",
        surface="operator",
    ),
    Tool(
        name="ci",
        summary="Gate the store: doctor issues plus approval and done gates, never a Check run.",
        permission="read",
        params=(
            Param("warnings_as_errors", "bool", help="fail on warnings too"),
        ),
        handler="context_rail.gateway.handlers.maintenance:ci",
        surface="operator",
        daemon=True,
    ),
    Tool(
        name="codegraph setup",
        summary="Check the code graph provider and build the first snapshot of the checkout's HEAD.",
        permission="read",
        params=(
            Param(
                "timeout_s",
                "int",
                help="seconds before extraction gives up; default 30 builtin, 120 external",
            ),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.codegraph:setup",
        surface="operator",
    ),
    Tool(
        name="codegraph refresh",
        summary="Build the code graph snapshot of the checkout's current HEAD when it has none.",
        permission="read",
        params=(
            Param(
                "timeout_s",
                "int",
                help="seconds before extraction gives up; default 30 builtin, 120 external",
            ),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.codegraph:refresh",
        surface="operator",
    ),
    Tool(
        name="codegraph status",
        summary="Show the code graph provider, its newest snapshot, coverage and freshness.",
        permission="read",
        params=(),
        handler="context_rail.gateway.handlers.codegraph:status",
        surface="operator",
    ),
    Tool(
        name="codegraph adopt",
        summary="Move the profiles and skills of a store off the hand-written code map.",
        permission="write",
        params=(
            Param("dry_run", "bool", help="report what would change without writing"),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.codegraph:adopt",
        surface="operator",
    ),
    Tool(
        name="bot list",
        summary="List the bots the store has granted, with role, anchor and granter.",
        permission="read",
        params=(Param("all", "bool", help="include revoked and replaced grants"),),
        handler="context_rail.gateway.handlers.bots:bot_list",
        surface="operator",
    ),
    Tool(
        name="bot grant",
        summary="Grant a bot a role on an anchor, inside the granter's write reach.",
        permission="write",
        params=(
            Param(
                "bot",
                "str",
                required=True,
                positional=True,
                help="the handle the bot is known by",
            ),
            Param("role", "str", required=True, help="a role the pack declares"),
            Param(
                "anchor",
                "str",
                help="an item slug, or 'project' for a project-anchored role",
            ),
            Param("profile", "str", help="an Actor profile in the store"),
            Param(
                "workspace",
                "str",
                default="none",
                help="none, external or hosted, within the role's ceiling",
            ),
            Param("key", "str", help="idempotency key"),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.bots:bot_grant",
        surface="operator",
    ),
    Tool(
        name="bot revoke",
        summary="Revoke a live bot and every bot it granted.",
        permission="write",
        params=(
            Param(
                "bot",
                "str",
                required=True,
                positional=True,
                help="the handle of the live bot",
            ),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.bots:bot_revoke",
        surface="operator",
    ),
    Tool(
        name="bot open",
        summary="Open a session for a live bot; --print-env prints its one-time token for RAIL_SESSION.",
        permission="write",
        params=(
            Param(
                "bot",
                "str",
                required=True,
                positional=True,
                help="the handle of the live bot",
            ),
            Param(
                "task",
                "str",
                help="the task item this session works; one live session per task",
            ),
            Param(
                "workspace_path",
                "str",
                help="the harness-side working directory for this task, as evidence",
            ),
            Param("ttl_hours", "int", default=12, help="session lifetime in hours"),
            Param(
                "print_env",
                "bool",
                help="include the one-time token in the result",
            ),
        ),
        handler="context_rail.gateway.handlers.bots:bot_open",
        surface="operator",
    ),
    Tool(
        name="bot render",
        summary="(Re)render a hosted bot's task workspaces and skill copies; --force rewrites edited copies.",
        permission="write",
        params=(
            Param(
                "bot",
                "str",
                required=True,
                positional=True,
                help="the handle of the live hosted bot",
            ),
            Param("force", "bool", help="rewrite edited copies"),
            Param("key", "str", help="idempotency key"),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.bots:bot_render",
        surface="operator",
    ),
    Tool(
        name="bot close",
        summary="Close a bot's sessions, or every session with --all.",
        permission="write",
        params=(
            Param("bot", "str", positional=True, help="the handle of the live bot"),
            Param("all", "bool", help="close every known bot's sessions"),
            Param("task", "str", help="close only this task's live session"),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.bots:bot_close",
        surface="operator",
    ),
    Tool(
        name="bot whoami",
        summary="The resolved bot, role, anchor, task, mode, pointer, store and expiry.",
        permission="read",
        params=(),
        handler="context_rail.gateway.handlers.bots:bot_whoami",
        surface="lead",
    ),
    Tool(
        name="bot journal add",
        summary="Write one cross-task journal note into the caller bot's own folder.",
        permission="write",
        params=(
            Param("title", "str", required=True, positional=True, help="the entry title"),
            Param("text", "str", help="the entry body"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.bots:bot_journal_add",
        surface="operator",
    ),
    Tool(
        name="bot journal show",
        summary="Show one journal entry, or list the caller bot's journal.",
        permission="read",
        params=(
            Param("slug", "str", positional=True, help="one journal entry"),
            Param("body_chars", "int", default=4000, help="body characters to return"),
            Param("limit", "int", help="entries to list"),
        ),
        handler="context_rail.gateway.handlers.bots:bot_journal_show",
        surface="operator",
    ),
    Tool(
        name="bot handoff",
        summary="Write a durable handoff into a bot's inbox; --reply answers an open one.",
        permission="write",
        params=(
            Param(
                "bot",
                "str",
                required=True,
                positional=True,
                help="the live bot whose inbox receives the handoff",
            ),
            Param("text", "str", required=True, help="the handoff body"),
            Param("reply", "str", help="an open handoff this note answers"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.bots:bot_handoff",
        surface="operator",
    ),
    Tool(
        name="bot packet",
        summary="Print a live bot's bounded read-only task launch packet.",
        permission="read",
        params=(
            Param(
                "bot",
                "str",
                required=True,
                positional=True,
                help="live bot",
            ),
            Param("task", "str", required=True, help="task item"),
        ),
        handler="context_rail.gateway.handlers.bots:bot_packet",
        surface="lead",
    ),
    Tool(
        name="bot show",
        summary="One bot's role, reach, skills, budget, workspace and queue head.",
        permission="read",
        params=(
            Param(
                "bot",
                "str",
                positional=True,
                help="the handle of a live bot; defaults to the caller's own",
            ),
        ),
        handler="context_rail.gateway.handlers.bots:bot_show",
        surface="lead",
    ),
    Tool(
        name="bot enable",
        summary="Bind this store to one local bot and its credential.",
        permission="write",
        params=(
            Param(
                "bot",
                "str",
                positional=True,
                help="the handle of the bot; defaults from the only live bot or role",
            ),
            Param("role", "str", help="a role the pack declares; defaults from the bot or the only role"),
            Param(
                "anchor",
                "str",
                help="an item slug, or 'project' (default: the bot's anchor, else project)",
            ),
            Param("profile", "str", help="an Actor profile in the store"),
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.agent:enable",
        surface="operator",
    ),
    Tool(
        name="bot disable",
        summary="Close and remove the local bot credential.",
        permission="write",
        params=(
            Param("approved_by", "str", help="the human whose chat approval this carries"),
            Param("user_approval", "str", help="the human's approval or faithful summary from chat"),
        ),
        handler="context_rail.gateway.handlers.agent:disable",
        surface="operator",
    ),
    Tool(
        name="alias propose",
        summary="Propose a phrase the project uses for an item or a note; the target is not changed.",
        permission="write",
        params=(
            Param("phrase", "str", required=True, positional=True, help="the phrase (1-6 words)"),
            Param("slug", "str", required=True, positional=True, help="the item or note it names"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.aliases:propose",
        surface="operator",
    ),
    Tool(
        name="alias accept",
        summary="Add a proposed phrase to its target's aliases and close the proposal.",
        permission="write",
        params=(
            Param("record", "str", required=True, positional=True, help="the alias.proposed record"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.aliases:accept",
        surface="operator",
    ),
    Tool(
        name="alias reject",
        summary="Close a proposed phrase without changing its target.",
        permission="write",
        params=(
            Param("record", "str", required=True, positional=True, help="the alias.proposed record"),
            Param("reason", "str", help="why the phrase does not belong"),
            Param("key", "str", help="idempotency key"),
        ),
        handler="context_rail.gateway.handlers.aliases:reject",
        surface="operator",
    ),
)


def reserved_bot_names() -> frozenset[str]:
    """Every word a bot name may not start with: a command, alias or fixed name."""
    names = {tool.name.split()[0] for tool in TOOLS}
    names.update(alias.split()[0] for alias in ALIASES)
    names.update(legacy.split()[0] for legacy in LEGACY_TO_SURFACE)
    names.update(removed.split()[0] for removed in REMOVED_COMMANDS)
    return frozenset(names | {"human", "project", "help", "seat", "bot"})


_PARAM_TYPES = ("str", "int", "bool")
for _tool in TOOLS:
    for _param in _tool.params:
        if _param.type not in _PARAM_TYPES:
            raise ValueError(
                f"tool {_tool.name!r} parameter {_param.name!r} has unknown type {_param.type!r}"
            )
del _tool, _param

_TOOLS_BY_NAME = {tool.name: tool for tool in TOOLS}
_SURFACE_LEAVES = {"init", "import", "start", "pending", "approve", "consent", "types", "check list", "next", "today", "task", "task start", "task submit", "task review", "task block", "task note", "task brief", "task assign", "task handoff", "loop new", "loop start", "loop advance", "loop done", "loop drop", "loop add", "loop remove", "loop show", "model", "explain", "why", "do", "serve daemon", "bot list", "bot grant", "bot revoke", "bot open", "bot render", "bot close", "bot show", "bot packet", "bot whoami", "bot journal add", "bot journal show", "bot handoff", "bot enable", "bot disable", "alias propose", "alias accept", "alias reject"}


def _alias_tool(alias: str, canonical: str, *, hidden: bool) -> Tool:
    """A surface clone of one canonical tool, optionally with alias defaults."""
    base = _TOOLS_BY_NAME[canonical]
    defaults = ALIAS_DEFAULTS.get(alias, {})
    params = tuple(
        param._replace(default=defaults[param.name])
        if param.name in defaults
        else param
        for param in base.params
    )
    return base._replace(
        name=alias,
        summary=ALIAS_SUMMARIES.get(alias, base.summary),
        params=params,
        hidden=hidden,
    )


SURFACE_TOOLS: tuple[Tool, ...] = (
    tuple(tool for tool in TOOLS if tool.name in _SURFACE_LEAVES)
    + tuple(
        _alias_tool(alias, canonical, hidden=False)
        for alias, canonical in VISIBLE_ALIASES.items()
    )
    + tuple(tool._replace(hidden=True) for tool in TOOLS if tool.name == "sync driver")
)

del _TOOLS_BY_NAME, _SURFACE_LEAVES, _alias_tool
