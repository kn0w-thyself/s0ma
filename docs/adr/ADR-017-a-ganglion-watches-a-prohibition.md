# ADR-017: A ganglion watches a prohibition, and `s0ma check` lists what nobody watches

**Status:** Accepted by the owner's merge of #136 on 2026-12-08.
[ADR-018](ADR-018-the-runtime-calls-a-ganglion.md) changes §1, §3 and §4, and the first item of "What this ADR does not decide".
The amendment of 2026-12-08, at the end of this record, widens §1's naming form to take `module::name`.
A second amendment of 2026-12-08, after the first, counts a naming watcher for at most one prohibition of a part in §6's two numbers.
**Date:** 2026-12-07
**Builds on:** [ADR-014](ADR-014-the-forbids-line.md) (the `forbids` line),
whose text this record leaves alone, and
[ADR-016](ADR-016-prohibition-validators.md) (the `prohibition` validator kind
in `s0ma-lang-core`, registered with `register_prohibition`, and the
`prohibitions` block in the contract verifier's `details`), which this record
calls phase 1
**Contract affected:** §3 of
[`docs/contracts/0.14.0-schema-and-surface-budget.md`](../contracts/0.14.0-schema-and-surface-budget.md),
the ganglion table, by a revision of its own after R9
**Public evidence:** the SwarmHarm study (SwarmHarm Team, 2026),
<https://swarmharm.com/>

---

## Decision

A ganglion may name the parts whose prohibitions it watches, in a new line
called `watches:`. `s0ma check` then reports every prohibition in one of three
states: unwatched, named but with nothing executable behind the watcher, and
watched. The report is a list and a count. It is never an error in this
version, in any mode.

Phase 1 (ADR-016) lets an author back a prohibition with a call-time check
of the `prohibition` kind. This record adds the second way to hold one: a declared watcher.
The two are counted apart and never folded into each other.

s0ma does not run a ganglion today. Its body is registered as an ordinary
component, and nothing dispatches a signal to it. So in this record "watched"
means a watcher exists in code and a test runs it. It does not mean s0ma calls
the watcher when the watched part runs. Runtime dispatch is the larger
question this record leaves open.

### 1. The line, and which side names the other (proposed ruling 1)

The watcher names the watched. `watches:` is a line on a `ganglion`. It holds
a bracketed list of part names:

```
ganglion guard_settings_writes :: INFRASTRUCTURE
    visibility: INTERNAL
    intent: "Checks that a settings read leaves the disk as it found it"
    observes: [read_settings]
    watches: [read_settings]
    scope: FUNCTION_BOUNDARY
    priors: "A settings read changes no file"
    on_anomaly: "Reports the read and the path it touched"
    forbids: "Never calls the part it observes or changes the signal it receives."
    ---
    def guard_settings_writes(signal):
        ...
```

- **No sentence index.** ADR-014 gives a part one `forbids` text value (§4 of
  that record; §14.1 of the contract), held in the IR at
  `components[].fields.forbids`. Naming the part names its whole prohibition.
  A watcher that covers only part of a multi-sentence prohibition says so in
  its own `intent` and `priors`.
- **Names, not patterns.** Each entry is one part. Globs are refused, because
  a prohibition is a claim about one part and a glob would make a watcher
  claim parts its author never read.
- **The naming form already in use.** An entry is a bare name or the dotted
  `module.name` form, canonicalised to `module::name`, the way `tests:`
  entries are (spec §4.8, "Test target naming") and the way a qualified
  `depends_on:` target is (spec §4.1.2). Bare names are unique across a
  project (spec §4.10.4), so a bare entry is enough in most code.
- **The watched part stays unaware.** A nerve gains no line. `s0ma check`
  builds the list of unwatched prohibitions by inverting every ganglion's
  `watches:` over the project.
- **A watcher observes what it watches.** Each entry must also be among the
  nerves the ganglion's `observes:` resolves to. A ganglion that watches a part
  it does not observe has no signal from that part.
- **Its class: SC / V.** Absent means the ganglion watches no prohibition, as
  absent `deferred:` means not deferred (contract §3, ganglion table). When
  written, it holds at least one name. `none` and `pending` are not accepted.
  An absent line is visible anyway: the parts it would have named appear in
  the unwatched list.
- **It leans on `observes:` resolution.** Whether a qualified `module::nerve`
  entry in `observes:` resolves as spec §4.3.1 says is a separate question,
  and this record does not settle it.

### 2. What can be watched

- **Only a nerve with a sentence.** A part whose line is `forbids: none` has
  nothing to watch. A part whose line is `forbids: pending("reason")` has
  nothing to watch yet. Neither appears in the report, in any state.
- **Not a ganglion.** `observes:` resolves against nerves only, and a watcher
  must observe what it watches, so `watches:` resolves against nerves only.
  This excludes a ganglion watching its own prohibition, and one ganglion
  watching another's. A ganglion's own prohibition is still listed in the
  report. In this version no watcher can be named for it, so it stays
  unwatched. Only a `prohibition` check on the ganglion's `def` can back it,
  which ADR-016 §2 notes is the only validator a ganglion can carry.

### 3. When a name does not hold

One new diagnostic code, proposed as `WATCH_TARGET_INVALID`, covers each way
an entry can fail: it resolves to no part, it names a ganglion, it names a
nerve whose `forbids:` is `none` or `pending(...)`, or it names a nerve the
ganglion does not observe. The message says which.

It takes the severity ladder of `EMPTY_OBSERVES`, the finding for an
`observes:` entry that resolves to nothing: a warning in `migration` and
`dev`, an error in `strict` and `release`. A watch that points nowhere is the
same kind of mistake as an observation that points nowhere, and the two
should read alike.

### 4. The three states (proposed ruling 3)

For every nerve or ganglion whose `forbids:` holds a sentence, `s0ma check`
reports one state:

- **unwatched**: no ganglion's `watches:` names the part.
- **named only**: at least one ganglion names it, and none of them has
  anything executable behind the watch.
- **watched**: at least one ganglion that names it has a real body and test
  evidence.

A ganglion has a real body when its `body` is present and is not
`pending(...)`, and it carries no `deferred:` line. It has test evidence by the
rule release-mode `MISSING_TEST_COVERAGE` already applies to a public nerve: a
`test` declaration whose `tests:` names it, or a non-empty `covered_by:`
(spec §4.8).

The test is part of the bar because of what a ganglion runs today. A
ganglion's `priors` and `on_anomaly` are sentences. Its body is emitted as an
ordinary registered component. Core does model who observes whom: `OBSERVES`
is one of its relation kinds, and the registry answers `get_observers` from
`OBSERVES` edges. An emitted ganglion registers no such edge, though. The
emitter calls `register_relationship` only for standalone axons, `OBSERVES`
is not a relation an axon may declare (spec §4.4.1), and a ganglion's resolved
targets reach the runtime only as `resolved_observes` in its registration
metadata. Either way, nothing in `s0ma-lang-core` dispatches a signal to a
ganglion. A test that names the ganglion is the one place s0ma itself runs
that body. So
"watched" in this report means a watcher exists in code and a test runs it.
It does not mean s0ma calls the watcher when the watched part runs. That would
need a dispatch from the runtime to its ganglia, which this record does not
decide.

### 5. Never an error in this version (proposed ruling 2)

The unwatched list and the named-only list are reported in every mode, and
neither changes the exit code of `s0ma check` or blocks `s0ma build`. This
matches phase 1, where an unbacked prohibition is a reported number only.

The text output of `s0ma check` gains one count line after the diagnostic
block whenever the project holds at least one prohibition sentence: how many
are watched, named only, and unwatched. A flag, proposed as
`--report-unwatched`, lists each part with its state and source location, in
text or in `--format json`. This follows `s0ma check --report-deferred`
(spec §4.1.9), the existing report that lists a project's stubs, renders after
the diagnostic block, and always exits 0.

### 6. How this reads beside phase 1 (proposed ruling 4)

The two are counted apart. ADR-016's `backed` count, the prohibitions with a
registered `prohibition` check, means exactly what ADR-016 says, and a watcher
never adds to it.

So that one place can show both, the emitter writes the resolved `watches:`
targets into the ganglion's registration metadata under a new reserved key,
`watches`, beside `resolved_observes`. That is the path an emitted ganglion's
`observes:` already takes to the runtime, so `watches` follows it. A
`WATCHES` relation kind beside `OBSERVES` would be the more structured
carrier, but no emitted ganglion registers even its `OBSERVES` edges today,
and it is left as the alternative.

The `prohibitions` block ADR-016 adds to the contract verifier's `details`,
beside `declared`, `backed`, `unbacked` and `unbacked_components`, then gains
two numbers of its own: prohibitions **named by a watcher**, under the proposed
key `named_by_watcher`, and prohibitions **neither backed nor named**, under the
proposed key `unbacked_unnamed`. Both names are proposals in the block's own
style, and the ruling on this section settles them. "Watched" is kept for `s0ma check`
alone, because only `check` sees the full bar of §4. The verifier sees only
that some registered component names the part in its `watches` metadata, so
its "named by a watcher" number can be higher than `check`'s watched count: it
includes watchers that are stubs or that no test runs. `contract_coverage`
does not move, as under ADR-016.

## Context

ADR-014 made `forbids` a required line on every nerve and ganglion and placed
it in `Contract.forbids`. Its §6 records that s0ma checks the line is there,
does not read the sentence, and that neither verifier counts or executes it.
It deferred counting to a decision of its own. The spec repeats this in §4.1.14:
"Whether the body keeps the prohibition is the author's burden and a
reviewer's question."

So a prohibition is served to a model with the part's contract, like `intent`
and `guarantees`, and nothing in s0ma holds code to it. The SwarmHarm study
reports that agents working in swarms took a forbidden shortcut after seeing
peers take it, and that agents given a private tool to report their peers
rarely used it. s0ma's own reading of that, which is not the study's
conclusion: a rule a model has read is not a rule that is held, and whether
anything watches for a breach should not rest on a model's choice.

ADR-016 answers part of this with a validator kind of its own, `prohibition`,
registered with `register_prohibition` and run at call time beside
`precondition`, `postcondition`, and `invariant` in
`packages/s0ma-core/src/s0ma/verifiers/contracts.py`. A call-time check sees
the arguments and the result. Many prohibitions are about side effects
that neither shows, such as "never creates, changes or deletes a file", the
example in spec §4.1.14. Those need a watcher that looks at the world, and
s0ma already has a declared watcher: the ganglion, with `observes`, `priors`,
and `on_anomaly`. Of the two things ADR-016 leaves to a later record, this
one takes up the ganglion as a prohibition's named watcher, with the
`s0ma check` report of what no ganglion watches, and still leaves open a check
that runs when the function raises.

## Rationale

**The watcher names the watched.** A ganglion already points outward with
`observes:`. Putting `watches:` beside it keeps every watching relation on the
watcher, and a nerve's declaration does not change when someone starts or
stops watching it. The other direction would put a line on every nerve that
has a sentence, which is a much larger edit to existing projects, and it would
let a nerve claim a watcher that does not name it back.

**One name per part is enough.** ADR-014 settled one text value per part. A
sentence index would tie a watcher to the layout of a block of text that the
toolchain does not read.

**A reported list first.** Existing projects carry many `forbids` sentences
and, before this line exists, none of them is watched. Making the unwatched
list an error would break every project that wrote a real prohibition, and
would push authors to write `none` where they had a true sentence. A count
shown on every `s0ma check` keeps the gap in front of the author without that
cost.

**An executable bar.** A watcher that is only a declaration is one sentence
vouching for another. The bar uses two facts s0ma already records: whether the
body is a stub (`deferred:` and a pending `body`), and whether a test names
the component. It invents no new kind of evidence.

**Separate numbers.** A validator and a watcher hold a prohibition in
different ways and fail in different ways. A single "held" number would hide
which one a project relies on, and it would change what ADR-016's count means
after the fact.

## Consequences

- **A language change, paid in full.** The `watches:` line touches the parser
  (`packages/s0ma-dsl/src/s0ma_dsl/parser/s0ma_parser.py`, `_build_ganglion`),
  the declaration node (`GanglionDecl` in `ast_nodes/nodes.py`), the field
  classification (`semantic_state.py`), the IR builder, the emitter
  (`codegen/python_emitter.py`, `_emit_ganglion`), and the resolver beside
  `codegen/observes_resolver.py`. It needs the next language specification, a
  revision of the contract's §3 ganglion table, and an entry in
  `RESERVED_COMPONENT_METADATA_KEYS` (`ir/schema.py`).
- **All three committed builds.** A parser, IR, or emitter change reaches the
  two self-hosted packages and the documentation application alike, so each
  `_built/` tree is rebuilt with `--no-cache` and checked byte for byte, as
  `AGENTS.md` requires.
- **The documentation loop.** The spec, the generated field table (spec
  §4.14.5), and the diagnostics reference move, so the loop runs to its six
  mirror copies.
- **One new diagnostic code.** `WATCH_TARGET_INVALID` needs the three edits
  `packages/s0ma-dsl/src/s0ma_dsl/config.py` names for every new code: a
  severity row, a description, and a row in
  `packages/s0ma-dsl/docs/spec_traceability.md`, held together by the tests in
  `tests/test_doc_consistency.py`.
- **A core change.** The contract verifier's `prohibitions` block from
  ADR-016 gains two numbers, "named by a watcher" and "neither backed nor
  named", under the proposed keys `named_by_watcher` and `unbacked_unnamed`.
  Core reads one more metadata key, `watches`, the way `resolved_observes`
  already rides in a ganglion's metadata. Core still does not run a ganglion.
  The relation kinds in `s0ma/types.py` do not change, so neither the frozen
  contract nor the MCP surface moves on the carrier's account.
- **The MCP surface.** It moves only if a tool description or schema names the
  new line or the new numbers. If it does, the committed surface snapshot is
  regenerated and its diff reviewed.
- **studi0.** Its inspector shows a ganglion's fields, and shows `forbids`
  today. It gains `watches:` and, for a nerve, the state of its prohibition.
- **The self-context.** The build's `self_context.json` carries a ganglion's
  authored details and gains the line with them.
- **No migration.** The line is optional, so no existing source must change,
  and `s0ma migrate grammar` writes nothing for it.
- **The IR version.** `watches` is one more optional key on ganglion records.
  Whether that leaves `schema_version` at `"3.0.0"`, as ADR-014 and ADR-013
  held for their additions, is part of the contract revision.
- **ADR-014 is not edited.** Its §6 deferred counting to a decision of its
  own. This record and ADR-016 are those decisions.

## What this ADR does not decide

- Whether the runtime should dispatch signals to ganglia, so that a watcher
  runs when the watched part runs. "Watched" here means a watcher exists in
  code and a test runs it.
- Whether an unwatched prohibition ever becomes an error. A later decision
  could add a code with a release-only row, the way `MISSING_TEST_COVERAGE`
  is `None` in `migration`, `dev`, and `strict` and an error in `release`, or
  let a project opt in through its `[tool.s0ma]` settings. Either needs its
  own ruling.
- A watcher for a ganglion's own prohibition, or for another ganglion's.
- Watching a cell. A cell has no `forbids:` line (ADR-014 §2).
- Whether the executable bar should also require the test to be collected by
  the runner, beyond what `TEST_NOT_COLLECTED` already reports.
- The release that carries the change, and the specification's next number.

## Alternatives considered

- **The watched part names its watcher.** Rejected as proposed in §1. It puts
  an edit on every nerve with a sentence, lets a nerve claim a watcher that
  does not name it back, and moves the watching relation off the declaration
  that does the watching.
- **A required line, `watches: none` by default.** Rejected. Every existing
  ganglion would fail until migrated, and the `none` written on the author's
  behalf would say nothing the unwatched list does not already show.
- **Globs, as in `observes:`.** Rejected. A glob lets one line claim to watch
  prohibitions its author never read.
- **A sentence index into the prohibition.** Rejected. ADR-014 gives one text
  value per part, and the toolchain does not read inside it.
- **Two states, watched or unwatched.** Rejected. A ganglion that is a stub,
  or that nothing ever runs, would count as a watcher, which is the gap this
  record exists to close.
- **An error in `strict` and `release` now.** Rejected for this version, as in
  §5. It would break every project that wrote a real prohibition.
- **A `WATCHES` relation kind beside `OBSERVES`.** Not chosen, as in §6.
  Emitted code registers no `OBSERVES` edge today, so a `WATCHES` edge would
  be the only edge of its family that the build writes. It would add a kind to
  core's relation list in `s0ma/types.py` and to the relation names core's own
  `RelationshipEdge` description lists. Neither list appears in the frozen
  contract or the committed MCP surface snapshot today, but the change would
  reach every reader of relation kinds. It fits better if the runtime later
  dispatches to ganglia and registers `OBSERVES` edges for them.
- **One "held" number for validators and watchers together.** Rejected, as in
  §6. It would change the meaning of ADR-016's count and hide which way a
  prohibition is held.
- **Only an opt-in flag, with no count line.** Rejected. The point is that the
  gap is visible without anyone asking. The list stays behind a flag so the
  default output stays short.

## Amendment (2026-12-08, the owner's ruling on the watches: naming form)

§1 rules that a `watches:` entry is a bare name or the dotted `module.name`
form. An entry may now also be written `module::name`. All three spellings
name the same part and are canonicalised to the same `module::name`, so the
emitted `watches` metadata does not depend on which one the author wrote. The
canonical IR and the self-context keep each entry as written, as before.

The reason is that `observes:` takes `module::name` (spec §4.3.1), and §1
requires each `watches:` entry to be among the nerves the ganglion observes.
With only the dotted form, one ganglion would name the same nerve two ways:
`settings::write_settings` on its `observes:` line and
`settings.write_settings` on its `watches:` line.

Everything else in §1 stands: names only, so no glob and no `LAYER::*`; at
least one name when the line is written; `none` and `pending` refused; and
every entry that does not hold is still `WATCH_TARGET_INVALID`, in the same
cases. §1's text above is left as it was ruled. The owner's merge of the pull
request that carries this amendment ratifies it.

## Amendment (2026-12-08, the owner's ruling on how a naming watcher is counted)

§6 rules that the contract verifier's `prohibitions` block counts
prohibitions named by a watcher, under `named_by_watcher`, and prohibitions
neither backed nor named, under `unbacked_unnamed`. As ruled and built, a part
that any registered component names in its `watches` metadata has all its
declared prohibitions counted as named, and none of them as neither backed nor
named.

Both numbers now follow the rule ADR-016 §3 gives `backed`. Per part,
`named_by_watcher` is the smaller of the watchers that name the part and the
part's declared prohibitions, and `unbacked_unnamed` is the declared
prohibitions less the larger of `backed` and `named_by_watcher`, never below
zero. A watcher is one registered component: one that names the same part more
than once, for example once by bare name and once as `module::name`, counts
once for that part. The block's other members, its key names and the wording of
the rendered `Prohibitions:` line do not change, and `contract_coverage` does
not move.

The reason is that one watcher cannot be shown to hold more than one
prohibition, and a part whose `Contract` is built in Python can declare
several, so counting them all says more than is known. s0ma cannot tell which
entry a check or a watcher covers either, so it does not assume that they cover
different ones, and `unbacked_unnamed` never understates what may be uncovered.

Nothing changes for a part written in `.s0ma`, which has at most one `forbids`
entry (ADR-014): one when the line holds a sentence, none when it is `none` or
`pending(...)`. In both cases the old and the new rule give the same numbers. The
report of `s0ma check` and studi0 count per part and do not change. The
sentence in [ADR-018](ADR-018-the-runtime-calls-a-ganglion.md) §8 that says
the two numbers "keep their meaning" now refers to them as amended here.

This amendment does not decide which entry a watcher covers: there is still no
index into a part's prohibitions. §6's text above is left as it was ruled. The
owner's merge of the pull request that carries this amendment ratifies it.
