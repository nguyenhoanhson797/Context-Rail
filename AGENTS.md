# Context Rail

Context Rail is an agentic project workspace and the context for agents: a
file-backed store, a workflow with gates, and role-scoped views. It never
launches an agent. Any coding tool (Claude Code, Codex, opencode, Droid, Cursor,
Gemini CLI) does the work in its own way with its own sub-agents and records the
result in the store. A human is accountable for the boundary, the quality bar
and irreversible actions; an approval records who signed it and the human it
names. A charter may delegate named operational actions to one lead: the engine
runs only those actions, records every use, and keeps creating or replacing the
boundary itself human-only. This repository is a clean rebuild. The legacy v1/v2
code lives in the private sibling `context-rail-link` repository and is frozen;
nothing here needs it.

## Source of truth

These records are working material: they stay on disk, untracked, and are never
published.

- Project intelligence roadmap (stage order and gates): `docs/superpowers/plans/2026-12-08-project-intelligence-roadmap.md`
- Agent experience design (active next move, Stage A): `docs/superpowers/specs/2026-12-08-agent-experience-design.md`
- Agent experience plan (active next move, Stage A): `docs/superpowers/plans/2026-12-08-agent-experience.md`
- Code-anchored context design (Stage B): `docs/superpowers/specs/2026-12-08-code-anchored-context-design.md`
- Code-anchored context plan (Stage B): `docs/superpowers/plans/2026-12-08-code-anchored-context.md`
- Execute loops design (complete): `docs/superpowers/specs/2026-12-02-execute-loops-design.md`
- Execute loops plan (complete): `docs/superpowers/plans/2026-12-02-execute-loops.md`
- Bot workspaces design (complete): `docs/superpowers/specs/2026-12-02-bot-workspaces-design.md`
- Bot workspaces plan (complete): `docs/superpowers/plans/2026-12-02-bot-workspaces.md`
- Project map design (complete): `docs/superpowers/specs/2026-11-26-project-map-design.md`
- Project map plan (complete): `docs/superpowers/plans/2026-11-26-project-map.md`
- Chat-attested operations design: `docs/superpowers/specs/2026-11-26-chat-attested-operations.md`
- Agent-signed approval design: `docs/superpowers/specs/2026-11-17-agent-signed-approval.md`
- Runtime-neutral engine design: `docs/superpowers/specs/2026-11-12-runtime-neutral-engine-design.md`
- Runtime-neutral engine plan: `docs/superpowers/plans/2026-11-12-runtime-neutral-engine.md`
- Design: `docs/superpowers/specs/2026-10-28-context-rail-v3-design.md`
- Operating-model design (v5): `docs/superpowers/specs/2026-11-04-v5-operating-model.md`
- Operating-model plan (v5): `docs/superpowers/plans/2026-11-04-v5-operating-model.md`
- Operating-model architecture: `library/arch-operating-model.md`
- Stage 3 plan (complete): `docs/superpowers/plans/2026-10-28-v3-stage-3.md`
- Stage 3 architecture: `library/arch-stage-3.md`
- Command surface (implemented): `docs/superpowers/specs/2026-11-02-command-surface-consolidation.md`
- Stage 2 plan (complete): `docs/superpowers/plans/2026-10-28-v3-stage-2.md`
- Stage 2 architecture: `library/arch-stage-2.md`
- Stage 1b plan (complete): `docs/superpowers/plans/2026-10-28-v3-stage-1b-cto-slice.md`
- Stage 1a plan (complete): `docs/superpowers/plans/2026-10-28-v3-stage-1a-engine-core.md`
- Stage 1a amendments: `docs/superpowers/plans/2026-10-28-v3-stage-1a-amendments.md`, which
  win over the Stage 1a plan where they differ.
- Stage 1b amendments: `docs/superpowers/plans/2026-10-29-v3-stage-1b-amendments.md`, which
  win over the Stage 1b plan where they differ.

Work the plan task by task, in order. If the plan and the code disagree, or a
step cannot be done as written, stop and report it rather than improvising a
different design. Stage 3 completes the planned product; a Stage 4 does not
exist, so new work starts from a new design rather than a new stage plan.

## Environment (Windows, PowerShell)

- Use `py`, not `python`.
- Install: `py -m pip install -e .[test]`
- Functional test lane (the CI "Default lane"):
  `py -m pytest -q -m "not slow and not perf"`. Do not use bare
  `py -m pytest -q` as the functional lane: it excludes only `slow`, so it also
  collects `perf` tests whose tight speed budgets fail under the full suite.
