"""The generic adapter targets: repo-root ``AGENTS.md`` and ``.agents/skills``.

This is the only module that names a destination outside the store. The write
pipeline resolves an ``@adapter/`` operation through :func:`resolve_adapter`,
which accepts exactly ``AGENTS.md`` and ``.agents/skills/<name>/SKILL.md`` and
refuses every way out of the canonical checkout.

Both targets carry the same ownership convention: one balanced START/END marker
pair around the generated payload, and a digest line inside it. The digest is the
SHA-256 of the owned payload with line endings normalized to LF; a skill file's
payload is its generated frontmatter and body, so the metadata the harness reads
is under the same ownership as the text.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from context_rail.core.util import dump_frontmatter, sha256_hex
from context_rail.model.errors import ModelError
from context_rail.model.primitives import ROLES, WINDOWS_RESERVED_NAMES
from context_rail.store.doc import parse_doc
from context_rail.store.location import PathEscape, worktree_git_dir

__all__ = [
    "ADAPTER_PREFIX",
    "AGENTS_PATH",
    "AdapterConflict",
    "AdapterTarget",
    "CAPABILITIES",
    "CapabilityUnsupported",
    "HARNESSES",
    "TARGETS",
    "adapter_rel",
    "carries_marker",
    "delegation_asset",
    "delegation_body",
    "descriptors",
    "display_of",
    "fenced_parts",
    "gitnexus_leftover_paths",
    "harness_for",
    "instruction_paths",
    "owned_prefix",
    "payload_digest",
    "project_root",
    "read_managed",
    "ROLE_AGENT_ROLES",
    "render_agents",
    "render_claude_hooks",
    "render_hooks",
    "render_managed",
    "render_skill",
    "require_capability",
    "resolve_adapter",
    "role_agent_body",
    "role_agent_frontmatter",
    "target_capabilities",
    "takes_frontmatter",
]

ADAPTER_PREFIX = "@adapter/"
AGENTS_PATH = "@adapter/AGENTS.md"
AGENTS_REL = "AGENTS.md"
SKILLS_REL = ".agents/skills"
CLAUDE_REL = "CLAUDE.md"
GEMINI_REL = "GEMINI.md"
CURSOR_REL = ".cursor/rules/context-rail.mdc"
CLAUDE_AGENTS_REL = ".claude/agents"
CLAUDE_SETTINGS_REL = ".claude/settings.json"
CLAUDE_DELEGATION_REL = ".claude/skills/context-rail-delegate/SKILL.md"
CURSOR_DELEGATION_REL = ".cursor/rules/context-rail-delegate.mdc"
GEMINI_DELEGATION_REL = ".gemini/skills/context-rail-delegate/SKILL.md"
#: Session hooks the harness runs; both only read, and neither names a model.
HOOK_COMMANDS = (
    ("SessionStart", "rail start --format hook"),
    ("Stop", "rail pending --format hook"),
)
ROLE_AGENT_ROLES = ROLES
CLAUDE_ROLES = ROLE_AGENT_ROLES
START_MARK = "<!-- CONTEXT-RAIL-START -->"
END_MARK = "<!-- CONTEXT-RAIL-END -->"
DIGEST_LINE = "<!-- digest: sha256:{digest} -->"
CAPABILITIES: tuple[str, ...] = ("instructions", "skills", "delegation", "hooks")


@dataclass(frozen=True)
class AdapterTarget:
    """One adapter target's fixed capabilities and rendering metadata."""

    name: str
    capabilities: tuple[str, ...]
    instruction_kind: str | None
    instruction_frontmatter: str = ""
    role_agent_kind: str | None = None
    role_agent_prefix: str | None = None
    hooks_kind: str | None = None
    delegation_kind: str | None = None
    delegation_frontmatter: str = ""


