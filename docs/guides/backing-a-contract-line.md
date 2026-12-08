# Backing a contract line with a check

A nerve's contract is written as sentences. s0ma keeps them, shows them, and checks that each line is there, but it does not read what they say. A sentence stays a sentence until a check written in Python backs it. This page shows how to back one, using the `forbids` line of the project that `s0ma new project shop --template service` makes, and how to read what the contract verifier reports afterwards.

## Contents

- [The four lines](#the-four-lines)
- [Two steps, and why there are two](#two-steps-and-why-there-are-two)
- [A worked example](#a-worked-example)
- [Reading the result](#reading-the-result)
- [What a check cannot do yet](#what-a-check-cannot-do-yet)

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
- `prohibitions` counts the `forbids` lines: `declared`, `backed`, `unbacked`, and `unbacked_components`, the names of the parts with at least one prohibition no check backs. A part's checks count against its prohibitions by number, whichever sentence each was written for, and never above the number declared. Two more numbers count watchers: `named_by_watcher`, the prohibitions of parts that some registered component names in its `watches` metadata, and `unbacked_unnamed`, the prohibitions neither backed nor named. A watcher never adds to `backed`.

When at least one prohibition is declared, the block is also shown as one `Prohibitions:` line, once in each rendering: the verifier result's `describe()` and `explain_for_llm()`, and the `describe()` and `explain_for_llm()` of the full report that `s0ma.verify()` returns. In the report's `explain_for_llm()`, a passing contract verifier gets the line beside its one-line entry. When a watcher names any part, the line goes on with those two numbers, as in `; 1 named by a watcher, 0 neither backed nor named`. A project with no declared prohibition shows no such line.

## What a check cannot do yet

- **It sees only the result and the arguments.** A prohibition about a side effect, such as a file written, a request sent or a row deleted, cannot be backed this way unless the result or the arguments show it. The scaffold's other prohibition is one of these: `handle_order_request` must never let a `ValueError` reach its caller, and a check that runs only on a returned value cannot see a raise.
- **It does not run when the function raises.** The check runs on the value the function returns. An exception leaves the call before the check is reached.
- **An unbacked prohibition is a number.** It raises no warning, no anomaly, and no gate. The count is there so a reader can see how many prohibitions nothing checks.
- **Checks can be switched off.** `S0MA_VERIFY_CONTRACTS=0`, or `set_contract_verification(False)`, stops the decorators' checks from running. The verifier still counts what is registered.

The decision behind the prohibition check is [ADR-016](../adr/ADR-016-prohibition-validators.md).
