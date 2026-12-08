# ADR-016: A check can back a prohibition, and the contract verifier counts how many do

**Status:** Proposed, put to the owner with this pull request; merging the
pull request is the ruling that accepts it
**Date:** 2026-12-07
**Context:** the `forbids` line of [ADR-014](ADR-014-the-forbids-line.md),
which is required, shown to every reader of a part's contract, and held to
nothing
**References:**
[`packages/s0ma-core/src/s0ma/verifiers/contracts.py`](../../packages/s0ma-core/src/s0ma/verifiers/contracts.py)
(the validator registry, the contract decorators and the contract verifier),
[`packages/s0ma-core/src/s0ma/models.py`](../../packages/s0ma-core/src/s0ma/models.py)
(`Contract.forbids`, and the `describe()` and `explain_for_llm()` renderings),
[ADR-014](ADR-014-the-forbids-line.md) §6 and "What this ADR does not decide"
(counting a prohibition in either verifier, P-6, deferred to a decision of its
own), Revision R6 (§14) of
[`docs/contracts/0.14.0-schema-and-surface-budget.md`](../contracts/0.14.0-schema-and-surface-budget.md)

---

## Decision

A prohibition gets a validator kind of its own, as a precondition, a
postcondition and an invariant already have. The contract verifier reports, in
a block of its own, how many prohibitions are declared and how many have a
check registered behind them. The contract coverage number does not move. The
first step changes `s0ma-lang-core` only.

### 1. A fourth validator kind

`ContractRegistry` gains `register_prohibition(component_name, description,
validator)`, beside `register_precondition`, `register_postcondition` and
`register_invariant` (`contracts.py`). `ContractValidators` gains a fourth list,
`prohibitions`. Its entries are `ContractValidatorEntry` records with kind
`"prohibition"`. The module gains a decorator, `prohibition(validator,
description="", *, pass_args=False)`, which records its entry on the function
as `__contract_prohibitions__`, as `postcondition` records
`__contract_postconditions__`. The decorator joins the module's `__all__`;
`register_prohibition` is a method of `ContractRegistry` and needs no entry
there.

The three existing names are nouns for the thing (`postcondition`, not
`guarantees`), and ADR-014 already calls what the line holds "a prohibition".
The new kind follows them.

### 2. When the check runs, and what it sees

The decorator uses the `postcondition` convention, unchanged:

- The check runs after the function returns, as `validator(result)`, or as
  `validator(result, *args, **kwargs)` with `pass_args=True`. It returns true
  when the prohibition held.
- A false result emits the same anomaly the other kinds emit, through
  `_emit_contract_violation` with `contract_kind` `"prohibition"` (a
  `NOCICEPTION` anomaly of severity `ERROR`), and then raises
  `ContractViolationError` with the message `Prohibition breached for
  <qualname>: <description>`.
- `S0MA_VERIFY_CONTRACTS=0` and `set_contract_verification(False)` turn it off,
  as they turn off the other three.

What it cannot see, stated as limits of this step:

- **Only a result and the arguments.** A prohibition about a side effect (a
  file written, a request sent, a row deleted) is out of reach unless the
  result or the arguments show it. A watcher for prohibitions about side
  effects is a later decision, and this record does not make it.
- **Nothing when the function raises.** The `postcondition` wrapper calls the
  function first and runs the validator only on the value it returns
  (`contracts.py`, `postcondition`, the `wrapper` body). An exception leaves
  the wrapper before the validator is reached. The prohibition keeps that
  behavior. A raise is often the way a part honors its prohibition (the
  scaffold's `price_of` forbids pricing a quantity below 1 and raises
  `ValueError` instead), so a check that ran on every raise would need the
  exception as its input and a second calling shape. That is left to the
  watcher decision above.

**Where the decorator goes.** A nerve emits as its body's `def`, or `class` for
a SERVICE or ADAPTER nerve, under its `@component(...)` decorator
(`python_emitter.py`, `_emit_nerve`). A ganglion emits the same way: its body's
`def`, or `def <name>(): pass` when the body is empty, under `@component(...)`
with `contracts=Contract(forbids=[...])` (`_emit_ganglion`). So the decorator is
written on the `def` inside the body, for a nerve and for a ganglion alike, and
it checks what that function returns. For a class-bodied nerve it goes on the
method whose result shows the prohibition; written on the class, it would check
only construction. A ganglion declares no other contract line, so its
prohibition check is the only validator it can carry.

### 3. A prohibitions block in the verifier's details

