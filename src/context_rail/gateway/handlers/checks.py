"""Check declaration and bounded verification.

A Check is a store document whose meaning is its validated spec. Verifying it
appends one immutable verdict Record bound to the declared inputs: a command
verdict carries the blob IDs git recorded for those inputs and the runner
digest of its bounded output. Missing, untracked or dirty inputs never produce
proof, and nothing is ever staged to make a check pass.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from context_rail.core.util import now_iso, sha256_hex
from context_rail.gateway.confirmation import confirmation_phrase, validate_confirmation
from context_rail.gateway.handlers.common import (
    compose_doc,
    prepare_document_fields,
    preset_for,
    template_body,
    unique_slug,
    validate_relation_targets,
)
from context_rail.gateway.handlers.result_checks import (
    result_freshness,
    run_result_check,
)
from context_rail.gateway.handlers.store_check import (
    resolve_child_store,
    store_freshness,
    store_payload,
)
from context_rail.kernel.rights import review_separation
from context_rail.model.cto import (
    VERDICT_OUTPUT_MAX,
    Check,
    parse_check,
    parse_verdict,
)
from context_rail.model.errors import ModelError
from context_rail.model.fields import SLUG_RE, glob_regex
from context_rail.model.pack import Preset
from context_rail.runner import git as git_runner
from context_rail.runner.run import run as run_command
from context_rail.store import query
from context_rail.store.doc import etag, parse_doc
from context_rail.store.git_index import (
    HASH_WIDTHS,
    GlobError,
    IndexEntry,
    IndexSnapshot,
    freshness,
    invalid_glob,
    match_inputs,
    read_index,
    selected_stats,
)
from context_rail.store.location import worktree_git_dir
from context_rail.store.lock import store_lock
from context_rail.store.placement import (
    PlacementContext,
    PlacementError,
    PlacementRequest,
    expected_path,
)
from context_rail.store.write import (
    ABSENT,
    Op,
    WriteRefused,
    commit,
    replay,
)

if TYPE_CHECKING:
    from context_rail.gateway.gateway import Context

__all__ = ["check", "check_decision", "freshness_of", "verify", "verify_decision"]

MAX_SPEC_BYTES = 256 * 1024
MAX_TIMEOUT_S = 3600
DEFAULT_TIMEOUT_S = 120
EMPTY_DIGEST = "sha256:" + sha256_hex(b"")
HUMAN_VERDICTS = ("pass", "fail")
SHELL_MODES = ("cmd", "environment", "exists")
#: The modes whose verification may carry a supplied ``--evidence`` list.
EVIDENCE_MODES = ("evidence", "human")
#: Modes an Item-wide verification leaves out: a human verdict is the human's,
#: and a review proves one exact candidate the review command produced.
ITEM_WIDE_SKIP = ("human", "review", "environment")
_RECORD_ID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
_EXECUTABLE_MODES = ("cmd", "environment", "exists", "evidence", "review", "store", "result")


class _DuplicateKey(Exception):
    """A JSON object repeated a key; the spec is refused instead of guessed."""


def check(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Create or edit one Check document and its declaration Record."""
    requested_slug = _check_slug(args["slug"])
    expect = args.get("expect") or ABSENT
    key = args["key"]
    store = ctx.store
    with store_lock(store):
        index = ctx.index
        saved = replay(store, key)
        if saved is not None:
            return _declared_response(store, saved)
        spec = parse_check(_read_spec(args["spec_file"]))
        _validate_definition(spec)
        if spec.mode == "store":
            assert spec.store is not None
            resolve_child_store(ctx, spec.store)
        preset = preset_for(ctx.pack, "check")
        target = _trimmed(args.get("target"))
        declared = spec.verifies[0] if spec.verifies else None
        item = target or declared
        slug = requested_slug
        if expect == ABSENT and item is not None and slug == item:
            # An item's natural check name would collide with the item itself.
            slug = unique_slug(index, f"{slug}-check")
        relations = {"verifies": (target,)} if target else {}
        validate_relation_targets(index, slug, "check", relations)
        try:
            rel = expected_path(
                PlacementContext(
                    manifest=ctx.manifest, pack=ctx.pack, index=index
                ),
                PlacementRequest(
                    primitive=preset.primitive,
                    preset=preset.name,
                    slug=slug,
                    created=now_iso(),
                    relations=relations,
                ),
            )
        except PlacementError as error:
            raise WriteRefused(
                error.write_code, error.message, error.details
            ) from None
        path = store / rel
        exists = path.is_file()
        used = [
            other
            for (other,) in index.conn.execute(
                "SELECT path FROM docs WHERE slug = ? ORDER BY path", (slug,)
            )
            if other != rel
        ]
        if used:
            raise WriteRefused(
                "CONFLICT",
                f"the slug {slug!r} is already used by another document",
                {"paths": used},
            )
        if expect == ABSENT:
            if exists:
                raise WriteRefused(
                    "CONFLICT", f"{rel!r} already exists", {"path": rel}
                )
            current = None
        else:
            if not exists:
                raise LookupError("not_found")
            data = path.read_bytes()
            actual = etag(data)
            if actual != expect:
                raise WriteRefused(
                    "CONFLICT",
                    f"{rel!r} is at etag {actual}, not {expect}",
                    {"path": rel, "expected": expect, "actual": actual},
                )
            current = parse_doc(rel, data)
            if current.primitive != "check":
                raise WriteRefused(
                    "VALIDATION_FAILED", f"{rel!r} is not a check", {"path": rel}
                )
            if target is None:
                inherited = current.relations.get("verifies", ())
                target = inherited[0] if inherited else None
        if target is not None and declared is not None and target != declared:
            raise WriteRefused(
                "VALIDATION_FAILED",
                "the target argument and the spec's verifies disagree",
                {"target": target, "verifies": declared},
            )
        item = target or declared
        if item is not None:
            _require_item(index, item)
        elif current is None:
            raise WriteRefused(
                "VALIDATION_FAILED", "a new check needs the Item it verifies",
                {"slug": slug},
            )
        if _is_acceptance(index, slug, current, spec) and not ctx.identity.human:
            raise WriteRefused(
                "PERMISSION_DENIED",
                "acceptance checks are written by the human only",
                {"slug": slug},
            )
        front = _frontmatter(preset, spec, item)
        body = template_body(store, ctx.pack, preset, slug)
        record_about = [slug, item] if item is not None else [slug]
        result = commit(
            store,
            ctx.manifest,
            [Op(rel, compose_doc(front, body), expect)],
            {
                "kind": "check.declared",
                "about": record_about,
                "data": {
                    "schema": 1,
                    "check": slug,
                    "item": item,
                    "path": rel,
                    "mode": spec.mode,
                    "acceptance": spec.acceptance,
                },
            },
            actor=actor,
            key=key,
            index=index,
        )
    return _declared_response(store, result)