TARGETS: tuple[AdapterTarget, ...] = (
    AdapterTarget(
        name="agents",
        capabilities=("instructions", "skills"),
        instruction_kind="agents",
    ),
    AdapterTarget(
        name="claude",
        capabilities=("instructions", "delegation", "hooks"),
        instruction_kind="claude",
        role_agent_kind="claude-agent",
        role_agent_prefix=f"{CLAUDE_AGENTS_REL}/",
        hooks_kind="claude-hooks",
        delegation_kind="claude-delegation",
        delegation_frontmatter=(
            "---\n"
            "name: context-rail-delegate\n"
            "description: Delegate one Context Rail bot task package\n"
            "---\n"
        ),
    ),
    AdapterTarget(
        name="cursor",
        capabilities=("instructions", "delegation"),
        instruction_kind="cursor",
        instruction_frontmatter=(
            "---\ndescription: Context Rail store rules\nalwaysApply: true\n---\n"
        ),
        delegation_kind="cursor-delegation",
        delegation_frontmatter=(
            "---\n"
            "description: Delegate one Context Rail bot task package\n"
            "alwaysApply: false\n"
            "---\n"
        ),
    ),
    AdapterTarget(
        name="gemini",
        capabilities=("instructions", "delegation"),
        instruction_kind="gemini",
        delegation_kind="gemini-delegation",
        delegation_frontmatter=(
            "---\n"
            "name: context-rail-delegate\n"
            "description: Delegate one Context Rail bot task package\n"
            "---\n"
        ),
    ),
)
HARNESSES = tuple(target.name for target in TARGETS)
_TARGETS_BY_NAME = {target.name: target for target in TARGETS}

for _target in TARGETS:
    if not set(_target.capabilities) <= set(CAPABILITIES):
        raise ValueError(f"adapter target {_target.name!r} declares an unknown capability")
del _target

_DIGEST = re.compile(r"^<!-- digest: sha256:([0-9a-f]{64}) -->$")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


class AdapterConflict(Exception):
    """A target's ownership markers cannot be replaced without manual repair."""


class CapabilityUnsupported(PathEscape):
    """A known adapter target does not declare the requested capability."""

    def __init__(self, target: str, capability: str) -> None:
        self.target = target
        self.capability = capability
        self.declared = target_capabilities(target)
        super().__init__(
            f"adapter target {target!r} does not support {capability!r}; "
            f"declared capabilities: {', '.join(self.declared)}"
        )


def descriptors(names: Iterable[str]) -> tuple[AdapterTarget, ...]:
    """The registered descriptors for ``names`` in request order."""
    return tuple(_target(name) for name in names)


def target_capabilities(target: str) -> frozenset[str]:
    """A registered target's fixed capability set; an unknown target is refused."""
    return frozenset(_target(target).capabilities)


def _target(name: str) -> AdapterTarget:
    spec = _TARGETS_BY_NAME.get(name)
    if spec is None:
        raise PathEscape(f"unknown adapter target {name!r}")
    unknown = set(spec.capabilities) - set(CAPABILITIES)
    if unknown:
        raise PathEscape(
            f"adapter target {name!r} declares unknown capability {sorted(unknown)[0]!r}"
        )
    return spec


def require_capability(target: str, capability: str) -> None:
    """Refuse an unknown capability or one the target does not declare."""
    if capability not in CAPABILITIES:
        raise PathEscape(f"unknown adapter capability {capability!r}")
    declared = target_capabilities(target)
    if capability not in declared:
        raise CapabilityUnsupported(target, capability)


def harness_for(display: str) -> str | None:
    """The registered target whose sync renders this display path, when one does."""
    for target in TARGETS:
        if (
            target.instruction_kind is not None
            and display == _display(adapter_rel(target.instruction_kind))
        ):
            return target.name
        if "skills" in target.capabilities and display.startswith(f"{SKILLS_REL}/"):
            return target.name
        if target.role_agent_prefix and display.startswith(target.role_agent_prefix):
            return target.name
        if (
            target.hooks_kind is not None
            and display == _display(adapter_rel(target.hooks_kind))
        ):
            return target.name
        if (
            target.delegation_kind is not None
            and display == _display(adapter_rel(target.delegation_kind))
        ):
            return target.name
    return None


def takes_frontmatter(display: str) -> bool:
    """Whether rail renders a frontmatter block ahead of this target's managed block."""
    for target in TARGETS:
        if (
            target.instruction_kind is not None
            and target.instruction_frontmatter
            and display == _display(adapter_rel(target.instruction_kind))
        ):
            return True
        if "skills" in target.capabilities and display.startswith(f"{SKILLS_REL}/"):
            return True
        if target.role_agent_prefix and display.startswith(target.role_agent_prefix):
            return True
        if (
            target.delegation_kind is not None
            and target.delegation_frontmatter
            and display == _display(adapter_rel(target.delegation_kind))
        ):
            return True
    return False