`ContractVerifier.verify()` and `verify_incremental()` add one key to
`details`, beside `contract_coverage` and outside it:

```json
{
  "prohibitions": {
    "declared": 0,
    "backed": 0,
    "unbacked": 0,
    "unbacked_components": []
  }
}
```

Per component: `declared` is `len(spec.contracts.forbids)`; `backed` is the
smaller of the registered prohibition validators and `declared`; `unbacked` is
the difference. The block sums them, and `unbacked_components` lists the names
of the components with at least one unbacked prohibition, sorted, so the order
does not depend on registration order. This is the rule `contract_coverage`
already uses for the other three kinds (`total_executable += min(exec_count,
string_count)`).

An unbacked prohibition is a reported number and nothing more: no anomaly, no
warning, no gate, and no change to `checks_performed` or `components_checked`.

**Shown where a reader looks.** Today neither `VerificationResult.describe()`
nor `VerificationResult.explain_for_llm()` renders `details` at all, so
`contract_coverage` is not shown by either (`models.py`). The report-level
`VerificationReport.describe()` and `explain_for_llm()` read two named keys
from every result's `details`, `erosion_coverage` and `automation_metric`, in
their footer. And `VerificationReport.explain_for_llm()` gives a passing
verifier one line, `- Contract Verifier: N components OK`, without calling the
result's own `explain_for_llm()`. The contract verifier usually passes, so a
line placed only in the result's rendering would not reach the reader of a
report. The line therefore appears once in each rendering:

- the result's `describe()` and `explain_for_llm()`;
- the report's `explain_for_llm()`, only for a passing contract verifier,
  with that verifier's one-line entry. A failing verifier is rendered in full
  there, through its own `explain_for_llm()`, which already carries the line;
- the report's `describe()` adds nothing of its own, because it already
  includes each result's `describe()` and so carries the result's line.

The line is rendered only when `declared` is above zero, in this shape:

```text
Prohibitions: 4 declared, 1 backed by a check, 3 not checked (price_of, submit_order)
```

The names are cut at ten, followed by the count of the rest; `details` keeps
the whole list. A result with no declared prohibition, and every result of the
other verifiers, renders byte for byte as it does today.

### 4. `contract_coverage` does not move

Its four keys keep their arithmetic and their values. As a rule:
prohibition validators stay out of `ContractValidators.total_count`, which sums
the three existing lists and feeds `total_executable_contracts` in both
`verify()` and `verify_incremental()`. Counting them there would raise a
component's executable count without raising its string count. The
coverage verifier's automation metric (`verifiers/coverage.py`, the contract
term that counts preconditions, postconditions and invariants) does not change
either. ADR-014 gave the reason for keeping the line out of these numbers:
folded in, a required line would lower every project's coverage at once, for
having written it.

### 5. The frozen contract needs a short revision, in the implementing pull request

Revision R6 of the 0.14.0 contract says, in §14.1: "s0ma checks that the line
is there and what state it is in; it does not read the sentence, and neither
verifier counts it." Once the contract verifier reports `prohibitions.declared`,
that sentence is untrue as written. The contract freezes no shape for the
contract verifier's `details`: its §1 lists the versioned documents (the score
report, the IR, the self-context and the others), and none of them is the
verifier's result. The score report it freezes in §2 is computed by
`s0ma score` (`packages/s0ma-dsl/src/s0ma_dsl/cli/score.py`), which does not
call the contract verifier. So no frozen output changes; one frozen sentence
does.

The revision would be R9, the next free number: R1 to R8 are taken in the
revision log of §10.5, and no other number is reserved in the file. It would
state that the contract verifier reports, beside `contract_coverage` and
outside it, how many prohibitions are declared and how many have a registered
check; that `contract_coverage` and the coverage verifier's automation metric
still do not count the line; that s0ma still does not read the sentence; and
that no versioned document, MCP surface or byte budget changes. The revision is
the owner's to rule, in the pull request that implements the hook. This record
does not edit the contract.

### 6. What does not change

- **The language.** Grammar, parser, IR and emitter: the change is in
  `contracts.py` and `models.py` of `s0ma-lang-core`, and nothing under
  `packages/s0ma-dsl/` reads the contract registry or the contract verifier
  (checked by search for `ContractVerifier`, `get_contract_registry` and
  `verify_contracts` across `packages/s0ma-dsl/src`).
