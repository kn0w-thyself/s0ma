# ADR-018: The runtime calls a `FUNCTION_BOUNDARY` ganglion at each call of a part it observes

**Status:** Accepted by the owner's merge of #138 on 2026-12-08.
The amendment of 2026-12-08, at the end of this record, rules that `s0ma score` refuses a pinned gate while `S0MA_DISPATCH_GANGLIA=0`.
**Date:** 2026-12-08
**Builds on:** [ADR-014](ADR-014-the-forbids-line.md) (the `forbids` line),
[ADR-016](ADR-016-prohibition-validators.md) (the `prohibition` check) and
[ADR-017](ADR-017-a-ganglion-watches-a-prohibition.md) (the `watches:` line
and the report of what no ganglion watches)
**Changes:** ADR-017 §1, §3 and §4, and the first item of its "What this ADR
does not decide", as listed under "What this changes in ADR-017". ADR-016's
and ADR-017's status lines now record their acceptance, and ADR-017's points
here; no other text in an earlier record is edited.
**Contract affected:** no versioned document moves on this record's account.
The revision after R9 that ADR-017 already needs, to §3 of
[`docs/contracts/0.14.0-schema-and-surface-budget.md`](../contracts/0.14.0-schema-and-surface-budget.md),
also records that `watches:` needs a `FUNCTION_BOUNDARY` ganglion and
authorizes what R9 §17.3 left out (§10)

---

## Decision

A `FUNCTION_BOUNDARY` ganglion is called at each call of each part it
observes, with that one call. One that watches the part (ADR-017) fails the
call on a breach; one that only observes it reports. Ganglia of the other two
scopes stay uncalled.

Line numbers are read at commit `01893243`. After its first citation a file is
named by its last part; the language specification, the PRD and the 0.14.0
contract are "spec", "PRD" and "contract".

**Where this starts.** s0ma has never called a ganglion.

- The spec (`packages/s0ma-dsl/docs/s0ma-dsl-spec-v0.17.0.md`) says a ganglion
  "receives signals from nerves and performs evaluation" (spec:1242) and never
  says when. §9 lists the signal format and the "Ganglion activation model" as
  open (spec:3325, 3327), and Appendix B defers both (spec:3380-3381). The
  template body is `def <n>(signal: Signal) -> EvaluationResult` (spec:1259),
  and neither type exists in any package's source outside comments.
- `@component` may not wrap a call. FR-CORE-1 says it "returns the entity
  unmodified" (`references/s0ma-prd.md:236-237`). INV-CORE-3 says "no
  interception of calls" and "Opt-in instrumentation for runtime metrics is a
  separate, explicit act"
  (`packages/s0ma-core/docs/s0ma-core-spec-v0.24.0.md:98-99, 105-106`). The
  decorator complies (`packages/s0ma-core/src/s0ma/decorators.py:72, 183`).
- No ganglion body here is written to return a verdict for one call. The one
  ganglion s0ma ships, the `agent` template's `watch_replies`, is `SUBSYSTEM`
  and takes a list
  (`packages/s0ma-dsl/src/s0ma_dsl/cli/templates.py:1309-1318`). The
  `FUNCTION_BOUNDARY` ganglia are teaching examples and test fixtures: the
  quick reference's `lending_watch` takes a list
  (`docs/s0ma_src/quick-reference.json:2117-2133`), and the spec's §4.1.14
  example returns its signal (spec:983-993). The ten `.s0ma` sources of the
  three committed builds declare no ganglion.

### 1. When a ganglion runs

A ganglion's `scope:` says when it runs, and this record settles one of its
three values (`packages/s0ma-dsl/src/s0ma_dsl/ast_nodes/enums.py:244-252`).

- **`FUNCTION_BOUNDARY`**: called at each call of each part its `observes:`
  resolves to, with that one call.
- **`SUBSYSTEM` and `SYSTEM`**: not called, as today, until a later record
  decides how a batch of calls reaches them (spec:3129-3130). That record
  needs no change to this one.
- **`watches:`** (ADR-017) is accepted only on a `FUNCTION_BOUNDARY` ganglion,
  the one scope called at every call of the part it watches.

### 2. Before the call as well

