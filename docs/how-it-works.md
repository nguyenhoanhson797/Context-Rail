# How Context Rail works

This page is the engineering view of Context Rail v3, the product generation
(the Python package release is 4.x): what the engine
guarantees, how a project's shape is declared, and which commands agents and
humans use. For the short pitch and the five-minute start, see the
[README](../README.md).

A CTO agent runs the project; sub-agents get narrow, role-specific context; a
human is accountable for the boundary, the quality bar and irreversible
actions, and every approval records who signed it and the human it names. The
store is plain files in your git repo: Markdown documents, JSON records and
`rail.yaml`.

- **No service to run.** Git in, files out: no database server, no proprietary format.
- **One write path.** CLI, MCP and UI all pass through validation → authorize → lock → atomic write → record → index.
- **Fail closed.** Unknown pack key, manifest schema or policy field is refused, never guessed.

## Requirements

Python 3.11+ · git · Node.js 22+ (only to rebuild the UI from source). Any coding tool
(Claude Code, Codex, opencode, Droid, Cursor, Gemini CLI) can do the work; the
rail does not run one.

## How it works in one picture

```text
  ┌──────────────┐   ┌──────────────┐   ┌─────────────────────┐
  │ pack.yaml    │   │ rail.yaml    │   │ your git repo       │
  │ domain +     ├──▶│ layout       ├──▶│ context-rail/       │
  │ operating    │   │ (placement)  │   │  Markdown + records │
  └──────┬───────┘   └──────┬───────┘   └─────────┬───────────┘
         │                  │                      │
         ▼                  ▼                      ▼
  ┌─────────────────────────────────────────────────────┐
  │ COMPILER — immutable ProjectModel                    │
  │ pack + placement + surface.yaml → digest, refusing   │
  └──────────────────────┬──────────────────────────────┘
                         │ one compiled model
                         ▼
  ┌──────────────────────────────────────────────────────┐
  │ GATEWAY — the only door                              │
  │ permissions → etag freshness → lock → atomic write   │
  └───┬─────────┬───────────┬──────────┬─────────────────┘
      ▼         ▼           ▼          ▼
  rail/ctx-rail   serve mcp  serve ui   briefs & agents

  reads fan out the same way:  model → SQLite cache → go fast;
  delete the cache, next command rebuilds it from the files.
```

**No command parses `pack.yaml`.** The compiler does, once, and everything else
reads what it produced, so the CLI, MCP, UI and every agent see one answer.

## Why the engine holds up

| Property | What it means in practice |
|---|---|
| **Files are the truth** | SQLite is a cache under the git dir (or `.rail-local/` outside git); deleting it only costs a rebuild. Records are append-only and never rewritten. |
| **Paths are derived, never chosen** | You pass `--rel part_of=sprint-3`; the placement template renders the path. `rail change repath --dry-run` shows every implied move before you apply it. |
| **Quality belongs to the workflow** | A status can name a charter gate and the checks it selects. A missing or stale check refuses the move and names the command that produces it. Check modes cover commands (`cmd`), files (`exists`), informational environment probes (`environment`), supplied proof (`evidence`), candidate `review`, completed result freshness (`result`), `human` sign-off, and `store` checks that prove a child store's committed item category without writing the child store or running git on reads (freshness checks the child's committed `HEAD` and item etag). |
| **Approval is data** | `approve` records who signed it, its channel and the human it names. A charter may set `approval.agents: false` to require a human signature. Change the semantics (transition, placement, quality `requires`, operating block) and the store reports `approval_mismatch` until it is reapproved. |
| **Agents get a narrow surface** | They never parse `pack.yaml`; they ask `rail types`, `rail next`, `rail read show`, `rail why`, `rail explain`, and run declared verbs with `rail do`. |
| **Your tool does the work** | The rail hands out a brief and records the candidate commit, the workflow-shaped Markdown `rail work result` record, the check and the review. Your tool runs its own sub-agents in its own git worktrees and you merge in git; `gate` never runs Checks. |
| **Collisions are impossible to miss** | Every write carries the etag it read; a stale write is refused. Every retry carries a `--key` and gets the same record back. |

## The loop in one line

```text
research: rail overview → approve → rail work brief → work → rail work result → checks → rail work review → done
code:     rail overview → approve → rail work brief → work/commit → rail work candidate → rail work result --commit → checks → rail work review → done
```

The old `rail loop ...` spellings still resolve (including `rail loop brief`,
`rail loop candidate`, `rail loop result` and `rail loop report`); the grouped
surface uses `rail work ...` so `loop` is free for the modeled run.

## Execute loops (pack v3)

A pack version 3 may declare loop presets and a recipe catalog. A recipe is an
ordered plan of fixed step kinds (`plan`, `test_plan`, `work`, `review`,
`human`, `gate`); a loop groups a task set under one recipe:

```yaml
operating:
  version: 3
  recipes:
    simple: [{kind: plan, preset: plan-note}, {kind: work}, {kind: review}]
```

The tasks keep their place in the tree; `runs_in` attaches each one to the
loop. Only the master or the human runs the lifecycle:

```text
rail loop new <preset> "<title>" --recipe <name>
rail loop add <loop> <task>       # draft only
rail loop start <loop>            # step 1 becomes current
rail loop advance <loop>          # every task carries the current step's evidence
rail loop done <loop>
rail loop drop <loop>
rail read loops                   # every live loop as one lane
```