- **The self-context and the MCP surface.** Neither the self-context builder
  nor any served tool, resource or prompt reads `contracts.py` (same search
  across `packages/s0ma-mcp` and `packages/s0ma-studi0`). The committed
  surface snapshot does not move.
- **The three committed builds.** No `.s0ma` source and no emitter changes,
  so the MCP, studi0 and documentation builds rebuild byte for byte. Not run
  for this record, since it changes no code; the implementing pull request runs
  the gate's `selfhost-build` and `docs-application` stages.
- **The PRD.** FR-CORE-4 already asks for a contract-coverage verifier with
  `describe()` and `explain_for_llm()` renderings; this adds to what they show.
- **Diagnostics.** No new diagnostic code.
- **Two comments become untrue and are rewritten with the hook:** the comment
  above `Contract.forbids` in `models.py` and the `contracts` paragraph of the
  `component` docstring in `decorators.py` both say that nothing executes the
  line.

This record departs from ADR-014 in two places and leaves ADR-014's text as it
is. ADR-014 §6 says that "neither verifier counts it or executes it", and its
consequences say "The verifiers do not change". Under this decision the
contract verifier counts prohibitions in a block of their own, and a check an
author writes for one runs at call time. The arithmetic ADR-014 protected, the
coverage numbers of both verifiers, stays exactly as it is.

## How a project backs a contract line today

No project is known to back a line with a check. A run against a project made
by `s0ma new project trial --template service` found the following, with no
grammar change. The scaffold's nerve `price_of` declares one `expects` and one
`guarantees` sentence, so its coverage starts at 0 of 2.

- **What the verifier counts is a `register_*` call, and only that.**
  `ContractVerifier.verify()` reads `get_contract_registry()`. A decorator does
  not write to that registry; it keeps its entry on the function
  (`__contract_postconditions__`), and nothing copies it across.
- **What runs at call time is a decorator, and only that.** Nothing calls a
  registry entry's validator: the registry is read only by the two counts in
  `ContractVerifier`.
- **The registry key is the component's registered name**, the bare
  declaration name (`price_of`). Registered as `catalog_domain.price_of`, the
  same validator counts nothing.
- **`@postcondition` on the `def` inside a nerve body** passes `s0ma check` in
  strict and release mode and is emitted under `@component(...)`. A false
  validator raised `ContractViolationError`. Coverage stayed at 0 of 2.
- **A `register_postcondition` call written in the body after the `def`** is
  emitted as a module-level statement and runs at import. Coverage moved to 1
  of 2, and a false validator raised nothing.
- **A statement before the `def` is refused** with `PARSE_ERROR` ("Classes and
  constants may follow the def, but not come before it",
  `parser/body_extractor.py`).
- **Both together work.** The shape a guide can rely on, in the nerve's body,
  with `s0ma.verifiers.contracts:postcondition` and
  `s0ma.verifiers.contracts:get_contract_registry` in the module's `requires:`:

  ```python
  @postcondition(lambda result: result >= 0, "Returns quantity * unit_price_cents; raises ValueError when quantity < 1.")
  def price_of(product: Product, quantity: int) -> int:
      ...

  for _entry in price_of.__contract_postconditions__:
      get_contract_registry().register_postcondition("price_of", _entry.description, _entry.validator)
  ```

  Coverage moved from 0 to 1 executable of 2, a false validator raised
  `ContractViolationError`, and the project's generated tests failed with it
  and passed without it. The registration is in the source, so `s0ma build
  --no-cache` keeps it. It exists only in a process that has imported the
  build, which is where the verifier has to run.

A prohibition is backed the same way once this decision is implemented:
`@prohibition` on the `def`, then `register_prohibition` from the decorator's
entries. The split between a decorator that runs and a registration that
counts is kept for the new kind, so all four kinds are backed alike.

## Context

ADR-014 made `forbids` required on every nerve and ganglion. It is carried to
every place a part's contract is shown: the self-context, the contract text the
runtime formats, studi0 and the teaching snippet. A model that reads a part's
contract sees `intent`, `guarantees` and `forbids` side by side, and nothing
tells it that the third line is held to nothing. A reader can take a
prohibition for a guarantee. In the SwarmHarm study (SwarmHarm Team, 2026),
<https://swarmharm.com/>, agents took a forbidden shortcut after seeing peers
do it, and agents given a private tool to report peers rarely used it. s0ma
reads that as a reason to treat a written rule as unheld until something
checks it: a rule a model has read is not a rule that is held.

