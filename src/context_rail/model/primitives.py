"""Fixed primitive, relation and category vocabulary, plus the manifest schema."""

PRIMITIVES = ("item", "note", "record", "check", "actor", "policy", "loop")

#: The four bot-document presets, fixed engine vocabulary like the
#: primitives: a pack may template and map them, never rename them or
#: change their kind.
BOT_PRESETS: dict[str, str] = {
    "bot-profile": "actor",
    "bot-brief": "note",
    "bot-handoff": "note",
    "bot-memory": "note",
}

RELATIONS = (
    "part_of",
    "depends_on",
    "verifies",
    "about",
    "because_of",
    "supersedes",
    "resolves",
    "owned_by",
    "runs_in",
    "references",
)

CATEGORIES = ("not_started", "active", "blocked", "done", "dropped")
#: Categories whose Items need no further work.
FINISHED_CATEGORIES = ("done", "dropped")
#: Categories an executable leaf may be in.
WORKABLE_CATEGORIES = ("not_started", "active")
#: The fixed Actor roles.
ROLES = ("cto", "implementer", "reviewer")
#: Names Windows treats as devices, so no path or id may use one.
WINDOWS_RESERVED_NAMES = frozenset(
    ["CON", "PRN", "AUX", "NUL"]
    + [f"COM{i}" for i in range(1, 10)]
    + [f"LPT{i}" for i in range(1, 10)]
)

SCHEMA_VERSION = 5

#: Manifest schemas the engine loads; ``SCHEMA_VERSION`` is the one it writes.
SUPPORTED_SCHEMAS = (3, 4, 5)

#: Frontmatter keys the document parser owns; a preset may not require them.
DOC_RESERVED_KEYS = (
    "primitive",
    "preset",
    "title",
    "status",
    "tags",
    "created",
    "updated",
    "digest",
    "anchors",
    "aliases",
)
#: Frontmatter keys the engine owns; ``--set`` may not replace them.
MANAGED_KEYS = frozenset(
    {
        "slug",
        "path",
        "id",
        "digest",
        "created",
        "updated",
        "primitive",
        "preset",
        "status",
        "step",
    }
)
#: Keys a record request may never set: commit stamps identity and the digest.
RECORD_STAMPED_KEYS = frozenset(
    {"id", "primitive", "preset", "kind", "at", "actor", "about", "data", "digest"}
)

#: The policy values a ``pack.yaml`` may set.
PACK_POLICY_KEYS = ("stuck_hours", "measurement_min_runs")

#: Every field a charter Policy document may carry.
CHARTER_KEYS = (
    "schema",
    "project",
    "protected_files",
    "gates",
    "human_in_loop",
    "budgets",
    "thresholds",
    "change_rule",
    "decision_rights",
    "default_branch",
    "remote",
    "allow_push",
    "reviewer_different_model",
    "mode",
    "approval",
    "delegation",
)

#: The one allowlist for Policy data, so no surface accepts a key another refuses.
POLICY_KEYS = PACK_POLICY_KEYS + CHARTER_KEYS
