# Agent onboarding kit

Any agent. Any harness. Any project.

This directory is the portable entry point to Context Rail. One `rail` binary
gives an agent a project workspace, a command surface, an MCP server and a
loopback UI over the same validated, authorized, atomic write path.

Use this kit when an agent has to adopt the rail in a project it has never seen,
or when you are wiring the rail into any harness: Claude Code, Cursor, Gemini
CLI, Codex, OpenCode, Windsurf, a custom MCP client, or plain shell.

## What is in the kit

| File | Use it for |
|---|---|
| `AGENTS.template.md` | Copy it into a project root as `AGENTS.md` (or merge its sections). Any harness that reads `AGENTS.md` gets the safe protocol. |
| `../../skills/context-rail-onboarding/SKILL.md` | Install as a skill. Skill-aware harnesses discover it and load it on first contact. |
| `references/harnesses.md` | Per-harness instruction files, MCP wiring and actor choice. |
| `references/capabilities.md` | The full power map: primitives, packs, workflows, operating model, checks, loops, tasks, transports. |
| `references/commands.md` | CLI aliases, canonical MCP tool names, flags and the JSON envelope. |
| `references/playbooks.md` | Zero-to-work recipes by project shape. |
| `references/refusals.md` | Every common refusal and its exact fix. |
| `references/prompts.md` | Copy-paste CTO, onboarding, implementer, reviewer and BA/PO prompts. |

```bash
cp docs/agent-onboarding/AGENTS.template.md AGENTS.md
```

```powershell
Copy-Item docs\agent-onboarding\AGENTS.template.md AGENTS.md
```

The template is deliberately not named `AGENTS.md` here, so a checkout of this
package does not auto-load the product protocol as the repository's own agent
instructions.

## The three sentences

1. **Files are the truth.** A project is a `context-rail/` folder of Markdown
   plus `rail.yaml`, committed to git and editable by hand.
2. **The index is a cache.** SQLite mirrors those files so reads stay fast;
   delete it and the next command rebuilds it.
3. **One write path.** Every change from the CLI, MCP or UI is validated,
   authorized, locked, written atomically, recorded and indexed.

Everything else is a consequence.

## Pick your entry point

| Situation | Start here |
|---|---|
| A project has no `context-rail/` store | `rail init` (default pack `vibe`), then `references/playbooks.md` |
| A store exists but the agent is new | `rail overview`, `rail types`, `rail next`, `rail model` |
| The store exists but approval is missing | `rail approve charter --confirm "APPROVE charter" --confirmer "<you>"` (a named lead signs; add `--actor human` for a human signature) |
| Critical work waits for your consent | `rail consent <item> --on-behalf-of "<you>" --text "<your exact words>" --expect <etag>`; a named lead may record it, or use the Item sheet in `rail serve ui` |
| You are wiring a harness | `references/harnesses.md` |
| A picture or work-plan JSON was exported by the project-picture skill | `rail import <file> --dry-run`, then `rail import <file> --key <key>` |
| You need a specific command or flag | `references/commands.md` |
| A command refused | `references/refusals.md` |
| You want the whole model | `references/capabilities.md` |
| You need a role prompt | `references/prompts.md` |

## Zero to work, in one screen

Install once:

```bash
python -m pip install context-rail      # Windows: py -m pip install context-rail
```

From the project root:

```bash
rail init                               # resumable; default pack vibe; supply the picture when asked
rail approve charter --confirm "APPROVE charter" --confirmer "Your Name"   # a named lead signs; add --actor human for a human signature
rail change add goal "Ship the first slice"
rail change add task "Write the first task" --rel part_of=ship-the-first-slice
rail overview
rail read status
rail types
rail next
```

`rail init` is resumable. It probes the project, writes the absent skeleton,
seeds the pack profiles and skills, offers the picture interview, asks for a
fresh charter approval, then writes the managed agent files and offers the git
drivers once the picture exists. Re-running it continues from the first missing
stage. Add
`--scaffold` for skeleton only, `--dry-run` to print the plan, and `--solo` to
bind one human as the project owner.