def verify(ctx: Context, args: dict[str, Any], actor: str) -> dict[str, Any]:
    """Verify one Check, or every executable Check one Item declares."""
    target = _trimmed(args.get("target"))
    if target is None:
        raise WriteRefused("VALIDATION_FAILED", "verify needs a check or Item slug")
    index = ctx.index
    row = query.check_state(index, target)
    if row is not None:
        rows, single = [row], True
    else:
        found = index.conn.execute(
            "SELECT slug FROM docs WHERE primitive = 'item' AND slug = ? "
            "AND broken = 0 LIMIT 1",
            (target,),
        ).fetchone()
        if found is None:
            raise LookupError("not_found")
        rows = query.check_states(index, target)
        if not rows:
            raise WriteRefused(
                "VALIDATION_FAILED", f"{target!r} declares no checks", {"item": target}
            )
        single = False
    supplied = {
        "verdict": _trimmed(args.get("verdict")),
        "confirm": args.get("confirm"),
        "evidence": list(args.get("evidence") or ()),
    }
    if supplied["verdict"] is not None or supplied["confirm"] is not None:
        if not single:
            raise WriteRefused(
                "VALIDATION_FAILED",
                "verdict and confirm apply to one Check",
                {"target": target},
            )
        if rows[0]["mode"] != "human":
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"a verdict is not valid for mode {rows[0]['mode']!r}",
                {"check": rows[0]["slug"], "mode": rows[0]["mode"]},
            )
    elif supplied["evidence"]:
        if not single:
            raise WriteRefused(
                "VALIDATION_FAILED",
                "evidence applies to one Check",
                {"target": target},
            )
        if rows[0]["mode"] not in EVIDENCE_MODES:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"evidence is not valid for mode {rows[0]['mode']!r}",
                {"check": rows[0]["slug"], "mode": rows[0]["mode"]},
            )
    key = args["key"]
    needs_worktree = any(
        (single or selected["mode"] not in ITEM_WIDE_SKIP)
        and selected["mode"] in SHELL_MODES
        for selected in rows
    )
    worktree = _resolve_worktree(ctx, args.get("worktree")) if needs_worktree else None
    results: list[dict[str, Any]] = []
    for selected in rows:
        if not single and selected["mode"] in ITEM_WIDE_SKIP:
            continue
        target_worktree = worktree if selected["mode"] in SHELL_MODES else None
        results.append(
            _verify_one(ctx, selected, supplied, actor, target_worktree, key)
        )
    if not results:
        return {
            "verdicts": [],
            "passed": False,
            "reason": "no_executable_checks",
        }
    return {
        "verdicts": results,
        "passed": bool(results) and all(entry["passed"] for entry in results),
        "reason": next((entry["reason"] for entry in results if entry["reason"]), None),
    }


def verify_item(
    ctx: Context,
    item: str,
    *,
    worktree: Any = None,
    key: str | None = None,
    actor: str,
) -> dict[str, Any]:
    """Run every executable check an item declares, for a bundled submit.

    A refusal inside verification (no declared checks, an invalid spec)
    never undoes the record the caller just wrote: it is reported in the
    returned verdicts, mirroring how a review still stands when its
    review-mode checks cannot verify.
    """
    ctx.index.sync()
    if not query.check_states(ctx.index, item):
        return {"verdicts": [], "passed": False, "reason": "no_checks_declared"}
    try:
        return verify(
            ctx,
            {
                "target": item,
                "worktree": worktree,
                "verdict": None,
                "evidence": [],
                "confirm": None,
                "key": key,
            },
            actor,
        )
    except (WriteRefused, ModelError) as exc:
        return {
            "verdicts": [],
            "passed": False,
            "reason": exc.message,
            "code": exc.code,
        }


def check_decision(ctx: Context, params: Mapping[str, Any]) -> str:
    """The class a declaration needs: acceptance edits are the human's."""
    slug = params.get("slug")
    existing = None
    if isinstance(slug, str) and slug.strip():
        try:
            existing = query.check_state(ctx.index, slug.strip())
        except query.QueryError:
            existing = None
    spec = _spec_quiet(params.get("spec_file"))
    acceptance = bool(existing and existing["acceptance"]) or (
        isinstance(spec, dict) and spec.get("acceptance") is True
    )
    return "human-only" if acceptance else "cto-alone"


