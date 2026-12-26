---
name: context-rail
description: 'Context Rail in one page: the store/index model, quick start, command families and which follow-up skill to load for workflows, the agent loop or operations. Load this first when a project has a context-rail/ store or when asked what the rail can do.'
---

# Context Rail — start here

Three sentences explain most of the product:

1. **Files are the truth.** A project is a `context-rail/` folder of Markdown
   documents plus `rail.yaml`, committed to git and editable by hand.
2. **The index is a cache.** SQLite mirrors those files so the views are fast
   at ten thousand documents; delete it and the next command rebuilds it.
3. **One write path.** Every change — CLI, MCP or web UI — is validated,
   authorized, locked, written atomically, recorded and indexed. Nothing else
   mutates the store.

## The map

```text
CLI / MCP / UI
      ↓
  Gateway  (validate → authorize → one JSON Result)
      ↓
  Kernel (pure rules)        Recipes (brief, status, digest)
      ↓                            ↓
  Write pipeline            Query layer (SQL only)
      ↓                            ↓
  files (truth)             SQLite index (cache)      Checks (cmd checks, git reads)
```

Fixed vocabulary: **7 primitives** (`item`, `note`, `record`, `check`,
`actor`, `policy`, `loop`), **10 relations** (`part_of`, `depends_on`,
`verifies`, `about`, `because_of`, `supersedes`, `resolves`, `owned_by`,
`runs_in`, `references`), **5 categories** (`not_started`, `active`, `blocked`,
`done`, `dropped`). Packs translate their own words into these; the engine never
reads a status name or a tag.

## 60-second start (verified)

```powershell
rail init --scaffold                   # skeleton only for this quick tour (default pack vibe)
rail change add goal "Ship the first slice"
rail change add task "Write the first task" --rel part_of=ship-the-first-slice
rail read status                       # executable: write-the-first-task
rail overview                          # the CTO's bounded starting page
```

Drop `--scaffold` to run the resumable onboarding pipeline instead: it offers
the picture, approval, agent files and optional git drivers.

Global options go **before** the command (`rail --store path read status`).
`change add` takes positional arguments: `rail change add <preset> "<title>"`.
Exit codes: `0` success, `1` refusal, `2` infrastructure failure.

## The daily loop for an agent

Four steps, in this order, every session:

1. `rail start`: who you are, your task and the head of its brief, anything
   unrecorded, and the next command. A response about an item carries
   `next_step: {command, why}`; run it.
2. Work in your own tool and commit.
3. `rail task submit --commit <sha> --body-file <md>` records the candidate and
   the result together (`--body-file -` reads stdin); a reviewer runs
   `rail task review --verdict approve|reject --notes-file <md>`.
4. `rail pending` before you stop: it lists unrecorded work and the command for
   each piece.

On a refusal, run the `command` it names. `rail serve mcp` lists the agent tools
for a bot and the lead tools for anyone else; `--surface full` lists all (the legacy `--audience` alias maps to the same value), and an
unlisted tool stays callable. A human can install session hooks that run steps 1
and 4 with `rail ops adapters render --hooks` (human-only or attested, once).
A lead delegates a task to a native sub-agent with the read-only `rail bot
packet <bot> --task <item>`: eligible booleans, workspace root and marker path,
visible tools, path-only skill/brief/memory/handoff pointers, and the open and
completion commands, with no token or document bodies. `rail ops adapters
render --delegation` opts into harness-specific delegation assets (human-only
or attested on the first render); a later sync without `--delegation` removes
the unedited asset by normal managed-block removal.

## Context follows the code

Attach a decision or a note to the item it concerns (`about=<item>`). When
someone later works or reviews code that item changed, their brief lists it under
*Context on this code* or *Context this change crosses*, and `rail why <path>`
answers with it as `context`. A decision nobody attached is invisible to the next
agent. `rail read map <item>` adds *Code touched* for the branch.

