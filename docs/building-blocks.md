# The seven building blocks

Every Context Rail project, whatever its shape, is built from the same seven
primitives. This page is the visual model: how the blocks relate, how a
project runs through them, and two worked examples. For the engineering
guarantees behind them, see [How Context Rail works](how-it-works.md).

## Build any project from seven building blocks

Every Context Rail project, whatever its shape, is built from the same seven
building blocks. The engine knows only these; a template gives them the names
your team already uses. Each section below shows two pictures: how the blocks
relate, and how a project runs through them. Colors are the same everywhere:
yellow policy, blue item, green check, gray record, pink note, purple actor;
a loop is an execution overlay over items.

### How the blocks relate

```mermaid
flowchart TD
    P["policy<br/>the charter: rules and who decides"]
    G{"gate"}
    I["item<br/>the work<br/>not_started → active → done<br/>blocked · dropped"]
    C["item<br/>a container"]
    D["item<br/>a dependency"]
    K["check<br/>a command, a file, evidence,<br/>a review or a human sign-off"]
    R["record<br/>append-only history"]
    N["note<br/>context"]
    A["actor<br/>cto · implementer · reviewer"]

    P -- "defines the gates" --> G
    K -- "verifies: fresh and passing" --> I
    K -- "proof" --> G
    R -- "approved review" --> G
    G -- "opens the finished status" --> I
    I -- "part_of: builds the tree,<br/>drives focus and progress" --> C
    I -- "depends_on: unfinished means blocked" --> D
    I -- "owned_by" --> A
    A -- "writes" --> R
    R -- "about" --> I
    N -- "about: feeds the agent brief" --> I

    classDef cPolicy fill:#fde68a,stroke:#b45309,color:#111
    classDef cItem fill:#bfdbfe,stroke:#1d4ed8,color:#111
    classDef cCheck fill:#bbf7d0,stroke:#15803d,color:#111
    classDef cRecord fill:#e5e7eb,stroke:#4b5563,color:#111
    classDef cNote fill:#fbcfe8,stroke:#be185d,color:#111
    classDef cActor fill:#ddd6fe,stroke:#6d28d9,color:#111
    classDef cGate fill:#fff,stroke:#111,color:#111
    class P cPolicy
    class I,C,D cItem
    class K cCheck
    class R cRecord
    class N cNote
    class A cActor
    class G cGate
```

The **policy** decides which gates exist. A **gate** keeps an **item** out of
its finished status until its **checks** pass and a review **record** approves
it. An unfinished `depends_on` blocks the item, and `part_of` builds the tree
that decides focus and progress. **Notes** give agents their context, and
**records** keep the history. Attach a note or a decision to the item it
concerns (`about`): the rail then shows it, with no more work from you, to
whoever later works or reviews code that item changed.

The seventh primitive, **loop**, is an execution overlay: a set of items under
one recipe. `runs_in` attaches the items; it never moves them in the tree. A
v3 pack compiles the recipe into ordered steps (`plan`, `test_plan`, `work`,
`review`, `human`, `gate`), and only the loop's current step accepts evidence.
The master or the human runs the loop lifecycle; the items stay ordinary work.

The tenth relation, `references`, points an item or a loop at another item -
for example a requirement at its goal, a task at its deliverable, or a loop at
the BA document every task needs. A workflow quality rule can require
referenced items of a declared preset in allowed states or a category before a
move passes; a loop's references apply to every task in it, and changing a
referenced item marks the gate snapshot stale until the move passes again. The
optional layered canvas in `surface.yaml` groups item presets into bands and
draws these reference edges, gate indicators and loop markers over the tree.

### How a project runs

```mermaid
flowchart LR
    S1["1 Approve<br/>policy"] --> S2["2 Plan<br/>item"] --> S3["3 Brief<br/>actor"] --> S4["4 Work<br/>record"] --> S5["5 Check<br/>check"] --> S6["6 Review<br/>record"] --> S7{"7 Gate"} --> S8["8 Finish<br/>item"]

    classDef cPolicy fill:#fde68a,stroke:#b45309,color:#111
    classDef cItem fill:#bfdbfe,stroke:#1d4ed8,color:#111
    classDef cCheck fill:#bbf7d0,stroke:#15803d,color:#111
    classDef cRecord fill:#e5e7eb,stroke:#4b5563,color:#111
    classDef cNote fill:#fbcfe8,stroke:#be185d,color:#111
    classDef cActor fill:#ddd6fe,stroke:#6d28d9,color:#111
    classDef cGate fill:#fff,stroke:#111,color:#111
    class S1 cPolicy
    class S2,S8 cItem
    class S3 cActor
    class S4,S6 cRecord
    class S5 cCheck
    class S7 cGate
```

