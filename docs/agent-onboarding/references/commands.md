# Command and tool reference

Two names exist for most operations:

- **CLI surface names** are the documented, grouped names (`rail read status`,
  `rail change add`).
- **Canonical tool names** are what the gateway, MCP server, stored profiles and
  recorded history use (`status`, `add`). MCP clients call these.

Both work on the CLI: every flat name is accepted and rewritten to its grouped
surface. MCP keeps the canonical names; do not send grouped aliases to an MCP
server.

## Global contract

```text
rail [--store PATH] [--actor NAME] [--session-env NAME] [--no-daemon] <command> [flags]
rail --version
```

- Global options go **before** the command.
- `rail --version` prints the version of the code it actually ran and exits.
  `pip show context-rail` reports the metadata for the interpreter pip runs
  in; if the two differ, two installs exist. Compare `py -m pip show
  context-rail` with the same launcher you use for `rail`, and remove the stale
  one rather than guessing which number is real.
- Without `--store`, the nearest `context-rail` folder above the current
  directory is used.
- `--actor` defaults to `RAIL_ACTOR`, then `human`; human-only tools require an
  explicitly named human (`--actor human` or `RAIL_ACTOR=human`). A store whose
  pack declares roles refuses `--actor`: the session token is the identity
  there.
- An approved charter authorizes its live project lead to run `ops upgrade`,
  `ops adapters render` and `ops rollback`. A `delegation` block may pin that to
  one named lead or narrow it to a list (`delegation: {to: <bot>, actions:
  [...]}`; omit `actions` for every operational action). Every use writes a
  `delegation.used` record naming the delegate and the human. `ops pack use`,
  `ops migrate`, `ops delegate`, `init`, `pack create` and a `--force` render
  stay human on a bot session, but an agent may run them with the human's chat
  approval (below).
  Set or narrow it as the human (name mode: prefix `--actor human`; role mode:
  run on a terminal with no session, or attested with `--approved-by`/
  `--user-approval`), then approve the edited charter:

  ```bash
  rail ops delegate <bot> --expect <charter-etag> \
    --confirm "DELEGATE <bot>"
  rail approve charter --confirm "APPROVE charter" --confirmer "<you>"
  ```

  Repeat `--action` to narrow; remove the block with `--remove` to restore the
  live lead's default.
- The operational tools (`init`, `ops migrate`, `ops upgrade`, `ops rollback`,
  `ops adapters render`, `ops sync`, `ops pack use`, `ops delegate`,
  `bot enable`, `bot grant` and friends) also accept a chat
  attestation: the agent passes the human's exact words as
  `--user-approval "<their words>"` plus `--approved-by <human>`. The record names the human, the verbatim text and the
  agent, and marks the claim `verified: false`. It is evidence, not a
  signature; a charter with `approval.agents: false` still requires a human
  signature for `approve`.
- `--session-env NAME` reads the call's session token from environment variable
  `NAME` instead of `RAIL_SESSION`; invalid variable names or unset/empty
  values are refused without falling back.
- `--no-daemon` (or `RAIL_NO_DAEMON=1`) bypasses the loopback RPC daemon.
  `RAIL_DAEMON_TIMEOUT_MS` tunes the wait (default 2000 ms) and
  `RAIL_DAEMON_IDLE_S` the idle time before it exits (default 600 s).
- Every command prints one JSON envelope and exits `0` success, `1` refusal,
  `2` infrastructure failure.

```json
{"ok": true, "value": {}}
{"ok": false, "error": {"code": "CONFLICT", "message": "...", "details": {}}}
```

Writes accept `--key` for idempotency: the same key returns the same record.
Writes that change a document accept `--expect <etag>`; a stale etag is refused.

## Daily surface