def verify_decision(ctx: Context, params: Mapping[str, Any]) -> str:
    """The class verification needs: a human Check can only be verified by a human."""
    target = params.get("target")
    if not isinstance(target, str) or not target.strip():
        return "cto-alone"
    try:
        row = query.check_state(ctx.index, target.strip())
    except query.QueryError:
        return "cto-alone"
    if row is not None and row["mode"] == "human":
        return "human-only"
    return "cto-alone"


def freshness_of(
    ctx: Context, row: Mapping[str, Any] | None, *, worktree: Path | None = None
) -> str:
    """How much a stored verdict still says about a checkout, from files only.

    ``worktree`` names the checkout the proof should describe, which is the
    git worktree a candidate was made in while it has not reached the project
    checkout.
    """
    if row is None:
        return "missing"
    if row.get("mode") == "store":
        return store_freshness(ctx, row)
    if row.get("mode") == "result":
        return result_freshness(ctx, row)
    if row.get("mode") == "review":
        review_state = _review_freshness(ctx, row)
        if review_state is not None:
            return review_state
    verdict: dict[str, Any] | None = None
    if row.get("verdict") is not None:
        verdict = {
            "passed": row.get("passed"),
            "check_etag": row.get("check_etag"),
            "input_blobs": row.get("input_blobs") or {},
        }
    definition = {
        "mode": row.get("mode"),
        "inputs": list(row.get("inputs") or ()),
        "definition_etag": row.get("definition_etag"),
    }
    located = worktree_git_dir(Path(worktree) if worktree is not None else ctx.store)
    if located is None:
        if verdict is None:
            return "missing"
        if verdict["passed"] is not True or verdict["check_etag"] != row["definition_etag"]:
            return "stale"
        return "fresh" if row.get("mode") in ("review", "human", "evidence") else "unknown"
    git_dir, worktree = located
    snapshot = read_index(git_dir, worktree)
    globs = list(row.get("inputs") or ())
    exclude = _exclude_globs(row)
    try:
        matched = match_inputs(snapshot, globs)
        if exclude:
            omitted = set(match_inputs(snapshot, exclude))
            matched = tuple(path for path in matched if path not in omitted)
    except GlobError:
        return "unknown"
    stats = selected_stats(worktree, matched)
    state = freshness(
        verdict,
        definition,
        snapshot,
        stats,
        verify_racy=_racy_content_verifier(worktree, snapshot),
        exclude=exclude,
    )
    if state == "fresh":
        untracked = _untracked_state(
            worktree, snapshot, globs, ctx.store, ctx.manifest, exclude
        )
        if untracked is not None:
            return untracked
    return state


def _racy_content_verifier(
    worktree: Path, snapshot: IndexSnapshot
) -> Callable[[str, IndexEntry], bool | None]:
    """Verify a racy input's current bytes against its index OID.

    The index reader never hashes; this caller-side exception reads only a
    selected input whose stat landed in the index's own write tick, bounded by
    the size git recorded, where a same-size rewrite is invisible to stat. A
    Windows checkout may hold CRLF where git stored LF, so both forms are
    compared: that is the equivalence git's text conversion applies, and a text
    checkout must not read stale merely for its line endings.
    """
    algo = "sha1" if snapshot.oid_width == HASH_WIDTHS["sha1"] else "sha256"

    def blob_oid(data: bytes) -> str:
        header = f"blob {len(data)}\0".encode("ascii")
        return hashlib.new(algo, header + data).hexdigest()

    def verify(path: str, entry: IndexEntry) -> bool | None:
        try:
            with open(worktree / path, "rb") as handle:
                data = handle.read(entry.size + 1)
        except OSError:
            return None
        if len(data) != entry.size:
            return False
        if blob_oid(data) == entry.oid:
            return True
        if b"\r\n" in data and blob_oid(data.replace(b"\r\n", b"\n")) == entry.oid:
            return True
        return False

    return verify


def _review_freshness(ctx: Context, row: Mapping[str, Any]) -> str | None:
    """File-only freshness for contract/result-backed ``mode: review`` Checks.

    Returns ``None`` only for commit-only legacy reviews in contractless
    workflows so they retain git/non-git legacy freshness handling.
    """
    from context_rail.gateway.handlers.proofs import verify_contract_review
    from context_rail.kernel import gates
    from context_rail.store.results import select_result

    item = row.get("item")
    if not isinstance(item, str) or not item:
        return None
    item_row = ctx.index.conn.execute(
        "SELECT workflow FROM docs WHERE slug = ? AND primitive = 'item' AND broken = 0 LIMIT 1",
        (item,),
    ).fetchone()
    wf_name = (item_row[0] or "default") if item_row is not None else "default"
    compiled_results = getattr(ctx, "model", None)
    results_map = getattr(compiled_results, "results", {}) if compiled_results is not None else {}
    compiled_protocol = (results_map or {}).get(wf_name)
    contract_enabled = compiled_protocol is not None

    evidence = [str(v) for v in (row.get("evidence") or ()) if isinstance(v, str) and v]
    review_id = evidence[0] if evidence else None
    bound_review = query.review_by_record(ctx.index, review_id) if review_id else None
    latest_review = query.review_for_item(ctx.index, item)
    carries_result = (
        bound_review is not None and bound_review.get("result_record") is not None
    ) or (
        latest_review is not None and latest_review.get("result_record") is not None
    )
    if not contract_enabled and not carries_result:
        return None

    if row.get("verdict") is None:
        return "missing"
    if row.get("passed") is not True or row.get("check_etag") != row.get("definition_etag"):
        return "stale"

    # Legacy JSON reviews in adopted historical items retain legacy commit-only freshness.
    if (
        bound_review is not None
        and isinstance(bound_review.get("path"), str)
        and bound_review["path"].lower().endswith(".json")
        and not (bound_review.get("data") or {}).get("review_contract_digest")
    ):
        return None

    if review_id is None or bound_review is None or latest_review is None:
        return "stale"
    if bound_review["record_id"] != latest_review["record_id"]:
        return "stale"
    if latest_review.get("verdict") != "approve":
        return "stale"
    if compiled_protocol is None:
        return "stale"

    latest_cand = query.latest_candidate(ctx.index, item)
    latest_cand_commit = str(latest_cand["commit"]) if latest_cand is not None else None
    selection = select_result(ctx, item, candidate_commit=latest_cand_commit)
    if not selection.current or not selection.completed or selection.binding is None:
        return "stale"
    result_state = gates.ResultState(
        record=selection.record["record_id"] if selection.record is not None else None,
        body_hash=selection.binding.body_hash,
        current=selection.current,
        completed=selection.completed,
        reasons=selection.reasons,
    )
    current, _reasons = verify_contract_review(
        ctx,
        bound_review,
        item=item,
        review_artifact=compiled_protocol.review,
        latest_candidate=latest_cand_commit,
        result_state=result_state,
    )
    return "fresh" if current else "stale"


