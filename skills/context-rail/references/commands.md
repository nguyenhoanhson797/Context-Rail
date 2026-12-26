# Command reference

Global options, before the command: `[--store PATH] [--actor NAME] [--session-env NAME] [--no-daemon]`.
`rail --version` prints the version of the code it ran. `pip show context-rail`
reports the metadata for pip's interpreter; if the two differ, two installs
exist, so compare `py -m pip show context-rail` with the launcher you use for
`rail`.
Human-only tools (`ops migrate`, `ops upgrade`, `ops pack use`, `ops delegate`)
need an explicitly named human: `--actor human` or `RAIL_ACTOR=human`.
`approve` records its signer: a named lead may sign when the charter allows it
(`approval.agents: true`, the default); `approval.agents: false` requires a human
signature. A charter may instead delegate named operational actions to one lead;
the delegate then runs only those actions, and each use is recorded. A role-mode
store refuses `--actor`: open a bot session instead.
`--session-env NAME` (`^[A-Z_][A-Z0-9_]*$`) reads the session token for that call
(and pins `rail --session-env NAME serve mcp`) from `NAME` instead of
`RAIL_SESSION`; if the name is malformed (`session_env_invalid`) or that variable
is unset or empty (`session_env_unset`), the call refuses with `VALIDATION_FAILED`
rather than falling back to `RAIL_SESSION`.
Every command accepts `--key` for idempotency where it writes.
A `--body-file`, `--notes-file` or `--report-file` of `-` reads piped standard
input (at most 256 KiB; never over MCP). A bound bot session may leave out the
item on `brief`, `candidate`, `result` and `review`: it defaults to the task.
Exit codes: `0` success, `1` refusal, `2` infrastructure failure.

## Daily

```text
rail init [--dir DIR] [--pack NAME] [--root DIR] [--scaffold] [--dry-run] [--code-graph PROVIDER]
          [--no-approve] [--no-git-drivers] [--harness ID]... [--confirmer NAME]
          [--interview | --answers-file FILE | --draft-file FILE]
rail import <file> [--dry-run] [--key KEY]
rail overview [--max-chars N] [--item-limit N]
rail read status
rail read map [<item>] [--depth N] [--find WORDS] [--since ISO] [--max-chars N]
rail read loops [<loop>] [--max-chars N]
rail read digest [--since ISO] [--limit N] [--max-chars N]
rail read find [--primitive P] [--preset P] [--tag T] [--status S]
               [--category C] [--text Q] [--rel [in:|out:]REL=SLUG]...
               [--limit N] [--offset N]
rail read show <slug> [--path PATH] [--body-chars N]
rail read ledger [--item SLUG] [--profile NAME] [--since ISO] [--limit N]
rail model
rail types [--item SLUG] [--limit N]
rail next [--item SLUG] [--all] [--into CONTAINER] [--focus-only]
rail explain <name> [--limit N]
rail why <slug>
rail change add <preset> "<title>" [--rel REL=SLUG]... [--tag TAG]...
                 [--set KEY=VALUE]... [--body-file FILE] [--confirm PHRASE]
rail change update <slug> --expect ETAG [--set KEY=VALUE]... [--tag TAG]...
                    [--body-file FILE] [--confirm PHRASE]
rail change move <slug> <status> --expect ETAG [--resolution TEXT]
                 [--confirm PHRASE]
rail change link <src> <rel> <dst> --expect ETAG [--remove | --replace] [--reason TEXT]
rail change rename <old> <new> [--confirm "APPROVE <slug>"]
rail change repath [--dry-run] [--confirm "APPROVE <slug>"]
```

`status` is managed: change it only with `change move`. `change move` enforces
the pack's transitions, and a move into a `done` category runs the charter's
done gate.

