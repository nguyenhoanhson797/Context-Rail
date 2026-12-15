---
name: context-rail-loop
description: 'Use when handing out, recording, verifying, or reviewing agent work through Context Rail: brief, workflow-shaped Markdown result records (commitless research or commit-bound code), candidate, review, report, digest, refusals, and the modeled loop lifecycle (recipe steps, start and step gates, human consent).'
---

# Context Rail — the record loop

The rail does not run agents. Your coding tool does, with its own sub-agents,
models and sandboxes (Claude Code, Codex, opencode, Droid, Cursor, Gemini CLI,
or a person). The canonical surface is `rail work ...`; the old
`rail loop brief`, `rail loop result`, `rail loop candidate`, `rail loop review`,
`rail loop report`, `rail loop triage` and `rail loop execution` spellings still
resolve for one release. The rail keeps the work order, the proof and the record. Whoever
leads the work keeps no state between sessions beyond the store and its memory
notes. Register one item per separate assignment (individual shell reads inside
an assignment do not need items; the rail never claims to detect unregistered
work).

## The cycle

Two public loop paths share one evidence contract:

```text
Research / commitless:
  1 Brief ─→ 2 Work ─→ 3 Result ─→ 4 Verify (when declared) ─→ 5 Review ─→ 6 Move ─→ 7 Report ─→ 8 Digest

Code:
  1 Brief ─→ 2 Work/commit ─→ 3 Candidate ─→ 4 Result --commit ─→ 5 Verify ─→ 6 Review ─→ 7 Move ─→ 8 Report ─→ 9 Digest
```

Begin every session with `rail start` and end it with `rail pending`; each
response about an item names the `next_step`. For code, `rail task submit
<item> --commit <sha> --body-file <md>` records the candidate and the result in
one call; the separate `candidate` then `result --commit` calls remain for the
explicit two-step form. Add `--verify` to `work result` or `task submit` to run
the item's declared checks in the same call (the verdicts ride in the
response's `checks` field), and `--close` to `work review` or `task review`
to move the item to done on an approve verdict — the etag is read fresh
inside the call, and the full done gate still decides. The bundled step keeps
its own permission (`verify`/`move`), so a profile or role without it refuses
before anything is recorded.

Steps 1, 3–6 and 7/8 are rail commands. Working/committing is your tool, in
your own checkout. Move is `rail change move`, which the item's gate allows or
refuses.

## Commands

```powershell
rail overview                                   # bounded starting page
rail read map [<item>]                          # where this item sits in the whole picture
rail read loops [<loop>]                        # every live loop as one lane
rail task [<item>]                              # the current loop step and its evidence

rail work brief <item> [--role implementer|reviewer] [--commit <sha>] [--max-chars N]
rail work result <item> --body-file <md> [--commit <sha>] [--outcome completed|partial|blocked|failed]
                 [--set <k=v>]... [--model <text>] [--harness <text>] [--verify] [--worktree <path>] [--key <k>]
rail work candidate <item> --commit <sha> [--base <sha>] [--model <text>] [--harness <text>]
                    [--usage NAME=NUMBER]... [--duration SECONDS] [--key <k>]
rail check run <item> [--worktree <path>]       # the declared checks (incl. mode: result)
rail work review <item> [--commit <sha>] [--result <id>] --verdict approve|reject
                 [--notes-file <md>] [--set <k=v>]... [--close] [--key <k>]
rail change move <item> <status> --expect <etag>

rail work report [<item>] [--candidate <sha>] --report-file <json>
rail work triage [--limit N] [--report <id>] [--acknowledge]
rail work execution <item> --action <name> --state running|succeeded|failed|cancelled [--output <file>]... [--error <why>]
rail read ledger [--item <slug>] [--since <iso>]
rail ops measure usage --group-by item|model|harness|role|profile|skill
                   [--item <slug>] [--since <iso>] [--until <iso>] [--limit N]
```

- Every `--key` is an idempotency key: a retry returns the same record (even if
  the temporary body file disappeared after the first commit).
- Every `--expect` is the etag just read: a stale write is refused.
- Paths and final titles are derived: `work result` has no `--path` or `--title`.
- `work triage --report <id> --acknowledge` records a deliberate
  acknowledgement for one report below the recurrence threshold; it writes a
  `report.triaged` record and clears the doctor warning.

## One loop for every work kind

Code, research, investigation, find and review all run one loop, keyed by the
item's `taskId`:

```text
plan    rail change add task "<title>" --rel part_of=<container>
pick    rail next
hand    rail work brief <taskId>
work    ... any harness, any sub-agents ...
report  rail work result <taskId> --body-file <file> [--commit <sha>]
        rail work candidate <taskId> --commit <sha> --usage tokens=...  (code only)
review  rail work review <taskId> --result <id> --verdict approve
close   rail change move <taskId> <done-status>
learn   rail work report <taskId> --report-file <json>                (optional)
```

Record proportionately:

- Navigation and orientation are not recorded.
- A conclusion that will be reused or will change a decision is a task plus a
  commitless result naming the model and harness that produced it.
- A decision that changes scope, design, a gate or an approval must cite
  evidence that already exists in the store.
- Sub-agents are the harness's own business: the parent creates the task, passes
  the brief, and records the answer as the accountable producer. The rail never
  launches an agent and cannot see inside a harness's tool calls.
- Use the `task` preset for research, not `question`: a lead's `can.move` names
  the presets it can close (the portfolio lead's: `component, slice, release,
  task, bug, fix`), so a question cannot be closed by that lead.
- `work result` is the report step; `work report` is optional findings for triage.

## Modeled loops and the task step

A pack v3 adds a modeled run beside the record loop. A **loop** groups a task
set under one compiled recipe; membership is `runs_in`, and the tasks keep
their place in the project tree. The master or the human runs the lifecycle:

```powershell
rail loop new <preset> "<title>" --recipe <name>
rail loop add <loop> <task>              # draft only
rail loop start <loop>
rail loop advance <loop>                 # every task carries the current step
rail loop done <loop>
rail loop drop <loop>
rail read loops
```

A recipe is an ordered list of fixed step kinds: `plan`, `test_plan`, `work`,
`review`, `human`, `gate`. Two gates follow from it:

- **Start gate:** an executable leaf of a v3 pack starts only inside exactly one
  live loop. `rail task start` refuses `loop_required` until `loop add` and
  `loop start`; a create that lands active already names `--rel runs_in=<loop>`.
- **Step gate:** the task records only the current step's evidence. `task
  submit` writes the `work` step and refuses `brief_required` without a brief;
  `task review` writes `review`; a `human` step needs `rail consent` naming the
  loop and the declared step.

Never create, start, advance or close a loop as a task session; ask the master
or the human. `rail task` names the current step, the evidence it still needs
and the exact next command. `rail read map` overlays each task's loop and step,
`rail read loops` is the lane view, and a `canvas` screen draws a layered tree
with reference edges, gate requirements and optional loop lanes with step chips
and assignees; its `canvas:` config is presentation only and keeps approval.
`rail today` adds the live loop, recipe and step to each assigned task. Handoffs
stay durable documents: live messages and sub-agents belong to your harness.

## How one item goes

1. **Brief.** `rail work brief <item> --role implementer` prints the objective,
   the selected scope, the compiled result shape and derived path, the Checks,
   the code area and how to record results. Hand it to your own sub-agent.
   `conventions` lists *Context on this code*: what is attached to earlier items
   that touched the same files, led by any rule anchored to that code
   (`[anchored <anchor>]`); read it before you change them. If you change files outside the
   expected code area, say why in your result. Nothing in it names a tool or
   parses `pack.yaml`.
2. **Work.** Your tool works in its own checkout or git worktree and commits
   when code changed. The rail never creates the worktree and never runs git
   writes for you.
3. **Candidate (code work only).** `rail work candidate <item> --commit <sha>`
   records the commit, the files it changed and, when you pass them, the model,
   harness, usage and duration. For discovery, research, design or other
   commitless work, skip `candidate` and never fabricate a commit SHA. Read
   `overlaps` in the response: each entry is another live loop whose items
   changed the same files. Split the work so the loops stop sharing files,
   sequence the loops so one lands first, or say in the review that you accept
   the overlap. The master's `rail overview` lists each overlapping pair.
   Read `outside_area` too: `inside`, or `outside` with the changed files that
   are not in the item's expected code area (at most 20, then a count), or
   `not assessed` when no area was predicted. It only reports; a file outside
   the area is fine when the result says why, and the reviewer's brief repeats
   it as a `scope:` line next to your result text.
4. **Result.** `rail work result <item> --body-file <md>` writes an immutable
   workflow-shaped Markdown record under `records/`:
   - Body limit: `256 KiB` (`262,144` bytes) checked on raw input bytes; BOM/CRLF
     normalized to LF.
   - Required sections: exact, ordered, unique nonempty `##` headings outside
     code fences (`Not applicable: <reason>` counts; extra headings allowed).
   - Commitless work leaves `candidate_commit` null (`None`); code work passes
     `--commit <sha>` matching a recorded candidate on the item.
   - Outcome: `completed`, `partial`, `blocked`, or `failed`. Only `completed`
     can satisfy a done gate; a newer partial/failed/altered attempt supersedes
     older proof.
   - Effort: a leading `---` block before the first heading carries
     `duration_s`, `usage: {tokens: ..., requests: ...}`, `model` and `harness`.
     The block stays in the stored body, so the review binds the numbers too.
     Use `unknown` for a counter the harness does not report; never guess, and
     never report money. An unknown key or an invalid counter refuses the write,
     and `--model`/`--harness` may not name the same fact the block names.
5. **Verify.** `rail check run <item> [--worktree <path>]` runs the declared
   Checks (including `mode: result`, which checks the current completed producer
   result via file-only freshness). A Check is fresh only while its inputs and
   result binding still match.
6. **Review.** A different actor reads
   `rail work brief <item> --role reviewer [--commit <sha>]` (bounded with up
   to `4000` chars of the selected result body, `5` history entries, and `20`
   lead summaries; full bodies stay on authorized `read show`) and records
   `rail work review <item> [--commit <sha>] [--result <id>] --verdict approve|reject --notes-file <md>`.
   The author of a candidate or result cannot approve it, reviewer notes never
   count as producer evidence, and the charter may require a different model.
7. **Move.** Merge or integrate in git yourself, then
   `rail change move <item> done`. The gate reads the records: current completed
   producer result bound to item content and work cycle, fresh Checks, the
   separated review, acceptance and any human verdict.
8. **Report.** `rail work report <item> --report-file <json>` is the diagnostic
   channel (target class, expectation, observation, impact, evidence) when
   something in the rail or environment needs attention, even when nothing
   happened.

**When a phrase finds nothing.** `rail show`, `rail why` and
`rail read map --find` accept the words the team uses. A phrase that is not a
slug resolves when exactly one document holds it as an alias; a phrase several
documents hold is refused with the candidates, and one nothing holds is
`NOT_FOUND` with the hint `once you find it: rail alias propose "<phrase>" <slug>`.
Find the document by other means first, then propose the phrase for it. A
proposal never edits the target: someone with write reach on it runs
`rail alias accept <record>` (or `rail alias reject <record>`), so the
vocabulary does not change behind anyone's back.

## Bots, workspaces and adoption

When the pack declares roles, every caller acts through a **bot** (the old name
is `seat`; `rail seat ...` and `rail agent ...` still resolve). For one local
agent, the owner runs `rail bot enable <bot> --role <role> --anchor <anchor>`
once and the CLI uses that credential automatically; no token is exported. For
several bots or a remote store, open one with `rail bot open <bot>
--print-env` (the old `rail seat open <bot> --print-env` spelling still works)
and export the printed `RAIL_SESSION`. The bot's role decides which commands it
may call and which items and paths it may reach (`can.result` and `sees.parts`
`results` are role-scoped). A bot cannot record a result, candidate or review
for an item outside its write reach, and independence compares the acting bot
and its profile with the bot and profile that produced the candidate or result.

In a **task workspace**, `rail task` replaces `rail work brief`: the worker runs
`rail task` → `rail task start` → work → `rail task submit`, and reads
`brief.md`/`memory/` in its folder instead of asking for them again. `today`,
`whoami` and the `work` verbs remain available to the chief/harness and to power
users; the generic evidence rules below still apply. A handoff is a durable
document, not a live message: native messaging and sub-agents stay in the
harness.

Existing stores adopt shipped result contracts explicitly when an agent runs
`rail ops upgrade --confirm "UPGRADE store"` with the human's chat approval
(`--approved-by <human> --user-approval "<their exact words>"`), or when a human
runs it in a terminal or the UI; name mode may instead use `--actor human`.
Then `approve`, and unchanged historical done items stay preserved without
fabricating retroactive results.

## Focus and the queue

The pack names one focus container (the active sprint, the current phase, the
active scene). The queue is focus-first and the brief's headline names it.

- `rail next` returns only the operating queue. `rail next --all` reaches every
  item preset when the focus is not what you want; it still respects workflow
  transitions, gates, claims and actor permissions.
- An ambiguous focus is refused with `AMBIGUOUS_FOCUS` and its candidates. Use
  `rail next --into <id>` or move one container out of the active category.
  Never pick one by guessing.
- `NO_FOCUS` on `add` means the pack needs a parent and none matches: pass
  `--rel part_of=<container>` or start the container first.
- A work order carries the focus breadcrumb and the applicable actions; a
  worker reads them rather than scanning the store.
- A pack may keep a status out of the queue with `execution: {<status>: {queue: false}}`.

## What each step guarantees

| Step | Guarantee |
|---|---|
| Brief | A bounded, role-scoped work order built from the store; the same item gives the same sections for any tool |
| Candidate | One immutable record: item, commit, base, changed files, producer, usage and duration |
| Verify | The item's declared checks run in the checkout you name; a check is fresh only while its inputs still match |
| Review | A different actor's verdict on one candidate commit; the author cannot approve its own work |
| Move | The workflow's transition and gate decide; the rail records, it does not merge |
| Report | One structured report per piece of work: target class, expectation, observation, impact, evidence |
| Digest | Counts, waits, reversible decisions, quality, usage — the human view |

## Refusals you should expect

| Refusal | Cause |
|---|---|
| `INVALID_STATE: '<slug>' is not an executable leaf` | Finish or drop the dependency, or pick a leaf item |
| `INVALID_STATE: the charter is not approved` (the gateway says “the charter is not approved; nothing executes yet”) | Run `rail approve charter ... --confirmer "<you>"` first; add `--actor human` when the charter requires a human signature |
| `BUSINESS_RULE_VIOLATED: the item_done gate is not satisfied` | Missing or stale checks, review, acceptance or human verdict |
| `PERMISSION_DENIED` with `actor_required` | Name yourself: pass `--actor <name>` or set `RAIL_ACTOR` |
| `AMBIGUOUS_FOCUS: N containers are active` | Two containers match; pass `--into <id>` or finish one |
| `NO_FOCUS: a 'story' needs a parent 'sprint'` | Start the container, or pass `--rel part_of=<container>` |
| A review from the candidate's author | Separation rule; use a different actor or profile |
| A candidate that touches code outside the producer's reach (role mode) | Widen the bot's reach as a human, or split the change |
| A commit the rail cannot read | Run it from the checkout that holds the commit, or pass a sha |

## Failure and retry

- A failed Check does not fail the loop. Fix the work, commit again, record a
  new candidate and verify again.
- A rejected review is the same: the next candidate is a new record.
- Still failing → say so plainly in the report. Nothing escalates on a timer:
  the item stays where it is and shows up as too_long once its attempts or
  seconds pass the budget, or as stuck when it goes quiet.
- Cheaper than guessing: `rail read status` names the blocked reason;
  `rail overview` lists what needs a human.

## Budgets and the ledger

- A budget only warns. The brief and `rail ops doctor` name an item that is over
  its attempts or seconds; nothing is refused for it.
- Attempts count candidates. Seconds and usage counters sum the joined effort:
  a result bound to a commit supplies that attempt's numbers, and a commitless
  result is its own pending attempt. `unknown` is recorded, never zero.
- `rail ops measure usage --group-by item` is the per-task view of that effort;
  the digest's usage line reads the same join.
- `rail read ledger` lists candidates with attempt-counted usage and unknown
  counters kept apart.
- The charter and the profile each carry budgets; the stricter non-null bound
  is the one reported.

## Human touchpoints

In a role-mode store, `rail bot show` enabled means these commands act as the
local bot directly; if it is disabled, ask the owner in chat once, then run
`rail bot enable <bot> --role <role> --anchor <anchor> --approved-by "<owner>"
--user-approval "<their exact words>"` yourself. The old
`rail agent show` / `rail agent enable` spellings still resolve.

| When | Command | What to look for |
|---|---|---|
| Morning | `rail overview` | approval, executable work, `needs_human`, stuck, too long |
| During the day | the brief's waits | approvals, stuck and too-long items, budget warnings |
| Evening | `rail read digest` | reversible decisions, quality, usage |
| Before pushing | `rail gate` | doctor issues, approval drift, open done gates |

You own the goal, the acceptance bar, secrets, money and anything
irreversible. Everything else is delegated on purpose.