_MAX_UNTRACKED_DIRS = 10_000
_MAX_IGNORE_LINES = 5_000
_MAX_IGNORE_LINE = 512


def _untracked_state(
    worktree: Path,
    snapshot: IndexSnapshot,
    globs: Sequence[str],
    store: Path,
    manifest: Any,
    exclude: Sequence[str] = (),
) -> str | None:
    """``'untracked'`` or ``'unknown'`` when the checkout adds an untracked input.

    Reads never run git: declared literal prefixes are walked directly with
    ``os.scandir`` against ``snapshot.entries``, skipping ``.git``, the store's
    own prefixes and paths the checkout's own ``.gitignore`` files ignore.
    Unreadable folders, walk caps or bad globs fail closed to ``'unknown'``.
    """
    from context_rail.store.location import owns_path, store_prefixes

    patterns: list[re.Pattern[str]] = []
    roots: set[str] = set()
    for text in globs:
        if not text:
            continue
        norm = str(text).replace("\\", "/").strip("/")
        try:
            patterns.append(glob_regex(norm))
        except re.error:
            return "unknown"
        head = _literal_prefix(norm)
        roots.add(head)
    if not patterns:
        return None
    if "" in roots:
        roots = {""}
    omitted: tuple[re.Pattern[str], ...] = ()
    if exclude:
        try:
            omitted = tuple(
                glob_regex(str(text).replace("\\", "/").strip("/"))
                for text in exclude
                if text
            )
        except re.error:
            return "unknown"
    ignored = store_prefixes(store, worktree, manifest)
    tracked = snapshot.entries
    scanned_dirs = 0
    stack: list[tuple[Path, str, tuple[_IgnoreRule, ...]]] = []
    for prefix in sorted(roots):
        target = worktree if not prefix else worktree / Path(*prefix.split("/"))
        try:
            os.lstat(target)
        except FileNotFoundError:
            continue
        except OSError:
            return "unknown"
        rules = _ignore_rules_to(worktree, prefix)
        if os.path.islink(target):
            rel = prefix
            if (
                rel
                and rel not in tracked
                and not _ignored(rel, False, rules)
                and any(p.match(rel) for p in patterns)
                and not any(p.match(rel) for p in omitted)
            ):
                return "untracked"
            continue
        if os.path.isdir(target):
            stack.append((target, prefix, rules))
        elif os.path.isfile(target):
            if (
                prefix
                and prefix not in tracked
                and not _ignored(prefix, False, rules)
                and any(p.match(prefix) for p in patterns)
                and not any(p.match(prefix) for p in omitted)
            ):
                return "untracked"
    while stack:
        scanned_dirs += 1
        if scanned_dirs > _MAX_UNTRACKED_DIRS:
            return "unknown"
        directory, prefix, inherited = stack.pop()
        inherited = _ignore_rules_from(directory, prefix, inherited)
        try:
            with os.scandir(directory) as handle:
                entries = list(handle)
        except OSError:
            return "unknown"
        for entry in entries:
            name = entry.name
            if name == ".git":
                continue
            rel = f"{prefix}/{name}" if prefix else name
            if owns_path(rel, ignored):
                continue
            try:
                is_symlink = entry.is_symlink()
                is_dir = False if is_symlink else entry.is_dir(follow_symlinks=False)
                is_file = False if (is_symlink or is_dir) else entry.is_file(follow_symlinks=False)
            except OSError:
                return "unknown"
            if _ignored(rel, is_dir, inherited):
                continue
            if is_dir:
                stack.append((Path(entry.path), rel, inherited))
            elif is_file or is_symlink:
                if (
                    rel not in tracked
                    and any(pattern.match(rel) for pattern in patterns)
                    and not any(pattern.match(rel) for pattern in omitted)
                ):
                    return "untracked"
    return None


class _IgnoreRule:
    """One ``.gitignore`` line, already anchored to its folder."""

    __slots__ = ("dir_only", "negated", "regex")

    def __init__(self, regex: re.Pattern[str], negated: bool, dir_only: bool) -> None:
        self.regex = regex
        self.negated = negated
        self.dir_only = dir_only


def _ignore_rules_to(worktree: Path, prefix: str) -> tuple[_IgnoreRule, ...]:
    """Rules from the root down to ``prefix``'s parent folder."""
    parent = prefix.rsplit("/", 1)[0] if "/" in prefix else ""
    rules: tuple[_IgnoreRule, ...] = _ignore_rules_from(worktree, "", ())
    rel = ""
    for part in (segment for segment in parent.split("/") if segment):
        rel = f"{rel}/{part}" if rel else part
        rules = _ignore_rules_from(worktree / Path(*rel.split("/")), rel, rules)
    return rules