A plain body is called once, after the call, with the finished signal. A
generator body is called before the call with the opening signal (the part,
the arguments and the start time, with no outcome) and runs to its first
`yield`. After the call it is sent the finished signal, which that `yield`
returns, and its return value is its verdict. Returning before the first
`yield` gives the verdict early, and the call still runs. Raising before it,
or yielding twice, is a watcher fault (§4). This is how a watcher of a side
effect takes a baseline:

```python
def guard_settings_writes(signal):
    before = os.stat(signal.args[0]).st_mtime_ns
    signal = yield
    if os.stat(signal.args[0]).st_mtime_ns != before:
        return EvaluationResult(False, "the file changed during a read")
```

A watcher cannot stop a call before it runs; that is what a precondition is
for (`packages/s0ma-core/src/s0ma/verifiers/contracts.py:243-283`).

### 3. The signal and the verdict

Core defines the two names the template uses, as frozen dataclasses in a new
module, proposed as `s0ma.ganglia`:

- **`Signal`**: `part`, the part's registered name; `args` and `kwargs`, as
  passed, not copied; `result`, `None` until the part returns and when it
  raised; `exception`, what it raised or `None`; `started_at` and `ended_at`,
  wall-clock seconds from `time.time()`, comparable with file times; and
  `duration_ns`, from a monotonic clock. An opening signal has no `ended_at`
  or `duration_ns`.
- **`EvaluationResult`**: `held`, `reason`, and `details`, a mapping that is
  empty by default.

A ganglion returns an `EvaluationResult`, `True` (held), `False` (not held),
or `None` (nothing found, read as held). Any other value is a watcher fault.
Nothing is kept after the watchers return: no history, no sampling, no
buffer.

### 4. What a verdict does

A breach is a verdict of not held. A watcher fault is a body that raises,
returns a value §3 does not accept, yields twice, or cannot be loaded.

- **A part the ganglion names in `watches:`.** A breach emits a `NOCICEPTION`
  anomaly of severity `ERROR` and raises `ContractViolationError`, as a
  `prohibition` check does (`contracts.py:378-392`), with the message
  `Prohibition breached for <part>, watched by <ganglion>: <reason>`. A fault
  counts as a breach here, with a reason that says what failed: a prohibition
  nobody could check is not held.
- **A part it only observes.** A breach or a fault emits a `NOCICEPTION`
  anomaly of severity `WARNING` and a warning on the logger `s0ma.ganglia`,
  and the call returns normally.

`NOCICEPTION`'s meaning widens from "Live call violating an executable
contract" (`packages/s0ma-core/src/s0ma/types.py:66`) to include a live call
that a ganglion judged wrong.

Anomalies go through `s0ma.anomaly_stream.emit_runtime_anomaly`
(`packages/s0ma-core/src/s0ma/anomaly_stream.py:87-106`), like the contract
decorators' (`contracts.py:429-455`). Each names the part by its registered
name, and its `details` hold `"source": "ganglion"`, the ganglion, whether the
part is watched, breach or fault, and the verdict's `details`. Nothing
subscribes to that channel by default (no package's source calls
`subscribe_runtime_anomalies`), so observed-only findings are also logged.

**When the part raises**, the watchers still run, with the exception in the
signal: the case ADR-016 §2 left to "the watcher decision" (ADR-016:67-75).
Only the verdict counts, since a raise is often how a part honors its
prohibition. The part's exception reaches the caller unless a watched
prohibition was breached; then `ContractViolationError` is raised from it. An
exception outside `Exception`, such as `KeyboardInterrupt`, skips the
watchers, and started generator bodies are closed.

### 5. The off switches

- **`S0MA_DISPATCH_GANGLIA`** stops every call to a ganglion. Like
  `S0MA_VERIFY_CONTRACTS` (`contracts.py:57`), it is read once, at import of
  `s0ma.ganglia`, and is on unless exactly `"0"`.
  `set_ganglion_dispatch(enabled)` and `is_ganglion_dispatch_enabled()` mirror
  `contracts.py:60-72`. The wrapper checks it at each call, as the contract
  wrappers check theirs (`contracts.py:267, 320, 378`); off, it calls the part
  and nothing else.
- **`S0MA_VERIFY_CONTRACTS=0`**, or `set_contract_verification(False)`, keeps
  ganglia running and stops only the raise for watched parts. A watched breach
  then emits its `ERROR` anomaly, is logged as an error, and the call returns.

### 6. How the build wires a part to its watchers