The **start gate** refuses a first active move, or a create that lands active,
for any executable leaf outside exactly one live loop (`loop_required`). The
**step gate** refuses candidate, result or review evidence outside the loop's
current step. A `test_plan` step selects the checks to run; a `human` step needs
`rail consent` naming the loop and the declared step; a `gate` step evaluates
the named charter gate. `rail read map` overlays each task's loop and step and
rolls each loop up, and a `canvas` screen in `surface.yaml` draws a layered
tree with reference edges, gate requirements and optional loop lanes with step
chips and assignees. `rail today` adds the assigned task's loop, step
and state; `rail task` returns the current step and the evidence it still needs.

When two live loops change the same file, the candidate's response lists the
other loop under `overlaps` (the loop, its items and the shared files), and
`rail overview` names each overlapping pair once under quality. Split the
work, sequence the loops, or accept the overlap in the review. A loop that is
done or dropped, and a task's own loop, never count.

`rail gate` is a read-only governance check. Nothing executes until the charter
is approved, or the charter binds `mode: solo` (one human owns the project;
approval ceremony is skipped, the quality gates still apply). The approval
record names its signer and the human it was made for. In a name-mode store
`--actor human` records that signature but does not prove a person typed it; a
role-mode store proves the human through a terminal, the UI channel or a live
bot, and refuses `--actor`. For `ops upgrade`, `ops adapters render` and
`approve`, an agent may instead pass a quote or faithful summary of the human's chat approval as
`--user-approval` (plus `--approved-by` for the two operational actions); the
record names the agent that relayed them and marks the claim unverified.
Every registered assignment leaves one workflow-shaped Markdown result record
(up to 256 KiB / 262,144 bytes, ordered nonempty `##` sections, 4000-char brief
contribution cap, `--key` idempotency, nullable `candidate_commit` so discovery
never fabricates a commit); a `rail ops upgrade` (run by the human or by an
agent carrying the human's chat approval) plus `approve` adopts shipped result
contracts on older stores without rewriting historical done items.

## References and layered gates

The `references` relation points an item or a loop at an item. A workflow
status quality rule may add a `requires` list of reference requirements, for
example:

```yaml
quality:
  accepted:
    gate: item_done
    requires:
      - {preset: deliverable, states: [approved]}
```

Each requirement names an item `preset` and exactly one of `states` or
`category`. Moving into the status passes only when at least one referenced
item of that preset satisfies the requirement, every readable reference of
that preset is in an allowed state or category, and no reference is dangling,
unreadable or ambiguous. An item's effective references are its own
`references` plus the references of every loop it runs in. A move that passes
a gate records a snapshot of the reference states in `status.changed`; when a
referenced item changes later, `rail why`, cards, map nodes and the UI report
the gate snapshot as stale until it passes again. Reference requirements are
always enforced; onboarding seeds every gate a workflow names, keeping the
standard gates' defaults and starting any custom gate with all four flags
false.

## Shape any kind of project

The engine doesn't know what a sprint is. A **pack** declares the
vocabulary; the engine enforces the shape. Every project is five declared
parts:

| Part | The question it answers | Declared in |
|---|---|---|
| **Container** | what groups work? | `operating.hierarchy` |
| **Unit** | what is executable? | `operating.unit` |
| **Focus** | what are we working right now? | `operating.focus` |
| **Queue** | what can start next? | `operating.queue` |
| **Progress** | what counts as finished? | `operating.progress` |

### Scrum: goal → scope → sprint → story

```text
  goal ──▶ scope ──▶ sprint ──▶ story ──▶ task
   why     what      when      unit      detail
```

- `goal` states the outcome; `scope` holds the prioritized `must/should/could/won't`;
- the `sprint` is the **required** hierarchy: stories hang off it and the
  plan groups by it;
- focus = the active sprint; an ambiguous focus is refused with candidates,
  never guessed;
- a `story` is the board column unit; a story to `done` needs `item_done`;
  a bug to `closed` additionally needs `repro-check` and `acceptance`;
- progress = done-category stories, grouped by sprint;
- queue = stories, tasks and bugs with a legal transition available.

### The same five parts, other domains

```text
video      scene ──▶ shot ──▶ storyboard ──▶ generating ──▶ review ──▶ approved ──▶ published
waterfall  phase ──▶ deliverable   (planned → designing → building → testing → done)
flow       epic ──▶ story           (backlog → ready → building → review → shipped)
basic      goal ──▶ task            (todo → doing → done)
portfolio  component ──▶ slice     (intake → planned → delegated → integrating → verified → released)
adaptive-contract  change          (intake → contracted → approved → building → verifying → review → done)
project-canvas  goal ──▶ requirement ──▶ BA document ──▶ deliverable ──▶ task
```

| | scrum | waterfall | video | flow | basic | portfolio | adaptive-contract | project-canvas |
|---|---|---|---|---|---|---|---|---|
| Container | sprint (required) | phase (required) | scene (required) | epic (optional) | goal (optional) | component (required) | goal (optional) | requirement, deliverable (optional) |
| Unit | story | deliverable | shot | story | task | slice | standard-change | task |
| Focus | active sprint | active phase | active scene | continuous | continuous | none (concurrent) | continuous | active requirement |
| Queue | story·task·bug | deliverable·task·bug | shot | story·task·bug | task·bug | slice·release | trivial·standard·critical change | task, bug, fix |
| Progress | done / sprint | done / phase | `approved` / scene | done / epic | done / goal | done / component | done / goal | done / requirement |
| Gate | `item_done` (bugfix adds `repro-check`+`acceptance`) | `item_done` | `item_done` | `item_done` (default) | `item_done` (default) | `item_done` + `release` (`store` checks) | `item_done` (critical adds `smoke`) | `g1` on `requirement` approved requires referenced `goal` approved; `g2` on `ba-doc` approved requires `requirement` approved; `g3` on `deliverable` approved requires `ba-doc` approved; `g4` on task `review` requires `ba-doc` approved; `item_done` on `accepted` requires `deliverable` approved |

Every move into a done-category status needs the charter's `item_done` gate
(or `scope_done` for a scope entry), whether or not the workflow names it.
Ideas stay off the queue in `basic` and `flow`; they wait in the Ideas
catalog until someone turns one into a task or story. In `scrum`, a story
that is not planned yet waits in a `backlog` container
(`--rel part_of=<backlog>`) and joins a sprint with `rail change link`.

In video, `render` runs are **execution records** on the approved shot, not a
status or an item of their own: they show up in the progress view and the
ledger, and are never merged with workflow completion. Context Rail does not
run the render. Whoever does reports each attempt with
`rail work execution <shot> --action render --state running`, then
`--state succeeded --output <file>` or `--state failed --error "<why>"`. A new
attempt can start only from the action's declared status (`approved`), and only
the CTO and the human may record one.
Same engine, same five parts; only the pack's data changed.

### Why this costs zero engine code

The spine is fixed: seven primitives (`item`, `note`, `record`, `check`,
`actor`, `policy`, `loop`), ten relations, five categories (`not_started`,
`active`, `blocked`, `done`, `dropped`), and the compiler refuses anything
it doesn't recognize. Everything project-specific is *data* in the pack: the
words, the order, the gates, the labels. So:

- relabelling a preset, retitling screens or configuring the canvas is a
  `surface.yaml` change, no reapproval;
- changing semantics (a transition, placement, quality `requires`, or the
  `operating` block) changes the digest and forces reapproval
  (`approval_mismatch`);
- a new shape is a copied pack with different data: no engine code, no
  special cases, no UI changes.

Don't like the word "story"? Your pack gets to call it anything; the engine
only knows "the unit".

New pack: `rail ops pack create --name <name> --from <pack>`, edit the draft,
switch with `rail ops pack use` (human-only, or attested with the human's chat
approval).

## The mental model in 60 seconds

- **Presentation is presentation**: it is never part of what you approve.
  Relabel a pack, retitle screens or configure the canvas in `surface.yaml` →
  the human's approval stands. Change a transition, placement, preset, quality
  `requires` or the `operating` block → `approval_mismatch`, and a human
  re-approves with
  `rail --actor human approve pack:<name>` (and `approve charter`).
- **Pack v2** adds an `operating` block (`unit`, `hierarchy`, `focus`, `queue`,
  `progress`), which is semantic and approved. A pack v1 loads with the
  neutral model and keeps its approval; nothing guesses what the pack meant.
  A **pack v3** may declare loop presets and an `operating` version 3 recipe
  catalog, and a workflow quality rule may add `requires` reference gates. A
  custom gate declared by a pack workflow is seeded on onboarding with all four
  flags false; its reference requirements are always enforced.
- **Quality is workflow-owned.** Two workflows can share a status name and
  still demand different proof; the engine never branches on a gate name.
- **Agents never read `pack.yaml`.** The compiled views are the whole surface:

| Command | Answers |
|---|---|
| `rail types` | every document type, its workflow and use line |
| `rail next` | the operating queue (or one worker's card) |
| `rail model` | the compiled operating model, its focus and digests |
| `rail read show <slug>` | the item plus its workflow and operating card |
| `rail why <slug>` | the missing proof and the command that produces it |
| `rail explain <name>` | a preset, workflow or action in full |

## Commands you will actually use

Every command answers with one JSON envelope on stdout (progress on stderr)
and exits `0` / `1` / `2`. Global flags: `rail --store <path> --actor <who> --session-env <name> <command>`.
`rail` and `ctx-rail` are the same entry point; `rail` examples also run as
`python -m context_rail`.

| I want to… | Command |
|---|---|
| Begin a session | `rail start` (who you are, your task, what is unrecorded, the next command) |
| See where things stand | `rail overview` |
| See the whole picture | `rail read map` (one branch: `rail read map <slug>`) |
| Get my next card | `rail next` |
| Add work | `rail change add <preset> "<title>"` |
| Move work | `rail change move <slug> <status>` |
| Move a branch to a new parent | `rail change link <slug> part_of <parent> --replace --expect <etag>` |
| Inspect one item | `rail read show <slug>` |
| Find broken references | `rail ops doctor` |
| Check gates | `rail gate` |
| Hand out work | `rail work brief <item> --role implementer` (old `rail loop brief`) |
| Record code work | `rail task submit <item> --commit <sha> --body-file <md>` (candidate and result in one call) |
| Before I stop | `rail pending` (unrecorded work, with the command for each) |
| See what work cost | `rail ops measure usage --group-by model` |
| Approve a pack | `rail --actor human approve pack:<name> ...` |

Former flat names (`status`, `brief`, `review`, `ci`, …) still work;
`rail <group> --help` is the grouped surface.

## What work cost

The rail records effort; it never measures it. A candidate carries what the
tool reported:

```bash
rail work candidate <item> --commit HEAD --model <name> --harness <tool> \
  --duration 5400 --usage tokens=152000 --usage requests=42
```

`rail loop candidate` is the same tool under its old spelling. A result body may
open with the same facts in a leading `---` block:

```yaml
---
duration_s: 5400
usage: {tokens: 152000, requests: 42}
model: <name>
harness: <tool>
---
```

The block stays in the stored body, so the body hash covers the numbers and
the review binds them. `usage` names physical counters only — `tokens`,
`input_tokens`, `output_tokens`, `requests`, `tool_calls` — never money. An
unknown key or an invalid counter refuses the write; `unknown` is allowed for
a counter the harness does not report. `--model`/`--harness` may not name the
same fact the block names.

`rail ops measure usage --group-by item|model|harness|role|profile|skill` rolls
that effort up over a window (`--item`, `--since`, `--until`, `--limit`).
Candidate and result join on the commit, once per attempt: a result bound to a
candidate commit supplies that attempt's effort field by field, and a result
with no commit is its own pending attempt. `attempts` still counts candidates;
seconds and usage counters sum the joined effort.
Each row reports candidates, pending, pass rate, mean attempts, mean duration
and usage totals; `total` covers the whole window. Rows are not additive: a
candidate pinned to two skills appears in both skill rows, and only `total`
counts it once.

`rail read digest` shows the same joined usage with unknown counters kept
apart; `rail read ledger` stays the candidate trail. The charter's `budgets`
turn the joined effort into an ok / near / exceeded state. A budget warns; the
rail never refuses work for being over budget. `rail ops measure versions`
compares two versions of a skill or profile, and `rail ops measure fix` asks
whether a resolved fix's reports came back.

Record proportionately: navigation is not recorded; a conclusion that will be
reused or will change a decision is a `task` plus a commitless result naming
the model and harness that produced it.

What this is not: no live timer, no token meter and no price table. Duration,
tokens and requests exist only because a tool reported them; anything unreported
stays `unknown` and is never counted as zero. Measurement is observational: it
never applies a change and never rolls one back.

### Steering a change

Measurement is not a decision. To change a skill or profile, compare two
versions with
`rail ops measure versions --target-class skill|profile --target <path> --before <n> --after <n>`,
then file the proposal through `rail work report` with the comparison as
evidence. A human decides. If the decision is to restore, `rail ops rollback`
restores an earlier version as a new version; a protected target needs the
human's typed phrase. Nothing measures, applies or rolls back automatically.

## Surfaces

| Surface | Command | For |
|---|---|---|
| CLI | `rail` / `ctx-rail` | agents + humans |
| MCP | `rail serve mcp [--surface agent|lead|full]` (legacy `--audience` is a compatibility alias) | any MCP client; a bot lists about 16 agent tools, anyone else the lead tools, and unlisted tools stay callable |
| Loopback UI | `rail serve ui` | humans: Flow/Plan/Records, token-gated, loopback-only |
| Daemon | `rail serve daemon` | one warm process per store; the CLI starts it, uses it and stops it after 10 idle minutes |

Every tool declares who it is for (`agent`, `lead` or `operator`), and `rail --help`
groups the commands that way; `--surface` selects the MCP listing (`--audience`
is the legacy compatibility alias). `rail ops adapters render --hooks`
(human-only or attested, the first time) writes Claude Code session hooks:
`rail start --format hook` at the start and `rail pending --format hook` at the
end. A settings file rail did not write is never overwritten.
`rail ops adapters render --delegation` (opt-in, human-only or attested on the
first render) writes a managed harness-specific delegation asset that points
the harness at `rail bot packet`; a later sync without `--delegation` removes
the unedited asset through normal managed-block removal, and a hand-edited one
still refuses. Rendering never runs a harness or passes a session token.

The daemon serves the everyday reads (`overview`, `read`, `next`, `types`,
`model`, `explain`, `why`, `gate`) and `change add|update|move|link`. A served
command skips loading the engine, which keeps it within 150 ms of bare Python
startup. Anything else, and any call that names a file or folder
(`--body-file`, `--spec-file`, ...), runs in your own process. Every call reads
the files afresh and acts as its caller (`--actor`, `RAIL_ACTOR`), never as the
process that started the daemon, so a result, a refusal and the actor on a
record match a direct call. Opt out with `RAIL_NO_DAEMON=1` or `--no-daemon`;
end it with `rail serve daemon --stop`; `RAIL_DAEMON_IDLE_S` changes the idle
time.

The UI carries the pack's labels and titles, renders the pinned populations,
and an empty screen says so instead of showing a blank page. No React module
branches on a pack name.

The Map screen draws the same tree as `rail read map` on a pannable canvas:
cards carry kind, status, markers and rollups; `part_of` edges form the spine
and `depends_on` edges can be shown on top. A pack's `surface.yaml` may declare
an optional `canvas:` block to present a layered project canvas: `orientation`
(`vertical` or `horizontal`), ordered `layers` (`id`, `title`, and item
`presets`), `show_references`, `show_loops`, `default_depth` (default 2, range
0-12) and `metrics` (`progress`, `gates`, `stale`, `loops`). Every preset in a
layer must be an item preset the pack declares and may appear in only one
layer. The canvas draws layer bands, reference edges with broken/stale
indicators, gate requirements and optional loop markers; the item sheet lists
gate requirements and references with origin and staleness. The `canvas` block
and screen kind are presentation only: changes touch the presentation digest
and never move the semantic approval.
Find highlights and frames the hits, a minimap shows where you are, and an
Outline view lists the same tree. Dragging a card onto another card proposes
moving that whole branch; nothing changes until you confirm, and the move runs
as the same `change link --replace --expect` call an agent would make.

## Code graph

`rail ops codegraph setup|refresh|status` manage a derived cache of files,
symbols and call edges under the store's local directory, one snapshot per git
commit. Nothing is written to the store, reads never start a process, and a
missing snapshot degrades to file-level answers with one line saying so.
`rail.yaml` `code_graph` (`builtin`, `graphify`, `gitnexus` or `none`) wins
over the pack's `policy.code_graph`, which wins over the default `builtin`; the
video pack ships `none`.

`builtin` is the zero-install provider. `graphify` uses Graphify's code-only
graph (`uv tool install "graphifyy>=0.9.100,<0.10"`, Apache-2.0) and `gitnexus`
uses GitNexus (`npm install -g gitnexus`, Node 22.18+ or 24.11+); both are
optional upgrades. Pass
`--code-graph graphify` (or `gitnexus`, `builtin`, `none`) to `rail init` to
write the choice into `rail.yaml`; for an external provider init runs a
readiness probe once and reports the line at the end, without building a
snapshot or failing the init. The rail never installs either tool.
`rail ops codegraph setup` checks the binary, the Node runtime for GitNexus, the
supported version and any tool-owned leftovers, then builds the first snapshot.
The result is cached in
`<local_dir>/codegraph/readiness.json`; `status`, the overview, an approval
summary and `rail ops doctor` read that cache and never spawn a probe.

GitNexus writes `.gitnexus`, `.gitignore` entries and agent skills into the
repository it indexes, so the adapter gives it a detached **mirror** worktree
under the local cache and points `GITNEXUS_HOME` at the same cache. The real
checkout stays clean, and the global `~/.gitnexus/registry.json` is not used.
GitNexus is PolyForm Noncommercial 1.0.0; commercial use needs a separate
license, which `rail ops doctor` reports once when it is configured. Graphify
is Apache-2.0 and is run with only `--code-only`, with hooks and auto-refresh
disabled.

When a configured external tool is missing, out of date or broken, the brief
**falls back to `builtin`** and says why in the work order. A provider failure
never blocks a brief, a candidate or a review. Override a binary with
`RAIL_GRAPHIFY_BIN` or `RAIL_GITNEXUS_BIN`.

- **`work brief`** writes a `code area` section into the work order and the
  candidate records `symbols_changed` with the files it changed.
- **Review** gets the changed symbols, their impact, anything outside the
  predicted area and tests that reach the change without being declared checks.
- **`rail why` / `rail read show`** accept `path` and `path:Symbol`. The answer's
  `context` lists what is attached (notes, checks, titled records, so decisions
  too) to the items that touched the file.
- **Context follows the code.** A brief's `conventions` section adds
  *Context on this code* for an implementer, and *Context this change crosses*
  for a reviewer: what is attached to earlier items that touched the same files, at
  most eight lines, newest first, then `+N more: rail why <path>`. It shows only
  what the caller may read. The `constraints` section names the expected code
  area; if you change files outside it, say why in your result.
- **Anchor a rule to its code.** When a rule must hold before anyone touches
  some code (an invariant, a "never do this here"), add the note with an anchor:
  `rail change add note "<title>" --anchor src/billing/charge.py`, or
  `--anchor src/billing/charge.py:Charger.round` for a symbol, or
  `--anchor 'src/billing/**'` for a glob (up to 20 per document;
  `rail change update <slug> --anchor ...` replaces them, `--no-anchors`
  clears them). A live anchored rule (not superseded) comes first in every brief
  and in `rail why` for that code, marked `[anchored <anchor>]`, even before
  anyone has changed the file. An item's own anchors name the code it is about
  and seed its predicted code area. `rail ops doctor` reports
  `anchor_unresolved` when the code an anchor names is gone and, once,
  `anchor_unchecked` when it cannot tell; read its warnings in CI after the code
  graph refresh so a rename cannot silently drop a rule.
- **Scope drift is reported, never enforced.** A candidate's response carries
  `outside_area`: `inside`, `outside` with the changed files that are neither
  anchored, predicted, callers, tests reaching them nor in a Check's input globs
  (at most 20 and a count), or `not assessed` when nothing was predicted. The
  review brief's `evidence` section repeats it as one `scope:` line next to the
  result text. It is computed when read and stored nowhere.
- **The project's words.** `--alias "<phrase>"` on an item or a note (1 to 12
  phrases, 1 to 6 words each, whole-word matching, no stemming) lets `rail show`,
  `rail why` and `rail read map --find` take a phrase, and lets a brief seed its
  predicted area from the anchors of the documents whose alias its text holds.
  `--alias` replaces the list and `--no-aliases` clears it. Aliases grow from
  misses: a phrase that finds nothing is `NOT_FOUND` with
  `once you find it: rail alias propose "<phrase>" <slug>`. A proposal is a
  record that never edits its target; `rail overview` lists it until someone
  with write reach on the target runs `rail alias accept <record>` or
  `rail alias reject <record>`. Accepting adds the phrase and resolves the
  proposal in one commit. `rail ops doctor` warns with `alias_conflict` when two
  live documents claim one phrase.
- **`rail read map <item>`** adds *Code touched*: the folders its branch's
  candidates changed files in, with file counts.
- **Implementers never write the store.** They state decisions in
  `what_happened` and the CTO records them.

### Upgrading a store that has a code map

Stores made with the earlier packs keep working: while the implementer profile
still pins the `code-map` skill, a candidate keeps allowing `code` notes in a
candidate. `rail ops doctor` reports `code_map_not_adopted` (info). Run
`rail --actor human ops codegraph adopt` (`--dry-run` first if you like) to
rewrite the cto, implementer and reviewer profiles and the `review-checklist`
skill and to delete the `code-map` skill copies. A copy you edited is left
alone and listed under `customized` with its difference from the pack. Existing
`code` notes stay as hand-written intent notes, found by their anchors: a note
that still has a `source_path` field is moved into `anchors` by
`rail --actor human ops upgrade`.

## Upgrading an existing video store

The video pack no longer has a `render` item type, and the `queued`,
`running`, `succeeded` and `failed` statuses are gone: a render attempt is an
execution record on the approved shot. A store made before that change keeps
reading, but `rail ops doctor` reports `unknown_preset`, `unknown_status` and
`placement_unresolved` for every old render item and every item left on one of
those statuses, and `rail change move` refuses them. The pack change also
shows as `approval_mismatch` until a human re-approves it. The same reapproval
covers the pack's new `code_graph: none` policy. A team that later wants the
code graph turns it on with a `code_graph:` line in `rail.yaml`, runs
`rail ops codegraph setup`, and reapproves the manifest; the rail never
installs the external tool.

Repair it once, as the human:

1. In each `items/render/<slug>.md`, set `preset: task`, `tags: [task]` and a
   status the pack knows (`dropped` for a render you no longer need).
2. In any other item left on `queued`, `running`, `succeeded` or `failed`, set
   `draft`, `doing`, `done` or `blocked`.
3. `rail ops reindex`, then `rail change repath` to move the old render files
   into `items/task/`.
4. `rail ops doctor` should show no errors. Then
   `rail --actor human approve pack:video` and `rail --actor human approve charter`.

## Upgrading a v1/v2 store

```bash
rail --actor human ops migrate --source <old> --dir <project> --dry-run
rail --actor human ops migrate --source <old> --dir <project>
```

## Bots and workspaces

A **bot** is one role on one anchor, bound to a session (`seat` is the old name).
The rail never spawns it; a harness does. The bot keeps its identity in a
profile actor and its work in a task folder, so context survives a harness
restart or a worker change. The live bot holding the pack's derived master role
is the **root CTO**: it works at the project root with the generated root
`AGENTS.md` and `.agents/skills/`, never in `bots/<master>/`, and its authority
comes from its master session or local credential.

```text
AGENTS.md                             root CTO/master instructions at the project root
bots/<bot>/AGENTS.md                  hosted only: fixed bot identity, protocol and skills index
bots/<bot>/profile.md                 the persona and actor document
bots/<bot>/skills/<name>/SKILL.md     rendered copies of the bot's effective skills
bots/<bot>/journal/<slug>.md          optional cross-task lessons
bots/<bot>/inbox/<slug>.md            handoffs addressed to the bot
tasks/<task>/CONTEXT.md               hosted only: task title, brief snapshot and pointers
tasks/<task>/brief.md                 the task brief, written by the master or human
tasks/<task>/memory/<slug>.md         durable work memory
tasks/<task>/handoffs/<slug>.md       master→task and task→master handoffs
```

A hosted bot's workspace root is `bots/<bot>/`. Its `AGENTS.md` is fixed per bot
- identity, write protocol, profile rules and a skills index relative to that
bot folder - and never names a task slug or brief. Task context is separate:
`tasks/<task>/CONTEXT.md` is a bounded snapshot of the task, and `rail task` or
`rail start` also carry context inline for every bot mode without writing a
file. New stores whose pack declares the bot presets include the `bot:` and
`task:` placement maps; an older store adopts those maps with its next pack
adoption.

A grant chooses one of three workspace modes; `none` is the default:

- **none** — identity and evidence only. The profile is placed; the harness owns
  the rest. Use it when the harness already has a bot system.
- **external** — the harness keeps its working directory. The rail places the
  durable task documents and the bot's documents, and renders no `AGENTS.md`.
- **hosted** — the rail renders `bots/<bot>/AGENTS.md`, copies the bot's
  effective profile and role skills to `bots/<bot>/skills/<name>/SKILL.md`, and
  renders `tasks/<task>/CONTEXT.md` when a hosted task is opened or rendered.
  The harness points each process at the bot folder `bots/<bot>/`; when several
  tasks share that cwd, give each process its own `RAIL_SESSION`, since the
  marker is one file per bot root. `rail bot render` refreshes the persistent
  bot workspace and every open task context; edited copies are reported and
  `--force` is human-only, attested, or a warning for the root CTO.

The daily reads are deltas, not a second workspace:

```text
chief/harness:  rail today → pick → rail bot open <bot> --task <item> --print-env
worker:         rail task → rail task start → work → rail task submit
master:         rail bot grant, rail task assign, rail task brief, rail task handoff
```

`rail today` lists assigned tasks and eligible unclaimed tasks in the bot's
reach in queue order, each entry's spawn command, open handoff pointers and
stale task folders; it omits identity, the brief, skills and memory. The chief
picks a task and runs its spawn command, `rail bot open <bot> --task <item>
--print-env`. A lead delegates a task to a native sub-agent with the read-only,
bounded `rail bot packet <bot> --task <item>` (schema 2): it reports eligibility
booleans, the workspace mode, root and marker path, the hosted bot folder as
`cwd`, the agent surface and visible tools, path-only skill, brief, memory,
open-handoff and context pointers, and the open and completion commands. It
includes no token, session secret, marker content or document body and writes
nothing. `rail task` returns the current step, the evidence it needs, the
waiting or blocked reason, the exact next command, context `{path, text,
truncated}` and pointers to `brief.md` and `memory/`; `rail start` returns the
same bounded context once. A worker in a task workspace does not need `today`
or `whoami`: it reads its workspace files. `rail bot whoami` is a harness
diagnostic, not the first step. The CTO prefers native delegation to track,
plan, steer and delegate work: each bot is a sub-project at `bots/<bot>/` that
knows the project root and store, native messaging is for live coordination,
and a handoff is for durable requests.

One live task session is the claim, opened only through `rail bot open --task`.
A task is eligible when it is in the bot's reach, not terminal, has no live
session holder, is not owned by another bot, and the bot's role can act on its
current status under the compiled workflow or action policy (`task_out_of_reach`,
`task_terminal`, `task_claimed` naming the holder, `task_assigned_other` and
`task_not_actionable` refuse otherwise). There is no lease, heartbeat or
renewal: `rail bot close --task` or `rail bot revoke` frees it, and a successor
opens afterwards. One bot may hold two tasks; two bots cannot hold one task. A
handoff is open until a later handoff answers it with `--reply`; `today` and
`task` list open pointers only. Use native messaging for live coordination and
a handoff only when the message must survive the session or cross harnesses.

A harness writes the printed marker payload
(`{"schema": 1, "store": "<absolute store>", "session": "<token>"}`) as
`.rail-workspace.json` in its workspace root. The rail reads the marker, never
writes it, and never falls back past a found marker. The recorded
`--workspace-path` is evidence only. Spawning, sub-agents, model choice,
worktrees and live messages stay with the harness; the rail models no
sub-agents and no chat bus. The old `rail seat ...` and `rail agent ...`
spellings remain compatibility aliases for `rail bot ...`.

## Roles and bots

A pack's `operating` block, version 2, can declare roles: a lead, one lead per hierarchy level
(sprint lead, scene lead), an implementer and a reviewer, or any names the pack
chooses. A **bot** binds one agent to one role on one anchor - the whole
project or one container. Roles live in the approved pack, so widening a role
changes the semantic digest and needs re-approval.

For one local agent, bind its bot once and drop the token ceremony:

```bash
rail bot enable impl-1 --role implementer --anchor send-invoice
rail read map                           # the agent runs this directly
rail change move <item> <status> --expect <etag>
rail bot show
rail bot disable
```

`bot enable` grants the bot if needed, resets that bot's sessions and writes a
local credential under the store's local directory. The CLI and MCP server use
it for non-terminal callers when no `RAIL_SESSION` is set, so every later
command acts as that bot without an environment variable. The credential is a
local bearer token: any process that can read the store's local directory can
act as the bot. Use an explicit session for a shared or remote store.

For several agents, or a remote environment, use explicit sessions:

```bash
rail bot grant impl-1 --role implementer --anchor send-invoice --workspace external
rail bot list
rail bot open impl-1 --print-env        # set RAIL_SESSION for that bot's process
rail impl-1 next                        # read the store as that bot
rail bot close impl-1
```

In role mode the session token is the identity: `--actor` is refused. A
tokenless caller that is not on a terminal and has no local bot credential has
no bot and an empty reach. `rail bot open <bot> --print-env` prints the
one-time token in its JSON result; export it as `RAIL_SESSION` in the
environment that runs the agent, never by pasting it into a conversation.
A bot sees only its anchor's subtree, the ancestors and shared notes its role
declares, and every write is checked against the same reach. `rail <bot> ...`
is a read-only lens when the session belongs to another bot. The old
`rail seat grant` and `rail seat open` spellings remain aliases.

Human-only actions - using a pack, granting a `human: true` role, and the first
grant when no bot exists yet - need the human on a terminal or through the UI,
or the human's chat approval carried by an agent (below). A bot session on its
own never satisfies these, and neither does the local agent credential, which
is a bot session, not the human. The one exception is the live **root CTO**
seat holding the derived master role: it sees the full operator surface, and a
human-only gate becomes a `human_only` warning in the result (the CLI prints
warnings to stderr and still exits 0) instead of a refusal. It may run without
an attestation or relay the human's chat approval; its records keep the real
CTO actor and never claim a human signature. The hard floor still refuses the
root CTO: it cannot grant or hold a `human: true` role, forge a human signature,
or edit immutable records, audit or evidence. Workers keep the existing role,
reach and human gates. Approval is different: a project-anchored lead bot may
sign it with its own session when the charter allows it, and the record names
the signer and the human it was made for.

The operational tools a human otherwise runs on a terminal accept a chat
attestation, so a human does not have to run the CLI for them: `init`,
`ops migrate`, `ops upgrade`, `ops rollback`, `ops adapters render` (including
`--force` and `--hooks`), `ops sync` and its driver, `ops measure fix`,
`ops codegraph setup`, `ops codegraph refresh` and `ops codegraph adopt`,
`rail pack create`, `ops pack use`, `ops delegate`, `bot enable`, `bot disable`,
`bot grant` (including the first grant and a `human: true` role), `bot render`
(including `--force`) and `bot close`, plus `approve`:

```bash
rail ops upgrade --confirm "UPGRADE store" \
  --approved-by "Ada" --user-approval "Ada approved the upgrade in chat."
rail bot enable impl-1 --role implementer --anchor send-invoice \
  --approved-by "Ada" --user-approval "Ada approved binding the local bot."
rail approve charter --confirmer "Ada" \
  --user-approval "Ada approved the charter." \
  --confirm "APPROVE charter"
```

The agent must have asked in chat first; it passes a quote or faithful summary
of the human's approval. The record keeps `approved_by`, the relayed text, the
agent that relayed it and `verified: false`. This is evidence, not a signature:
an agent that invents the approval can still pass the gate. A charter with
`approval.agents: false` still requires a human signature for `approve`, so chat
attestation cannot open that floor. The same command without `--user-approval`
keeps the older human-channel and delegation behaviour.

A pack can also ask for a per-item consent before a specific action. The agent
asks the human in chat; when the human answers in their own words, the lead
records exactly that answer with
`rail consent <item> --on-behalf-of "<name>" --text "<their words>" --expect <etag>`.
The record is bound to the version the human saw, so an edit needs a new answer.
An action declares `requires: {consent: true}` and refuses without a matching
record. The engine can prove who recorded the consent, not who spoke; the text
is kept verbatim and attributed instead of being reduced to a boolean. The
local web view records the same consent from the Item sheet and signs the
charter from Health.

An approved charter authorizes its live project-anchored lead to run the
operational actions: `ops upgrade`, `ops adapters render` and `ops rollback`. No
extra block is required; each use writes a `delegation.used` record naming the
delegate and the human the approval names.

A `delegation` block may pin that authority to one named lead or narrow it to a
subset:

```yaml
delegation:
  to: portfolio-lead
  actions: [ops upgrade, ops adapters render]   # omit actions for all operational actions
```

The block is part of the charter's approved meaning. While the approval is
current, that live project-anchored bot may run every operational action, or
only the listed subset. A stale approval makes the delegation dormant until a
fresh approval records the edited charter, and a delegate never widens its own
list. `ops pack use`, `ops migrate`, `ops delegate`, `init`, `pack create` and a
`--force` render create, replace or install the boundary that authorizes the
delegate, so they stay human-only on a bot session — but an agent carrying the
human's chat approval may run them attested, as above. A store whose charter
cannot load cannot delegate either: the human repairs it.

Set or narrow it with `ops delegate` (human-only, attested, or a warning for the
root CTO), then approve the edited charter:

```bash
rail show charter                       # copy doc.etag
rail ops delegate portfolio-lead \
  --expect <charter-etag> --confirm "DELEGATE portfolio-lead"
rail approve charter --confirm "APPROVE charter" --confirmer "<you>"
```

Repeat `--action` to narrow the block; omit it to cover every operational
action. Remove the block with `--remove` to restore the default for the live
lead; the approval becomes stale until you approve the edited charter again.

A store whose pack
declares no roles keeps the name-based `--actor` behaviour unchanged; there
the bot commands and the lens refuse with "this pack declares no roles" and
point at `rail ops pack use`.

To opt a pack into role mode, write a draft with starter roles and select it:

```bash
rail ops pack create --name mine --from scrum --roles
rail ops pack use --name mine --expect <rail-yaml-etag> \
  --confirm "USE PACK mine"
```

Run the pack switch yourself in a terminal: role mode refuses `--actor`, and a
session is never human. The generated roles are a starting point; edit them in
the draft before the new pack is approved. The human's first project bot
can then be granted; after that, a lead may grant only the roles its own
`can.grant` lists and only inside its write reach.

## Several projects

When several repositories need to land together, run one master store with the
`portfolio` pack (`rail init --pack portfolio`) and keep each child project in
its own repo and `context-rail/` store. The master store tracks cross-project
`component`, `slice`, `release`, and `contract` notes, while each child keeps
its own pack, workflow, and history — whether the child repos are git submodules
inside the master checkout or sibling folders next to it, and whether or not a
child uses roles.

The human grants each project's CTO a `component-cto` bot anchored on its
`component`. That bot plans and moves its own slices up to `integrating`,
declares and runs `store` checks bound to the child's committed items, and files
reports; `portfolio-lead` verifies slices through `item_done` and ships each
`release` through `release`.

For one local agent working in both stores, bind each store once and skip the
environment variables:

```powershell
rail --store child/context-rail bot enable cto-1 --role lead --anchor project
rail --store master/context-rail bot enable auth-cto --role component-cto --anchor auth
rail --store ../master/context-rail next
```

Each store's CLI call uses that store's local credential. For several agents or
a remote environment, give each store its own session variable with
`--session-env NAME` so a child CTO keeps its child token in `RAIL_SESSION` and
its master token in a named variable such as `RAIL_SESSION_PORTFOLIO`:

```powershell
$env:RAIL_SESSION = (rail --store child/context-rail bot open cto-1 --print-env | ConvertFrom-Json).value.token
$env:RAIL_SESSION_PORTFOLIO = (rail --store master/context-rail bot open auth-cto --print-env | ConvertFrom-Json).value.token
rail --store ../master/context-rail --session-env RAIL_SESSION_PORTFOLIO next
```

## Layout

| Path | Owns |
|---|---|
| `src/context_rail/kernel/` | pure rules, no I/O |
| `src/context_rail/store/` | the only write path + SQLite cache |
| `src/context_rail/gateway/` | tool table, permissions, envelope |
| `src/context_rail/model/` | compiler, placement, operating model |
| `src/context_rail/packs/` | `basic`, `flow`, `scrum`, `waterfall`, `video`, `portfolio`, `adaptive-contract`, `project-canvas` |
| `web/` | React shell; built into `ui/static` and served by `rail serve ui` |
| `docs/agent-onboarding/` | portable onboarding kit for any harness |
| `skills/` | operator skills (`context-rail*`) for agent skill directories |

## Engine invariants

Every mutation goes through `store.write.commit`; reads never run store commands
or hash source trees (the CLI transport may start the store's background
daemon); `kernel` is pure; unknown pack version, schema, policy
field → refused, never guessed. The full working rules are in
[AGENTS.md](../AGENTS.md).

## Development

```bash
python -m pip install -e .[test]
python -m pytest -q -m "not slow and not perf"          # functional lane
python -m pytest -q -m "perf and not slow" -p no:xdist  # speed budgets (serial)
python -m pytest -q -m slow -p no:xdist                 # 10k-document stores
```

Speed budgets are fixed; a change that needs more time is a bug in the change.
On Windows use `py` for `python`.