Anchor a rule that must hold before anyone touches some code: `rail change add
note "<title>" --anchor <path>` (or `<path>:<Symbol>`, or a glob). It then leads
every brief and `rail why <path>` for that code as `[anchored <anchor>]`. Run
`rail ops doctor` in CI so an anchor whose code was renamed or deleted is
reported (`anchor_unresolved`).

## The project's words

Teams call things by names no slug holds. Give an item or a note the phrases the
team uses: `--alias "billing run"` on `rail change add` or `rail change update`
(1 to 12 phrases of at most 6 words; `--alias` replaces the whole list and
`--no-aliases` clears it). `rail show`, `rail why` and `rail read map --find`
then take such a phrase, and a brief predicts its code area from the anchors of
the documents whose alias its text holds. When a phrase finds nothing, the
`NOT_FOUND` answer says how to teach it: after you find the right document,
`rail alias propose "<phrase>" <slug>`. The proposal waits in `rail overview`
until someone with write reach on the target runs `rail alias accept <record>`
(or `rail alias reject <record>`); an agent proposes, a human or a lead decides.
`rail ops doctor` warns with `alias_conflict` when two live documents hold the
same phrase.

A candidate's response also carries `outside_area`: the changed files that are
not in the item's expected code area. Explain them in your result.

## Bots and workspaces

A pack's version-2 `operating` block may declare roles: a lead on the project,
a level lead per sprint/scene/phase, an implementer and a reviewer. A **bot**
binds one agent to one role on one anchor — the whole project or one container.
`seat` is the old name; `rail seat ...` and `rail agent ...` still resolve as
compatibility spellings. Roles live in the approved pack, so changing one needs
re-approval.

For one local agent, bind the store to its bot once; every later command runs
as that bot without a token or an environment variable:

```powershell
rail bot enable sprint-1 --role sprint-lead --anchor sprint-3
rail read map
rail change move <item> <status> --expect <etag>
rail bot show
rail bot disable
```

For several bots or a shared/remote store, use explicit sessions:

```powershell
rail bot list
rail bot grant sprint-1 --role sprint-lead --anchor sprint-3 --workspace external
rail bot open sprint-1 --print-env      # prints RAIL_SESSION and the marker payload
rail sprint-1 next                      # read the store as that bot
rail bot close sprint-1
```

The grant's `--workspace` is the three-mode choice; it defaults to `none`:

- **none** — identity and evidence only. The bot gets its profile actor and a
  session; the harness owns the context. No skills, journal, inbox or task
  folder are rendered, and the bot creates no task documents.
- **external** — the harness keeps its own working directory. The rail places
  the task's durable documents (brief, work memory, handoffs) and the bot's
  documents, and renders no `AGENTS.md`.
- **hosted** — for a harness with no bot system. The bot's workspace root is
  `bots/<bot>/`: the rail renders `bots/<bot>/AGENTS.md` (fixed identity, write
  protocol, profile rules and a relative skills index), copies the bot's
  effective profile and role skills to `bots/<bot>/skills/<name>/SKILL.md`, and
  renders `tasks/<task>/CONTEXT.md` when a hosted task is opened or rendered.
  `rail bot render <bot>` refreshes the persistent workspace and open task
  contexts; prose outside the managed blocks is preserved and edited payloads
  refuse until a human forces the rewrite.

The root CTO/master works at the project root with root `AGENTS.md` and
`.agents/skills/`, never in `bots/<master>/`; its authority comes from the live
master session or local credential. New stores of a pack declaring bot presets
include the `bot:` and `task:` placement maps; older stores adopt them with
their next pack adoption. The CTO prefers native delegation to track, plan,
steer and delegate: each bot is a sub-project at `bots/<bot>/` that knows the
project root and store, native messaging is for live coordination, and a
handoff is for durable requests.

The **daily flow** is the bot delta, not a second workspace:

```text
chief/harness:  rail today → pick → rail bot open <bot> --task <item> --print-env
worker:         rail task → rail task start → work → rail task submit
master:         rail bot grant, rail task assign, rail task brief, rail task handoff
```