def _ignore_rules_from(
    directory: Path, prefix: str, inherited: tuple[_IgnoreRule, ...]
) -> tuple[_IgnoreRule, ...]:
    path = directory / ".gitignore"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return inherited
    rules = list(inherited)
    for line in text.splitlines()[:_MAX_IGNORE_LINES]:
        rule = _ignore_rule(line, prefix)
        if rule is not None:
            rules.append(rule)
    return tuple(rules)


def _ignore_rule(line: str, prefix: str) -> _IgnoreRule | None:
    text = line.rstrip()
    if not text or text.startswith("#") or len(text) > _MAX_IGNORE_LINE:
        return None
    negated = text.startswith("!")
    if negated:
        text = text[1:]
    if not text:
        return None
    dir_only = text.endswith("/")
    text = text.rstrip("/")
    anchored = text.startswith("/") or "/" in text
    text = text.lstrip("/")
    body = _ignore_body(text)
    if anchored:
        base = re.escape(prefix) + "/" if prefix else ""
        regex = re.compile("^" + base + body + "$")
    else:
        regex = re.compile("(?:^|/)" + body + "$")
    return _IgnoreRule(regex, negated, dir_only)


def _ignore_body(pattern: str) -> str:
    pieces: list[str] = []
    index = 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            pieces.append("(?:.*/)?")
            index += 3
        elif pattern.startswith("**", index):
            pieces.append(".*")
            index += 2
        elif pattern[index] == "*":
            pieces.append("[^/]*")
            index += 1
        elif pattern[index] == "?":
            pieces.append("[^/]")
            index += 1
        elif pattern[index] == "[":
            end = pattern.find("]", index + 1)
            if end == -1:
                pieces.append(r"\[")
                index += 1
            else:
                char_class = pattern[index : end + 1]
                if char_class.startswith("[!"):
                    char_class = "[^" + char_class[2:]
                pieces.append(char_class)
                index = end + 1
        else:
            pieces.append(re.escape(pattern[index]))
            index += 1
    return "".join(pieces)


def _ignored(rel: str, is_dir: bool, rules: tuple[_IgnoreRule, ...]) -> bool:
    result = False
    for rule in rules:
        if rule.dir_only and not is_dir:
            continue
        if rule.regex.search(rel):
            result = not rule.negated
    return result


def _literal_prefix(glob_text: str) -> str:
    parts: list[str] = []
    for segment in glob_text.split("/"):
        if not segment or any(ch in segment for ch in "*?["):
            break
        parts.append(segment)
    return "/".join(parts)


# ── verification modes ────────────────────────────────────────────────────


def _verify_one(
    ctx: Context,
    row: Mapping[str, Any],
    supplied: Mapping[str, Any],
    actor: str,
    worktree: Path | None,
    key: str | None,
) -> dict[str, Any]:
    mode = row["mode"]
    try:
        if mode in ("cmd", "environment"):
            payload = _cmd_payload(ctx, row, worktree)
        elif mode == "exists":
            payload = _exists_payload(row, worktree)
        elif mode == "evidence":
            payload = _evidence_payload(ctx, row)
        elif mode == "review":
            payload = _review_payload(ctx, row)
        elif mode == "human":
            payload = _human_payload(ctx, row, supplied, actor)
        elif mode == "store":
            payload = store_payload(ctx, row)
        elif mode == "result":
            payload = run_result_check(ctx, row)
        else:  # pragma: no cover - parse_check pins the mode enum
            raise WriteRefused("VALIDATION_FAILED", f"unknown check mode {mode!r}")
    except GlobError as error:
        return {
            "check": row["slug"],
            "record": None,
            "passed": False,
            "freshness": "unknown",
            "reason": f"the declared inputs are not valid globs: {error}",
        }
    if mode in ("cmd", "environment") and not payload["input_blobs"]:
        # A cmd verdict is only valid bound to its input blobs; a run that could
        # not name a committed input is reported as no proof and never recorded.
        return {
            "check": row["slug"],
            "record": None,
            "passed": False,
            "freshness": "missing",
            "reason": payload["reason"],
        }
    return _commit_verdict(ctx, row, payload, actor, key)