def instruction_paths() -> tuple[str, ...]:
    """The repo-relative instruction files of every registered target."""
    found: list[str] = []
    for target in TARGETS:
        if target.instruction_kind is None:
            continue
        path = _display(adapter_rel(target.instruction_kind))
        if path not in found:
            found.append(path)
    return tuple(found)


def gitnexus_leftover_paths() -> tuple[str, ...]:
    """Harness-owned paths the code graph tool may leave behind."""
    return (".gitnexus", f"{CLAUDE_AGENTS_REL.rsplit('/', 1)[0]}/skills/gitnexus")


def display_of(rel: str) -> str:
    return rel[len(ADAPTER_PREFIX) :] if rel.startswith(ADAPTER_PREFIX) else rel


_display = display_of


def project_root(store: Path) -> Path:
    """The canonical checkout the generated instruction files live in."""
    found = worktree_git_dir(Path(store).absolute())
    root = found[1] if found is not None else Path(store).resolve().parent
    return root.resolve()


def adapter_rel(kind: str, name: str | None = None) -> str:
    """The adapter path for one managed target kind."""
    if kind == "agents":
        return AGENTS_PATH
    if kind == "claude":
        return f"{ADAPTER_PREFIX}{CLAUDE_REL}"
    if kind == "gemini":
        return f"{ADAPTER_PREFIX}{GEMINI_REL}"
    if kind == "cursor":
        return f"{ADAPTER_PREFIX}{CURSOR_REL}"
    if kind == "claude-hooks":
        return f"{ADAPTER_PREFIX}{CLAUDE_SETTINGS_REL}"
    if kind == "claude-agent":
        _check_name(name)
        if name not in CLAUDE_ROLES:
            raise PathEscape(f"{name!r} is not a declared Claude agent role")
        return f"{ADAPTER_PREFIX}{CLAUDE_AGENTS_REL}/{name}.md"
    if kind == "claude-delegation":
        return f"{ADAPTER_PREFIX}{CLAUDE_DELEGATION_REL}"
    if kind == "cursor-delegation":
        return f"{ADAPTER_PREFIX}{CURSOR_DELEGATION_REL}"
    if kind == "gemini-delegation":
        return f"{ADAPTER_PREFIX}{GEMINI_DELEGATION_REL}"
    if kind != "skill":
        raise PathEscape(f"unknown adapter kind {kind!r}")
    _check_name(name)
    return f"{ADAPTER_PREFIX}{SKILLS_REL}/{name}/SKILL.md"


def resolve_adapter(project_root: Path, rel: str) -> Path:
    """The absolute path of a legal adapter target inside ``project_root``."""
    if not isinstance(rel, str) or not rel.strip():
        raise PathEscape("an adapter path must be text")
    if "\x00" in rel:
        raise PathEscape(f"NUL byte in {rel!r}")
    text = rel.replace("\\", "/")
    if text.startswith("/"):
        raise PathEscape(f"{rel!r} is absolute, rooted or UNC")
    if len(text) > 1 and text[1] == ":" and text[0].isalpha():
        raise PathEscape(f"{rel!r} is drive-qualified")
    if not text.startswith(ADAPTER_PREFIX):
        raise PathEscape(f"{rel!r} is not an adapter path")
    segments = [part for part in text[len(ADAPTER_PREFIX) :].split("/") if part not in ("", ".")]
    for segment in segments:
        if segment.startswith(".."):
            raise PathEscape(f"parent segment in {rel!r}")
        if segment.split(".", 1)[0].upper() in WINDOWS_RESERVED_NAMES:
            raise PathEscape(f"{segment!r} is a reserved name")
    if segments == [AGENTS_REL] or segments in (
        [CLAUDE_REL],
        [GEMINI_REL],
        [".cursor", "rules", "context-rail.mdc"],
        [".claude", "settings.json"],
        CLAUDE_DELEGATION_REL.split("/"),
        CURSOR_DELEGATION_REL.split("/"),
        GEMINI_DELEGATION_REL.split("/"),
    ):
        pass
    elif (
        len(segments) == 4
        and segments[0] == ".agents"
        and segments[1] == "skills"
        and segments[3] == "SKILL.md"
    ):
        _check_name(segments[2])
    elif (
        len(segments) == 3
        and segments[0] == ".claude"
        and segments[1] == "agents"
        and segments[2].endswith(".md")
    ):
        role = segments[2][:-3]
        if role not in CLAUDE_ROLES:
            raise PathEscape(f"{rel!r} is not a declared Claude agent target")
    else:
        raise PathEscape(f"{rel!r} is not a declared adapter target")
    root = Path(project_root).resolve()
    target = root.joinpath(*segments).resolve()
    if not target.is_relative_to(root):
        raise PathEscape(f"{rel!r} resolves outside the checkout")
    return target


