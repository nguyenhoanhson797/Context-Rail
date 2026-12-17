"""Where a store lives and where its local state lives, standard library only.

``local_dir`` locates the git directory by reading ``.git``: a directory in the
main checkout, or a ``gitdir:`` file in a linked worktree. It never launches
git. The lookup is a handful of stats over the store's ancestors on every call,
so a ``.git`` that appears or disappears between calls is seen immediately.

The CLI and the daemon client need this before they may import YAML or SQLite,
so nothing here imports outside the standard library.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from context_rail.core.slug import sha256_hex, slugify

__all__ = [
    "AGENT_TOKEN",
    "GIT_SUBDIR",
    "LOCAL_DIR",
    "MARKER_NAME",
    "ROOT_KEY",
    "PathEscape",
    "StoreLocationError",
    "WorkspaceMarker",
    "WorkspaceMarkerError",
    "find_marker",
    "find_store",
    "head_sha",
    "local_dir",
    "worktree_git_dir",
]

LOCAL_DIR = ".rail-local"
AGENT_TOKEN = "agent.token"
GIT_SUBDIR = "context-rail"
ROOT_KEY = "_root"
MARKER_NAME = ".rail-workspace.json"
_MARKER_FIELDS = frozenset({"schema", "store", "session"})


class PathEscape(Exception):
    """A store-relative path would land outside the store."""


class StoreLocationError(PathEscape):
    """A ``.git`` marker exists but does not name a usable git directory."""


class WorkspaceMarkerError(PathEscape):
    """A workspace marker exists but is invalid or names no usable store."""

    def __init__(self, message: str, *, reason: str, marker: Path) -> None:
        super().__init__(message)
        self.reason = reason
        self.marker = marker


@dataclass(frozen=True)
class WorkspaceMarker:
    """One validated ``.rail-workspace.json`` and what it names."""

    path: Path
    store: Path
    session: str


def find_marker(start: Path) -> WorkspaceMarker | None:
    """The nearest workspace marker at or above ``start``, validated fail closed."""
    current = Path(start).resolve()
    for directory in (current, *current.parents):
        path = directory / MARKER_NAME
        if path.is_file():
            return _read_marker(path, directory)
    return None


def _read_marker(path: Path, directory: Path) -> WorkspaceMarker:
    """Parse one marker; any unknown field or shape is refused, never guessed."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise WorkspaceMarkerError(
            f"workspace marker {path} is not readable JSON",
            reason="marker_invalid",
            marker=path,
        ) from exc
    if not isinstance(raw, dict) or set(raw) != _MARKER_FIELDS:
        raise WorkspaceMarkerError(
            f"workspace marker {path} must hold exactly schema, store and session",
            reason="marker_fields",
            marker=path,
        )
    schema = raw["schema"]
    if isinstance(schema, bool) or schema != 1:
        raise WorkspaceMarkerError(
            f"workspace marker {path} has an unsupported schema",
            reason="marker_schema",
            marker=path,
        )
    store, session = raw["store"], raw["session"]
    if not isinstance(store, str) or not store.strip():
        raise WorkspaceMarkerError(
            f"workspace marker {path} names no store",
            reason="marker_invalid",
            marker=path,
        )
    if not isinstance(session, str) or not session.strip():
        raise WorkspaceMarkerError(
            f"workspace marker {path} names no session",
            reason="marker_invalid",
            marker=path,
        )
    target = Path(store)
    if not target.is_absolute():
        target = directory / target
    target = target.resolve()
    if not (target / "rail.yaml").is_file():
        raise WorkspaceMarkerError(
            f"workspace marker {path} names a missing store at {target}",
            reason="marker_store_missing",
            marker=path,
        )
    return WorkspaceMarker(path=path, store=target, session=session)


def find_store(start: Path) -> Path | None:
    """The store containing ``start``, or None when no ancestor holds one.

    A workspace marker at or above ``start`` names the store outright; an
    invalid marker refuses instead of falling through to an ancestor store.
    """
    current = Path(start).resolve()
    for directory in (current, *current.parents):
        marker = directory / MARKER_NAME
        if marker.is_file():
            return _read_marker(marker, directory).store
        if (directory / "rail.yaml").is_file():
            return directory
        nested = directory / GIT_SUBDIR
        if (nested / "rail.yaml").is_file():
            return nested
    return None


