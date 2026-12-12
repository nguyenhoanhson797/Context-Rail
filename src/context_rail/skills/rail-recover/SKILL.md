---
schema: 1
version: 3
name: rail-recover
description: Recover from a refused rail command by reading its error code and details, retrying only what the error allows, and stopping when the budget is spent.
primitive: note
preset: skill
title: Recover from a refusal
tags: []
---
### Recover from a refusal

Read the refusal before you retry. The error has a `code` and `details`. Act on them, not on a guess. When `details.command` names a command, run it; refusals name the command that fixes them, and the rail measures how often that command is the next call.

- `CONFLICT`: the document changed after you read it. Read it again with `rail show <slug>`, then retry with the new etag as `--expect`. Never overwrite a change you have not read.
- `SESSION_REQUIRED`: you have no bot session. Check `rail bot show`; if the CLI resolves a bot, run from the non-terminal process that has the store. If it does not, ask the owner in chat once, then run `rail bot enable <bot> --role <role> --anchor <anchor> --approved-by "<owner>" --user-approval "<their exact words>"` yourself (or the owner runs it in a terminal or the local UI), then retry. Never ask for the token in chat.
- `AMBIGUOUS_FOCUS` or `NO_FOCUS`: pick the container on purpose with `rail next --into <container>`, or see the candidates with `rail overview`. The escapes never skip a gate or a permission.
- Store integrity: run `rail ops doctor` to list the issues, then `rail ops reindex` to rebuild the index.
- Rollback restores an earlier version of an unprotected skill or profile as a new version: `rail ops rollback --target-class <skill|profile> --target <workspace path> --version <n> --expect <etag>`. Read the current `version` and `etag` with `rail show <slug>`. It is refused if that version's text was not kept; do not guess another number.
- A protected target (`allowed_tools`, `budget`, `budgets`, `allowed_methods`, `gates` or the Acceptance section) needs the human, who runs it with `--confirm "APPROVE <slug>"`. In a store with roles a bot cannot roll back at all. In either case, and after any refused rollback, file a proposal with `rail work report <item> --report-file <json>` that names the target and the version, then stop.
- Work you did but did not record: `rail pending` lists it with the command that records each piece. Run it before you stop.
- Attempt budgets: when you have used the attempts your profile allows, stop. Say "I could not finish", name the refusal and what you tried, and leave the Item as it is.

Never retry a refusal with the same input and hope for a different result.