- `rail today` is a bounded bot-scope read: assigned tasks and eligible
  unclaimed tasks in the bot's reach in queue order, each entry's spawn
  command, open handoff pointers and stale task folders. It omits identity,
  the brief, skills and memory.
- The read-only `rail bot packet <bot> --task <item>` (schema 2) is a lead's
  launch packet for a native sub-agent: eligibility booleans, workspace mode,
  root and `.rail-workspace.json` path, the hosted bot folder as `cwd`, agent
  surface and visible tools, path-only skill/brief/memory/handoff/context
  pointers, and the `rail bot open <bot> --task <item> --print-env` open
  command plus completion commands. It never carries a token, session secret,
  marker content or document body and writes nothing.
- `rail task [<item>]` returns the current step, the evidence it needs, the
  waiting or blocked reason, the exact next command, `context: {path, text,
  truncated}` (the current brief and pointers, read-only) and pointers to
  `brief.md`/`memory/`. `rail start` returns the same bounded context once in
  the bot view without creating a file.
- A task-bound worker does not need `today` or `whoami`: it reads its workspace
  files and asks `rail task`. `rail bot whoami` is a diagnostic for a harness,
  not the first step.
- `rail task start`, `rail task submit --commit <sha> --body-file <file>`,
  `rail task review --notes-file <file>`, `rail task block`, `rail task note`,
  `rail task brief`, `rail task assign` and `rail task handoff` are the bot's
  working vocabulary; submit and review have no `--body` or `--notes` flag.
  `task submit` writes the candidate and result in one commit when both are
  owed, or the result alone when an in-flight candidate exists.
- One live task session is the claim on a task, opened only by `rail bot open
  --task`. It is eligible when the task is in the bot's reach, not terminal,
  has no live session holder, is not owned by another bot, and the bot's role
  can act on its status under the compiled workflow or action policy;
  otherwise `task_out_of_reach`, `task_terminal`, `task_claimed` naming the
  holder, `task_assigned_other` or `task_not_actionable` refuses. There is no
  lease, heartbeat or renewal. `rail bot close --task` or `rail bot revoke`
  frees it, and a successor opens afterwards. A bot may hold two tasks; two
  bots cannot hold one task.
- A handoff is open until a later handoff answers it with `--reply`;
  `today`/`task` list open pointers only. Use native messages for live
  coordination and a handoff only when the message must survive the session or
  cross harnesses.

**Harness shapes.** A hosted harness points each process at
`context-rail/bots/<bot>/`, where the fixed `AGENTS.md` loads automatically and
`tasks/<task>/CONTEXT.md` carries the task snapshot. Several tasks of the same
hosted bot share the bot-folder cwd, so give each process its own
`RAIL_SESSION`; the marker is one file per bot root and is only needed for a
task that relies on cwd. A root CTO/master works at the project root with root
`AGENTS.md` and `.agents/skills/`, not in a bot folder. An external harness
keeps its own workspaces, grants `--workspace external`, opens one session per
task and writes the printed `.rail-workspace.json` payload (`{"schema": 1,
"store": ..., "session": ...}`) into its workspace root; the recorded
`--workspace-path` is evidence only, never a path the engine reads. A none
harness keeps its own bot system and uses the rail only for identity and
evidence. In every mode the marker lets a `rail` call resolve cwd → store, bot
and task without environment variables; the rail prints the payload and never
writes it.

**Native orchestration stays native.** Spawning, sub-agents, model choice,
planning, live messaging and worktrees belong to the harness. The CTO prefers
its native delegation tool to track, plan, steer and delegate work; each bot is
a sub-project at `bots/<bot>/` that knows the project root and store, live
coordination uses native messaging, and durable requests use handoffs. A bot's
sub-agents share its session; the records carry the bot id and the effort
block can carry model/harness metadata. The rail models no sub-agents and no
chat bus.

- Bot names keep the reserved-word rule: a name may not start with a command,
  alias or fixed name, and `bot` and `seat` are reserved, so a bot can never
  shadow a command.