def local_dir(store: Path) -> Path:
    """The folder holding this store's index and lock (never created here).

    Inside a git worktree it is ``<this worktree's git dir>/context-rail/<key>``
    so two worktrees of one repo never share state; outside git it is
    ``<store>/.rail-local``.
    """
    store = Path(store)
    found = worktree_git_dir(store.absolute())
    if found is None:
        return store / LOCAL_DIR
    git_dir, root = found
    return git_dir / GIT_SUBDIR / _store_key(store.absolute(), root)


def worktree_git_dir(store: Path) -> tuple[Path, Path] | None:
    """``(this worktree's git dir, worktree root)``, or None outside git.

    The git dir is found by reading ``.git`` in the store or an ancestor; git
    is never run.
    """
    return _worktree_git_dir(Path(store).absolute())


def head_sha(path: Path) -> str | None:
    """The commit the checkout containing ``path`` has checked out, or None.

    Reads ``HEAD`` and at most one ``ref:`` through loose refs and then
    ``packed-refs``; git is never run and history is never walked. A linked
    worktree keeps ``HEAD`` in its own git dir and its refs in the common one.
    """
    try:
        found = _worktree_git_dir(Path(path).absolute())
    except StoreLocationError:
        return None
    if found is None:
        return None
    git_dir = found[0]
    head = _read_line(git_dir / "HEAD")
    if head is None:
        return None
    if not head.startswith("ref:"):
        return head if _is_sha(head) else None
    ref = head[4:].strip()
    common = _common_dir(git_dir)
    for base in dict.fromkeys((git_dir, common)):
        loose = _read_line(base / ref)
        if loose is not None and _is_sha(loose):
            return loose
    packed = common / "packed-refs"
    try:
        lines = packed.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for line in lines:
        sha, _, name = line.partition(" ")
        if name.strip() == ref and _is_sha(sha):
            return sha
    return None


def _common_dir(git_dir: Path) -> Path:
    pointer = _read_line(git_dir / "commondir")
    if pointer is None:
        return git_dir
    target = Path(pointer)
    if not target.is_absolute():
        target = git_dir / target
    return Path(os.path.normpath(target))


def _read_line(path: Path) -> str | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    first = text.strip().splitlines()
    return first[0].strip() if first else None


def _is_sha(text: str) -> bool:
    return len(text) in (40, 64) and all(char in "0123456789abcdef" for char in text)


def _worktree_git_dir(store: Path) -> tuple[Path, Path] | None:
    """``(this worktree's git dir, worktree root)``, or None outside git."""
    for directory in (store, *store.parents):
        # A stray ``.git`` at a drive root must not capture every temp store.
        if directory == directory.parent:
            break
        marker = directory / ".git"
        try:
            os.lstat(marker)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as exc:
            raise StoreLocationError(f"{marker} cannot be inspected: {exc}") from None
        if marker.is_dir():
            return marker, directory
        if marker.is_file():
            return _gitdir_target(marker), directory
        raise StoreLocationError(f"{marker} is not a git directory or gitdir file")
    return None


def _gitdir_target(marker: Path) -> Path:
    try:
        text = marker.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise StoreLocationError(f"{marker} cannot be read: {exc}") from None
    for line in text.splitlines():
        name, separator, value = line.partition(":")
        target = value.strip()
        if separator and name.strip().lower() == "gitdir" and target:
            path = Path(target)
            if not path.is_absolute():
                path = marker.parent / path
            found = Path(os.path.normpath(path))
            if not found.is_dir():
                raise StoreLocationError(
                    f"{marker} names a missing git directory: {target!r}"
                )
            return found
    raise StoreLocationError(f"{marker} has no gitdir line")


def _store_key(store: Path, root: Path) -> str:
    """The store's key under the git dir: slug plus a path hash, or ``_root``."""
    try:
        rel = store.relative_to(root).as_posix()
    except ValueError:
        rel = store.name
    if rel in ("", "."):
        return ROOT_KEY
    return f"{slugify(rel)}-{sha256_hex(rel.encode('utf-8'))[:8]}"