`next` is focus-aware: it defaults to the operating queue, `--all` reaches every
item preset (still respecting transitions, gates and actor rights), `--into`
overrides the focus for one call, and `--focus-only` filters. `add` gives a unit
its focus container as `part_of` unless `--rel part_of=...` is explicit.
`model` prints the compiled operating model, presentation labels/screens/canvas
config and its three digests.
`read find` accepts only the pack's declared presets and statuses. Repeat
`--rel` to require every relation filter; `REL=SLUG` (or `out:REL=SLUG`)
matches documents whose outgoing `REL` points at `SLUG`, while
`in:REL=SLUG` matches documents the slug points at through `REL`. `--limit N`
(1-100) and `--offset N` page through the full list; the result reports
`total`, `offset` and `omitted` (rows remaining after this page).
`read map` is the project map: bare, the focus path, progress, next and the work
tree; with `<item>`, that branch with its path, etag, dependencies, attachments,
siblings and subtree; `--find` lists every hit with its branch; `--since` marks
and lists what changed. `change link --replace` makes `dst` the only target;
with `part_of` it moves the whole branch and its files in one write.
`references` links an item or loop to an item (`--rel references=<dst>` on
`change add`, or `rail change link <src> references <dst> --expect <etag>`).
A workflow quality rule may declare `requires` reference requirements: a move
passes only when referenced items of the declared preset are in allowed
states/category, unreadable/dangling references block, and a loop's references
apply to every task in it. Passing a gate snapshots references in
`status.changed`; later changes make that snapshot stale on `why`, cards, the
map and the UI. Onboarding seeds every gate a workflow names, custom ones with
all four flags false and reference-only enforcement.
`read show --path PATH` selects one document when several share a slug, such as
a skill copied into each profile.

`init --answers-file` runs the full onboarding pipeline and reports each stage
plus the next steps. Add `--confirmer NAME` with the `--confirm` phrase to
record the charter approval in the same call; otherwise approve separately.

`import <file>` validates and imports a JSON file exported by the
`context-rail-project-picture` skill: either a picture schema 1 (into a store
without a picture) or a work-plan bundle schema 1 (all documents in one commit).
`--dry-run` validates and prints the planned slugs or paths without writing.
Unknown presets, duplicate slugs, malformed fields, bad relation endpoints and
pack mismatches refuse the whole file.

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

rail start [--max-chars N] [--format json|hook]
rail pending [--format json|hook]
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

A role is declared in a pack's version-2 `operating.roles`; a **bot** binds one
role to one anchor (`project` or a container). `seat` is the old name. The
compatibility spellings `rail seat list`, `rail seat grant`, `rail seat revoke`,
`rail seat open`, `rail seat close`, `rail seat show`, `rail <seat>`,
`rail agent enable`, `rail agent show` and `rail agent disable` still resolve.

- `bot enable` is the one-step local path: it grants the bot if needed, resets
  its sessions and writes a local credential. The CLI and MCP server use it for
  non-terminal callers; the bot runs commands directly with no `RAIL_SESSION`.
  It needs a terminal/UI human or the human's attested chat approval;
  `bot show` reports it and `bot disable` removes it. The
  credential is a local bearer token, not a human signature; use explicit
  sessions for a shared or remote store.
- `bot grant` is human-only for a `human: true` role and for the first grant
  when no granting bot exists, unless the caller carries the human's attested
  chat approval or is the live root CTO (hard floors still apply). A live bot
  may grant only inside its `can.grant` and write reach. `bot revoke` closes
  the target's sessions and every bot it granted. The mode defaults to `none`;
  `external` and `hosted` are explicit opt-ins and must fit the role's
  `workspace` ceiling. New stores of packs declaring bot presets include the
  `bot:` and `task:` placement maps; older stores adopt them on their next
  pack adoption.
- `bot open` writes a session. `--print-env` includes its one-time token and
  the workspace-marker payload in the JSON result; export the token as
  `RAIL_SESSION` in the environment that runs the bot, never by pasting it into
  a conversation. Sessions expire after `--ttl-hours` (default 12). One live
  session per task is the claim: a second `open --task` for the same item
  refuses with `task_claimed` naming the holder. `open --task` is the only
  claim path and requires the task in the bot's reach, not terminal, unclaimed,
  not owned by another bot, and actionable for its role under the compiled
  workflow or action policy (`task_out_of_reach`, `task_terminal`,
  `task_assigned_other`, `task_not_actionable`); there is no lease, heartbeat
  or renewal. `bot close --task` or `bot revoke` frees the claim. A bot may
  hold two tasks; two bots cannot hold one task.