- Serial perf lane: `py -m pytest -q -m "perf and not slow" -p no:xdist`
  (one process, comparable readings). Slow lane: `py -m pytest -q -m slow -p no:xdist`.
  The milestone gate runs functional then serial perf; see `.github/workflows/ci.yml`.
- Profile a slow command: `py -m cProfile -s cumtime -m context_rail <command>`

## Legacy reference code

`docs/reference/legacy/` (local only, never published) holds read-only copies of
the v2 modules the plan reuses (see its README for which task uses what). Copy
what a task names into `src/context_rail/` and adapt it there. Never import from
`docs/`, never edit the copies, and never modify the `context-rail-link`
repository.

## Engine rules (from the design; do not break them)

- The engine never launches an agent and never runs git writes for agent work.
  Agents reach it through `rail work brief|candidate|result|review|report` and
  `rail task ...`; the old `rail loop ...` spellings still resolve. Only the
  master or the human runs the loop lifecycle (`rail loop
  new|start|advance|done|drop`); no engine code names a coding tool, a model or a
  runner.
- Files are the truth. The SQLite index is a rebuildable cache under the
  worktree's git dir (or `<store>/.rail-local/` outside git), never in the repo
  tree.
- Every store change goes through `context_rail.store.write.commit`. Nothing
  else writes store files.
- A role-mode store may bind one local agent bot with `rail bot enable` (the old
  `rail agent enable` spelling still resolves). The CLI and MCP server use that
  local credential for non-terminal callers when no explicit session is set. It
  is local bearer proof, not a human signature; the raw token lives only under
  the store's local directory and `bot disable` removes it.
- Reads never run store commands and never hash source trees. The CLI transport
  may start the store's background daemon.
- `context_rail.kernel` is pure: no file, git, process or index access, and no
  imports from `store/`, `runner/` or `gateway/`.
- Fail closed: an unknown manifest schema, pack version, key or policy field is
  refused, never guessed.
- Primitive, relation and category names are fixed (see the plan's Global
  Constraints): seven primitives (`item`, `note`, `record`, `check`, `actor`,
  `policy`, `loop`) and ten relations (`part_of`, `depends_on`, `verifies`,
  `about`, `because_of`, `supersedes`, `resolves`, `owned_by`, `runs_in`,
  `references`). The
  four bot-document presets (`bot-profile`, `bot-brief`, `bot-handoff`,
  `bot-memory`) are fixed engine vocabulary too: a pack may template and map
  them, never rename them. Engine logic never branches on tag names.
- Paths are derived: `rail.yaml` plus the work graph decides where a document or
  record lives. No caller supplies a path, a parent folder or a final title, and
  nothing but the resolver renders one.
- A pack is one project type with many named workflows; `statuses` is pack-wide
  and a preset selects exactly one workflow. Transitions and execution flags are
  read through the workflow, never the pack. A pack v3 also names a recipe
  catalog; a loop is the only interpreter boundary between a task set and its
  recipe.
- Pack version 2 may declare `operating`: unit, hierarchy, focus, queue, progress
  and execution relevance. Pack version 3 may declare `operating` version 3,
  which also names loop workflows and the recipe catalog. It is semantic and
  approved; version 1 packs load with the neutral model and may not declare it.
- A live loop gates execution: an executable leaf starts only inside exactly one
  live loop, and candidate, result and review evidence must match the loop's
  current step. The engine resolves the step through the compiled recipe, never
  by parsing a recipe or branching on its name.
- `surface.yaml` is presentation only and is not part of the approval. It cannot
  introduce a preset, workflow, status or action. Screens may pin one `preset`
  (or `presets`) and a `group_by` on the declared kinds (`summary`, `board`,
  `plan`, `timeline`, `workflow`, `execution`, `explorer`, `queue`, `catalog`,
  `records`, `pack`, `canvas`); all are checked against the pack, and an unknown
  kind, reference or field is refused. A `canvas` screen needs a pack that
  declares a loop preset. A label or card change changes
  the presentation digest; an operating, transition, preset or placement change
  changes the semantic digest and needs reapproval.
- The compiler is the only interpreter. Commands, agents and the UI read the
  compiled model (`model`, `types`, `next`, `show`, `explain`, `why`) and never
  parse `operating` or `surface.yaml` themselves.
- Focus lives in the container's own status. Ambiguity is refused with its
  candidates; `--into` and `--all` are the explicit escapes, and neither
  bypasses a gate, a claim or actor permissions.