```text
rail init [--dir DIR] [--pack NAME] [--root DIR] [--scaffold] [--dry-run] [--code-graph PROVIDER]
          [--no-approve] [--no-git-drivers] [--harness ID]... [--confirmer NAME]
          [--interview | --answers-file FILE | --draft-file FILE]
          [--solo] [--key KEY]
rail import <file> [--dry-run] [--key KEY]
rail approve <target> --confirm "APPROVE <target>" --confirmer NAME [--user-approval "WORDS"] [--expect DIGEST]
rail consent <item> --on-behalf-of NAME --text "WORDS" --expect ETAG
rail overview [--max-chars N] [--item-limit N]
rail read status
rail read map [<item>] [--depth N] [--find WORDS] [--since ISO] [--max-chars N]
rail read loops [<loop>] [--max-chars N]
rail read digest [--since ISO] [--limit N] [--max-chars N]
rail read find [--primitive P] [--preset P] [--tag T] [--status S]
               [--category C] [--text Q] [--rel [in:|out:]REL=SLUG]...
               [--limit N] [--offset N]
rail read show <slug> [--path PATH] [--body-chars N]
rail alias propose "<phrase>" <slug> [--key KEY]
rail alias accept <record> [--key KEY]
rail alias reject <record> [--reason TEXT] [--key KEY]
rail read ledger [--item SLUG] [--profile NAME] [--since ISO] [--limit N]
rail model
rail types [--item SLUG] [--limit N]
rail next [--item SLUG] [--all] [--into CONTAINER] [--focus-only]
rail explain <name> [--limit N]
rail why <slug>
rail gate [--warnings-as-errors]
```

`approve` target is `charter`, a protected slug, or `pack:<name>`. Approval
binds to the semantic digest. A named lead signs by default; add `--actor human`
for a human signature. The record carries `signer`, `signer_kind`, `channel` and
`on_behalf_of`; `--confirmer` names the human the approval is for. A charter with
`approval.agents: false` accepts only a human signature. When an agent records
the approval from the human's chat answer, add `--user-approval "<their exact
words>"`: the record keeps that text and `verified: false`, and still refuses
when `approval.agents` is false.

`consent` records a human's explicit go-ahead for one item version, in their
own words: `--text` is what they said, `--on-behalf-of` names them, and
`--expect` is the item etag they saw. A named lead records it; the record names
the agent that called as `signer` and the human as `on_behalf_of`. An edit to
the item makes the consent stale, so a pack action that requires consent (such
as `approve-critical`) waits for a new one. `approval.agents: false` keeps
consent human-only too.