def payload_digest(payload: str) -> str:
    """SHA-256 of an owned payload, with line endings normalized to LF."""
    return sha256_hex(_lines(payload).encode("utf-8"))


def render_agents(existing: str | None, payload: str) -> tuple[str, str]:
    """The ``AGENTS.md`` text holding the managed ``payload``, and its digest."""
    offending = _marker_line(payload)
    if offending is not None:
        raise AdapterConflict(
            f"the generated payload carries a {offending} line, so the managed block "
            "would hold two marker pairs; escape that line in the source Note"
        )
    payload = _terminated(payload)
    digest = payload_digest(payload)
    block = _block(payload, digest)
    if existing is None:
        return block, digest
    bounds = _markers(existing)
    if bounds is None:
        if START_MARK in existing or END_MARK in existing:
            raise AdapterConflict(
                "AGENTS.md carries malformed CONTEXT-RAIL markers; repair them by hand"
            )
        separator = _separator(existing)
        return existing + separator + block, digest
    start, _start_body, _end_line, end = bounds
    return existing[:start] + block + existing[end:], digest


def render_claude_hooks() -> tuple[str, str]:
    """The whole hooks settings file rail writes, and its digest.

    JSON holds no marker comments, so this file is owned by the digest the
    ``adapters.synced`` record keeps, never merged into a settings file a person
    wrote.
    """
    document = {
        "hooks": {
            event: [{"hooks": [{"type": "command", "command": command}]}]
            for event, command in HOOK_COMMANDS
        }
    }
    text = json.dumps(document, indent=2) + "\n"
    return text, payload_digest(text)


def render_hooks(kind: str) -> tuple[str, str]:
    """The whole hooks file for a registered hooks kind, and its digest."""
    if kind != "claude-hooks":
        raise PathEscape(f"unknown hooks kind {kind!r}")
    return render_claude_hooks()


def _registry_command(name: str) -> str:
    """A live read or work command on the agent or lead surface."""
    from context_rail.gateway.tools import TOOLS

    tool = next((found for found in TOOLS if found.name == name), None)
    if tool is None or tool.surface not in ("agent", "lead"):
        raise PathEscape(
            f"delegation asset command {name!r} is not on an agent or lead surface"
        )
    return f"rail {tool.name}"


def delegation_body(target: str) -> str:
    """The shared launch contract body for one delegation-capable target."""
    spec = _target(target)
    if "delegation" not in spec.capabilities or spec.delegation_kind is None:
        raise CapabilityUnsupported(target, "delegation")
    packet = _registry_command("bot packet")
    start = _registry_command("start")
    submit = _registry_command("task submit")
    pending = _registry_command("pending")
    return (
        f"# Context Rail delegation ({spec.name})\n\n"
        "Use this entry when a user asks for a Context Rail bot task package.\n\n"
        "1. Call `{packet} <bot> --task <task>` and confirm the packet reports "
        "the task eligible; the packet names the bot, role, workspace root, "
        "marker and visible surface.\n"
        "2. Run the packet's open command to claim the one live task session. "
        "Write the marker payload the open command returned to the packet's "
        "marker path, then spawn the native subagent in the packet's working "
        "directory with `{start}` as its first step.\n"
        "3. The subagent follows the task surface, records evidence with "
        "`{submit}`, runs `{pending}`, and stops.\n"
        "4. Complete the packet's completion contract, including the close "
        "command, to free the claim. A stale packet is refused by the open "
        "command; launch nothing then.\n\n"
        "Never print a session token, never claim a task the packet refuses, "
        "and never write outside the packet's workspace root.\n"
    ).format(
        packet=packet,
        start=start,
        submit=submit,
        pending=pending,
    )


def delegation_asset(target: str) -> tuple[str, str, str]:
    """``(adapter_rel, body, frontmatter)`` for one delegation-capable target."""
    spec = _target(target)
    if "delegation" not in spec.capabilities or spec.delegation_kind is None:
        raise CapabilityUnsupported(target, "delegation")
    return (
        adapter_rel(spec.delegation_kind),
        delegation_body(target),
        spec.delegation_frontmatter,
    )