1. The charter is approved; nothing runs before that. A human signs by default,
   or a named lead signs on the human's behalf when the charter allows it.
2. The CTO agent plans work under the container in focus.
3. An implementer agent, started by your own tool, gets one item and a brief built from notes.
4. Its commit is written down as a candidate record, and the work is written
   down as a Markdown result record. The result may open with an effort block
   (`duration_s`, `usage: {tokens: ..., requests: ...}`, `model`, `harness`);
   commitless research records only the result.
5. The item's checks run on that commit. A failed check means a new commit and a new candidate.
6. A different actor reviews the work.
7. The gate opens only with fresh, passing checks and an approved review.
8. The item finishes, you merge in git, and progress updates in your daily digest.

The recorded effort is what the tool reported; `rail ops measure usage` rolls
it up, unknown counters stay apart, and a budget warns rather than refuses.
Neither measuring nor comparing applies or rolls back a change: a human decides,
and `rail ops rollback` restores a version as a new one when the target and
delegation allow.

### Example: a video production (a custom pack)

The `video` pack is no longer built in; this example shows how a custom pack
built from the same seven primitives can model another domain.

```mermaid
flowchart TD
    CH["charter · policy"]
    GO["film goal · item"]
    SC["scene · container item<br/>focus: the active scene"]
    SH["shot · the unit of work<br/>draft → storyboard → generating<br/>→ review → approved → published"]
    AS["asset · item<br/>example: a character model"]
    GT{"item_done gate"}
    QC["quality check · check"]
    RV["review · record"]
    RN["render run · execution record<br/>running → succeeded or failed"]
    NT["vision, style guide · note"]
    IM["implementer · actor"]
    RE["reviewer · actor"]

    SC -- "part_of" --> GO
    SH -- "part_of" --> SC
    SH -- "depends_on (example)" --> AS
    CH -- "defines" --> GT
    QC -- "verifies" --> SH
    QC --> GT
    RE -- "writes" --> RV
    RV -- "about" --> SH
    RV --> GT
    GT -- "opens approved" --> SH
    SH -- "owned_by" --> IM
    SH -- "render, once approved" --> RN
    NT -- "about" --> SH

    classDef cPolicy fill:#fde68a,stroke:#b45309,color:#111
    classDef cItem fill:#bfdbfe,stroke:#1d4ed8,color:#111
    classDef cCheck fill:#bbf7d0,stroke:#15803d,color:#111
    classDef cRecord fill:#e5e7eb,stroke:#4b5563,color:#111
    classDef cNote fill:#fbcfe8,stroke:#be185d,color:#111
    classDef cActor fill:#ddd6fe,stroke:#6d28d9,color:#111
    classDef cGate fill:#fff,stroke:#111,color:#111
    class CH cPolicy
    class GO,SC,SH,AS cItem
    class QC cCheck
    class RV,RN cRecord
    class NT cNote
    class IM,RE cActor
    class GT cGate
```

```mermaid
flowchart LR
    V1["1 Approve<br/>charter"] --> V2["2 Start scene<br/>scene"] --> V3["3 Storyboard<br/>shot"] --> V4["4 Generate<br/>execution record"] --> V5["5 Check<br/>quality check"] --> V6["6 Review<br/>review record"] --> V7{"7 Approve"} --> V8["8 Render<br/>render run"] --> V9["9 Publish<br/>shot"]

    classDef cPolicy fill:#fde68a,stroke:#b45309,color:#111
    classDef cItem fill:#bfdbfe,stroke:#1d4ed8,color:#111
    classDef cCheck fill:#bbf7d0,stroke:#15803d,color:#111
    classDef cRecord fill:#e5e7eb,stroke:#4b5563,color:#111
    classDef cNote fill:#fbcfe8,stroke:#be185d,color:#111
    classDef cActor fill:#ddd6fe,stroke:#6d28d9,color:#111
    classDef cGate fill:#fff,stroke:#111,color:#111
    class V1 cPolicy
    class V2,V3,V9 cItem
    class V4,V6,V8 cRecord
    class V5 cCheck
    class V7 cGate
```