- `rail bot packet <bot> --task <item>` (schema 2) is a read-only, bounded
  launch packet for a lead: eligibility booleans, workspace mode/root/marker
  path (hosted `cwd` is the bot folder), visible agent-surface tools, path-only
  skill/brief/memory/open-handoff/context pointers, and the open and completion
  commands. It writes nothing and carries no token, session secret, marker
  content or document body.
- Bot names keep the reserved-word rule: a name may not start with a command,
  alias or fixed name, and `bot` and `seat` are reserved, so a bot can never
  shadow a command.
- `bot render` refreshes a hosted bot's `bots/<bot>/AGENTS.md`, effective
  `bots/<bot>/skills/<name>/SKILL.md` copies and open `tasks/<task>/CONTEXT.md`
  files. Unedited copies refresh; an edited copy refuses the batch. `--force`
  is human-only, attested, or a warning for the root CTO.
- `rail <bot> ...` is a lens. The bot's own session may read and write; another
  bot's session gives a read-only view only when the target anchor is inside
  the caller's read reach; a terminal with no session gets a read-only view.
- A caller with no session, no local bot credential and no terminal has read
  tools and an empty reach. In role mode `--actor` is refused.
- Human-only actions (`ops migrate`, `ops upgrade`, `ops pack use`, `ops
  delegate`, a `human: true` grant, the first grant) need a terminal human, the
  UI channel, or an agent carrying the human's attested chat approval. The live
  root CTO seat holding the derived master role sees the full operator surface
  and gets a `human_only` warning in `warnings` (CLI prints it to stderr and
  exits 0) instead of a refusal; it may run unattested or relay a quote or
  faithful summary of the human's approval with the real CTO actor and
  `verified: false`. It still cannot grant or hold a `human: true` role, forge
  a human signature or edit immutable records/audit/evidence; workers keep the
  role, reach and human gates. `approve` lets a project-anchored lead bot sign
  when the charter allows it, and a charter `delegation` block lets that bot
  run the named operational actions while the approval is current.
- A pack without roles stays in compat mode: name-based `--actor` behaviour is
  unchanged, and the bot commands plus the lens refuse with "this pack declares
  no roles" and point at `ops pack use`.
- `rail ops pack create --roles` writes a draft with operating version 2 and
  starter roles, without selecting it; it refuses a version-1 source and an
  extending pack without its own `operating` block.
- In a role-mode store, run `ops pack use` yourself in a terminal (or through
  the UI), or attested with `--approved-by`/`--user-approval`; `--actor` is
  refused and a session on its own is never human. A project-anchored
  lead bot may sign `approve` with its own session; other bots cannot.
- MCP in role mode lists read tools plus the write tools the bot's role holds;
  a legacy store and the human still see the whole table.

### The bot day

`rail today` is the bot-scope delta for the chief/harness: assigned tasks and
eligible unclaimed tasks in the bot's reach in queue order, each entry's spawn
command, open handoff pointers and stale task folders. It lists no identity,
brief, skills or memory. The chief picks a task and runs
`rail bot open <bot> --task <item> --print-env`; that session is the claim.

A worker inside a task workspace does not need `today`: the marker resolves the
store, bot and task, and `rail task` returns the current step, the evidence that
step needs, the waiting or blocked reason, the exact next command, `context`
(`path`, `text`, `truncated`) and pointers to `brief.md`/`memory/`; `rail start`
returns the same bounded context once. The normal day is `rail task` → `rail
task start` → work → `rail task submit --body-file <file>`; review uses
`--notes-file <file>`, not `--body` or `--notes`. `rail bot whoami` is a
diagnostic for a harness, not the first step. The CTO prefers native delegation
to track, plan, steer and delegate work: each bot is a sub-project at
`bots/<bot>/` that knows the project root and store, native messaging is for
live coordination, and a handoff is for durable requests.

The three workspace modes:

- `none` (default) — identity, session and records only; no rendered workspace
  and no task documents. Use it when the harness already has a bot system.
- `external` — the harness owns the working directory; the rail places durable
  task documents and the bot's documents, and renders no `AGENTS.md`.
- `hosted` — the bot workspace root is `bots/<bot>/`: the rail renders
  `bots/<bot>/AGENTS.md` (fixed identity, protocol, profile rules and relative
  skills index), copies effective skills to `bots/<bot>/skills/<name>/SKILL.md`
  and renders `tasks/<task>/CONTEXT.md` when a hosted task is opened or
  rendered. The root CTO/master works at the project root with root `AGENTS.md`
  and `.agents/skills/`, never in `bots/<master>/`.