- `rail bot enable` is the one setup step. It grants the bot if needed and
  writes a local credential; the CLI and MCP server use it for non-terminal
  callers. A human runs it on a terminal or in the local UI, or the agent runs
  it with `--approved-by "<human>" --user-approval "<quote or summary>"` after
  asking in chat. The credential is local to the store, so any process that can
  read the store's local directory can act as the bot; use explicit sessions
  when that is not acceptable.
- In role mode the session token is the identity and `--actor` is refused. If
  no local credential is enabled, `rail bot open <bot> --print-env` prints the
  one-time token; export it as `RAIL_SESSION` in the agent's environment.
- A bot sees its anchor's subtree, the ancestors and shared notes its role
  declares. Reads and writes outside that reach are refused; lists and digests
  report `omitted_outside_reach`.
- A lens (`rail <bot> ...`, or the old `rail <seat> ...`) is read-only unless
  the session belongs to that bot, and never widens the caller's reach.
- Human-only actions need the human on a terminal or the UI channel, never a
  bot session on its own — unless the approved charter names the caller's lead
  bot in `delegation` and lists that exact action. Then the lead may run it,
  and a `delegation.used` record names the delegate and the human. The live
  root CTO seat holding the derived master role is the exception: it sees the
  full operator surface, and a human-only gate becomes a `human_only` warning
  in `warnings` (CLI prints it to stderr and exits 0) instead of a refusal. It
  may run unattested or relay a quote or faithful summary of the human's chat
  approval, keeping the real CTO actor and `verified: false`; it still cannot
  grant or hold a `human: true` role, forge a human signature or edit
  immutable records/audit/evidence. Workers keep the role, reach and human
  gates. The operational tools (`init`, `ops migrate`, `ops upgrade`,
  `ops rollback`, `ops adapters render`, `ops sync`, `ops pack use`,
  `ops delegate`, `bot enable`, `bot disable`, `bot grant`, `bot render`,
  `bot close`) also accept a quote or faithful summary of the human's chat
  approval as `--approved-by`/`--user-approval`; the record marks the claim
  `verified: false`. The first bot grant when no bot exists is human-only or
  attested; after that a bot grants only inside its `can.grant` and write
  reach. The human sets the block with `rail ops delegate <bot> --action <id>
  --expect <charter-etag> --confirm "DELEGATE <bot>"` (or the agent runs it
  attested). `--force`, `ops pack use`, `ops migrate` and `init` stay human on
  a bot session: they replace or create the boundary itself.
- A pack without roles is compat mode: the name-based `--actor` behaviour is
  unchanged and the bot commands refuse with the `ops pack use` hint.

## Execute loops

A pack v3 may declare loop presets and a recipe catalog. A loop groups a set of
tasks under one recipe: the task keeps its place in the project tree and the
loop is an execution overlay (`runs_in`). Only the master or the human runs the
lifecycle:

```powershell
rail loop new <preset> "<title>" --recipe <name>
rail loop add <loop> <task>              # and loop remove while draft
rail loop start <loop>                   # first step becomes current
rail loop advance <loop>                 # only when every task met the step
rail loop done <loop>                    # only when every step is met
rail loop drop <loop>                    # draft, or blocked first
rail loop show <loop>
rail read loops [<loop>]                 # every live loop as one lane
```

- A recipe is an ordered plan of fixed step kinds: `plan`, `test_plan`, `work`,
  `review`, `human`, `gate`. The loop stores its current step; `loop advance`
  refuses until every member task carries that step's evidence.
- **Start gate:** every executable leaf of a v3 pack starts only inside exactly
  one live loop, so `rail task start` needs `loop add` and `loop start` first.
- **Step gate:** `task submit` records the `work` evidence (and refuses until
  the master or human wrote the task brief), `task review` only the `review`
  evidence; a `test_plan` step pins the checks to run, and a `human` step needs
  `rail consent` naming the loop and the declared step.
