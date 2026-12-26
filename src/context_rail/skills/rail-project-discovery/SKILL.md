---
schema: 1
version: 1
name: rail-project-discovery
description: Discover a project's structure, types, relations and rules through the compiled rail surface and read tools, not grep alone.
primitive: note
preset: skill
title: Discover the project through the rail
tags: []
---
### Discover the project through the rail

Grep tells you where text lives in source code; it does not tell you how this project models work or which rule applies. Learn the project through the rail's compiled surface and read tools first, then grep code only for code.

1. **Orient.** `rail start` names you and the next command. `rail overview` is the bounded first page; `rail read map` is the whole work tree with focus, hierarchy, progress, loops and labels. Read a branch with `rail read map <item>`, or search titles, slugs and aliases with `rail read map --find "<words>"`.
2. **Learn the schema and rules.** `rail types` lists the project's document types, workflows and use lines. `rail model` prints the compiled operating model: unit, hierarchy, focus, queue, progress, recipes, labels and the semantic/presentation digests. `rail explain <name>` gives the full definition of a preset, workflow or action: states, transitions, gates, required proof and allowed verbs. Never parse `pack.yaml`, `rail.yaml` or the charter to infer these.
3. **Query the work.** `rail read find` filters by `--preset`, `--status`, `--category`, `--tag`, `--primitive`, `--text` and `--rel` (repeatable). Preset and status names are validated against the pack, so use the exact names `rail types` and `rail model` print. `--rel REL=SLUG` (or `out:REL=SLUG`) matches documents whose outgoing relation points at the slug; `--rel in:REL=SLUG` matches documents the slug points at through that relation; repeated `--rel` filters all must match. `--limit` accepts 1-100 rows and `--offset` skips rows; each answer reports `total`, `offset`, `omitted` and, under a role's read reach, `omitted_outside_reach`. Read those counters and page with `--offset` or narrow the filters rather than assuming one page is the whole list.
4. **Read a document and its rules.** `rail read show <slug>` returns fields, tags, relations in both directions, body, workflow card and evidence state. `rail why <slug>` names the proof the item still needs; `rail read loops` lists live loops with their current step; `rail read status` counts categories, focus and queue.
5. **Take the contract from the rail.** Before filing or judging work, read `rail work brief <item> --role <role>`; it selects the item's checks, result shape, paths and rules. Refusals name their fix in `details.command`; run it instead of guessing.

Project state, relations and gates come from the rail, scoped to your read reach. Do not reconstruct them by grepping files in the store.
