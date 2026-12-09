# Backing a contract line with a check

A nerve's contract is written as sentences. s0ma keeps them, shows them, and checks that each line is there, but it does not read what they say. A sentence stays a sentence until a check written in Python backs it. This page shows how to back one, using the `forbids` line of the project that `s0ma new project shop --template service` makes, and how to read what the contract verifier reports afterwards. It then shows how a ganglion watches a prohibition a check cannot see, such as one about a side effect.

## Contents

- [The four lines](#the-four-lines)
- [Two steps, and why there are two](#two-steps-and-why-there-are-two)
- [A worked example](#a-worked-example)
- [Reading the result](#reading-the-result)
- [What a check cannot do yet](#what-a-check-cannot-do-yet)
- [Watching a prohibition with a ganglion](#watching-a-prohibition-with-a-ganglion)
- [What else a watcher does](#what-else-a-watcher-does)
- [Reading the watcher count](#reading-the-watcher-count)

## The four lines

| Line | Written on | Decorator | Registration |
|---|---|---|---|
| `expects` | a nerve | `@precondition` | `register_precondition` |
| `guarantees` | a nerve | `@postcondition` | `register_postcondition` |
| `invariants` | a cell | `@invariant` | `register_invariant` |
| `forbids` | a nerve or a ganglion | `@prohibition` | `register_prohibition` |

All of them live in `s0ma.verifiers.contracts`. `@precondition` runs its check before the call, and `@postcondition` and `@prohibition` run theirs after it. `@invariant` records its check on the class, and s0ma does not call it.

## Two steps, and why there are two

Backing a line takes two steps, both written in the nerve's body:

1. **The decorator makes the check run.** Put it on the `def` inside the body. When the check returns false, the call raises `ContractViolationError`.
2. **The `register_*` call makes the verifier count it.** The contract verifier reads only the contract registry. A decorator keeps its entry on the function and does not write to the registry, so a check that is only decorated runs but is never counted, and a check that is only registered is counted but never runs.

The registry key is the component's registered name, which is the bare declaration name: `price_of`, not `catalog_domain.price_of`. A check registered under the module-qualified name counts for nothing.

The registration must come after the `def`. A statement placed before the `def` is refused by the check with `PARSE_ERROR`.

## A worked example

Make the project and look at the line to back:

```bash
s0ma new project shop --template service
cd shop
grep -n "forbids" src/catalog/catalog_domain.s0ma
```

```text
33:    forbids: "Never price a quantity below 1; price_of raises ValueError instead."
```

Save this as `count.py` in the project folder. It imports the build and runs the contract verifier in the same process, which matters: a registration exists only in a process that has imported the build.

```python
from s0ma import get_registry
from s0ma.bootstrap import bootstrap_imports
from s0ma.verifiers import verify_contracts

bootstrap_imports("build")
result = verify_contracts(get_registry(persist=False))
print(result.details["prohibitions"])
print(result.describe())
```

Before any change, `python count.py` prints:

```text
{'declared': 2, 'backed': 0, 'unbacked': 2, 'unbacked_components': ['handle_order_request', 'price_of'], 'named_by_watcher': 0, 'unbacked_unnamed': 2}
[PASSED] Contract Verifier (CONTRACT)
  Components checked: 81, Checks performed: 81, Duration: 0.0ms
  Errors: 0, Warnings: 0, Info: 0
  Prohibitions: 2 declared, 0 backed by a check, 2 not checked (handle_order_request, price_of)
```

The project declares two prohibitions, one on `price_of` and one on `handle_order_request`, and nothing checks either. The component count includes s0ma's own parts.

Now back the one on `price_of`. In `src/catalog/catalog_domain.s0ma`, the module header names the two things the body uses:

```s0ma
    requires: [dataclasses:dataclass, s0ma.verifiers.contracts:prohibition, s0ma.verifiers.contracts:get_contract_registry]
```

and the body of `nerve price_of`, from its `---` to the end of the file, becomes:

```s0ma
    ---
    @prohibition(
        lambda result, product, quantity: quantity >= 1,
        "Never price a quantity below 1.",
        pass_args=True,
    )
    def price_of(product: Product, quantity: int) -> int:
        """Return the line price (cents) for *quantity* units of *product*."""
        if quantity < 1:
            raise ValueError("quantity must be at least 1")
        return product.unit_price_cents * quantity

    for _entry in price_of.__contract_prohibitions__:
        get_contract_registry().register_prohibition("price_of", _entry.description, _entry.validator)
```

`pass_args=True` hands the check the call's arguments after the result, so it can look at `quantity`. The loop copies the decorator's entry into the registry under the bare name. Then:

```bash
s0ma check --mode release
s0ma build
python count.py
```

```text
{'declared': 2, 'backed': 1, 'unbacked': 1, 'unbacked_components': ['handle_order_request'], 'named_by_watcher': 0, 'unbacked_unnamed': 1}
[PASSED] Contract Verifier (CONTRACT)
  Components checked: 81, Checks performed: 81, Duration: 0.1ms
  Errors: 0, Warnings: 0, Info: 0
  Prohibitions: 2 declared, 1 backed by a check, 1 not checked (handle_order_request)
```

`s0ma check` reports no errors, and the project's own tests still pass with `s0ma test`.

To see the check at work, save this as `call.py`:

```python
from s0ma.bootstrap import bootstrap_imports

catalog = bootstrap_imports("build")["catalog_domain"]
widget = catalog.Product(sku="W1", name="Widget", unit_price_cents=250)
print(catalog.price_of(widget, 3))
print(catalog.price_of(widget, 0))
```

As written, `python call.py` prints `750`, and then the second call ends in the body's own guard:

```text
ValueError: quantity must be at least 1
```

The check did not run, because the function raised first. Now delete the guard's two lines, the `if quantity < 1:` and the `raise` under it, as a careless edit might, and run `s0ma build` and `python call.py` again. The second call now returns 0 instead of raising, and the check catches it:

```text
s0ma.exceptions.ContractViolationError: Prohibition breached for price_of: Never price a quantity below 1.
```

## Reading the result

The contract verifier keeps two separate tallies in its result's `details`:

- `contract_coverage` counts the `expects`, `guarantees` and `invariants` lines against the checks registered for them. Prohibition checks never enter it, so backing a `forbids` line does not move it.
- `prohibitions` counts the `forbids` lines: `declared`, `backed`, `unbacked`, and `unbacked_components`, the names of the parts with at least one prohibition no check backs. A part's checks count against its prohibitions by number, whichever sentence each was written for, and never above the number declared. Two more numbers count watchers, by the same rule: `named_by_watcher` counts each registered component that names a part in its `watches` metadata for one of that part's prohibitions, never above the number declared, and `unbacked_unnamed` is what is left after the larger of the backed and the named, since s0ma cannot tell which sentence a check or a watcher holds. A part written in `.s0ma` has at most one prohibition, so a watcher that names a part whose `forbids:` holds a sentence counts that one as named. A watcher never adds to `backed`.

When at least one prohibition is declared, the block is also shown as one `Prohibitions:` line, once in each rendering: the verifier result's `describe()` and `explain_for_llm()`, and the `describe()` and `explain_for_llm()` of the full report that `s0ma.verify()` returns. In the report's `explain_for_llm()`, a passing contract verifier gets the line beside its one-line entry. When a watcher names any part, the line goes on with those two numbers, as in `; 1 named by a watcher, 0 neither backed nor named`. A project with no declared prohibition shows no such line.

## What a check cannot do yet

- **It sees only the result and the arguments.** A prohibition about a side effect, such as a file written, a request sent or a row deleted, cannot be backed this way unless the result or the arguments show it. The scaffold's other prohibition is one of these: `handle_order_request` must never let a `ValueError` reach its caller, and a check that runs only on a returned value cannot see a raise. A ganglion can watch both kinds; see [Watching a prohibition with a ganglion](#watching-a-prohibition-with-a-ganglion).
- **It does not run when the function raises.** The check runs on the value the function returns. An exception leaves the call before the check is reached. A ganglion's watcher still runs then.
- **An unbacked prohibition is a number.** It raises no warning, no anomaly, and no gate. The count is there so a reader can see how many prohibitions nothing checks.
- **Checks can be switched off.** `S0MA_VERIFY_CONTRACTS=0`, or `set_contract_verification(False)`, stops the decorators' checks from running. The verifier still counts what is registered.

The decision behind the prohibition check is [ADR-016](../adr/ADR-016-prohibition-validators.md).

## Watching a prohibition with a ganglion

A ganglion is a declared watcher. One whose `scope:` is `FUNCTION_BOUNDARY` is called at each call of each part it observes, with that one call. When it also names the part in a `watches:` line, it holds that part's `forbids:` line: a breach fails the call, as a `prohibition` check's does. Because it can run before the call as well as after, it can take a baseline, and that is how it catches a side effect that neither the result nor the arguments show.

Add a stock table to the same project. Save this as `src/stock/stock_domain.s0ma`:

```s0ma
module stock_domain
    layer: DOMAIN
    version: 0.1.0
    intent: "Stock domain: how many units of each SKU are on hand, and taking some out."
    requires: [s0ma.ganglia:EvaluationResult]
    exports: [reserve]

    uses: none
    soft_requires: none
    runtime_only_requires: none
    deferred_requires: none
    exports_helpers: none
nerve reserve :: DOMAIN
    kind: FUNCTION
    visibility: PUBLIC
    intent: "Take a quantity of one SKU out of a stock table and return what is left of it."
    expects: "A stock table of SKU to count, a SKU in it, and a positive quantity no larger than its count."
    guarantees: "Lowers that SKU's count by the quantity and returns the new count."
    forbids: "Never changes the count of any SKU other than the one it reserves."
    evaluates_at: FUNCTION_BOUNDARY
    provides: none
    returns: none
    raises: none
    interface: none
    latency_ms: none
    depends_on: none
    internal: none
    expected_exceptions: none
    consumes_via_dict: none
    declares_attributes: none
    covered_by: none
    ---
    def reserve(stock: dict[str, int], sku: str, quantity: int) -> int:
        """Take *quantity* units of *sku* out of *stock* and return what is left."""
        stock[sku] -= quantity
        return stock[sku]

ganglion guard_other_skus :: DOMAIN
    visibility: INTERNAL
    intent: "Checks that a reservation leaves every other SKU's count as it found it."
    observes: [reserve]
    watches: [reserve]
    scope: FUNCTION_BOUNDARY
    priors: "A reservation touches one SKU."
    on_anomaly: "Fails the call and names the change."
    forbids: none
    depends_on: none
    covered_by: none
    ---
    def guard_other_skus(signal):
        stock, sku = signal.args[0], signal.args[1]
        before = {key: count for key, count in stock.items() if key != sku}
        signal = yield
        after = {key: count for key, count in stock.items() if key != sku}
        if after != before:
            return EvaluationResult(False, "another SKU's count changed")
        return None
```

A `prohibition` check cannot hold this line. It runs after the call and sees the stock table only as it is then, with nothing to compare it with.

`observes:` gives the ganglion its signal from `reserve`, and `watches:` says the ganglion holds `reserve`'s prohibition. Each `watches:` entry must be a nerve the ganglion observes, with a `forbids:` sentence and a function for its body, and the line is accepted only on a `FUNCTION_BOUNDARY` ganglion. `reserve`, `stock_domain.reserve` and `stock_domain::reserve` all name the same part.

The body is a generator, and that is what takes the baseline. Before each call of `reserve`, s0ma starts it with an opening signal, which holds the part's name, its arguments and the start time, and runs it to its `yield`. There it copies every count but the one being reserved. After the call, s0ma sends it the finished signal, which also holds the result or the exception, and the body compares. What it returns is its verdict: an `EvaluationResult`, `True`, `False`, or `None`, which reads as held. A body with no baseline to take is a plain `def` of one parameter, called once, after the call, with the finished signal.

This body reads `stock` and `sku` by position, from `signal.args`. Arguments passed by keyword arrive in `signal.kwargs` instead. A body that looks only in `signal.args` raises on a keyword call such as `reserve(stock=stock, sku="W1", quantity=2)`, and on a watched part that fault fails the call. A watcher for a part called both ways reads each argument from whichever of the two holds it.

Check and build:

```bash
s0ma check
s0ma build
```

`s0ma check` reports no errors and ends with a count of the project's prohibitions:

```text
Ganglion watchers: 1 watched, 0 named only, 2 unwatched, of 3 prohibitions. A prohibition check registered in code is not counted here.
```

The build writes `@observed_by(...)` from `s0ma.ganglia` on `reserve`. That wrapper is what calls the ganglion. Save this as `reserve.py`:

```python
from s0ma.bootstrap import bootstrap_imports

stock_domain = bootstrap_imports("build")["stock_domain"]
stock = {"W1": 5, "W2": 0}
print(stock_domain.reserve(stock, "W1", 2))
print(stock)
```

`python reserve.py` prints:

```text
3
{'W1': 3, 'W2': 0}
```

The call kept the prohibition, so it returns as written. Now add a tidy-up to the body, as a careless edit might, that drops every SKU that is out of stock. The top of the body becomes:

```s0ma
        """Take *quantity* units of *sku* out of *stock* and return what is left."""
        for empty in [key for key, count in stock.items() if count == 0]:
            del stock[empty]
        stock[sku] -= quantity
```

Run `s0ma build` and `python reserve.py` again. The result and the arguments look fine, but `W2` has gone from the table, and the ganglion's baseline shows it:

```text
s0ma.exceptions.ContractViolationError: Prohibition breached for reserve, watched by stock_domain:guard_other_skus: another SKU's count changed
```

The tidy-up still ran. A watcher cannot stop a call before it runs; it fails the call after.

## What else a watcher does

- **When the part raises**, its watchers still run, with the exception in `signal.exception`. Only the verdict counts. The part's own exception reaches the caller, unless a watched prohibition was breached; then `ContractViolationError` is raised from it.
- **A ganglion that only observes a part**, and does not name it in `watches:`, reports a breach and lets the call return. The breach is a `NOCICEPTION` anomaly of severity `WARNING` and a warning on the logger `s0ma.ganglia`. A watched breach is a `NOCICEPTION` anomaly of severity `ERROR`, and it raises.
- **A body that raises or returns something that is not a verdict** is a fault. For a watched part, a fault fails the call like a breach: a prohibition nobody could check is not held. For a part the ganglion only observes, a fault is reported as a warning too, and the call returns.
- **A body s0ma cannot call once per call is not wired.** That is an `async def`, a body without exactly one parameter, or one whose parameter is annotated as a `list`, `tuple`, `Sequence` or `Iterable`, since it would be handed one signal. An observed part whose body is a class is not wired either. `s0ma check` and `s0ma build` report each as `GANGLION_NOT_CALLABLE`: a warning in `migration` and `dev`, an error in `strict` and `release`. A stub, a ganglion whose body is `pending(...)` or that carries a `deferred:` line, is not wired and not reported.
- **`SUBSYSTEM` and `SYSTEM` ganglia are not called.** Their bodies are written for a batch of calls, and s0ma does not hand them one yet. A `watches:` line on one is reported as `WATCH_TARGET_INVALID`.
- **Dispatch can be switched off.** `S0MA_DISPATCH_GANGLIA=0` stops every call to a ganglion. It is read once, when `s0ma.ganglia` is imported, and `set_ganglion_dispatch(False)` does the same at run time. With it, the edited `reserve` runs bare, and `S0MA_DISPATCH_GANGLIA=0 python reserve.py` prints:

  ```text
  3
  {'W1': 3}
  ```

  `S0MA_VERIFY_CONTRACTS=0` is a different switch. Ganglia keep running and only the raise stops: a watched breach is still reported and logged as an error, and the call returns.

  `s0ma score` refuses to compute a pinned gate while `S0MA_DISPATCH_GANGLIA=0` is set, as it does while `S0MA_VERIFY_CONTRACTS=0` is: a run with every watcher off is not gate evidence.

## Reading the watcher count

`s0ma check` prints the count line after its diagnostics whenever the project holds a `forbids:` sentence. Each prohibition is in one of three states:

- **watched**: a ganglion the build wires to the part names it in `watches:`;
- **named only**: ganglia name it, and the build wires none of them, as when the body is one `GANGLION_NOT_CALLABLE` reports;
- **unwatched**: no ganglion names it.

`s0ma check --report-unwatched` lists every prohibition with its state, the ganglia that watch it, and its file and line. With `--format json` the same list is the `ganglion_watchers` block of the report. Neither changes the exit code, in any mode.

The count sees ganglion watchers only. A `prohibition` check is registered in code at run time, where `s0ma check` cannot see it, so a prohibition held that way still reads as unwatched there. That is why `price_of` counts as unwatched above even after you back it as the worked example does. Unwatched in this count does not mean nothing holds the line. The contract verifier counts the other way: its `backed` number counts registered checks, its `named_by_watcher` number counts, for each part a registered ganglion names in `watches:`, one prohibition per ganglion that names it, never above the part's declared prohibitions, and a watcher never adds to `backed`.

The decisions behind the watcher are [ADR-017](../adr/ADR-017-a-ganglion-watches-a-prohibition.md) and [ADR-018](../adr/ADR-018-the-runtime-calls-a-ganglion.md).