`init --answers-file` runs the same stages as the resumable pipeline: it writes
the picture and workspace, renders the selected agent harnesses, installs the
git drivers, and returns every stage plus the next steps. Add `--confirmer NAME`
with the `--confirm` phrase to record the charter approval in the same call;
without it, approval stays missing and `rail approve ...` does it later.
`--answers-file` and `--draft-file` share one JSON shape, documented under
[The picture file](../README.md#the-picture-file). `--dry-run` plans the stages
but does not read the picture file.

`import <file>` validates and imports a JSON file exported by the
`context-rail-project-picture` skill: either a picture schema 1 (into a store
without a picture) or a work-plan bundle schema 1 (all documents in one commit).
`--dry-run` validates and prints the planned slugs or paths without writing.
Unknown presets, duplicate slugs, malformed fields, bad relation endpoints and
pack mismatches refuse the whole file.

`model` prints the compiled operating model, presentation labels/screens/canvas
config and its three digests.

`read find` accepts only the pack's declared presets and statuses. Repeat
`--rel` to require every relation filter; `REL=SLUG` (or `out:REL=SLUG`)
matches documents whose outgoing `REL` points at `SLUG`, while
`in:REL=SLUG` matches documents the slug points at through `REL`. `--limit N`
(1-100) and `--offset N` page through the full list; the result reports
`total`, `offset` and `omitted` (rows remaining after this page).

`overview` is the bounded daily page. `read status` is the machine view.
`read map` is the project map: the focus path, progress, next and the work
tree with markers and rollups; `<item>` reads one branch with its etag,
`--find` locates words with their branch, `--since` marks what changed. In a
pack v3 each task also carries its live loop and current step, and each loop is
rolled up. `read loops [<loop>]` is the loop-first view: every live loop as one
lane with recipe, current step, owner, per-task evidence and blockers.
`read show`, `why` and `read map --find` also take a phrase an item or note holds
as an alias (`--alias` on `add`/`update`; it replaces the list, `--no-aliases`
clears it). A phrase nothing holds is `NOT_FOUND` with the hint
`once you find it: rail alias propose "<phrase>" <slug>`. A proposal never edits
its target; `overview` lists it until someone with write reach on the target runs
`alias accept` or `alias reject`. A candidate's response carries `outside_area`,
the changed files outside the item's expected code area.
`read show --path PATH` selects one document when several share a slug, such as
a skill copied into each profile. `types` is role-aware with `--item`. `next` is
focus-aware: `--all` ignores the queue scope but never a gate, claim or
permission; `--into` overrides the focus for one call; `--focus-only` filters.
`explain` accepts a preset, a workflow or an action.

`report` files the one structured report a run owes. `triage` clusters the
unclaimed reports by fingerprint; `--report ID --acknowledge` records a
deliberate acknowledgement for one report that has not reached the recurrence
threshold, writes a `report.triaged` record and clears the doctor warning.

## Bots and workspaces

```text
rail bot enable <bot> --role ROLE --anchor SLUG|project [--profile NAME]
rail bot show [<bot>]
rail bot disable

rail bot list [--all]
rail bot grant <bot> --role ROLE --anchor SLUG|project [--profile NAME]
                [--workspace none|external|hosted] [--key KEY]
rail bot revoke <bot> [--key KEY]
rail bot open <bot> [--task ITEM] [--workspace-path PATH]
                    [--ttl-hours N] [--print-env]
rail bot close [<bot> | --all] [--task ITEM]
rail bot whoami
rail bot packet <bot> --task <item>
rail bot render <bot> [--force] [--key KEY]
rail bot journal add <title> [--text TEXT] [--key KEY]
rail bot journal show [<slug>] [--body-chars N] [--limit N]
rail bot handoff <bot> --text TEXT [--reply SLUG] [--key KEY]
rail <bot> [command ...]

rail today [--limit N]
rail task [<item>] [--limit N]
rail task start [<item>] [--key KEY]
rail task submit [<item>] [--commit SHA] --body-file FILE
                  [--outcome completed|partial|blocked|failed] [--key KEY]
rail task review [<item>] [--commit SHA] [--result ID] --verdict approve|reject
                  [--notes-file FILE] [--key KEY]
rail task block [<item>] --reason TEXT [--key KEY]
rail task note [<item>] "<title>" --text TEXT [--key KEY]
rail task brief [<item>] [--text TEXT | --body-file FILE] [--key KEY]
rail task assign [<item>] --bot BOT [--key KEY]
rail task handoff [<item>] --text TEXT [--reply SLUG] [--key KEY]
```

- A **role** comes from the pack's `operating.roles` (version 2). A **bot** is
  one role on one anchor: `project` or one container slug. `seat` is the old
  name. The compatibility spellings `rail seat list`, `rail seat grant`,
  `rail seat revoke`, `rail seat open`, `rail seat close`, `rail seat show`,
  `rail <seat>`, `rail agent enable`, `rail agent show` and
  `rail agent disable` still resolve.
- `rail bot enable` is the one-step path for one local agent: it grants the bot
  if needed, resets its sessions and writes a local credential. The CLI and MCP
  server use that credential for non-terminal callers; the bot then runs
  commands directly, with no `RAIL_SESSION`. It needs the human on a terminal
  or the UI, or the human's attested chat approval, because it binds the
  store's authority. `rail bot show` reports the bot; `rail bot disable`
  closes and removes the credential. The credential is a local bearer token: any
  process that can read the store's local directory can act as the bot, so use
  explicit sessions for a shared machine or remote store.
- `rail bot grant` is human-only for a `human: true` role and for the first
  grant when no granting bot exists, unless the caller carries the human's
  attested chat approval or is the live root CTO (a `human_only` warning still
  applies to the hard floors). After that a bot may grant only a role its
  own `can.grant` lists and only inside its write reach. Revoking a bot closes
  its sessions and every bot it granted. `--workspace` defaults to `none`;
  `external` and `hosted` are explicit opt-ins and must fit the role's
  `workspace` ceiling (`none`, `read` or `write`). New stores of packs declaring
  bot presets include the `bot:` and `task:` placement maps; older stores adopt
  them on their next pack adoption.
- `rail bot packet <bot> --task <item>` (schema 2) is a read-only, bounded
  launch packet for a lead delegating to a native sub-agent: eligibility
  booleans, workspace mode/root/marker path (hosted `cwd` is the bot folder),
  visible agent-surface tools, path-only
  skill/brief/memory/open-handoff/context pointers, and the open and completion
  commands. It writes nothing and carries no token, session secret, marker
  content or document body.
- `rail bot open` writes a session. `--print-env` includes its one-time token
  and the workspace-marker payload in the JSON result; export the token as
  `RAIL_SESSION` in the environment that runs the bot, never by pasting it into
  a conversation. Sessions expire after `--ttl-hours` (default 12). One live
  session per task is the claim and `rail bot open --task` is the only claim
  path: the task must be in the bot's reach, not terminal, unclaimed, not
  owned by another bot, and actionable for its role under the compiled
  workflow or action policy (`task_out_of_reach`, `task_terminal`,
  `task_claimed` naming the holder, `task_assigned_other`,
  `task_not_actionable`). There is no lease, heartbeat or renewal; `bot close
  --task` or `bot revoke` frees it. A bot may hold two tasks; two bots cannot
  hold one task.
- `rail bot render` refreshes a hosted bot's `bots/<bot>/AGENTS.md`, effective
  `bots/<bot>/skills/<name>/SKILL.md` copies and open `tasks/<task>/CONTEXT.md`
  files. Unedited copies refresh; an edited copy refuses the batch. `--force`
  is human-only, attested, or a warning for the root CTO.
- `rail <bot> ...` is a lens. With that bot's own session it reads and writes as
  the bot; with another bot's session it is read-only and allowed only when the
  target anchor is in the caller's read reach; with no session on a terminal it
  is a read-only view. A lens never widens the caller's reach.
- In role mode a caller with no session, no local bot credential and no terminal
  has read tools and an empty reach; enable the local bot or open a session to
  read or write. `--actor` is refused.
- Human-only actions need the human on a terminal or the UI channel, or an
  agent carrying the human's attested chat approval; a session caller on its
  own is never human. This covers `ops migrate`, `ops pack use`, `init`,
  `pack create`, a `human: true` grant and the first bootstrap grant. The live
  root CTO seat holding the derived master role is the exception: it sees the
  full operator surface, and a human-only gate becomes a `human_only` warning
  in `warnings` (CLI prints it to stderr and still exits 0) instead of a
  refusal; it may run unattested or relay a quote or faithful summary of the
  human's chat approval with the real CTO actor and `verified: false`. It still
  cannot grant or hold a `human: true` role, forge a human signature or edit
  immutable records/audit/evidence; workers keep the existing role, reach and
  human gates. `ops upgrade`, `ops adapters render` and `ops rollback` are
  available to the caller's live lead bot while the charter approval is
  current; a `delegation` block may narrow or pin them. The lead runs them and
  a `delegation.used` record names the delegate and the human. `approve` is
  different: a project-anchored lead bot may sign it with its own session when
  the charter allows it (`approval.agents: true`, the default). For the
  operational tools and `approve`, an agent may instead pass a quote or
  faithful summary of the human's chat approval as `--user-approval` (and
  `--approved-by`); the record marks the claim unverified and still refuses
  `approve` when `approval.agents: false`.
