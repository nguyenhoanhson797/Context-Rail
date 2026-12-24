# Operator skills

Agent skills that teach the rail itself — not the project. They exist so an
agent can answer “what can this do?” and “how do I customize it?” without
reading the engine source.

| Skill | Use it when |
|---|---|
| `context-rail` | First contact with a `context-rail/` store; quick start and command map |
| `context-rail-onboarding` | Adopting the rail in a new or existing project, with any harness |
| `context-rail-workflows` | Custom document types, statuses, transitions, BA/PO steps, pack switching |
| `context-rail-pack-authoring` | Creating or adjusting a pack: presets, required metadata, defaults, declarative placement |
| `context-rail-surface` | Working from `model`, `types`, `next`, `show`, `explain` and `why` without reading the pack |
| `context-rail-loop` | Handing out and recording agent work: brief → candidate → verify → review → report; plus modeled loops and recipe steps |
| `context-rail-ops` | Doctor, reindex, recovery, git sync, budgets, cost, steering, test lanes |
| `context-rail-project-picture` | Turn an idea or brief into a project picture and an importable work plan before creating work |

Each `SKILL.md` is short and routes to `references/` only when needed:
`context-rail/references/commands.md` for exact flags,
`context-rail-workflows/references/ba-po-pack.yaml` for a complete tested
example pack (three workflows, per-workflow quality, verbs).

Do not confuse these with the skills a store carries. `rail init` seeds the
engine skills and the pack skills into the store's workspace, and
`rail ops upgrade` refreshes them, so an agent reads them from the store with
its live brief. These public skills are the optional setup reference for a human
or an operator agent who sets up a project, and they are how such an agent
drives the product.

## Install

The public skills are optional: a store does not need them, because its own
skills come with the store. Install them only when an agent should set up
projects from this checkout. Skills are discovered from the agent's skill
directory. For this environment:

```powershell
Copy-Item -Recurse skills\context-rail* "$HOME\.agents\skills\"
```

Restart the session (or reload the skills directory) so they are discovered.