ADR-014 left the line out of both verifiers on purpose (P-6) and deferred
counting it to a decision of its own. This is that decision, for the smallest
step that lets an author hold code to the line and lets every reader see how
many prohibitions nothing holds.

## Rationale

**A kind of its own, not a postcondition.** A prohibition could be backed today
by registering a postcondition against it, but it would then count toward
`contract_coverage`, whose string count does not include prohibitions, and an
anomaly would say "Postcondition failed" for a breached prohibition. Its own
kind keeps the count honest and names the breach correctly.

**The postcondition convention.** It is the only existing convention that runs
after the work and sees what the work produced, and `pass_args=True` already
lets a check compare the result with the call that produced it. A new calling
shape would be a second thing to learn for the same reach.

**A count, not a match.** s0ma does not read the sentence (ADR-014), and
`contract_coverage` does not match a validator's description to a sentence
either. A count is stable when a sentence is reworded. Its known weakness is
shared with coverage: a component's validator counts against any of its
prohibitions, whichever one it was written for.

**Reported, not gated.** Every nerve and ganglion carries the line, and most
hold `none` or a sentence no code can check from a result. A warning or a gate
would fire on nearly every project the day it shipped. The number makes the
gap visible first; whether a gate follows is a later decision.

**Outside `contract_coverage`.** Folded in, the line would lower every
project's coverage at once, which is the reason ADR-014 gave for leaving it
out, and every recorded coverage number would stop being comparable with the
ones before it.

## Consequences

- An author can hold a part to its prohibition when a breach shows in the
  part's result or arguments, and the call fails loudly when it does.
- Every verification of a project that declares prohibitions reports how many
  have no check, by component, in `details` and in one rendered line.
- `contract_coverage` and the automation metric are identical before and after
  for every project.
- `VerificationResult.to_dict()` gains the `prohibitions` key inside `details`
  for the contract verifier's result. A reader that walks `details` sees one
  more key; no reader in this repository walks it (`api/rest.py` and
  `self_model/formatters.py` read named keys only). The health summary those
  two build (`format_health_summary`) does not gain the line in this step.
- The rendered text of a contract-verifier result and of a report changes for a
  project that declares at least one prohibition, by one line, shown once in
  each rendering.
- The implementing pull request carries the `CHANGELOG.md` entry, the R9
  revision for the owner's ruling, and the tests. This record changes no code.

## What this ADR does not decide

- A ganglion as the named watcher of a prohibition, and any `s0ma check` report
  of prohibitions that no ganglion watches. A later ADR.
- A watcher for prohibitions about side effects, and a check that runs when the
  function raises.
- Any anomaly, warning or gate on an unbacked prohibition.
- Backing s0ma's own prohibitions. The packages' own sources declare them, and
  which of them get a check is a separate decision.
- Changes to the other three kinds, including whether a decorator should also
  register its entry so that one step does both.
- A guide that teaches the backing shape. The section above records what works
  today so that a guide can rely on it.

## Alternatives considered

1. **Name the kind after the line: `forbids` and `register_forbids`.**
   Rejected. The existing kinds are named for the thing, not the keyword, and
   `ContractValidators.forbids` would hold validators while `Contract.forbids`
   holds sentences: one name for two different lists on two objects a reader
   meets together.
2. **Count a prohibition inside `contract_coverage`**, adding `forbids` to the
   string count and prohibition validators to `total_count`. Rejected for the
   reason ADR-014 gave: every project's coverage would drop the day the change
   shipped.
3. **Match a validator's description to the declared sentence**, and count a
   prohibition as backed only when the texts agree. Rejected. s0ma does not
   read the sentence; a reworded sentence would silently become unbacked; and
   coverage does not match descriptions either, so the two blocks would count
   by different rules.
4. **Run the check when the function raises as well**, passing it the
   exception. Rejected for this step. It needs a second calling shape, a raise
   is often how a part honors its prohibition, and the question belongs with
   the watcher for side effects.
5. **Warn on an unbacked prohibition.** Rejected for this step. Nearly every
   nerve and ganglion would warn at once, and a warning nobody can act on is
   noise. A gate, if any, is decided later.
6. **Render the block only in the result's `describe()` and
   `explain_for_llm()`.** Rejected. The report's `explain_for_llm()` does not
   call a passing verifier's own rendering, so the line would rarely reach the
   reader it is for.
7. **Render the block in a footer of both report renderings as well.**
   Rejected. The report's `describe()` already includes each result's
   `describe()`, and its `explain_for_llm()` renders a failing verifier in
   full, so a footer would show the same line twice in both.
