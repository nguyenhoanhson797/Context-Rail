---
schema: 1
version: 1
name: vibe-plan
description: Plan a vibe project along feature > epic > story > task, write the per-epic and per-story spec docs, and open one run loop with the right recipe.
primitive: note
preset: skill
title: Vibe planning
tags: []
---
### Vibe planning

- Shape work as `feature` → `epic` → `story` → `task` (or `bug`). Link each child with
  `rail change link <slug> part_of <parent> --expect <etag>`. There is no sprint preset and
  no start/close sprint action.
- Every `epic` and `story` carries three spec docs linked with the `references` relation:
  `user-flow` (actors, flow, failure paths), `uat` (preconditions, steps, expected results)
  and `wireframe` (screen layout, states, interactions; mark `Not applicable` for
  non-visual work). Write them first:
  `rail change add user-flow "Checkout flow"`, `rail change add uat "Checkout UAT"`,
  `rail change add wireframe "Checkout screen"`, then link each to the Epic or Story with
  `rail change link <story> references <spec> --expect <etag>`.
- Move each spec through `draft` → `in_review` → `approved` as a human or lead decision.
  A Story or Epic reaches `done` only when all three referenced specs are `approved`; a
  Task reaches `done` only when its effective references include approved `user-flow` and
  `uat` (link them to the Task or to the loop it runs in).
- Pick one active Story as focus (`start-story` action or `rail change move <story> doing`).
  Read `rail next` to choose the next Task or Bug under it.
- Open a loop with `rail loop new run "<title>" --recipe flow` (or `uat-flow`, `fix`,
  `spike`). Link the Story's specs to the loop with
  `rail change link <loop> references <spec> --expect <etag>` so every Task in the loop
  inherits them as gate references and brief context. Add the Tasks or Bugs while it is a
  draft with `rail loop add <loop> <task>`, then start it with `rail loop start <loop>`.
  Only the master or the human runs the loop lifecycle.
- The `flow` recipe is plan → test_plan → work → review. `uat-flow` adds a human `uat`
  consent step and an `item_done` gate. `fix` pins `repro-check` and `acceptance` for
  named checks. `spike` is plan → work → review.
- A Story closes only after its Tasks are finished, its spec docs are approved, and its
  result and review are current; use `rail do close-story --item <story> --etag <etag>`.