A harness writes the printed marker payload
(`{"schema": 1, "store": "<absolute store>", "session": "<token>"}`) as
`.rail-workspace.json` in the workspace root (the bot folder for hosted, the
project root for the master); the rail reads it, never writes it. When several
hosted tasks share one bot-folder cwd, give each process its own
`RAIL_SESSION`; the marker is one file per bot root and is only needed for a
task that relies on cwd. `--workspace-path` is recorded evidence only. A task
handoff is open until a later handoff answers it with `--reply`; live
coordination stays in native messaging. Spawning, sub-agents, model choice,
worktrees and live messages stay with the harness.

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
```

A pack v3 declares loop presets and a recipe catalog; a loop is an execution
overlay over a task set, and membership is the `runs_in` relation. Only the
master or the human runs `loop new|start|advance|done|drop`; a bot never does.
`loop add`/`loop remove` are draft-only.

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

## Checks, reports and the work loop

```text
rail check declare <slug> --spec-file FILE --expect ETAG|absent [--target ITEM]
                    [--confirm "APPROVE <slug>"]
rail check run <target> [--worktree PATH] [--verdict pass|fail]
                 [--evidence RECORD] [--confirm PHRASE]
rail work brief <item> [--role implementer|reviewer] [--commit SHA] [--max-chars N]
rail work result <item> --body-file FILE [--commit SHA] [--outcome completed|partial|blocked|failed]
                 [--set KEY=VALUE]... [--model TEXT] [--harness TEXT] [--key KEY]
rail work candidate <item> --commit SHA [--base SHA] [--profile NAME] [--model TEXT]
                    [--harness TEXT] [--usage NAME=NUMBER|unknown]... [--duration SECONDS]
                    [--key KEY]
rail work review <item> [--commit SHA] [--result RECORD_ID] --verdict approve|reject
                 [--notes-file FILE] [--set KEY=VALUE]... [--model TEXT] [--harness TEXT]
                 [--key KEY]
rail work report [item] [--candidate SHA] --report-file FILE
rail work triage [--limit N] [--report ID] [--acknowledge]
rail work execution <target> --action NAME --state running|succeeded|failed|cancelled
                    [--output FILE]... [--error WHY]
rail gate [--warnings-as-errors]
```

The old `loop` group spellings (`brief`, `result`, `candidate`, `review`,
`report`, `triage`, `execution`) still resolve to the same tools for one
release; `loop` now names the modeled run in the execute-loops surface.

`rail check declare` accepts JSON specs with `mode`: `cmd`, `exists`,
`environment`, `evidence`, `review`, `human`, `result`, or `store`. An
`environment` check runs a command probe but its verdict is informational and
never a gate proof. A `result` check verifies
the current completed producer Markdown result without running git. A `store`
check proves a committed item's category in another store (a submodule or
sibling repo):

```json
{"schema": 1, "mode": "store", "acceptance": false, "verifies": ["<slice>"],
 "store": "<rel-path>", "item": "<child-slug>", "category": "done"}
```

`work result` writes the workflow-shaped Markdown record; its body may open
with a leading `---` effort block (`duration_s`,
`usage: {tokens: ..., requests: ...}`, `model`, `harness`). `unknown` is
allowed for an unreported counter, money is not a counter, and
`--model`/`--harness` may not name a fact the block already names.

## Gates and approvals

```text
rail approve <target> --confirm "APPROVE <target>" --confirmer NAME [--expect DIGEST]
rail consent <item> --on-behalf-of NAME --text "WORDS" --expect ETAG
```

`target` is `charter`, a protected slug, or `pack:<name>`. A named lead signs by
default; add `--actor human` for a human signature. The record carries `signer`,
`signer_kind`, `channel` and `on_behalf_of`, and `--confirmer` names the human
the approval is for. A charter with `approval.agents: false` accepts only a
human signature.

`consent` records a human's explicit go-ahead for one item version, in their
own words, bound to the etag they saw. A named lead may record it and the
record names both the agent (`signer`) and the human (`on_behalf_of`); an edit
to the item makes it stale. A pack action may declare `requires: {consent:
true}`, and `approval.agents: false` keeps consent human-only too.

`rail ops pack show` reports `operating` (or `"neutral"`), `semantic_digest`,
`presentation_digest`, `full_digest` and the approval state. Approval binds to
the semantic digest; `surface.yaml` (labels, screens, fields, `icons`,
`colors` and its optional `canvas:` block: `orientation`, `layers`,
`show_references`, `show_loops`, `default_depth`, `metrics`) changes only the
presentation digest.

## Operations

```text
rail ops doctor [--repair]
rail ops reindex [--full]
rail ops codegraph setup|refresh|status
rail --actor human ops codegraph adopt [--dry-run]
rail ops migrate --source LEGACY --dir DIR [--root DIR] [--pack NAME] [--dry-run]
rail ops rollback --target-class skill|profile --target PATH --version N --expect ETAG
                  [--confirm "APPROVE <slug>"]