- A pack without `roles` stays in compat mode: the name-based `--actor`
  behaviour is unchanged and the bot commands / the lens refuse with "this pack
  declares no roles", pointing at `rail ops pack use`.
- `rail ops pack create --roles` writes a draft with operating version 2 and
  starter roles, and does not select it. It refuses a version-1 source and an
  extending pack that has no own `operating` block. Select the draft with the
  human-only `ops pack use` (or attested with the human's chat approval).
- In a role-mode store, run `ops pack use` yourself in a terminal (or through
  the UI), or attested with `--approved-by`/`--user-approval`; `--actor` is
  refused and a session on its own is never human. A project-anchored
  lead bot may sign `approve` with its own session; other bots cannot.

### The bot day and the three workspace modes

`rail today` is the bot-scope delta for the chief/harness: assigned tasks in
queue order, the spawn command, open handoff pointers and stale task folders.
It lists no identity, brief, skills or memory. The chief picks a task and opens
one session with `rail bot open <bot> --task <item> --print-env`.

A worker in a task workspace does not need `today`: the marker resolves the
store, bot and task, and `rail task` returns the current step, the evidence that
step needs, the waiting or blocked reason, the exact next command, `context`
(`path`, `text`, `truncated`) and pointers to `brief.md`/`memory/`; `rail start`
returns the same bounded context once. In a pack v3 the step comes from the
task's live loop; `task start`, `task submit` and `task review` act only at that
step, and `today` adds the live loop, recipe and step to each assigned task.
The normal worker day is `rail task` → `rail task start` → work → `rail task
submit --body-file <file>`; review uses `--notes-file <file>`, not `--body` or
`--notes`. `rail bot whoami` is a diagnostic for a harness, not the first step.
The CTO prefers native delegation to track, plan, steer and delegate work: each
bot is a sub-project at `bots/<bot>/` that knows the project root and store,
native messaging is for live coordination, and a handoff is for durable
requests.

- `none` (the default) — identity, session and records only. No rendered
  workspace and no task documents; the harness owns the context.
- `external` — the harness owns the working directory. The rail places the
  task's durable documents and the bot's documents; it renders no `AGENTS.md`.
- `hosted` — the bot workspace root is `bots/<bot>/`: the rail renders
  `bots/<bot>/AGENTS.md` (fixed identity, protocol, profile rules and relative
  skills index), copies effective skills to `bots/<bot>/skills/<name>/SKILL.md`
  and renders `tasks/<task>/CONTEXT.md` when a hosted task is opened or
  rendered. The root CTO/master works at the project root with root `AGENTS.md`
  and `.agents/skills/`, never in `bots/<master>/`.

The harness writes the printed marker payload
(`{"schema": 1, "store": "<absolute store>", "session": "<token>"}`) as
`.rail-workspace.json` in its workspace root (the bot folder for hosted, the
project root for the master); the rail reads it, never writes it, and never
falls back past a found marker. When several hosted tasks share one bot-folder
cwd, give each process its own `RAIL_SESSION`; the marker is one file per bot
root and is only needed for a task that relies on cwd. `--workspace-path` is
recorded evidence only. A handoff is open until a later handoff answers it with
`--reply`; `today`/`task` list open pointers. Spawning, sub-agents, model
choice, worktrees and live messages stay with the harness; the rail models no
sub-agents and no chat bus.

## Execute loops

```text
rail loop new <preset> "<title>" --recipe NAME [--key KEY]
rail loop add <loop> <task> [--key KEY]
rail loop remove <loop> <task> [--key KEY]
rail loop start <loop> [--key KEY]
rail loop advance <loop> [--key KEY]
rail loop done <loop> [--key KEY]
rail loop drop <loop> [--key KEY]
rail loop show <loop> [--limit N]
rail read loops [<loop>] [--max-chars N]
```

A pack v3 declares loop presets and a recipe catalog; a loop is an execution
overlay over a task set, and membership is the `runs_in` relation. Only the
master or the human runs `loop new|start|advance|done|drop`; a bot never does.
`loop add` and `loop remove` are draft-only.

A recipe's step kinds are `plan`, `test_plan`, `work`, `review`, `human` and
`gate`; `plan` and `test_plan` come before `work`, and `review` after it. The
loop stores its current step, and `loop advance` refuses until every member
task carries that step's evidence:

- Start gate: every executable leaf of a v3 pack starts only inside exactly one
  live loop. `rail task start` refuses with `loop_required` otherwise, and a
  create that lands in an active status must already name its loop in
  `--rel runs_in=<loop>`.
- Step gate: `task submit` records only the `work` step, and only after
  `task brief` exists (`brief_required`); `task review` records only `review`.
  Candidate, result and review evidence outside the current step is refused.
- `test_plan` writes a check selection at step entry: `named` checks, every
  declared check, or the checks whose declared input globs cover the code the
  loop's tasks touched. `code_touch` needs the code graph.
- A `human` step needs `rail consent <loop> --step "<declared name>" ...`; the
  consent record names the loop and step and is version-bound.
- A `gate` step passes only when the charter gate it names is satisfied.

`rail read loops [<loop>]` is the loop-first read: every live loop as a lane
with recipe, current step, owner, per-task evidence and blockers. `rail read
map` marks each task with its loop and step and rolls each loop up; a `canvas`
screen in `surface.yaml` draws a layered tree with reference edges, gate
requirements and optional loop lanes/step chips. Its optional `canvas:` block
(`orientation`, `layers`, `show_references`, `show_loops`, `default_depth`,
`metrics`) is presentation only and keeps approval.
`rail today` adds each assigned task's live loop, step and state; `rail task`
returns only the current step and the evidence it still needs.

## Change surface

```text
rail change add <preset> "<title>" [--rel REL=SLUG]... [--tag TAG]...
                 [--set KEY=VALUE]... [--body-file FILE] [--confirm PHRASE]
                 [--key KEY]
rail change update <slug> --expect ETAG [--set KEY=VALUE]... [--tag TAG]...
                    [--body-file FILE] [--confirm PHRASE] [--key KEY]
rail change move <slug> <status> --expect ETAG [--resolution TEXT]
                 [--confirm PHRASE] [--key KEY]
rail change propose <slug>=<status>... [--reason TEXT] [--key KEY]
rail change link <src> <rel> <dst> --expect ETAG [--remove | --replace] [--reason TEXT]
                 [--confirm PHRASE] [--key KEY]
rail change rename <old> <new> [--confirm "APPROVE <slug>"] [--key KEY]
rail change repath [--dry-run] [--confirm "APPROVE <slug>"] [--key KEY]
rail do <action> [--item SLUG] [--etag ETAG] [--set NAME=VALUE]... [--key KEY]
```

- `change add` is positional: preset, then title.
- `change update` tag edits use `+TAG` / `-TAG`.
- `change move` enforces the item's workflow; a move into a `done` category
  runs the charter's done gate.
- `change propose` records status changes without moving anything: an agent
  may propose any status its workflow declares, even one it cannot reach yet
  (a done status without a loop). One open proposal per target; a human
  applies or rejects the queue with `ops apply` / `ops reject`.
- `change link` adds or removes one relation; `--reason` records a reversible
  decision. `--replace` makes `dst` the only target: with `part_of` it moves the
  whole branch, descendants included, to a new parent in one write.
- `references` links an item or loop to an item (`--rel references=<dst>` on
  `change add`, or `rail change link <src> references <dst> --expect <etag>`).
  A workflow quality rule may declare `requires` reference requirements: the
  move passes only when referenced items of the declared preset are in allowed
  states/category, unreadable/dangling references block, and a loop's
  references apply to every task in it. Passing a gate snapshots the references
  in `status.changed`; later changes make that snapshot stale on `why`, cards,
  the map and the UI. Onboarding seeds every gate a workflow names, custom ones
  with all four flags false and reference-only enforcement.
- `change repath` lists and applies every move the current placement implies.
- `do` runs one declarative pack verb through the gateway as the caller.

## Checks, reports and the work loop

```text
rail check declare <slug> --spec-file FILE --expect ETAG|absent [--target ITEM]
                    [--confirm "APPROVE <slug>"] [--key KEY]
rail check run <target> [--worktree PATH] [--verdict pass|fail]
                 [--evidence RECORD]... [--confirm PHRASE] [--key KEY]
rail work brief <item> [--role implementer|reviewer] [--commit SHA] [--max-chars N]
rail work result <item> --body-file FILE [--commit SHA] [--outcome completed|partial|blocked|failed]
                 [--set KEY=VALUE]... [--model TEXT] [--harness TEXT] [--key KEY]
rail work candidate <item> --commit SHA [--base SHA] [--profile NAME] [--model TEXT]
                    [--harness TEXT] [--usage NAME=NUMBER|unknown]... [--duration SECONDS]
                    [--key KEY]
rail work review <item> [--commit SHA] [--result RECORD_ID] --verdict approve|reject
                 [--notes-file FILE] [--set KEY=VALUE]... [--model TEXT] [--harness TEXT]
                 [--key KEY]
rail work report [item] [--candidate SHA] --report-file FILE [--key KEY]
rail work triage [--limit N] [--report ID] [--acknowledge] [--key KEY]
rail work execution <target> --action NAME --state running|succeeded|failed|cancelled
                    [--output FILE]... [--error WHY] [--key KEY]
```

The old `loop` group spellings (`brief`, `result`, `candidate`, `review`,
`report`, `triage`, `execution`) still resolve to the same tools for one
release; `loop` now names the modeled run in the execute-loops surface.

`check run` on an item runs every executable check it declares, including
`result` checks (file-only verification of the current completed producer
Markdown result) and `store` checks verified against committed items in child
stores. A `human` check needs `--verdict` and the typed phrase. The rail never
launches an agent: your tool does the work with its own sub-agents, then records
its Markdown result with `work result` (preceded by `work candidate` when code
changed; discovery/commitless work leaves `candidate_commit` null; the old
`loop result`/`loop candidate` spellings still work). Bodies are
capped at 256 KiB (`262,144` bytes) with ordered nonempty `##` headings. The
body may open with a leading `---` effort block (`duration_s`,
`usage: {tokens: ..., requests: ...}`, `model`, `harness`); `unknown` is
allowed for an unreported counter, money is not a counter, and
`--model`/`--harness` may not name a fact the block already names. You
merge in git yourself.

## Operations

```text
rail ops doctor [--repair] [--fix] [--dry-run]
rail ops reindex [--full]
rail ops upgrade [--dry-run] [--text] [--confirm "UPGRADE store"]
                 [--approved-by NAME --user-approval "WORDS"]
rail ops upgrade --all [--root DIR] [--dry-run] [--text]
                 [--confirm "UPGRADE store"]
                 [--approved-by NAME --user-approval "WORDS"]
rail --actor human ops migrate --source LEGACY --dir DIR [--root DIR] [--pack NAME] [--dry-run]
rail ops rollback --target-class skill|profile --target PATH --version N
                  --expect ETAG [--confirm "APPROVE <slug>"]
rail ops measure versions --target-class skill|profile --target NAME
                          --before N --after N [--since ISO] [--until ISO]
rail ops measure fix --item SLUG [--until ISO]
rail ops measure usage --group-by item|model|harness|role|profile|skill
                       [--item SLUG] [--since ISO] [--until ISO] [--limit N]
rail ops codegraph setup|refresh|status
rail --actor human ops codegraph adopt [--dry-run]
rail ops sync [--remote NAME] [--branch NAME] [--key KEY]
rail ops sync install
rail ops adapters render [--harness agents|claude|cursor|gemini]... [--dry-run]
                         [--approved-by NAME --user-approval "WORDS"]
                         [--hooks --confirm "FORCE ADAPTERS adapters"]
                         [--delegation --confirm "FORCE ADAPTERS adapters"]
                         [--force --confirm "FORCE ADAPTERS adapters"]
rail ops pack list
rail ops pack show --name NAME
rail ops pack validate --name NAME
rail ops pack create --name NAME [--from SOURCE] [--roles] [--key KEY]
rail --actor human ops pack use --name NAME --expect RAIL_YAML_ETAG [--map OLD=NEW]...
                  [--dry-run] --confirm "USE PACK <name>"
rail ops proposals [--limit N]
rail --actor human ops apply [<proposal>...] [--all] [--dry-run]
                    --confirm "APPLY proposals" [--key KEY]
                    [--approved-by NAME --user-approval "WORDS"]
rail --actor human ops reject <proposal>... [--reason TEXT] [--key KEY]
```

`doctor` is read-only unless `--repair`/`--fix`. `reindex` is a read-permission
tool that may write the index. `migrate` and `pack use` are human-only, or
attested with the human's chat approval. `proposals` lists the open
status-proposal queue. `apply` is human-only (or attested) and applies every
selected proposal in one commit: it rewrites the frontmatter status directly,
so it runs no workflow transition, gate or loop check, and the typed phrase is
`APPLY proposals`. An item or etag that moved since the proposal refuses the
whole batch; `reject` closes proposals without touching their targets.
`upgrade --text` keeps the JSON on stdout and prints the plain summary on
stderr. `upgrade --all` scans one root (the current project by default) for
`rail.yaml`, prints a table with one row per store, and upgrades only the stores
that need no human decision; it also renders each safe store's adapters. A store
whose plan needs a charter approval or a conflict repair is reported and left
untouched. `--dry-run` plans the whole batch without writing.
`adapters render` writes the managed `AGENTS.md`, `CLAUDE.md`, `GEMINI.md` and
`.cursor/rules/context-rail.mdc` blocks plus one `.agents/skills/<name>/SKILL.md`
per workspace skill. The `AGENTS.md` block holds a read-first table, the write
protocol, a "Start here" pointer and a skills index without bodies; the bodies
come with each session's brief. `--hooks` installs session hooks and
`--delegation` writes a managed harness-specific delegation asset that points
at `rail bot packet`; both are opt-in and human-only or attested on the first
render. A later sync without `--delegation` removes the unedited asset through
normal managed-block removal; a hand-edited asset refuses. `--surface` chooses
the MCP listing and `--audience` remains its compatibility alias.

## Transports

```text
rail serve mcp
rail serve ui [--port N]
rail serve daemon [--port N] [--idle SECONDS] [--stop]
rail sync driver <kind> <base> <ours> <theirs> <path>   # internal Git driver
```

A role-mode store's MCP server uses the same local agent credential as the CLI,
so start it from the non-terminal process that has the store; it needs no
`RAIL_SESSION`. A name-based store may pass `--actor cto`.

The CLI starts `serve daemon` on its own after the first eligible command, so
running it by hand is rarely needed. It serves the everyday reads (`overview`,
`read`, `next`, `types`, `model`, `explain`, `why`, `gate`) and `change
add|update|move|link`; any other command, and any call that names a file or
folder, runs in your own process. It exits after `--idle` seconds (default 600) without a request, and
`--stop` ends the one running for this store. If a command seems to act on old
data, run it with `--no-daemon` and report any difference.

`serve mcp` pins its actor from `--actor`, then `RAIL_ACTOR`, then `cto`.
Launch with `--actor human` only when that session must perform a human-only
tool.

## Canonical MCP tool names

MCP clients see the canonical table, generated from the same source as the CLI:

| Group | Canonical names |
|---|---|
| Setup | `init`, `import`, `migrate`, `approve` |
| Read | `cto brief`, `status`, `digest`, `find`, `show`, `ledger`, `loops`, `types`, `next`, `model`, `explain`, `why` |
| Change | `add`, `update`, `move`, `link`, `rename`, `relocate`, `do` |
| Proof | `check`, `verify` |
| Work | `brief`, `result`, `candidate`, `review`, `report`, `triage` |
| Loop | `loop new`, `loop start`, `loop advance`, `loop done`, `loop drop`, `loop add`, `loop remove`, `loop show` |
| Ops | `doctor`, `ci`, `reindex`, `rollback`, `pack list`, `pack show`, `pack validate`, `pack create`, `pack use`, `measure versions`, `measure fix`, `measure usage`, `codegraph setup`, `codegraph refresh`, `codegraph status`, `codegraph adopt`, `sync`, `sync driver`, `adapters sync` |
| Bot | `bot list`, `bot grant`, `bot revoke`, `bot open`, `bot close`, `bot show`, `bot enable`, `bot disable`, `bot render`, `bot whoami`, `bot journal add`, `bot journal show`, `bot handoff` |
| Alias | `alias propose`, `alias accept`, `alias reject` |
| Bot day | `today`, `task`, `task start`, `task submit`, `task review`, `task block`, `task note`, `task brief`, `task assign`, `task handoff` |
| Transports | `mcp serve`, `ui serve`, `serve daemon` |

Each tool declares a closed object schema, a `permission` (`read`, `write`,
`human`) and a `decision` (`cto-alone`, `cto-reversible`, `human-only`) in its
metadata. The envelope is the same as the CLI's. In role mode the MCP tool list
is scoped to the bot's role: read tools plus the write tools its role holds;
a legacy store and the human see every tool.

## Compatibility aliases

Every former flat name works: `status`, `digest`, `find`, `show`, `ledger`,
`add`, `update`, `move`, `link`, `rename`, `relocate`, `check`, `verify`,
`brief`, `candidate`, `review`, `report`, `triage`, `ci`, `doctor`, `reindex`,
`migrate`, `rollback`, `pack ...`, `measure ...`, `sync`, `adapters sync`,
`cto brief`, `mcp serve`, `ui serve`. The old launcher commands are removed and
name their replacement when called.

Hidden compatibility spellings: `inbox`, `read brief`, `repath`,
`sync install`, `adapters render`, `ops gate`, `ops sync driver`,
`ops adapters sync`.

The renamed groups keep their old spellings: `rail seat list`, `rail seat grant`,
`rail seat revoke`, `rail seat open`, `rail seat close`, `rail seat show`,
`rail agent enable`, `rail agent show`, `rail agent disable`, `rail loop brief`,
`rail loop result`, `rail loop candidate`, `rail loop review`, `rail loop report`,
`rail loop triage` and `rail loop execution`. The `loop` group is the
modeled-loop lifecycle (`new`, `start`, `advance`, `done`, `drop`, `add`,
`remove`, `show`), and `rail loops` is a flat alias for `rail read loops`.

## Error codes

| Code | Meaning |
|---|---|
| `NOT_FOUND` | no store, unknown slug, unknown pack |
| `VALIDATION_FAILED` | bad flags, illegal transition, wrong typed phrase |
| `CONFLICT` | etag changed, adapter conflict, duplicate identity |
| `INVALID_STATE` | non-executable item, immutable record, wrong recipe |
| `BUSINESS_RULE_VIOLATED` | a charter gate is not satisfied |
| `PERMISSION_DENIED` | the caller's role, reach or identity does not allow it |
| `SESSION_REQUIRED` | a role-mode caller has no session; enable the local bot or open a bot session |
| `NO_FOCUS` | the pack needs a parent container and none matches |
| `AMBIGUOUS_FOCUS` | several containers match; `details.candidates` names them |
| `INVALID_FOCUS` | `--into` is not a declared hierarchy container |
| `INFRA_FAILURE` | a process, git or filesystem failure |

A refusal always names the reason and the fix in `error.details`.
