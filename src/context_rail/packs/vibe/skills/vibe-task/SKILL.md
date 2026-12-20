---
schema: 1
version: 1
name: vibe-task
description: Work one vibe Task, Bug, or Fix inside its live loop - read the brief and linked specs, produce the candidate and result, and report evidence honestly.
primitive: note
preset: skill
title: Vibe task work
tags: []
---
### Vibe task work

- Start from `rail work brief <item>`. It carries the Story, the linked `user-flow`, `uat`
  and `wireframe` specs, the acceptance criteria, the code area, the compiled result shape
  and the current loop step. Read the specs before editing code; they are the contract.
- Work only inside the live loop's current step. Recording a candidate or result before
  the `work` step, or a review before the `review` step, is refused with
  `loop_step_mismatch`; `rail loop show <loop>` names the current step and what is missing.
- For code work, run the declared Checks with `rail check run <item>`, commit with a
  Conventional Commits subject, then record the candidate with
  `rail work candidate <item> --commit <sha>` and the structured Markdown result with
  `rail work result <item> --commit <sha> --body-file <md>`.
- For discovery or design work inside the loop, still record a candidate bound to the
  evidence commit the loop expects and a completed result in the compiled sections.
- Match the spec decisions: if behaviour must change, say so in the result and report the
  spec delta instead of silently diverging from an approved `user-flow`, `uat` or `wireframe`.
- Prove the change with the smallest sufficient check; reuse existing tests and do not
  widen acceptance criteria. Use `rail work report <item> --report-file <json>` for rail or
  environment problems, and never edit the store directly.