def _cmd_payload(
    ctx: Context, row: Mapping[str, Any], worktree: Path | None
) -> dict[str, Any]:
    spec = row["spec"]
    globs = [str(value) for value in spec.get("inputs") or ()]
    command = [str(value) for value in spec.get("cmd") or ()]
    timeout = float(spec.get("timeout_s") or DEFAULT_TIMEOUT_S)
    exclude = _exclude_globs(row)
    root = _git_worktree(worktree)
    if root is None:
        return _payload(
            row,
            input_globs=globs,
            reason="the project checkout is not a git worktree, so no input can be proven",
            runner_digest=EMPTY_DIGEST,
            exit=-1,
        )
    staged = git_runner.ls_files_staged(root, root)
    matched = _without_excluded(_match(staged, globs), exclude)
    untracked, dirty = _status_paths(root)
    uncommitted = sorted(set(matched) & dirty)
    if uncommitted or _without_excluded(_match(untracked, globs), exclude):
        return _payload(
            row,
            input_globs=globs,
            reason=_inputs_reason(matched, untracked, uncommitted, globs, exclude),
            runner_digest=EMPTY_DIGEST,
            exit=-1,
        )
    if not matched:
        return _payload(
            row,
            input_globs=globs,
            reason=(
                "no committed file matches the declared inputs "
                + ", ".join(globs)
            ),
            runner_digest=EMPTY_DIGEST,
            exit=-1,
        )
    blobs = {path: staged[path] for path in matched}
    try:
        ran = run_command(command, cwd=root, confine_to=root, timeout=timeout)
    except OSError as error:
        return _payload(
            row,
            input_globs=globs,
            input_blobs=blobs,
            reason=f"the command could not start: {error}",
            runner_digest=EMPTY_DIGEST,
            exit=-1,
        )
    after = git_runner.ls_files_staged(root, root)
    after_untracked, after_dirty = _status_paths(root)
    changed = sorted(
        {
            *[path for path in matched if after.get(path) != blobs[path]],
            *(set(matched) & after_dirty),
            *_without_excluded(_match(after_untracked, globs), exclude),
        }
    )
    exit_code = ran["exit"] if ran["exit"] is not None else -1
    output = None
    if changed:
        reason: str | None = (
            "the declared inputs changed while the check ran: " + ", ".join(changed)
        )
    elif ran["timed_out"]:
        reason = f"the command timed out after {timeout:g} s"
    elif exit_code != 0:
        reason = f"the command exited {exit_code}"
    else:
        reason = None
    if reason is not None:
        output = _failure_output(ran)
        if output is None:
            reason += " (no output was captured)"
    return _payload(
        row,
        passed=reason is None,
        input_globs=globs,
        input_blobs=blobs,
        runner_digest=ran["digest"],
        exit=exit_code,
        reason=reason,
        output=output,
        candidate_commit=git_runner.rev_parse_head(root, root),
    )


def _exists_payload(row: Mapping[str, Any], worktree: Path | None) -> dict[str, Any]:
    spec = row["spec"]
    globs = [str(value) for value in spec.get("inputs") or ()]
    if worktree is None:
        return _payload(
            row,
            input_globs=globs,
            reason="the project checkout is not a worktree",
        )
    root = worktree.resolve()
    missing: list[str] = []
    for declared in spec.get("exists") or ():
        path = (root / str(declared)).resolve()
        if not path.is_relative_to(root):
            raise WriteRefused(
                "FORBIDDEN", f"{declared!r} leaves the worktree", {"path": declared}
            )
        if not path.exists():
            missing.append(str(declared))
    staged = (
        git_runner.ls_files_staged(root, root) if _git_worktree(worktree) else {}
    )
    matched = _without_excluded(_match(staged, globs), _exclude_globs(row))
    blobs = {path: staged[path] for path in matched}
    reason = None if not missing else "missing path(s): " + ", ".join(sorted(missing))
    return _payload(
        row,
        passed=reason is None,
        input_globs=globs,
        input_blobs=blobs,
        reason=reason,
        candidate_commit=(
            git_runner.rev_parse_head(root, root) if _git_worktree(worktree) else None
        ),
    )


def _evidence_payload(ctx: Context, row: Mapping[str, Any]) -> dict[str, Any]:
    declared = [str(value) for value in row["spec"].get("evidence") or ()]
    unavailable = _unavailable_evidence(ctx, declared)
    reason = (
        None
        if not unavailable
        else "unavailable evidence record(s): " + ", ".join(unavailable)
    )
    return _payload(
        row, passed=reason is None, evidence=declared, reason=reason
    )


def _review_payload(ctx: Context, row: Mapping[str, Any]) -> dict[str, Any]:
    item = row["item"]
    review = query.review_for_item(ctx.index, item) if item else None
    if review is None:
        return _payload(
            row, reason="no separated reviewer verdict has been recorded for this Item"
        )
    data = review.get("data") or {}
    reason: str | None = None
    if review.get("verdict") != "approve":
        reason = f"the reviewer verdict is {review.get('verdict')!r}"
    else:
        separation = review_separation(
            str(data.get("implementer_actor") or ""),
            str(data.get("reviewer_actor") or review.get("reviewer") or ""),
            str(data.get("implementer_model") or ""),
            str(data.get("reviewer_model") or ""),
            _different_model_required(ctx),
        )
        if separation is not None:
            reason = separation
    return _payload(
        row,
        passed=reason is None,
        evidence=[review["record_id"]],
        reason=reason,
        candidate_commit=review.get("candidate_commit"),
    )


def _different_model_required(ctx: Context) -> bool:
    """Whether this project's charter requires the reviewer to use another model."""
    return False if ctx.policy is None else ctx.policy.reviewer_different_model


def _human_payload(
    ctx: Context,
    row: Mapping[str, Any],
    supplied: Mapping[str, Any],
    actor: str,
) -> dict[str, Any]:
    if not ctx.identity.human:
        raise WriteRefused(
            "PERMISSION_DENIED", "a human verdict needs the human", {"actor": actor}
        )
    verdict = supplied.get("verdict")
    if verdict not in HUMAN_VERDICTS:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "a human Check needs --verdict pass or fail",
            {"check": row["slug"]},
        )
    action = "pass" if verdict == "pass" else "fail"
    reason = validate_confirmation(action, row["slug"], supplied.get("confirm"))
    if reason is not None:
        raise WriteRefused(
            "VALIDATION_FAILED",
            reason,
            {"check": row["slug"], "confirm": confirmation_phrase(action, row["slug"])},
        )
    evidence = [str(value) for value in supplied.get("evidence") or ()]
    if verdict == "fail" and not evidence:
        raise WriteRefused(
            "VALIDATION_FAILED",
            "a failed human verdict needs at least one evidence Record",
            {"check": row["slug"]},
        )
    unavailable = _unavailable_evidence(ctx, evidence)
    if unavailable:
        return _payload(
            row,
            evidence=evidence,
            reason="unavailable evidence record(s): " + ", ".join(unavailable),
        )
    return _payload(
        row,
        passed=verdict == "pass",
        evidence=evidence,
        reason=None if verdict == "pass" else "the human failed this check",
    )