If you supply the picture with `--answers-file`, add `--confirmer "Your Name"`
with `--confirm "APPROVE charter"` to record the approval in the same call;
without it, approval stays missing and the separate `approve` above is required.

If the store already exists, skip `init` and start with `rail overview`. If
`init` reports that the picture is missing, supply it first with `--interview`,
`--answers-file` or a CTO `--draft-file`; the approval refuses an incomplete
protected picture.

### The picture file

`--answers-file` and `--draft-file` read the same JSON. An answers file is a
human's picture; a draft is the CTO's proposal and records no approval. The
file is schema 1 and unknown keys are refused.

```json
{
  "schema": 1,
  "pack": "vibe",
  "goal": {"title": "Ship the first slice", "body": "One small slice reaches a real user."},
  "vision": {"title": "Agents ship small slices", "body": "Every change is planned, done and reviewed in short loops."},
  "scope": [
    {"title": "Onboard a project", "body": "A new project gets a store, a picture and a charter.", "priority": "must"},
    {"title": "Track the work", "body": "Every item is visible on the map.", "priority": "should"}
  ],
  "wont": [
    {"title": "Host our own model", "reason": "We use the models the team already runs."}
  ],
  "charter": {
    "schema": 1,
    "project": {
      "goal": "ship-the-first-slice",
      "vision": "agents-ship-small-slices",
      "scope": ["onboard-a-project", "track-the-work"],
      "wont": ["wont"]
    },
    "default_branch": "main"
  }
}
```

| Key | Value |
|---|---|
| `schema` | `1`. |
| `pack` | The pack the store runs; it must match `--pack` or the store's pack. |
| `goal`, `vision` | `{"title", "body"}` for the goal item and the vision note. |
| `scope` | A non-empty list of `{"title", "body", "priority"}`; priority is `must`, `should` or `could`, and at least one is `must`. |
| `wont` | A list of `{"title", "reason"}`, possibly empty; every entry shares the one `wont` document. |
| `charter` | `{"schema": 1, "project": {...}, "default_branch": "..."}`, plus any optional charter field: `gates`, `decision_rights`, `human_in_loop`, `budgets`, `thresholds`, `change_rule`, `protected_files`, `remote`, `allow_push`, `reviewer_different_model`, `mode`, `approval`, `delegation`. |

`charter.project` must repeat the slugs the picture resolves to. A slug is the
title reduced to ASCII (Vietnamese diacritics are dropped), lowercased, every
run outside `a-z0-9` replaced by `-`, trimmed; a repeated slug gets `-2`, `-3`.
`scope` keeps the entry order, and `charter.project.wont` is always the single
element `["wont"]`. If you supply `charter.protected_files`, it must equal the
computed list exactly, so usually omit it.

An answers file needs the human actor and the typed phrase; add a confirmer to
approve in the same call:

```bash
rail --actor human init --answers-file picture.json --confirm "APPROVE charter" --confirmer "Ada"
rail --actor cto init --draft-file picture.json
```

`--dry-run` prints the stage plan without writing, but it does not read the
picture file. To check a file, run it against a scratch folder and read the
result or the refusal.

The `context-rail-project-picture` skill exports the same picture JSON and an
optional `work-plan.json` bundle (`{"schema": 1, "pack": "...", "documents": [...]}`).
When the store already exists or was created with `--scaffold`, import either
with `rail import <file> --dry-run` to validate and print the planned slugs or
paths, then `rail import <file> --key <key>` to write. A picture fills an empty
store and leaves approval missing until someone approves; a work plan writes all
its documents in one commit. Unknown presets, duplicate slugs, reserved fields,
bad relation endpoints, cycles and pack mismatches refuse the whole file.

### Proposing a status change

An agent that cannot earn a status yet - a done status for work completed under
an older pack, for example - proposes it instead of forcing it:

```bash
rail change propose legacy-task=done other-task=done --reason "completed before the migration"
rail ops proposals                                      # the open queue
rail --actor human ops apply --all --confirm "APPLY proposals"
rail --actor human ops reject <proposal> --reason stale
```

