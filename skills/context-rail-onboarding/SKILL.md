---
name: context-rail-onboarding
description: 'Adopt Context Rail in any project, with any agent harness: probe, install, init, approve, seed first work, verify and hand off. Load when a project has no context-rail/ store, when asked to set up or onboard Context Rail, or when an agent needs a safe zero-to-work path.'
---

# Context Rail — onboarding any project

This skill is the adoption path. It assumes no prior rail knowledge and no
specific harness. The product itself is one binary, one JSON envelope and one
write path; everything below is a sequence of reads and gated writes.

## First, probe — change nothing

```powershell
rail --help                             # is the tool installed and what is the surface?
rail --store <project>/context-rail read status   # is there a store?
rail ops pack list                      # which pack is active?
rail ops doctor                         # is the store healthy?
```

If `rail` is missing:

```powershell
py -m pip install context-rail          # Windows
python -m pip install context-rail      # macOS / Linux
```

Then use one of three entry points:

| What you found | Do |
|---|---|
| No store | `rail init` (default pack `vibe`; pass `--pack scrum` or `--pack waterfall` to choose) |
| A store, no approval | `rail --actor human approve charter --confirm "APPROVE charter" --confirmer "<you>"` |
| A store, approved | `rail overview`, then `rail types` and `rail next` |
| A store you do not understand | `rail model`, `rail types`, `rail ops pack show --name <pack>` |

Bare `rail` prints a one-value JSON envelope pointing at `rail init`; it does not
create anything.

## The onboarding pipeline

Bare `rail init` is a resumable reconcile, not a one-shot scaffold. It probes,
then runs the stages that are missing:

| Stage | Writes | Resume behavior |
|---|---|---|
| Skeleton | `rail.yaml`, `.gitignore`, pinned folders | kept if present |
| Workspace | the pack's profiles and skills | absent-only |
| Picture | goal, vision, scope, Won't, `charter.md` | skipped when present |
| Approval | an approval record with protected-file hashes and its signer | fresh phrase; a named lead may sign unless the charter sets `approval.agents: false` |
| Agent files | `AGENTS.md` (an index of the store's skills and a "Start here" pointer) and `.agents/skills/<name>/SKILL.md` | runs after the picture exists; regenerated when a skill changes |
| Git drivers | `.gitattributes` and clone-local merge drivers | offered only in a git checkout |

```powershell
rail init                               # full pipeline, default pack vibe
rail init --pack scrum                  # the same pipeline on another built-in pack
rail init --dry-run                     # print the stage plan, write nothing
rail init --scaffold                    # skeleton only, for scripts
rail init --solo --interview            # one human owns the project
```

Useful flags: `--dir DIR`, `--root NAME`, `--no-approve`, `--no-git-drivers`,
`--harness agents|claude|cursor|gemini`, `--key KEY`. `--solo` with a picture
source writes a charter whose `mode: solo` binds one human as the project owner:
the approval gates are skipped, but the workflow quality gates (checks and
review) still apply.

Re-running the same command continues from the first missing stage. A stage
reports `written`, `unchanged`, `skipped` or `refused`; a refusal writes nothing
and prints the reason.

## The picture and the approval

The picture is the project's protected meaning: why it exists, what is in scope,
what is explicitly out, and the charter that sets gates, rights and budgets.
Three ways to supply it:

```powershell
rail --actor human init --interview                                  # terminal only
rail --actor human init --answers-file answers.json --confirm "APPROVE charter" --confirmer "Ada"
rail --actor cto init --draft-file draft.json                        # propose only
```

Both files share one JSON shape (schema 1): `goal`/`vision` are
`{title, body}`, `scope` is `[{title, body, priority}]` with at least one
`must`, `wont` is `[{title, reason}]`, `pack` must match the active pack, and
`charter` needs `project` and `default_branch`. `charter.project` repeats the
slugs of the titles (ASCII, lowercase, hyphenated; `wont` is always
`["wont"]`). Unknown keys are refused, and `--dry-run` plans the stages without
reading the file.

An answers-file init runs the full onboarding pipeline: it writes the picture
and workspace, renders the selected agent harnesses, installs the git drivers,
and reports every stage plus the next steps. `--confirmer` with the confirm
phrase records the charter approval in the same call; without it, approval stays
missing and the separate approval below is required.

A draft records no approval. The interview records no approval either: the
approval is a separate decision with its own fresh phrase. (An answers-file init
records it in the same call only when you pass `--confirmer`.) A named lead may
sign when the charter allows it (`approval.agents: true`, the default); a charter
that sets `approval.agents: false` accepts only a human signature. To require
that, a human sets `approval: {agents: false}` in the frontmatter of
`charter.md` (a protected edit) before approving.

The `context-rail-project-picture` skill exports the same picture JSON plus an
optional `work-plan.json` bundle. When a store already exists or was scaffolded,
import them without hand-writing each command:

```powershell
rail import picture.draft.json --dry-run      # validate and print the planned slugs
rail import picture.draft.json --key <key>    # write the picture; approval stays missing
rail import work-plan.json --dry-run          # validate and print the planned paths
rail import work-plan.json --key <key>        # write every document in one commit
```

A work plan names the active `pack` and a list of `documents` with `ref`,
`preset`, `title` and optional `body`, `fields`, `tags`, `relations`. Import
refuses the whole file on unknown presets, duplicate slugs, reserved fields, bad
relation endpoints, cycles or pack mismatches; fix `error.details` and retry
with a fresh key.

An agent that cannot earn a status yet - a done status for work completed under
an older pack - proposes it instead of forcing it:

```powershell
rail change propose legacy-task=done --reason "completed before the migration"
rail ops proposals
rail --actor human ops apply --all --confirm "APPLY proposals"
```

A proposal is a Record and changes nothing. `ops apply` rewrites the statuses in
one recorded batch, running no workflow transition, gate or loop check;
`ops reject` closes proposals without touching their targets, and a stale item
or etag refuses the whole batch.

```powershell
rail approve charter --confirm "APPROVE charter" --confirmer "Ada"   # agent signs, names the human
rail --actor human approve charter --confirm "APPROVE charter" --confirmer "Ada"
```

The charter binds the protected files' hashes. Editing them later reports
`approval_mismatch`; inspect the new state and reapprove deliberately.

If you only need a working store for a script or a quick tour, `--scaffold` is
the old behavior. It is not a complete onboarding: it writes no profiles, no
skills, no picture and no agent files. With an external `--code-graph` it only
probes readiness; run `rail ops codegraph setup` to build the first snapshot.

## Seed the first work

Agents never pass a path or a parent folder. They pass a relation and fields;
the resolver derives the path from the work graph.

```powershell
rail change add goal "Ship the first slice"
rail change add task "Write the first task" --rel part_of=ship-the-first-slice
rail change add task "Review the first task" --rel part_of=ship-the-first-slice --tag review
rail read status
rail overview
```

On a role-mode store, run `rail bot show` first (the old `rail agent show`
still works). If it is enabled, these commands run as the local bot with no
token. If it is disabled, ask the owner in chat once, then run `rail bot enable
<bot> --role <role> --anchor <anchor> --approved-by "<owner>" --user-approval
"<their exact words>"` yourself (the owner may instead run it in a terminal or
the local UI), then continue.

Read the compiled surface, never `pack.yaml`:

```powershell
rail types                  # what kinds of work exist, their workflows and use lines
rail next                   # the operating queue, or one bot's card
rail read show <slug>       # the item, its workflow and its proof
rail why <slug>             # the missing proof and the command that produces it
rail explain <name>         # one preset, workflow or action in full
rail model                  # unit, hierarchy, focus, queue, progress, digests
```

## Make the harness agent-ready

The pipeline already renders the managed agent files. Re-run the renderer when
a workspace skill changes:

```powershell
rail ops adapters render                              # AGENTS.md + .agents/skills/ (skills index, no bodies)
rail ops adapters render --harness claude --harness cursor --harness gemini
rail ops adapters render --dry-run
```

The generated `AGENTS.md` is a managed block: prose outside the markers is
preserved, and a hand-edited owned block refuses until a human runs
`--force --confirm "FORCE ADAPTERS adapters"`. The same render writes
`CLAUDE.md`, `.cursor/rules/context-rail.mdc`, `GEMINI.md` and the Claude role
files for the requested harnesses.

For any harness that does not read those files, copy
`docs/agent-onboarding/AGENTS.template.md` into the project root as `AGENTS.md`,
or paste `docs/agent-onboarding/references/prompts.md` into the session. The
transport is the same: `rail serve mcp` for MCP (a role-mode store uses the
local agent credential; a name-based store may pass `--actor cto`), or the CLI.

## Prove the onboarding worked

```powershell
rail ops doctor                 # integrity: clean or informational only
rail gate                       # doctor + approval + open done gates
rail ops pack show --name <pack>  # operating model, digests, approval state
rail read status                # counts, executable items, blockers, focus
rail read digest                # activity, waits, quality, usage
```

The store is ready when:

- `rail.yaml` names the intended pack and the folder layout resolves;
- `doctor` has no error-severity issue;
- the charter is approved and `gate` passes;
- `rail next` returns at least one executable item, or explains why none is;
- `AGENTS.md` has exactly one managed block, or the harness was wired another
  way.

## Hand off to the right skill

| You need | Load |
|---|---|
| The map and command families | `context-rail` |
| Custom types, statuses, transitions, BA/PO | `context-rail-workflows` |
| Create or change a pack | `context-rail-pack-authoring` |
| Work from `types`, `next`, `show`, `explain`, `why` | `context-rail-surface` |
| Brief, record candidates, verify, review, report; run a modeled loop | `context-rail-loop` |
| Doctor, reindex, recovery, budgets, cost and steering | `context-rail-ops` |
| Shape an idea or brief into a project picture and an importable work plan | `context-rail-project-picture` |

## Onboarding an existing project (no picture rewrite)

If the project already has a store and an approved picture, do not run `init`
again. Do this instead:

1. `rail overview` and `rail read status` — what is executable and what waits.
2. `rail model`, `rail types`, `rail ops pack show --name <pack>` — the operating model
   and approval state.
3. `rail ops doctor` — placement, metadata and index integrity.
4. `rail ops upgrade` — adopt missing result templates/placements and update
   unedited workspace files while preserving historical done items and custom
   guidance. The charter may delegate this to your lead bot, or you may carry
   the human's exact chat words with `--approved-by <human> --user-approval
   "<their words>"`. Otherwise the human runs it: in a name-mode store `rail
   --actor human ops upgrade --confirm "UPGRADE store"`; in a role-mode store
   `rail ops upgrade --confirm "UPGRADE store"` in a terminal or the local UI,
   with no `--actor` (a role-mode store acts by bot). Run `approve` when
   prompted, with the same chat-evidence flags when the agent records it.
5. `rail ops adapters render` — refresh the agent files if a skill moved.
6. `rail next` — take work, or `rail why <slug>` — explain the block.

## Onboarding a project with no code

The rail does not require a codebase. Use it for docs, research, operations or a
content pipeline:

```powershell
rail init
rail change add goal "Publish the handbook"
rail change add backlog "Product backlog"
rail change add story "Draft chapter one" --rel part_of=product-backlog
rail change add note "Audience notes" --rel part_of=publish-the-handbook
```

`vibe` (default) flows `feature → epic → story → task`, carries approved
`user-flow`/`uat`/`wireframe` specs into role briefs, and runs loops through
compiled recipes; `scrum` plans work in sprints with user stories; `waterfall`
runs ordered phases with deliverables. If none fits, copy a pack and edit it -
never fork the engine.

## Refusals during onboarding

| Message | Fix |
|---|---|
| `NOT_FOUND: no store found` | `rail init`, or put `--store` before the command |
| `CONFLICT: a store already exists here` | You used `--scaffold` on an existing store; run bare `rail init` to resume instead |
| The charter is not approved | `rail --actor human approve charter --confirm "APPROVE charter" --confirmer "<you>"` |
| `approval_mismatch` after a pack upgrade | `rail ops pack show --name <pack>`, then reapprove `pack:<pack>` and the charter |
| `NO_FOCUS` on `add` | The pack needs a parent: start the container or pass `--rel part_of=<container>` |
| `AMBIGUOUS_FOCUS` | Two containers match: pass `--into <id>` from the candidates |
| `VALIDATION_FAILED: unrecognized arguments` | Global options belong before the command; `add` is positional |
| A check is `stale` | `rail check run <target>` again |
| `agents` stage is `skipped (picture_deferred)` | Supply the picture, then re-run `rail init`; agent files need the picture to exist |
| `doctor` reports an interrupted write | `rail ops repair`, then `rail ops reindex` |
| Two agents write at once | Both are safe: every write is an etag-checked commit; the loser re-reads and retries |

## What not to do

- Do not lower a gate, sign an approval the human did not make, or switch packs
  to make a refusal disappear.
- Do not pass a path, a parent folder or a final title to `change add`.
- Do not edit `records/`; they are history.
- Do not hand-edit the SQLite index or delete the store to fix a view.
- Do not copy `pack.yaml` into a prompt to "understand the project"; read
  `rail model`, `rail types` and `rail explain`.
- Do not create a second store for a team that needs a different workflow; one
  active pack per store, or a superset pack.

## The one-screen checklist

```text
[ ] rail installed and on PATH
[ ] rail init run without refusal
[ ] picture present, charter approved by a named human
[ ] rail.yaml pack and placement resolve
[ ] profiles and skills seeded
[ ] AGENTS.md / harness files rendered
[ ] rail ops doctor clean
[ ] rail gate passes
[ ] rail next returns work, or explains why it does not
[ ] the next operator skill is named
```