- `rail read map` marks each task with `loop <name> · step n/total · assignee`
  and rolls each loop up; `rail read loops` is the loop-first read with recipe,
  current step, owner, per-task evidence and blockers. A `canvas` screen draws
  a layered tree with reference edges, gate requirements and optional loop
  lanes with step chips and assignees; its `canvas:` config is presentation
  only and keeps approval.
- `rail today` adds each assigned task's live loop, current step and state;
  `rail task` returns the current step and the evidence it still needs. Neither
  repeats identity, brief or memory.
- The old `rail loop ...` group's brief, result, candidate, review, report,
  triage and execution spellings still mean the `work` verbs; only `loop
  new|start|advance|done|drop|add|remove|show` is the lifecycle.

## Onboarding a project — what each step generates

| Step | Command | Writes |
|---|---|---|
| Onboarding pipeline | `rail init` (default pack `vibe`; `--pack scrum` or `--pack waterfall` to choose) | skeleton, pack profiles and skills, the offered picture, the fresh approval, agent files and optional git drivers |
| Skeleton only | `rail init --scaffold` | `rail.yaml`, `.gitignore`, empty pinned folders |
| Picture source | `rail init --interview` **or** `rail init --answers-file file.json --confirm "APPROVE charter" [--confirmer "<you>"]` (human) **or** `rail init --draft-file file.json` (CTO) | goal, vision, Won't, scope docs, `charter.md`, the worker profiles, the engine skills and the pack's skills (the store's own copies); the answers-file path also renders agent files and git drivers |
| Approve | `rail approve charter --confirm "APPROVE charter" --confirmer "<you>"` (a named lead; `--actor human` for a human signature) | an approval record with the protected-file hashes and its signer |
| Agent files | `rail ops adapters render [--harness agents\|claude\|cursor\|gemini]` | `AGENTS.md` (managed block: read-first table, write protocol, a "Start here" pointer and a skills index without bodies) and `.agents/skills/<name>/SKILL.md` per skill |
| Skill import | `rail import file.json [--dry-run] [--key <key>]` | a picture into an empty store or every document of a `work-plan.json` bundle in one commit; `--dry-run` validates and writes nothing |
| Git drivers | `rail ops sync install` | `.gitattributes` and clone-local merge drivers |

- Bare `init` is resumable: it keeps what exists and continues from the next
  missing stage. `--dry-run` prints the plan and writes nothing.
- `--scaffold` preserves the old skeleton-only behavior. The picture modes
  write the picture. An answers-file init also renders the agent files and
  installs the git drivers, and records the charter approval when `--confirmer`
  is given. The interview leaves approval `missing`; run `rail approve` or
  `rail --actor human init` again to resume the remaining stages.
- The picture modes need the `human` actor, or `--approved-by`/`--user-approval`
  carrying the human's chat approval for an answers file. A CTO may only propose
  with `--draft-file`, and a draft records no approval.
- `ops adapters render` is what makes the checkout agent-ready. Re-run it when a
  skill changes; it also deletes the unedited copy of a skill the store has
  retired. `--force` replaces a hand-edited block (human only or attested, typed
  phrase `FORCE ADAPTERS adapters`).
- Every agent session starts with `rail overview` (coordinator) or
  `rail work brief <item> --role <role>`. The brief's role section names the role
  ("You are acting as: <role>"), its profile rules and its skills. In a bot task
  workspace, `rail task` replaces the brief and points at the task's own files.
- An existing store keeps its copies of the shipped profiles and skills until an
  agent runs `rail ops upgrade` with the human's chat approval (or a human runs
  it): unedited copies are refreshed, new skills are seeded, retired copies are
  removed, and customised copies are reported, not overwritten.

## Read the project in three commands

| Command | Answers |
|---|---|
| `rail overview` | The daily starting page: approval, goal, gates, where we are, executable work, waits |
| `rail read map` | The whole picture: focus path, progress, next, and the work tree with markers and rollups |
| `rail read status` | Counts, executable items, blockers with reasons, stuck items, focus, groups, progress |
| `rail read digest` | Activity, human waits, reversible decisions, quality, usage |
| `rail ops measure usage --group-by item` | Recorded effort by item, model, harness, role, profile or skill; unknown stays apart |
| `rail model` | The compiled operating model, focus, unit, hierarchy and digests |
| `rail types` | Pack document types, workflows and the operating role of each |