The build writes a wrapper from core, proposed as `s0ma.ganglia.observed_by`,
on each part a `FUNCTION_BOUNDARY` ganglion observes:

```python
@component(...)
@observed_by("settings_audit:watch_settings_reads",
             "settings_guard:guard_settings_writes",
             watching=("settings_guard:guard_settings_writes",))
def read_settings(path: str) -> str:
```

- **Where.** Directly under `@component(...)`, above any decorator the author
  wrote on the `def`, such as `@prohibition`. The authored body follows the
  `@component(...)` lines today
  (`packages/s0ma-dsl/src/s0ma_dsl/codegen/python_emitter.py:1144-1156`), so
  `@component` registers the outermost wrapper, as it does for a contract
  decorator.
- **What it names.** Each observing ganglion as `"<module>:<name>"`, the
  import form `requires:` entries use (spec:1590), sorted; `watching=` marks
  those that also watch the part. Hand-written code may pass the ganglia
  themselves.
- **When it loads them.** On the first call, importing each module itself. A
  built package's `__init__.py` imports nothing
  (`packages/s0ma-mcp/src/s0ma_mcp/_built/__init__.py:1-7`), and
  `bootstrap_imports` orders modules by `uses:` alone
  (`packages/s0ma-core/src/s0ma/bootstrap.py:213`;
  `packages/s0ma-dsl/src/s0ma_dsl/resolver/topological.py:5`), so a watcher
  runs whether or not the application imported its module. Loading them at
  the part's own import could make a cycle, since a ganglion's module may
  import the part (`python_emitter.py:820-831`).
- **What it leaves alone.** A part nothing observes is emitted as today and
  pays nothing. `@component` still returns the entity unmodified, so FR-CORE-1
  holds, and the wrapper is the separate, explicit act INV-CORE-3 allows. It
  comes from core, so emitted code gains no import from the authoring packages
  (INV-9, PRD:219-225). `watches` stays ADR-017 §6's metadata key. No
  `OBSERVES` or `WATCHES` edge is registered, and `get_observers` stays as it
  is (`packages/s0ma-core/src/s0ma/registry.py:1495-1508`).
- **Where `@component` reads the source file.** From the function its
  wrappers wrap, `inspect.getfile(inspect.unwrap(entity))`, in place of
  `inspect.getfile(entity)` (`decorators.py:146-148`). The contract wrappers
  already use `functools.wraps` (`contracts.py:265, 317, 375`) and
  `observed_by` will too, so a wired part, and a part under an authored
  contract decorator today, keeps its own file. FR-CORE-1 still holds, since
  the entity is returned unmodified. A run at commit `9d62fe01` confirmed the
  reason: `inspect.getfile` names the file of the outermost wrapper it is
  given, core's module for a wired part, and the structural verifier compares
  each component's `source_file` with its module
  (`packages/s0ma-core/src/s0ma/verifiers/_checks_m1.py:384-403`, run at
  `verifiers/structural.py:120-126`), so without this ruling it would report a
  mismatch as a `WARNING`. In that run, a part under `@postcondition` recorded
  core's `contracts.py` as its `source_file`, and the verifier reported a
  `source_file mismatch`, a `PHANTOM_LIMB` anomaly of severity `WARNING`.

Not wired:

- **A stub**, a ganglion without a real body in ADR-017 §4's sense
  (ADR-017:123-124). Its shape is not checked.
- **A body the runtime could not call as written**: one that is neither a
  plain `def` nor a generator function with exactly one parameter; an
  `async def`, which the parser accepts as a function today
  (`packages/s0ma-dsl/src/s0ma_dsl/parser/body_extractor.py:180-181`); or one
  whose parameter is annotated as a `list`, `tuple`, `Sequence` or `Iterable`
  type (the outer name of the annotation, read from source), since it would be
  handed one signal.
- **An observed part whose body is a class**, emitted as a factory that
  returns bound methods (`python_emitter.py:1158-1216`), where a wrapper would
  see construction and not use. In this case only, the ganglion stays wired to
  its other parts.

