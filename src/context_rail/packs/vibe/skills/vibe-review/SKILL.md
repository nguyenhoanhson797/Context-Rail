---
schema: 1
version: 1
name: vibe-review
description: Review one vibe Task, Bug, or Fix against its result record, candidate commit, checks, and linked story specs.
primitive: note
preset: skill
title: Vibe review
tags: []
---
### Vibe review

- Start with `rail work brief <item> --role reviewer`. Read the exact current producer
  result record and the linked story specs (`user-flow`, `uat`, `wireframe`) it carries.
- Check the diff against the Story's specs and the Item's acceptance criteria: every UAT
  step the change claims must have evidence, and each UI change must match its wireframe
  states and interactions. Missing or draft spec docs are findings, not assumptions.
- Verify the candidate commit matches the result binding, the declared Checks ran against
  that commit and are fresh, and no protected store document was edited.
- Approve only what the evidence shows; reject with concrete, actionable findings when the
  result, checks, or spec coverage is missing. Record the verdict with
  `rail work review <item> --verdict approve|reject --notes-file <md>`.
- Keep reviewer independence: your review record is judgment, never producer evidence.
