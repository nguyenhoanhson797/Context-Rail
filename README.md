# Context Rail

[![PyPI](https://img.shields.io/pypi/v/context-rail)](https://pypi.org/project/context-rail/)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue)](https://pypi.org/project/context-rail/)
[![CI](https://github.com/nguyenhoanhson797/Context-Rail/actions/workflows/ci.yml/badge.svg)](https://github.com/nguyenhoanhson797/Context-Rail/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/nguyenhoanhson797/Context-Rail/blob/master/LICENSE)

**Keep your AI agents on the rails.**

AI agents are fast until they go off-script. A prompt file is a suggestion an
LLM can ignore. Context Rail turns your git repo into a file-backed workflow
engine: you declare the stages, the evidence each stage owes, the paths work
lives at, and the approvals that cannot be skipped. Your coding tool still runs
the agent; Context Rail decides what counts as done.

![Context Rail's workflow: ask, build, check, approve, done](docs/assets/context-rail-hero.jpg)

The problem is not model speed. It is coordination: agents forget decisions,
lose track of finished work, skip checks and change things nobody asked for.
Context Rail fixes the coordination, not the model. It plans the work, hands
each agent only what its job needs, and refuses to call anything *done* until
the declared checks pass and a separate reviewer signs off. Scope, the quality
bar and irreversible actions still wait for a human yes.

## Shape the work from declarative files

The engine is deliberately small: seven primitives, ten relations, five status
categories. Everything project-specific is data.

```text
rail.yaml     The manifest  → pack name, placement templates, code-graph provider
pack.yaml     The domain    → statuses, transitions, presets, workflows, gates, actions
surface.yaml  The view      → labels, screens, card/filter/column fields, canvas config
charter.md    The bar       → gates, decision rights, budgets, human-only actions
```

- **`rail.yaml` does not run agents or assign models.** It decides where each
  primitive and preset lives (`items/{preset}/{slug}.md`, for example) and which
  pack the store uses.
- **`pack.yaml` is the state machine.** It names the statuses and their
  categories, the allowed moves, the item presets and their fields, and the
  workflow whose quality rule selects a charter gate and its checks.
- **`surface.yaml` is presentation only.** It can relabel a preset, retitle a
  screen or configure the project canvas (`orientation`, `layers`,
  `show_references`, `show_loops`, `default_depth`, `metrics`); it cannot
  introduce a status, a transition, an action or a permission. A presentation
  change keeps approval. A pack, placement or operating change moves the
  semantic digest and needs reapproval.
- **`charter.md` is the quality bar.** Standard gates (`item_done`, `scope_done`,
  `merge`, `release`), pack-declared custom gates, decision rights, budgets and
  the human-only floor live there.

Paths are derived, never supplied. An agent asks for a brief and gets the item,
the checks, the result shape and the exact path its record will take. It cannot
choose a different folder, title or schema.

## Every write passes a fail-closed pipeline

Nothing reaches the store unless it clears the same six stages:

```text
Validate → Authorize → Lock → Atomic write → Record → Index
```

A malformed pack key, an unauthorized actor, a stale etag, a missing gate or a
write outside a bot's reach **halts the write**. A refusal leaves the store
unchanged and names the command that would produce the missing proof. The SQLite
index is only a cache under the git directory; delete it and the next command
rebuilds it from the files.

## What you can build with it

- **Risk-routed changes without test overhead.** The built-in
  `adaptive-contract` pack classifies work as `trivial`, `standard` or
  `critical`. Trivial work gets a build and typecheck; standard work runs the
  existing checks; critical work adds a few boundary, failure-path and smoke
  tests, and a human records approval before the build starts. Lessons are short
  and structural changes are proposed, never auto-applied.
- **Separated builder and reviewer.** A role binds an agent to one project or
  container, with a declared reach and workspace. Role mode uses a bot session
  (or one local credential bound with `rail bot enable`); `seat` is the old
  name. It refuses `--actor` and checks every write against that reach. The
  reviewer is a different actor; the gate refuses self-review and a same-model
  review when the charter requires another model. The code area is review
  evidence, not a sandbox: a diff outside it is a review question the reviewer
  must see.
- **A durable task workspace.** A bot grant chooses `none` (the default),
  `external` or `hosted`. The root CTO/master works at the project root with
  root `AGENTS.md` and `.agents/skills/`, never in `bots/<master>/`. A hosted
  bot works in `bots/<bot>/`, where `bots/<bot>/AGENTS.md` is its fixed
  instruction and `tasks/<task>/CONTEXT.md` is the task context snapshot;
  `rail task` and `rail start` also return task context inline, and `rail bot
  packet` schema 2 gives its path plus the bot folder as `cwd`. `external` keeps
  the harness's own directory and places the task's brief, memory and handoffs;
  `none` uses the rail only for identity and evidence. The harness runs
  `rail today`, opens one task session per item, and the worker runs `rail task`,
  `rail task start`, `rail task submit --body-file <file>` and
  `rail task review --notes-file <file>`. A workspace marker resolves the store,
  bot and task from its root; when one hosted bot works several tasks in its
  shared bot folder, each process uses its own `RAIL_SESSION`. A handoff is a
  durable document rather than a chat message.
- **A relay across models and tools.** State lives in Git, not chat history.
  Plan with one model, implement with another, review with a third. Each
  candidate and result can record the model and harness that produced it; the
  rail stores those facts and never chooses a model for you.
- **Non-coding state machines.** The built-in `video` pack runs
  `scene → shot → storyboard → generating → review → approved → published`.
  Copy a pack with `rail ops pack create` and declare your own vocabulary for
  research, legal drafting, publishing or any other staged process.
- **Several repositories, one queue.** The `portfolio` pack coordinates child
  stores: a master slice is gated on a child's committed, proven item, without
  writing the child store or running git on reads.
- **Requirements traced to delivery.** The `project-canvas` pack links
  requirement, BA document, deliverable and task layers with the `references`
  relation and workflow `requires` gates. A declarative `canvas` block in
  `surface.yaml` draws the layers, reference edges, gates and loop steps; its
  settings are presentation only and keep approval.

## Try it in 5 minutes

You need Python 3.11+ and git.

```bash
python -m pip install context-rail     # Windows: py -m pip install context-rail
cd your-project
rail init --pack basic                 # creates context-rail/ and asks about the project
rail change add task "Write the first task"
rail overview                          # progress, focus, blockers and the next eligible work
rail serve ui                         # the local web view
```

`rail init` writes a `context-rail/` store and asks a few questions about what
you are building. If it reports that approval is missing, approve the brief. A
named lead may sign on the human's behalf; the record names both:

```bash
rail approve charter --confirm "APPROVE charter" --confirmer "Your Name"
```

The local web view (`rail serve ui`) can sign the same approval from Health,
and an Item that needs consent asks for your own words on its sheet.

> [!NOTE]
> Working alone? `rail init --solo` binds one human as the project owner and
> skips the approval ceremony. The quality gates still apply.

### Run one governed work loop

```bash
rail work brief <task>                          # the work order: objective, checks, code area, result shape
# ... your coding tool does the work and commits ...
rail work candidate <task> --commit <sha>       # code changes only
rail work result <task> --body-file <result.md> --commit <sha>
rail check run <task>                           # the declared checks
rail work review <task> --verdict approve --notes-file <review.md>
rail change move <task> done --expect <etag>
```

The old `rail loop brief|candidate|result|review|report` spellings still work.
For research or discovery, skip `candidate` and leave the commit out of
`rail work result`; never fabricate a commit. The result body is capped at
256 KiB, needs its ordered `##` sections, and can open with a small effort block
naming `duration_s`, `usage`, `model` and `harness`. See the
[loop skill](skills/context-rail-loop/SKILL.md) for the exact contract.

A pack v3 can also model the run itself. A **loop** groups a task set under a
compiled recipe and gates each step; only the master or the human runs
`rail loop new|start|advance|done|drop`. Workers read `rail read loops` and act
through `rail task`, which names the current step and the evidence it needs.

## Connect your tools

Context Rail speaks one JSON envelope over the CLI, MCP and a local web UI. It
works with Claude Code, Codex, opencode, Cursor, Gemini CLI, Droid and any MCP
client. Your harness keeps its own agents, worktrees and models.

```bash
rail serve mcp     # MCP server for your coding tool
rail serve ui      # token-protected local dashboard
```

The rail never launches an agent. It hands out the brief and records the result.

An agent's day on the rail is four steps:

1. `rail start`: who you are, your task and its brief, anything left
   unrecorded, and the next command. Every response about an item carries a
   `next_step` that names the one after it.
2. Work in your own tool.
3. `rail task submit --commit <sha> --body-file <md>`: records the candidate and
   the result in one call (`-` reads the body from stdin).
4. `rail pending` before you stop: it lists unrecorded work with the command
   that records each piece.

`rail serve mcp` lists about 16 tools to a bot and the lead tools to everyone
else, so a session does not load the whole table; `--audience full` lists every
tool, and an unlisted tool stays callable. A human can run
`rail ops adapters render --hooks` once to write Claude Code session hooks that
run `rail start` and `rail pending` for the agent.

## Built-in packs

Start with a built-in pack, or copy one into your store and make it yours:

| Pack | Designed for | How work flows |
|---|---|---|
| `basic` | Getting started, small projects | todo → doing → done |
| `flow` | Continuous delivery, no sprints | backlog → ready → building → review → shipped |
| `scrum` | Teams working in sprints | goal → scope → sprint → story → task |
| `waterfall` | Projects with distinct phases | planned → designing → building → testing → done |
| `video` | Video and content production | scene → shot: storyboard → generating → review → approved → published |
| `portfolio` | Several projects coordinated from one master store | component → slice, gated by child store checks |
| `adaptive-contract` | Risk-aware code changes without test overhead | classify trivial, standard or critical → contract → build → proportionate checks → lesson |
| `project-canvas` | Projects traced from requirements through BA documents to deliverables and tasks | requirement → BA document → deliverable → task, with reference gates and a layered project canvas |

Want your own words or steps?

```bash
rail ops pack create --name <name> --from basic
```

Edit the copy, then switch with `rail ops pack use` (human-only, or attested
with the human's chat approval). Relabelling a
preset, retitling a screen or configuring the canvas never needs re-approval;
changing a transition, placement, preset, quality `requires` or operating
block does.

## Why it holds up

- **Files are the truth.** The store is Markdown, JSON records and `rail.yaml`
  in your repo. SQLite is only a cache under the git dir.
- **One write path.** CLI, MCP and UI all go through validate → authorize →
  lock → atomic write → record → index. No lost updates; every retry is safe.
- **Fail closed.** An unknown pack key, manifest schema or policy field is
  refused, never guessed.
- **Agents never read `pack.yaml`.** The compiler turns the pack into one
  model; agents ask `rail next`, `rail read show`, `rail why`, `rail explain`
  and `rail model`.
- **Project shape is data.** Sprints, phases and scenes are pack data, not
  engine code, so one engine runs any of them.
- **Your project stays yours.** Plain files, no server account, no lock-in.

## Learn more

- [How Context Rail works](https://github.com/nguyenhoanhson797/Context-Rail/blob/master/docs/how-it-works.md): architecture, operating model, commands, surfaces
- [Bots and workspaces](https://github.com/nguyenhoanhson797/Context-Rail/blob/master/docs/how-it-works.md#bots-and-workspaces): task folders, sessions, reach and the compat rule
- [The seven building blocks](https://github.com/nguyenhoanhson797/Context-Rail/blob/master/docs/building-blocks.md): the visual model and two worked examples
- [User guide](https://github.com/nguyenhoanhson797/Context-Rail/blob/master/docs/context-rail-v3-guide.html): diagrams and a zero-to-daily walkthrough
- [Interactive engine graph](https://github.com/nguyenhoanhson797/Context-Rail/blob/master/docs/context-rail-v3-engine-graph.html)
- [Agent onboarding kit](https://github.com/nguyenhoanhson797/Context-Rail/blob/master/docs/agent-onboarding/README.md): set up any agent harness
- [Operator skills](https://github.com/nguyenhoanhson797/Context-Rail/blob/master/skills/README.md): drop-in skills for your agents
- [Upgrading from v1/v2](https://github.com/nguyenhoanhson797/Context-Rail/blob/master/docs/how-it-works.md#upgrading-a-v1v2-store)

The test lanes, speed budgets and working rules are in
[How Context Rail works](https://github.com/nguyenhoanhson797/Context-Rail/blob/master/docs/how-it-works.md#development)
and [AGENTS.md](https://github.com/nguyenhoanhson797/Context-Rail/blob/master/AGENTS.md).

## License

MIT License. See [LICENSE](LICENSE).