`s0ma check` and `s0ma build` report the last two under one new code,
proposed as `GANGLION_NOT_CALLABLE`, on the ladder of `EMPTY_OBSERVES`: a
warning in `migration` and `dev`, an error in `strict` and `release`
(`packages/s0ma-dsl/src/s0ma_dsl/config.py:654-659`). A `watches:` line on a
ganglion that is not `FUNCTION_BOUNDARY`, or naming a class-bodied nerve, is
reported by ADR-017's `WATCH_TARGET_INVALID`, with a message for each case.

### 7. Running it

- **`async def` parts** get an async wrapper that awaits the part before it
  finishes the watchers. `observed_by` decides whether a part is async from
  the function it finally wraps (`inspect.unwrap`), so an authored contract
  decorator between them does not hide an `async def` part. Watcher bodies are
  plain functions and run on the caller's thread or event loop, so a slow
  watcher slows the call.
- **When two threads make the first call at once**, both load the ganglia,
  and the import system makes that safe.
- **Calls a watcher makes are not watched again.** A context variable
  (`contextvars`) marks the watchers' run; a wired part called in it runs bare.
- **Several watchers on one part** run in the order the wrapper names them, by
  module and then name: generator bodies start in that order before the call
  and finish in that order after it. All of them run, even after a breach, and
  one `ContractViolationError` names every watched breach, one line each.
- **The cost on the call path** is the wrapper, one signal and the watchers'
  own time, only for parts a `FUNCTION_BOUNDARY` ganglion observes.

### 8. What "watched" means in `s0ma check`

A prohibition is watched when a ganglion the build wires names its part in
`watches:`: a `FUNCTION_BOUNDARY` ganglion with a real body of a shape the
runtime can call, which the runtime then calls after every call of the part. A
ganglion that names the part and is not wired leaves it "named only". The test
evidence ADR-017 §4 required is dropped: it stood in for "something runs the
body", and the runtime now does. The contract verifier's two numbers from
ADR-017 §6, `named_by_watcher` and `unbacked_unnamed`, keep their meaning.

### 9. `priors` and `on_anomaly`

They stay sentences that s0ma does not read. The anomaly names the ganglion,
whose registration metadata carries both (`python_emitter.py:1747-1751`).

### 10. The frozen contract

No versioned document moves on this record's account. Emitted Python is not
one of those §1 of the contract lists
(`docs/contracts/0.14.0-schema-and-surface-budget.md:15-24`), and the IR, the
self-context and the build manifest gain nothing, since the wiring comes from
the `scope` and resolved `observes:` the IR already holds. The §3 `body` row
(contract:176) keeps its class and states.

R9 §17.3 lists "A check that runs when the function raises, or a watcher for
prohibitions about side effects" among what R9 does not authorize
(contract:839-843). The revision after R9 that ADR-017's `watches:` line
already needs (ADR-017:12-14) therefore does two more things: it records that
`watches:` needs a `FUNCTION_BOUNDARY` ganglion, and it authorizes what R9
§17.3 left out, a watcher called at each call, including when the function
raises. That revision is the owner's to rule in the implementing pull request,
as R9 was (ADR-016:175-176).

### 11. The specifications

- **The spec**: §4.3 (its first sentence and template), §6, §9, Appendix B,
  and the §4.1.14 sentence that core's verifiers "neither count nor run" the
  line (spec:1008), stale since ADR-016, change with the language change that
  carries this record and ADR-017, as does the §4.1.14 example, whose body
  returns its signal.
- **The core specification**, cut at each release (`docs/RELEASING.md:12`),
  gains a section on dispatch at its next cut, and INV-CORE-3 a clause naming
  `observed_by` as opt-in instrumentation.
- **The PRD** does not change. FR-STUDI0-4 bars a "watcher, daemon, or push
  channel" in core "for visualization" (PRD:563-565); dispatch serves no view.

## What this changes in ADR-017

The owner's merge of this record accepts these changes. ADR-017's rulings
keep their text; only its status line changes, to record its acceptance and
point here.

- **§1**: `watches:` is accepted only on a `FUNCTION_BOUNDARY` ganglion, and
  each entry must name a nerve whose body is a function.
- **§3**: `WATCH_TARGET_INVALID` covers those two cases as well.
- **§4**: "watched" drops the test evidence (ADR-017:120-127), and its
  statements that nothing runs a ganglion (ADR-017:32-36, 137-143, 271) no
  longer hold for `FUNCTION_BOUNDARY` ganglia.
- **The first item of its "What this ADR does not decide"**, runtime dispatch
  (ADR-017:291-293), is decided here.