The shot is the unit of work, and the scene in production is the focus. A shot
reaches approved only through the `item_done` gate. Progress counts approved
shots per scene; render runs show up as execution progress and never count as
finished work.

### Example: shipping a story in the vibe pack (default)

```mermaid
flowchart TD
    CH["charter · policy"]
    FE["feature · container item"]
    EP["epic · container item"]
    ST["story · container item<br/>focus: the active story"]
    TK["task · the unit of work<br/>todo → doing → review → done"]
    BG["bug · leaf item<br/>reported → fixing →<br/>verifying → closed"]
    SP["user-flow, uat, wireframe · spec items<br/>draft → in_review → approved"]
    LP["run · loop<br/>recipe: flow, uat-flow, fix or spike"]
    GT{"item_done gate"}
    TS["tests · check"]
    RP["repro-check + acceptance · check"]
    RV["review · record"]
    NT["vision, conventions · note"]
    IM["implementer agent · actor<br/>own git worktree"]
    RE["reviewer · actor<br/>never the implementer"]

    EP -- "part_of" --> FE
    ST -- "part_of" --> EP
    TK -- "part_of" --> ST
    BG -- "part_of" --> ST
    ST -- "references" --> SP
    LP -- "references" --> SP
    TK -- "runs_in" --> LP
    CH -- "defines" --> GT
    TS -- "verifies" --> TK
    RP -- "verifies" --> BG
    TS --> GT
    RP --> GT
    SP -- "approved specs" --> GT
    RE -- "writes" --> RV
    RV -- "about" --> ST
    RV --> GT
    GT -- "opens done / closed" --> ST
    GT --> TK
    GT --> BG
    ST -- "owned_by" --> IM
    NT -- "about: feeds every brief" --> ST

    classDef cPolicy fill:#fde68a,stroke:#b45309,color:#111
    classDef cItem fill:#bfdbfe,stroke:#1d4ed8,color:#111
    classDef cCheck fill:#bbf7d0,stroke:#15803d,color:#111
    classDef cRecord fill:#e5e7eb,stroke:#4b5563,color:#111
    classDef cNote fill:#fbcfe8,stroke:#be185d,color:#111
    classDef cActor fill:#ddd6fe,stroke:#6d28d9,color:#111
    classDef cGate fill:#fff,stroke:#111,color:#111
    classDef cLoop fill:#e0e7ff,stroke:#4338ca,color:#111
    class CH cPolicy
    class FE,EP,ST,TK,BG,SP cItem
    class TS,RP cCheck
    class RV cRecord
    class NT cNote
    class IM,RE cActor
    class GT cGate
    class LP cLoop
```

```mermaid
flowchart LR
    Q1["1 Approve<br/>charter"] --> Q2["2 Plan<br/>story + specs"] --> Q3["3 Open loop<br/>recipe flow"] --> Q4["4 Build<br/>candidate record"] --> Q5["5 Test<br/>tests"] --> Q6["6 Review<br/>review record"] --> Q7{"7 Gate"} --> Q8["8 Finish<br/>task + story done"]

    classDef cPolicy fill:#fde68a,stroke:#b45309,color:#111
    classDef cItem fill:#bfdbfe,stroke:#1d4ed8,color:#111
    classDef cCheck fill:#bbf7d0,stroke:#15803d,color:#111
    classDef cRecord fill:#e5e7eb,stroke:#4b5563,color:#111
    classDef cNote fill:#fbcfe8,stroke:#be185d,color:#111
    classDef cActor fill:#ddd6fe,stroke:#6d28d9,color:#111
    classDef cGate fill:#fff,stroke:#111,color:#111
    classDef cLoop fill:#e0e7ff,stroke:#4338ca,color:#111
    class Q1 cPolicy
    class Q2,Q8 cItem
    class Q3 cLoop
    class Q4,Q6 cRecord
    class Q5 cCheck
    class Q7 cGate
```

The task is the unit of work, and the active story is the focus. Each epic and
story references three spec items — `user-flow`, `uat` and `wireframe` (write
`Not applicable` for non-UI work) — so they supply both brief context and gate
requirements. A story reaches done only with approved referenced specs, and the
`close-story` action also requires its tasks to be done; a task needs approved
`user-flow` and `uat` references (its own or its loop's) plus passing tests and
an approved review; a bug also needs its `repro-check` and `acceptance` checks
before it closes. In a pack v3, a task starts only inside exactly one live loop,
and progress counts done tasks, bugs and fixes per story.