def _commit_verdict(
    ctx: Context,
    row: Mapping[str, Any],
    payload: dict[str, Any],
    actor: str,
    key: str | None,
) -> dict[str, Any]:
    parse_verdict(payload)
    item = row["item"]
    about = [row["slug"], item] if item else [row["slug"]]
    result = commit(
        ctx.store,
        ctx.manifest,
        [],
        {"kind": "check.verdict", "about": about, "item": item, "data": payload},
        actor=actor,
        key=None if key is None else f"{key}:{row['slug']}",
        index=ctx.index,
    )
    current = query.check_state(ctx.index, row["slug"]) or row
    return {
        "check": row["slug"],
        "record": result.get("record"),
        "passed": bool(payload["passed"]),
        "freshness": freshness_of(ctx, current),
        "reason": payload["reason"],
        "output": payload.get("output"),
    }


def _payload(row: Mapping[str, Any], **values: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "schema": 1,
        "check": row["slug"],
        "check_etag": row["definition_etag"],
        "passed": False,
        "mode": row["mode"],
        "input_blobs": {},
        "input_globs": [],
        "runner_digest": None,
        "exit": None,
        "evidence": [],
        "reason": None,
        "output": None,
        "candidate_commit": None,
    }
    data.update(values)
    return data


# ── declaration helpers ───────────────────────────────────────────────────


def _frontmatter(preset: Preset, spec: Check, item: str | None) -> dict[str, Any]:
    front: dict[str, Any] = {
        "primitive": "check",
        "preset": preset.name,
        "schema": spec.schema,
        "mode": spec.mode,
        "acceptance": spec.acceptance,
    }
    if spec.mode in ("cmd", "environment"):
        front["cmd"] = list(spec.cmd)
        front["inputs"] = list(spec.inputs)
        if spec.exclude:
            front["exclude"] = list(spec.exclude)
    elif spec.mode == "exists":
        front["exists"] = list(spec.exists)
        front["inputs"] = list(spec.inputs)
        if spec.exclude:
            front["exclude"] = list(spec.exclude)
    elif spec.mode == "evidence":
        front["evidence"] = list(spec.evidence)
    elif spec.mode == "store":
        front["store"] = spec.store
        front["item"] = spec.item
        front["category"] = spec.category
    if spec.timeout_s is not None:
        front["timeout_s"] = spec.timeout_s
    if spec.legacy is not None:
        front["legacy"] = dict(spec.legacy)
    if item is not None:
        front["verifies"] = [f"[[{item}]]"]
    return prepare_document_fields(preset, front)


def _validate_definition(spec: Check) -> None:
    if spec.timeout_s is not None and spec.timeout_s > MAX_TIMEOUT_S:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"check.timeout_s must not exceed {MAX_TIMEOUT_S} seconds",
            {"timeout_s": spec.timeout_s},
        )
    if spec.mode == "evidence":
        for record_id in spec.evidence:
            if not _RECORD_ID.match(record_id):
                raise WriteRefused(
                    "VALIDATION_FAILED",
                    f"{record_id!r} is not a Record id",
                    {"evidence": record_id},
                )
    for glob in (*spec.inputs, *spec.exclude):
        problem = invalid_glob(glob)
        if problem is not None:
            raise WriteRefused(
                "VALIDATION_FAILED",
                f"{glob!r} is not a valid input glob: {problem}",
                {"inputs": glob},
            )


def _is_acceptance(
    index: Any, slug: str, current: Any, spec: Check
) -> bool:
    if spec.acceptance:
        return True
    if current is None:
        return False
    row = query.check_state(index, slug)
    return bool(row and row["acceptance"])


def _require_item(index: Any, slug: str) -> None:
    row = index.conn.execute(
        "SELECT primitive FROM docs WHERE slug = ? AND broken = 0 LIMIT 1", (slug,)
    ).fetchone()
    if row is None:
        raise WriteRefused(
            "VALIDATION_FAILED", f"unknown check target {slug!r}", {"target": slug}
        )
    if row[0] != "item":
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"a check verifies an Item, not a {row[0]!r}",
            {"target": slug},
        )


def _declared_response(store: Path, result: Mapping[str, Any]) -> dict[str, Any]:
    written = result.get("written") or []
    path = written[0] if written else None
    value = None
    if path is not None:
        target = store / path
        if target.is_file():
            value = etag(target.read_bytes())
    return {
        "slug": Path(path).stem if path else result.get("record"),
        "path": path,
        "etag": value,
        "record": result.get("record"),
    }


def _check_slug(value: Any) -> str:
    text = _trimmed(value)
    if text is None or not SLUG_RE.match(text):
        raise WriteRefused(
            "VALIDATION_FAILED", f"{value!r} is not a check slug", {"slug": value}
        )
    return text


