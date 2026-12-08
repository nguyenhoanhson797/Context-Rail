"""A local, content-free log of tool calls, for measuring how agents use the rail.

One JSON line per call under the store's local directory, beside the index
cache: never in the store, never published and never part of the truth. A line
names the tool, the caller's kind and role, the outcome and its size; it never
holds a parameter or any returned content.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from context_rail.core.tool_names import canonical_tool

__all__ = [
    "DISABLE_ENV",
    "LOG_NAME",
    "MAX_BYTES",
    "ROTATED_NAME",
    "append",
    "read_entries",
    "suggested_tool",
]

LOG_NAME = "calls.jsonl"
ROTATED_NAME = "calls.1.jsonl"
MAX_BYTES = 5 * 1024 * 1024
#: Setting this to ``0`` in the process that runs the call turns the log off.
DISABLE_ENV = "RAIL_CALL_LOG"

_COMMAND_WORDS = 3


def append(local: Path, entry: dict[str, Any]) -> None:
    """Append one entry to the log in ``local``, rotating it at ``MAX_BYTES``.

    The log is the one fail-open path in the engine: it carries no truth, so a
    disk that refuses the write must never change the call's result.
    """
    if os.environ.get(DISABLE_ENV) == "0":
        return
    line = json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n"
    try:
        _write(Path(local), line)
    except OSError:
        return


def _write(local: Path, line: str) -> None:
    local.mkdir(parents=True, exist_ok=True)
    path = local / LOG_NAME
    try:
        if path.stat().st_size + len(line.encode("utf-8")) > MAX_BYTES:
            os.replace(path, local / ROTATED_NAME)
    except FileNotFoundError:
        pass
    with open(path, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(line)


def read_entries(
    local: Path, *, since: str | None = None, until: str | None = None
) -> tuple[list[dict[str, Any]], int]:
    """Entries oldest first within ``[since, until]``, and how many lines were malformed."""
    entries: list[dict[str, Any]] = []
    skipped = 0
    for name in (ROTATED_NAME, LOG_NAME):
        try:
            text = (Path(local) / name).read_text(encoding="utf-8")
        except FileNotFoundError:
            continue
        for line in text.splitlines():
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                skipped += 1
                continue
            at = entry.get("at") if isinstance(entry, dict) else None
            if not isinstance(at, str) or not isinstance(entry.get("tool"), str):
                skipped += 1
                continue
            if (since is not None and at < since) or (until is not None and at > until):
                continue
            entries.append(entry)
    return entries, skipped


def suggested_tool(command: Any) -> str | None:
    """The canonical tool a refusal's ``rail ...`` command names, or None."""
    if not isinstance(command, str):
        return None
    words = command.split()
    if not words or words[0] != "rail":
        return None
    from context_rail.gateway.tools import TOOLS

    known = {tool.name for tool in TOOLS}
    names: list[str] = []
    for word in words[1 : 1 + _COMMAND_WORDS]:
        if word.startswith(("-", "<", '"', "'")):
            break
        names.append(word)
    for size in range(len(names), 0, -1):
        candidate = canonical_tool(" ".join(names[:size]))
        if candidate in known:
            return candidate
    return None