def role_agent_frontmatter(role: str) -> str:
    """The generated frontmatter one role agent definition carries."""
    front = {
        "name": f"context-rail-{role}",
        "description": f"Context Rail {role} role",
        "model": "inherit",
    }
    return "---\n" + dump_frontmatter(front) + "---\n"


def role_agent_body(role: str) -> str:
    """The generated body one role agent definition carries."""
    return (
        f"# Context Rail {role}\n\n"
        f"You act as the Context Rail {role}. Start with `rail start`, then "
        f"`rail work brief <item> --role {role}` (the CTO starts with `rail overview`) "
        "and follow its role section.\n"
    )


def render_managed(
    existing: str | None, payload: str, *, frontmatter: str = ""
) -> tuple[str, str]:
    """A managed file with optional generated frontmatter outside the block.

    The digest covers the frontmatter and the payload, matching
    :func:`read_managed`, which returns both.
    """
    offending = _marker_line(payload)
    if offending is not None:
        raise AdapterConflict(
            f"the generated payload carries a {offending} line, so the managed block "
            "would hold two marker pairs"
        )
    payload = _terminated(payload)
    digest = payload_digest(frontmatter + payload)
    block = _block(payload, digest)
    if existing is None:
        return frontmatter + block, digest
    remainder = _strip_frontmatter(existing) if frontmatter else existing
    bounds = _markers(remainder)
    if bounds is None:
        if START_MARK in remainder or END_MARK in remainder:
            raise AdapterConflict(
                "the file carries malformed CONTEXT-RAIL markers; repair them by hand"
            )
        separator = _separator(remainder)
        return frontmatter + remainder + separator + block, digest
    start, _start_body, _end_line, end = bounds
    return frontmatter + remainder[:start] + block + remainder[end:], digest


def render_skill(name: str, text: str) -> tuple[str, str]:
    """One skill Note rendered as a portable ``SKILL.md``, and its digest.

    ``text`` is the source Note as stored; the rendered file carries only the
    validated ``name``, ``description`` and optional ``allowed-tools`` metadata,
    plus the Note's body.
    """
    _check_name(name)
    doc = parse_doc(f"{name}.md", text.encode("utf-8"))
    if doc.problems:
        raise ModelError(
            "VALIDATION_FAILED", f"skill {name!r} does not parse: {doc.problems[0]}"
        )
    if doc.fields.get("name") != name:
        raise ModelError(
            "VALIDATION_FAILED", f"skill {name!r} must declare name: {name}"
        )
    description = doc.fields.get("description")
    if not isinstance(description, str) or not description.strip():
        raise ModelError("VALIDATION_FAILED", f"skill {name!r} needs a description")
    front: dict[str, object] = {"name": name, "description": description}
    allowed = doc.fields.get("allowed_tools")
    if allowed is not None:
        if not isinstance(allowed, list) or not all(
            isinstance(tool, str) for tool in allowed
        ):
            raise ModelError(
                "VALIDATION_FAILED", f"skill {name!r} allowed_tools must be a list of tool ids"
            )
        if allowed:
            front["allowed-tools"] = list(allowed)
    frontmatter = "---\n" + dump_frontmatter(front) + "---\n"
    body = _terminated(doc.body)
    payload = frontmatter + body
    offending = _marker_line(payload)
    if offending is not None:
        raise ModelError(
            "VALIDATION_FAILED",
            f"skill {name!r} carries a {offending} line, so its SKILL.md would hold "
            "two marker pairs; escape or remove that line in the skill Note",
        )
    digest = payload_digest(payload)
    text_out = (
        frontmatter
        + START_MARK
        + "\n"
        + DIGEST_LINE.format(digest=digest)
        + "\n"
        + body
        + END_MARK
        + "\n"
    )
    return text_out, digest


def read_managed(text: str) -> tuple[str, str] | None:
    """The owned payload and recorded digest, when the markers pair exactly once.

    A skill file's frontmatter precedes its markers and is part of the owned
    payload, so the metadata and the body share one digest.
    """
    normalized = _lines(text)
    bounds = _markers(normalized)
    if bounds is None:
        return None
    start, start_body, end_line, _end = bounds
    prefix = normalized[:start]
    inner = normalized[start_body:end_line]
    head, separator, body = inner.partition("\n")
    if not separator:
        return None
    match = _DIGEST.fullmatch(head.strip())
    if match is None:
        return None
    return _frontmatter(prefix) + body, match.group(1)