def _trimmed(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _read_spec(value: Any) -> dict[str, Any]:
    text = _trimmed(value)
    if text is None:
        raise WriteRefused("VALIDATION_FAILED", "check needs a spec file")
    path = Path(text)
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        raise WriteRefused(
            "NOT_FOUND", f"check spec {text!r} does not exist", {"spec_file": text}
        ) from None
    except OSError as exc:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"cannot read check spec {text!r}: {exc}",
            {"spec_file": text},
        ) from None
    if size > MAX_SPEC_BYTES:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"the check spec is larger than {MAX_SPEC_BYTES} bytes",
            {"spec_file": text},
        )
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise WriteRefused(
            "NOT_FOUND", f"check spec {text!r} does not exist", {"spec_file": text}
        ) from None
    except OSError as exc:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"cannot read check spec {text!r}: {exc}",
            {"spec_file": text},
        ) from None
    try:
        payload = json.loads(raw, object_pairs_hook=_unique_keys)
    except _DuplicateKey as error:
        raise WriteRefused(
            "VALIDATION_FAILED",
            f"the check spec repeats the key {error.args[0]!r}",
            {"spec_file": text},
        ) from None
    except ValueError:
        raise WriteRefused(
            "VALIDATION_FAILED", "the check spec is not valid JSON", {"spec_file": text}
        ) from None
    if not isinstance(payload, dict):
        raise WriteRefused(
            "VALIDATION_FAILED", "the check spec must be a JSON object", {"spec_file": text}
        )
    return payload


def _spec_quiet(value: Any) -> dict[str, Any] | None:
    text = _trimmed(value)
    if text is None:
        return None
    try:
        raw = Path(text).read_text(encoding="utf-8-sig")
        payload = json.loads(raw)
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for name, value in pairs:
        if name in data:
            raise _DuplicateKey(name)
        data[name] = value
    return data


# ── proof helpers ─────────────────────────────────────────────────────────


def _failure_output(ran: Mapping[str, Any]) -> str | None:
    """The tail of a failed command's output, bounded for the verdict record."""
    parts = [
        str(stream)
        for stream in (ran.get("stdout"), ran.get("stderr"))
        if isinstance(stream, str) and stream.strip()
    ]
    if not parts:
        return None
    return "\n".join(parts)[-VERDICT_OUTPUT_MAX:]


def _exclude_globs(row: Mapping[str, Any]) -> tuple[str, ...]:
    spec = row.get("spec") or {}
    return tuple(str(value) for value in spec.get("exclude") or ())


def _without_excluded(
    paths: Sequence[str], exclude: Sequence[str]
) -> tuple[str, ...]:
    if not exclude or not paths:
        return tuple(paths)
    omitted = set(_match(paths, exclude))
    return tuple(path for path in paths if path not in omitted)


def _match(paths: Iterable[str], globs: Sequence[str]) -> tuple[str, ...]:
    entries = {
        path: IndexEntry(
            path=path,
            oid="",
            mode=0,
            size=0,
            mtime_s=0,
            mtime_ns=0,
            stage=0,
            flags=0,
            unknown=None,
        )
        for path in paths
    }
    return match_inputs(IndexSnapshot(entries, None, 20, None, None, None), globs)


def _status_paths(root: Path) -> tuple[set[str], set[str]]:
    untracked: set[str] = set()
    dirty: set[str] = set()
    for entry in git_runner.status_porcelain(root, root):
        code = entry[:2]
        path = entry[3:] if len(entry) > 3 and entry[2] == " " else entry
        path = path.replace("\\", "/")
        if code == "??":
            untracked.add(path)
        else:
            dirty.add(path)
    return untracked, dirty


def _inputs_reason(
    matched: Sequence[str],
    untracked: Sequence[str],
    uncommitted: Sequence[str],
    globs: Sequence[str],
    exclude: Sequence[str] = (),
) -> str:
    parts: list[str] = []
    if uncommitted:
        parts.append("declared inputs have uncommitted changes: " + ", ".join(uncommitted))
    missing = _without_excluded(_match(untracked, globs), exclude)
    if missing:
        parts.append("declared inputs are untracked: " + ", ".join(missing))
    if not matched and not missing:
        parts.append("no committed file matches the declared inputs " + ", ".join(globs))
    return "; ".join(parts) or "no committed file matches the declared inputs"


def _unavailable_evidence(ctx: Context, record_ids: Sequence[str]) -> list[str]:
    missing: list[str] = []
    for record_id in record_ids:
        row = ctx.index.conn.execute(
            "SELECT 1 FROM docs WHERE primitive = 'record' AND slug = ? AND broken = 0",
            (record_id,),
        ).fetchone()
        if row is None:
            missing.append(record_id)
    return missing


# ── worktree resolution ───────────────────────────────────────────────────


def _canonical_worktree(ctx: Context) -> Path:
    located = worktree_git_dir(ctx.store)
    if located is not None:
        return located[1].resolve()
    return Path(ctx.store).parent.resolve()


def _git_worktree(worktree: Path | None) -> Path | None:
    """The Git worktree root for ``worktree``, or None when it is not one.

    Only a Git worktree can name the blob IDs a verdict is bound to; a plain
    directory still supports checks that need no such proof.
    """
    if worktree is None:
        return None
    located = worktree_git_dir(worktree)
    return None if located is None else located[1].resolve()


def _resolve_worktree(ctx: Context, value: Any) -> Path:
    canonical = _canonical_worktree(ctx)
    text = _trimmed(value)
    if text is None:
        return canonical
    candidate = Path(text)
    if not candidate.is_absolute():
        raise WriteRefused(
            "VALIDATION_FAILED", "worktree must be an absolute path", {"worktree": text}
        )
    resolved = candidate.resolve()
    known = {os.path.normcase(str(canonical))}
    try:
        known.update(os.path.normcase(str(path)) for path in git_runner.worktree_paths(canonical))
    except WriteRefused:
        pass
    if os.path.normcase(str(resolved)) in known:
        return resolved
    raise WriteRefused(
        "VALIDATION_FAILED",
        "worktree must be the project checkout or a git worktree of it",
        {"worktree": text, "canonical": str(canonical)},
    )