- **§6** does not change.

ADR-016's rulings do not change: the `prohibition` decorator still runs after
a return and never after a raise, and its `backed` count keeps its meaning. Of
the items ADR-016 left open, this record takes up the second, "A watcher for
prohibitions about side effects, and a check that runs when the function
raises" (ADR-016:329-330), through a ganglion. The rest stay open.

## Context

ADR-016's `prohibition` check sees a result and arguments, and only when the
function returns. ADR-017 had to define "watched" as "a watcher exists in code
and a test runs it", because s0ma never calls a ganglion. So a prohibition
about a side effect, or one breached while raising, has nothing that checks it
as the part runs. ADR-017 is not in code yet (the parser, the emitter and core
have no `watches` field, and `config.py` has no `WATCH_TARGET_INVALID`), so
the two records are implemented by one language change.

## Rationale

**The scope already says when.** §6 gives `FUNCTION_BOUNDARY` one nerve to
judge, "Single nerve: latency, contracts, errors." (spec:3128), so "at each
call" adds no line to the language. A prohibition holds "however it is
called" (spec:965), so its watcher must see every call.

**One call keeps nothing.** A batch needs answers to §9's questions on
correlation, redaction, retention, sampling and backpressure (spec:3325); one
call needs none. Principle 1 asks that evaluator signals be "queryable at
runtime" (spec:244). Under this record a finding reaches the anomaly stream's
subscribers and the log, and keeping signals so they can be queried waits for
the batch record.

**A generator for the baseline.** A side effect shows only as a difference
between before and after, and a generator holds the baseline in its own frame
for one call. ADR-016 §2 said a check on a raise would need the exception as
input and a second calling shape (ADR-016:71-75). A signal carries the result
or the exception, so one shape covers both.

**Raise only where the author asked.** `watches:` says this ganglion holds the
part's prohibition, so its breach fails the call, as a `prohibition` check's
does. A ganglion that only observes has claimed nothing, so it reports. A
fault fails a watched call too; otherwise a crashed watcher would leave the
prohibition looking held.

## Consequences

- **The language.** The parser and semantic checks gain the `watches:` scope
  condition, the class-bodied case of `WATCH_TARGET_INVALID`, and
  `GANGLION_NOT_CALLABLE`, with the three edits `config.py` names for a new
  code (`config.py:1096-1100`): a severity row, a description, and a row in
  `packages/s0ma-dsl/docs/spec_traceability.md`.
- **The emitter.** `_emit_nerve` (`python_emitter.py:1102-1125`) gains the
  wrapper and its import, from the project's observations inverted part by
  part. A module's emitted code then depends on which ganglia, in any module,
  observe its parts. Its build cache key holds the s0ma-lang-dsl version, the
  module's source, its embedded files and a load-order key, and nothing from
  another module (`packages/s0ma-dsl/src/s0ma_dsl/cache.py:573-605`,
  `cli/main.py:1844-1850`); it gains the wiring of the module's parts.
- **Core** gains `s0ma.ganglia` (`Signal`, `EvaluationResult`, `observed_by`,
  the switch and its two functions) and its tests. `@component` reads
  `source_file` through `inspect.unwrap` (§6), and the comment on
  `NOCICEPTION` (`types.py:66`) widens (§4).
- **The three committed builds** are rebuilt with `--no-cache` and expected to
  match byte for byte: their ten `.s0ma` sources declare no ganglion. Not run.
- **The documentation loop** runs for the spec, the diagnostics reference, the
  quick reference's example, and the ganglion page, which says a ganglion
  "runs alongside the system" (`docs/learn/ganglion.md:23`).
- **The MCP surface** moves only if a description is changed to name
  dispatch; none does (`packages/s0ma-mcp/tests/snapshots/mcp_surface.json`).
- **No migration.** `s0ma migrate grammar` writes nothing, and no source must
  change to build in `migration` or `dev`. Two kinds of source do behave
  differently. A `FUNCTION_BOUNDARY` ganglion that is not a stub and that the
  runtime could not call as written (§6) meets `GANGLION_NOT_CALLABLE` at
  check time, an error in `strict` and `release`: here the quick reference's
  `lending_watch`, whose parameter is a `list`, and a test fixture whose body
  takes no parameter
  (`packages/s0ma-dsl/tests/test_expected_exceptions_and_deferred.py:160-173`).
  A wired ganglion whose body returns its signal still faults at each call of
  its part, logged as a warning while the call goes on: here the §4.1.14
  example and a test fixture
  (`packages/s0ma-dsl/tests/test_metadata_field.py:187-200`). Each changes
  with the implementation.