def fenced_parts(text: str) -> tuple[str, str] | None:
    """The text before the managed block and the text after it, when the markers pair.

    Both parts are outside the owned payload: a frontmatter block may precede the
    block, and anything else in either part is a human's prose.
    """
    normalized = _lines(text)
    bounds = _markers(normalized)
    if bounds is None:
        return None
    start, _start_body, _end_line, end = bounds
    return normalized[:start], normalized[end:]


def owned_prefix(prefix: str, *, frontmatter: bool) -> bool:
    """Whether the text before a managed block is only what rail writes there.

    Rail writes nothing before the block, or exactly one frontmatter block closed
    by a bare ``---`` line. A spaced closer, an extra line or a ``...`` closer is
    text a human put there.
    """
    if not frontmatter:
        return prefix == ""
    return prefix.endswith("\n---\n") and _frontmatter(prefix) == prefix


def carries_marker(payload: str) -> bool:
    """Whether a payload holds a marker line, which rail never renders into one."""
    return _marker_line(payload) is not None


def _lines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _check_name(name: object) -> None:
    if not isinstance(name, str) or not name:
        raise PathEscape("a skill needs a directory name")
    if not _NAME.fullmatch(name) or name.startswith("."):
        raise PathEscape(f"{name!r} is not a safe skill directory name")
    if name.split(".", 1)[0].upper() in WINDOWS_RESERVED_NAMES:
        raise PathEscape(f"{name!r} is a reserved name")


def _strip_frontmatter(text: str) -> str:
    """The text after one leading YAML frontmatter block, when present."""
    normalized = _lines(text)
    if not normalized.startswith("---\n"):
        return normalized
    lines = normalized.split("\n")
    for index in range(1, len(lines)):
        if lines[index].strip() in ("---", "..."):
            return "\n".join(lines[index + 1 :])
    return normalized


def _terminated(text: str) -> str:
    """The text with LF endings and one trailing newline, when it has content."""
    body = _lines(text)
    if body and not body.endswith("\n"):
        body += "\n"
    return body


def _block(payload: str, digest: str) -> str:
    return (
        START_MARK
        + "\n"
        + DIGEST_LINE.format(digest=digest)
        + "\n"
        + payload
        + END_MARK
        + "\n"
    )


def _separator(existing: str) -> str:
    if existing.endswith("\n\n"):
        return ""
    if existing.endswith("\n"):
        return "\n"
    return "\n\n"


def _markers(text: str) -> tuple[int, int, int, int] | None:
    """The offsets of the one START line and the one END line after it.

    Returns ``(start_line, start_body, end_line, end_after)``: where the START
    line begins, where its content ends, where the END line begins, and where
    it ends including its newline.

    The pair is anchored on the digest line a rendered block always puts
    directly under START, so a marker-shaped line inside the owned payload never
    moves the boundary. Every marker line outside that region is then a real
    second boundary: a file with one is malformed and needs manual repair.
    """
    lines = text.splitlines(keepends=True)
    offsets: list[int] = []
    offset = 0
    for line in lines:
        offsets.append(offset)
        offset += len(line)
    start = None
    for index, line in enumerate(lines[:-1]):
        if line.strip() == START_MARK and _DIGEST.fullmatch(lines[index + 1].strip()):
            start = index
            break
    if start is None:
        return None
    end = None
    for index in range(start + 2, len(lines)):
        if lines[index].strip() == END_MARK:
            end = index
            break
    if end is None:
        return None
    for index, line in enumerate(lines):
        if start < index < end:
            continue
        if line.strip() in (START_MARK, END_MARK) and index != start and index != end:
            return None
    start_body = offsets[start] + len(lines[start])
    return offsets[start], start_body, offsets[end], offsets[end] + len(lines[end])


def _marker_line(payload: str) -> str | None:
    """The ownership marker a rendered payload carries, when it carries one."""
    for line in _lines(payload).splitlines():
        stripped = line.strip()
        if stripped in (START_MARK, END_MARK):
            return stripped
    return None


def _frontmatter(prefix: str) -> str:
    """The frontmatter block a skill file carries before its markers."""
    if not prefix.startswith("---\n"):
        return ""
    lines = prefix.split("\n")
    if lines[0].strip() != "---":
        return ""
    for index in range(1, len(lines)):
        if lines[index].strip() in ("---", "..."):
            return "\n".join(lines[: index + 1]) + "\n"
    return ""