rail ops measure versions --target-class skill|profile --target NAME
                          --before N --after N [--since ISO] [--until ISO]
rail ops measure fix --item SLUG [--until ISO]
rail ops measure usage --group-by item|model|harness|role|profile|skill
                       [--item SLUG] [--since ISO] [--until ISO] [--limit N]
rail ops measure calls [--since ISO] [--until ISO] [--limit N]
rail ops sync [--remote NAME] [--branch NAME]
rail ops sync install
rail ops adapters render [--harness agents|claude|cursor|gemini]... [--dry-run]
                          [--hooks --confirm "FORCE ADAPTERS adapters"]   # human, first time
                          [--delegation --confirm "FORCE ADAPTERS adapters"]   # opt-in, human first time
                          [--force --confirm "FORCE ADAPTERS adapters"]
rail ops pack list
rail ops pack show --name NAME
rail ops pack validate --name NAME
rail ops pack create --name NAME [--from SOURCE] [--roles]
rail --actor human ops pack use --name NAME --expect RAIL_YAML_ETAG
                    [--map OLD=NEW]... [--dry-run] --confirm "USE PACK <name>"
```

## Transports

```text
rail serve mcp [--surface agent|lead|full]   # legacy: --audience maps to --surface
rail serve ui [--port N]
```

## Compatibility

Every former flat command name is still accepted: `status`, `digest`,
`cto brief`, `find`, `show`, `ledger`, `add`, `update`, `move`, `link`,
`rename`, `relocate`, `check`, `verify`, `brief`, `result`, `candidate`, `review`,
`report`, `triage`, `ci`, `doctor`, `reindex`, `migrate`, `upgrade`,
`rollback`, `pack`, `measure`, `sync`, `adapters sync`, `mcp serve` and
`ui serve`.

The old spellings still resolve: `rail loop brief`, `rail loop result`,
`rail loop candidate`, `rail loop review`, `rail loop report`, `rail loop triage`,
`rail loop execution`, `rail seat list`, `rail seat grant`, `rail seat revoke`,
`rail seat open`, `rail seat close`, `rail seat show`, `rail agent enable`,
`rail agent show` and `rail agent disable`. The grouped names above are the
documented surface. The bot commands and the `rail <bot>` lens exist only in a
store whose pack declares roles; a legacy store keeps the name-based behaviour
and refuses them with the `pack use` hint.

## Error codes seen most

| Code | Meaning |
|---|---|
| `NOT_FOUND` | No store, unknown slug, unknown pack |
| `VALIDATION_FAILED` | Bad flags, illegal transition, unapproved confirmation phrase |
| `CONFLICT` | Etag changed since read; re-read and retry |
| `INVALID_STATE` | A candidate or brief for a non-leaf item, immutable record, unapproved charter |
| `BUSINESS_RULE_VIOLATED` | A charter gate is not satisfied |
| `PERMISSION_DENIED` | The role, reach or identity does not allow the call |
| `SESSION_REQUIRED` | A role-mode caller has no session; enable the local bot or open a bot session |
| `NO_FOCUS` | The pack needs a parent container and none matches; pass `--into` or `--rel part_of=...` |
| `AMBIGUOUS_FOCUS` | Several containers match; `error.details.candidates` names them, pass `--into <id>` |
| `INVALID_FOCUS` | The `--into` slug is not a declared hierarchy container |

A refusal always names the reason and the fix in `error.details`.