## What this ADR does not decide

- How `SUBSYSTEM` and `SYSTEM` ganglia are called: batch signals, and their
  retention, redaction and sampling.
- A watcher that stops a call before it runs.
- Watching a part whose body is a class, and `async def` watcher bodies.
- Registering observer edges in core's registry.
- An error for an unwatched prohibition, which stays as ADR-017 left it.
- How the contract decorators themselves handle `async def`.
- What a watcher sees of a part that returns a generator or callables: the
  call that returns them, not their later use.
- Whether `s0ma score` should refuse a pinned gate while dispatch is off, as
  it does while `S0MA_VERIFY_CONTRACTS=0`
  (`packages/s0ma-dsl/src/s0ma_dsl/cli/score.py:1271-1278`).
- The release that carries the change, and the spec's next number.

## Alternatives considered

1. **Dispatch inside `@component`.** Rejected: FR-CORE-1 and INV-CORE-3 rule
   it out, and every registered part would pay.
2. **Only ganglia that watch, whatever their scope.** Rejected: a `SUBSYSTEM`
   or `SYSTEM` body is written for many calls, and a `FUNCTION_BOUNDARY`
   ganglion that only observes would never run.
3. **Every scope now, with batches.** Rejected for now: it needs answers to
   §9's batch questions, and a batch has no single call to fail.
4. **After the call only.** Rejected: a side-effect watcher has no baseline.
5. **Report only, never raise.** Rejected: a watched prohibition would rest
   on a log line, while a `prohibition` check on the same part raises.
6. **Raise on every breach, watched or observed.** Rejected: an observer has
   claimed nothing, and its findings would fail calls nobody put under it.
7. **One switch for both.** Rejected: an operator may stop dispatch for its
   cost while contracts stay on, and an author may want reports without raises.
8. **Edges in the registry, looked up on each call.** ADR-017 named a
   `WATCHES` relation kind as the better fit once the runtime dispatches
   (ADR-017:323-330). Not taken: an edge exists only once its ganglion's module
   is imported, so a watcher whose module was never imported would be skipped
   without a word, and each lookup copies and scans the whole edge list
   (`registry.py:1414-1423`) on every call.
9. **Ganglia subscribed to the anomaly stream.** Rejected: it carries
   anomalies, a breached contract check or a physical reading past its bound
   (`anomaly_stream.py:9-17`), not calls.
10. **A background thread or queue.** Rejected: it cannot raise to the caller,
    and a watched breach must.
11. **Keep ADR-017's test requirement for "watched".** Rejected: it stood in
    for a run the runtime now makes, and would leave a watcher that runs at
    every call "named only" for want of a test.

## Amendment (2026-12-08, the owner's ruling on a pinned gate while dispatch is off)

`s0ma score` refuses to compute a pinned gate while `S0MA_DISPATCH_GANGLIA`
is exactly `"0"`. When the caller pins a gate mode, the command prints a
refusal to stderr and exits with the usage error, the same exit it gives
while `S0MA_VERIFY_CONTRACTS=0`. Report-only scoring, with no pinned gate
mode, is not refused. The rule does not look at whether the project declares
any ganglion. When both variables are `"0"`, the verification refusal is the
one printed.

The reason is that the release that adds §5's switch would otherwise add a
way to stop every watcher while the gate still passes: a project could turn
dispatch off and still produce passing gate evidence. The rule mirrors the
one `s0ma score` already applies to contract verification.

The dispatch switch is read once, at import of `s0ma.ganglia`, from
`S0MA_DISPATCH_GANGLIA`, and `set_ganglion_dispatch(False)` changes the same
state at run time. The refusal reads the environment variable only, as the
verification rule does, so a call to `set_ganglion_dispatch(False)` in code
is not seen by `s0ma score` and is not covered by this rule.

This settles the item of "What this ADR does not decide" that asks whether
`s0ma score` should refuse a pinned gate while dispatch is off. That item's
text above is left as it was written. The owner's merge of the pull request
that carries this amendment ratifies it.