- Queue eligibility is workflow transitions (default) or declared actor actions
  (`require: action`). Completion counts declared `done`-category states;
  execution progress comes from execution records only and is never merged.
- No engine logic branches on a pack name, a pack-defined preset or a tag name,
  and no React module may branch on a pack name.
- Quality belongs to the workflow: a status may name a charter gate and the
  checks it selects. The engine never branches on a gate name.
- An approved charter authorizes its live project-anchored lead to run the fixed
  operational action ids. A `delegation` block may pin that to one named lead or
  narrow it to a subset; it never changes `decision_rights` or `human_in_loop`,
  and it is dormant while the charter approval is stale. Every delegated use
  writes a `delegation.used` record naming the delegate and the human. The
  operational tools a human otherwise runs on a terminal — `init`, `migrate`,
  `upgrade`, `rollback`, `ops adapters render` (including `--force`/`--hooks`),
  `sync`, `sync driver`, `measure fix`, `ops codegraph setup|refresh|adopt`,
  `pack create`, `ops pack use`, `ops delegate`, `bot enable|disable|grant|
  render|close` (including the first grant and a `--force` render) — also accept
  the human's approval from chat as a quote or faithful summary
  (`--approved-by`, `--user-approval`); the record marks the claim unverified.
  The live seat holding the pack's derived master role is the root CTO: it sees
  the full operator surface and runs human-only operations with a `human_only`
  warning instead of a refusal, while records keep the real CTO actor and an
  unverified chat attestation when the human's approval is relayed. For every
  other caller without those words or a delegation they stay human-only, and
  `approval.agents: false` still requires a human signature for non-root
  `approve`. The hard floor does not bend for the root CTO: granting or holding
  a `human: true` role, forging a human signature, and editing immutable
  records, audit or evidence directly are refused. The kernel's human-only
  decision floor (`decision_rights`, `human_in_loop`) is unchanged: attestation
  carries operational commands, never new decisions.
- Agents read the compiled surface (`model`, `types`, `next`, `show`, `explain`,
  `why`),
  never `pack.yaml`. Pack actions are declarative and run as the caller through
  the gateway; no agent-defined executable tools.
- `cli.py` imports only stdlib modules and `gateway.tools` at import time; every
  heavier import is lazy.
- The speed budgets and safety assertions in the plan are fixed. Fix the code,
  never the budget or the assertion.

## Working rules

- Lean testing: choose the smallest sufficient check; prefer existing tests and
  checks; add a permanent test only when it guards a named failure and asserts an
  externally required property; when a new test is warranted, see it fail first.
- Do not default to TDD. Write the test first only for a named failure or a
  contract the change can break. A refactor, a rename, a doc edit, a config
  change or a new screen earns no test by itself; the existing suite is the
  check unless the change adds a branch that can fail.
- Weight tests by logic, not by file count. A parser, resolver, gate, lifecycle,
  rights or placement module earns a table of cases. A thin handler, formatter,
  adapter or pass-through wrapper does not: one happy path and one refusal are
  enough. Never write a test whose only assertion is that a call returned `ok`,
  and never assert a value that is always true (`>= 0`, `!= None`).
- Do not build a whole store fixture to test one function. Ask what the smallest
  store is that reaches the branch, and reuse a cached template when a full
  picture is genuinely needed; a test that spends seconds on setup for a
  one-line assertion is a design defect, not coverage.
- UI work is verified by hand. Run the app, open the changed screen and click
  through its states: default, empty, loading, error, long content, narrow
  width and keyboard navigation. A test over a rendered string or a snapshot
  never replaces that; report what you actually saw before calling UI work done.
- One commit per plan task, Conventional Commits style with the area as scope,
  e.g. `feat(store): ...`, `test: ...`, `docs: ...`.
- Type hints on public functions; no bare `except`.
- Comments only for a reason the code cannot show (a hidden constraint, a
  workaround, a surprising invariant). Do not narrate the code or mention the
  task or plan in comments.
- Shared test fixtures and helpers are defined once, as listed in plan Task 1;
  reuse them instead of writing local variants.
- A new operating or presentation refusal gets a negative test: unknown key,
  preset, workflow, state, category, field, screen kind or action, an ambiguous
  or missing focus, an invalid completion rule, and an invalid surface.
- Every doctor code is in `SEVERITIES`; an invalid pack is a `pack validate`
  error, never a doctor cascade.
- Docs and skills tests cover the public files only; `docs/superpowers/` stays
  local working material.