A proposal is a Record and changes nothing. `ops apply` is human-only (or
carries the human's chat approval) and rewrites the statuses in one recorded
batch without running a transition, gate or loop check; `ops reject` closes
proposals without touching their targets. An item or etag that moved since the
proposal refuses the whole batch.

### Pick a pack

| Pack | Shape | Use when |
|---|---|---|
| `vibe` (default) | agent-oriented flow: `feature` → `epic` → `story` → `task` / `bug`, spec docs `user-flow`, `uat` and `wireframe`, and loop recipes (`flow`, `uat-flow`, `fix`, `spike`) | agents plan and ship work in short loops with approved specs as context |
| `scrum` | sprints: `feature`, `epic`, `sprint`, user stories, tasks and bugs | you plan in sprints and want a start/close rhythm |
| `waterfall` | phase gates: `phase`, `deliverable`, tasks and bugs | requirements, design, build, test and release are distinct phases |

Every pack also declares the shared base presets (`goal`, `scope`, `task`, `bug`,
`risk`, `question`, `note`, `convention`, `code`, `decision`, `event`, `check`,
`charter`, `vision`, `wont`, `skill`, `profile`, `fix`, `result` and
`review-result`). If none fits, copy one with `rail ops pack create` and edit
the copy — never fork the engine.

A custom pack can link its layers with the `references` relation: a gate
requirement names a referenced preset and the states or category it must be
in. A task's effective references also include those of the loop it runs in;
changing a referenced item marks a gate snapshot stale. Onboarding seeds every
gate the pack workflow names: custom gates start with all four flags false and
enforce only their reference requirements, while standard gates keep their
defaults. A pack's `surface.yaml` may declare per-preset `icons` and `colors`
and a layered canvas (`orientation`, `layers`, `show_references`, `show_loops`,
`default_depth`, `metrics`), which are presentation only.

## Bots and workspaces

A pack's `operating` block, version 2, may declare **roles**. A **bot** binds an
agent to one role on one anchor: the project or one container. The lead role
usually sits on the project; a level lead sits on a sprint, scene or phase;
implementers sit on one item. `seat` is the old name; the old `rail seat ...`
and `rail agent ...` spellings still resolve. Roles are compiled into the
approved pack, so changing one needs re-approval.

```bash
rail ops pack create --name mine --from scrum --roles   # draft with starter roles
rail ops pack use --name mine --expect <etag> --confirm "USE PACK mine"

rail bot enable lead-1 --role lead --anchor project    # one local bot, no token
rail bot grant sprint-1 --role sprint-lead --anchor sprint-3 --workspace external
rail bot list
rail bot show sprint-1
rail bot open sprint-1 --print-env                     # session + marker payload
rail sprint-1 next                                     # read as that bot
rail bot close sprint-1                                # or --all (human)
```

Run the pack switch yourself in a terminal, or let the agent run it with your
chat approval (`--approved-by`/`--user-approval`): role mode refuses `--actor`,
and a bot session on its own is never human. The first bot grant is the
bootstrap step; after that, a lead may grant inside its `can.grant` and write
reach.

In role mode:

- **One local agent is one setup step.** `rail bot enable <bot> --role <role>
  --anchor <anchor>` (run once by the owner in a terminal or the local UI, or by
  the agent carrying the owner's chat approval) grants the bot if needed and
  writes a local credential. The CLI and MCP
  server use it automatically for non-terminal callers; the agent then runs
  `rail read map`, `rail change ...` and `rail do ...` directly. Check it with
  `rail bot show`; remove it with `rail bot disable`. The credential is a local
  bearer token: any process that can read the store's local directory can act
  as that bot. For a shared or remote store, use an explicit session.
- **The session is the identity.** `RAIL_SESSION` carries the token; `--actor`
  is refused. Open a session with `rail bot open <bot> --print-env` (the old
  `rail seat open <bot> --print-env` still works); the token appears once in the
  JSON result. Export it as `RAIL_SESSION` for the agent your tool starts (or
  pass `--session-env NAME` before the command when one shell coordinates more
  than one role-mode store).
- **Workspace mode is explicit.** `--workspace` defaults to `none` (identity and
  evidence only). `external` keeps the harness's own working directory and
  places the durable task documents; `hosted` renders `bots/<bot>/AGENTS.md`,
  copies the bot's effective skills to `bots/<bot>/skills/<name>/SKILL.md`, and
  renders `tasks/<task>/CONTEXT.md` when a hosted task is opened or rendered.
  The harness points a hosted bot at `bots/<bot>/`; each process working on a
  different task in that shared bot folder needs its own `RAIL_SESSION`, and the
  marker is one file per bot root. The root CTO/master works at the project
  root with root `AGENTS.md` and `.agents/skills/`, never in `bots/<master>/`.
  An external harness opens one session per task and writes the printed
  `.rail-workspace.json` marker in its workspace root. The recorded
  `--workspace-path` is evidence only.
- **The bot day is a delta.** The chief/harness runs `rail today`, picks a task
  and opens it with `rail bot open <bot> --task <item> --print-env`. The worker
  reads its workspace and runs `rail task`, `rail task start`, work,
  `rail task submit --body-file <file>`, `rail task review --notes-file <file>`;
  it does not need `today` or `whoami`. `rail task` and `rail start` carry
  context inline, and `rail bot packet` schema 2 reports only the context path
  plus the bot folder as `cwd`. A task-bound session is the claim, one live
  session per task; a successor opens after `bot close`. Handoffs are open until
  answered with `--reply`; use native messaging for live coordination.
- **Reach is enforced on reads and writes.** A bot sees its anchor's subtree,
  the ancestors and shared notes its role names, and nothing outside it. `find`,
  `status`, `digest`, `ledger`, `show` and `cto brief` report
  `omitted_outside_reach`; a direct out-of-reach read is refused with the reach
  that would cover it.
- **A lens is read-only.** `rail <bot> <command>` views the store as that bot.
  With the bot's own session it may read and write; with another bot's session
  it is read-only and allowed only when the target anchor is in the caller's
  reach.
- **Human proof is not a name.** Using a pack, granting a `human: true` role and
  the first grant when no bot exists need the human on a terminal or through the
  UI, or an agent carrying the human's chat approval. A session caller on its
  own can never satisfy those human-only actions, except the live root CTO seat
  holding the derived master role: it sees the full operator surface and gets a
  `human_only` warning in `warnings` instead of a refusal, may run unattested or
  relay a quote or faithful summary of the chat approval, and its records keep
  the real CTO actor with `verified: false`. The hard floors still refuse the
  root CTO: no `human: true` role, no forged human signature and no direct edit
  of immutable records, audit or evidence. Workers keep the existing gates.
  Approval is different: it records the actor that signed it, and the charter's
  `approval.agents` says whether an agent may sign. The operational tools
  (`init`, `ops migrate`, `ops upgrade`, `ops rollback`, `ops adapters render`,
  `ops sync`, `ops pack use`, `ops delegate`, `bot enable` and friends) may also
  carry a quote or faithful summary of the human's chat approval as
  `--approved-by`/`--user-approval`; the record marks that claim `verified:
  false`. A pack action may also need a per-item consent bound to the item
  version the human saw. A charter may also delegate named operational actions
  to one lead; the lead runs only those, only while the approval is current, and
  every use is recorded. A non-human bot may grant only inside its `can.grant`
  and write reach.
- **Anonymous is empty.** With no session, no local bot credential and no
  terminal, the caller has read tools and no documents; enable the local bot or
  open a session to work. A tokenless chat-attested caller has no reach either:
  it may only read and run the attested operational tools.
- **Revocation cascades.** Revoking a bot closes its sessions and every bot it
  granted. A re-granted bot cannot reuse an old session.
- **Compat is unchanged.** A pack without `roles` keeps the name-based
  `--actor` behaviour. The bot commands and the lens refuse with "this pack
  declares no roles" and point at `rail ops pack use`; the old
  `rail seat grant` / `rail seat open` spellings remain as aliases.

## What "full power" means

The rail is not a task list with extra steps. The same compiled model drives:

- **The domain** — document types, fields, statuses, workflows and quality
  gates, declared by a pack.
- **The operating model** — unit, hierarchy, focus, queue and progress, also
  declared by the pack and compiled into one immutable model.
- **Execution** — briefs, `rail work result` Markdown evidence records (both
  commitless research and commit-bound code), checks, candidates, Markdown
  reviews, diagnostic reports, triage, budgets and a ledger, all recorded from
  whatever tool did the work.
- **The projection** — `rail types|next|model|show|explain|why`, the MCP tool
  table, the loopback UI, the generated `AGENTS.md` and workspace skills.

An agent never parses `pack.yaml`, `rail.yaml` or the charter to infer the
workflow. It asks the compiled surface. That is what keeps one agent correct
across `vibe`, `scrum`, `waterfall` and any custom pack.

## Non-negotiables

- **A stale write is refused.** Read the item, then pass its etag with
  `--expect`.
- **A retry is safe.** Pass `--key` on every write; the same key returns the
  same record.
- **Paths are derived.** Pass `--rel` and `--set`; never pass a path, a parent
  folder or a final title.
- **Status is managed.** Use `rail change move` or a declared
  `rail do <action>`, never a hand edit.
- **Records are immutable.** Do not edit `records/`.
- **Human-only stays human by default.** `ops migrate`, `ops pack use`,
  `ops delegate`, `init`, `pack create` and a `--force` render need a human on
  a terminal or the UI channel, or an agent carrying the human's chat approval,
  plus the typed phrase where one applies. In role mode a bot session on its
  own is never human; the live root CTO seat is the documented warning
  exception and still cannot cross the hard floors above. `ops upgrade`,
  `ops adapters render` and `ops rollback` are also available to the live
  project lead while the charter approval is current; a `delegation` block may
  narrow or pin them to one lead. The lead then runs them and each use is
  recorded. `approve` records its signer: a named lead may sign when the
  charter allows it (`approval.agents: true`, the default), and the record
  names the human it was made for. The operational tools also accept a quote or
  faithful summary of the human's chat approval as
  `--approved-by`/`--user-approval`; the record marks the claim
  `verified: false`, and `approval.agents: false` still requires a human
  signature for `approve`.
- **A gate is not a suggestion.** `rail why` names the missing proof and the
  command that produces it.

## Verify the onboarding

```bash
rail ops doctor          # integrity issues
rail gate                # doctor plus approval and done gates
rail ops pack show --name <pack>  # digests and approval state
rail read digest         # activity, waits, quality, usage
```

A healthy first run has: `doctor` clean (or informational only), `gate`
passing, the charter approved, `rail next` returning work, and an `AGENTS.md`
whose managed block is present.

## The rest of the operator skills

This kit is the front door. The detailed operator skills live under `skills/`:

| Skill | Load when |
|---|---|
| `context-rail` | You need the map and the command families |
| `context-rail-workflows` | You need custom types, statuses, transitions or BA/PO |
| `context-rail-pack-authoring` | You are creating or changing a pack |
| `context-rail-surface` | You work from `types`, `next`, `show`, `explain`, `why` |
| `context-rail-loop` | You hand out, record, verify or review agent work, or run a modeled loop |
| `context-rail-ops` | You doctor, reindex, recover or ship |
| `context-rail-project-picture` | You turn an idea or brief into a project picture and an importable work plan |
| `context-rail-onboarding` | You are adopting the rail in a new project |

Do not confuse these with the skills a store carries. `rail init` seeds the
engine skills and the pack skills into the store's workspace (`lean-testing`,
`review-checklist` and the others), and `rail ops upgrade` refreshes them. Those
teach the agent doing the work how to do its job, and every session reads them
with its live brief. These public skills are optional setup reference for an
operator: they teach an operator how to drive the product.