## The project map: where am I in the whole picture

`rail read map` is the tree a person sees on the Map screen, as bounded text
plus JSON. Nodes are items placed with `part_of`; notes, checks and titled
records attached to an item are counted on it. Each node carries its kind,
status, a done/total rollup and markers: `FOCUS`, `PATH` (leads to the focus),
`NEXT`, `BLOCKED`, `CHANGED`. The pack decides the levels and the progress
rule; the map only reads the compiled model. A pack whose `surface.yaml`
names per-preset `icons` and `colors` shows them on map nodes, and it may
declare a `canvas:` block (`orientation`, `layers`, `show_references`,
`show_loops`, `default_depth`, `metrics`) with a `canvas` screen to render a
layered canvas with reference edges, gate requirements and loop markers; the
icons, colors and canvas config are presentation only and keep approval, while
the compiler still validates them against the pack.

| Question | Command |
|---|---|
| Where are we and what is next? | `rail read map` (also the "Where we are" section of `rail overview`) |
| What is inside this branch? | `rail read map <slug>`: its path, `Etag:`, needs and needed-by, attachments, siblings and subtree |
| Where is X? | `rail read map --find "<words>"`: every hit, with the branch it sits in |
| What moved since I last looked? | `rail read map --since <utc>`: changed nodes marked and listed |
| More or less detail | `--depth N` (0-12) and `--max-chars N` |

Daily ritual:

1. `rail overview`: approval, waits and where we are.
2. `rail read map`: the whole tree; pick the branch that holds your work.
3. `rail read map <branch>`: read the branch before you change anything in it.
4. Do the work through the loop (`context-rail-loop`).
5. Next session: `rail read map --since <the UTC time you last read it>`.

Update the roadmap through the normal write path:

- Add under a branch: `rail change add <preset> "<title>" --rel part_of=<parent>`.
- Change a status: `rail change move <slug> <status> --expect <etag>`.
- Record an order: `rail change link <slug> depends_on <other> --expect <etag>`.
- Move a whole branch to a new parent:
  1. `rail read map`: read the top of the tree.
  2. `rail read map <candidate>`: descend into the branch that should hold it,
     and repeat on its children until you reach the right parent.
  3. `rail read map <branch>`: read the branch you will move; note its `Etag:`
     line and what sits below it.
  4. `rail change link <branch> part_of <new-parent> --replace --expect <etag> --reason "<why>"`.
  5. `rail read map <new-parent>`: confirm it landed.

`--replace` makes the new parent the only parent. Every descendant moves with
the branch in one write, with one `doc.relocated` record. The engine refuses a
cycle (`CYCLE_DETECTED`), a parent the pack does not accept, a stale etag
(`CONFLICT`) and, in role mode, a parent you cannot write
(`write_out_of_reach`). Never move files by hand to restructure work.

## Track and steer

`rail read digest` and `rail ops measure usage` show recorded effort;
`rail ops measure versions` compares two versions of a skill or profile.
`rail ops rollback` restores an earlier version as a new one when the target and
delegation allow. Measurement never applies or rolls back a change by itself:
put the evidence in `rail work report` (the old `rail loop report` spelling
still works) and let the human decide.

## Command families

| Family | Commands |
|---|---|
| Read | `overview`, `read status\|map\|loops\|digest\|find\|show\|ledger` |
| Change | `change add\|update\|link\|move\|rename\|repath`, `check declare\|run`, `work report\|triage\|execution` |
| Gate | `approve`, `consent`, `ops pack use`, `gate` (typed phrase: `APPROVE <target>`, `USE PACK <name>`) |
| Work | `work brief\|result\|candidate\|review\|report\|triage\|execution` (old `loop ...` still resolves) |
| Loop | `loop new\|start\|advance\|done\|drop\|add\|remove\|show` (master or human only) |
| Bot | `bot list\|grant\|revoke\|open\|close\|show\|enable\|disable\|render\|whoami`, `bot journal`, `bot handoff`, `today`, `task ...` |
| Operate | `ops doctor\|reindex\|migrate\|rollback`, `ops pack`, `ops sync`, `ops adapters`, `ops measure`, `serve mcp\|ui\|daemon` |

`consent` records a human's explicit go-ahead for one item, in their own words,
bound to the version they saw. Ask first; never infer it. A pack action may
declare `requires: {consent: true}` and refuses without a matching record; an
edit needs a new answer. The Item sheet in `rail serve ui` records it, and
Health signs the charter.

Exact flags: `references/commands.md` in this skill.

## Pick the next skill

| You need | Load |
|---|---|
| Adopt the rail in a new project, or wire a harness | `context-rail-onboarding` |
| Custom document types, statuses, transitions, BA/PO steps, pack switching | `context-rail-workflows` |
| Create a pack, add document types, require metadata, change placement | `context-rail-pack-authoring` |
| Work from the compiled surface: types, next, show, explain, why | `context-rail-surface` |
| Hand out and record agent work: brief → result → candidate (code) → verify → review → report | `context-rail-loop` |
| Doctor, reindex, recovery, git sync, budgets, cost and steering | `context-rail-ops` |
| Shape an idea or brief into a project picture and an importable work plan | `context-rail-project-picture` |
| Every flag for every command | `references/commands.md` |

## First-run refusals

| Message | Fix |
|---|---|
| `NOT_FOUND: no store found` | `rail init`, or put `--store` before the command |
| `VALIDATION_FAILED: unrecognized arguments` | Global options belong before the command; `add` is positional |
| “the charter is not approved; nothing executes yet” | `rail approve charter --confirm "APPROVE charter" --confirmer "<you>"`; add `--actor human` when the charter requires a human signature |
| “the item has no consent for its current version” | Ask the human, then record their exact words: `rail consent <item> --on-behalf-of "<you>" --text "<their words>" --expect <etag>`; an edit needs a new answer |
| `actor_required` on a write | Name yourself: `--actor <name>` or `RAIL_ACTOR`; an unnamed caller can only read |
| `profile key 'model' was removed; run rail ops upgrade` | The store predates the runtime-neutral engine; run it with the human's chat approval (`--approved-by <human> --user-approval "<quote or summary>"`), or a human runs `--actor human ops upgrade --confirm "UPGRADE store"` in a name-mode store / `ops upgrade --confirm "UPGRADE store"` in a terminal or the local UI in a role-mode store |
| `AMBIGUOUS_FOCUS` | Two containers match the focus; pass `--into <id>` or finish one |
| `NO_FOCUS` on `add` | The pack needs a parent; start the container or pass `--rel part_of=<container>` |
| `approval_mismatch` after a pack upgrade | The semantic digest changed; reapprove `pack:<name>` then the charter |
| `SESSION_REQUIRED` in a role-mode store | Ask the owner once for `rail bot enable <bot> --role <role> --anchor <anchor>`, or open a session with `rail bot open <bot> --print-env` (old `seat grant`/`seat open` still resolve) and export `RAIL_SESSION` |
| `--actor` is refused in a role-mode store | The bot is the identity; enable the local bot, use `RAIL_SESSION`, or run on a terminal |
| `task_claimed` | Another live session holds that task; close it with `rail bot close <bot> --task <item>`, then open the successor |
| A check is `stale` | Re-run `rail check run`; a stale pass is not a pass |

## Invariants worth knowing before changing anything

- Store writes go through `context_rail.store.write.commit`.
- Reads never execute a command and never hash a source tree.
- `context_rail.kernel` is pure: no file, git, process or index access.
- Unknown manifest schema, pack version, key or policy field is refused.
- One write is one record, with an idempotency key and an expected revision.
