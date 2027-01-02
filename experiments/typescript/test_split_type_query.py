"""Black-box checks of a class type query beside its constructor in split mode."""

import json

import pytest
from test_installed import JSON, NODE, s0ma, tree
from test_migrate_type_deps import LIB, migrate, project  # noqa: F401
from test_split_incremental import MODE, mixed  # noqa: F401

QUERY = f"""import type {{ Ledger as Book }} from "{LIB}";

export function total(book: typeof Book, quantity: number): number {{
  return book.cents * quantity;
}}
"""
CONSTRUCTOR = f"""import {{ Ledger }} from "{LIB}";

export function balance(amount: number): number {{
  return new Ledger(amount).amount;
}}
"""
IMPLEMENTATION = b"""export class Ledger {
  static cents = 250;
  constructor(amount) {
    this.amount = amount;
  }
}
"""
DECLARATION = b"""export declare class Ledger {
  static readonly cents: number;
  readonly amount: number;
  constructor(amount: number);
}
"""


@pytest.fixture
def ledger(mixed):  # noqa: F811
    package = mixed / "node_modules" / LIB
    with (package / "index.js").open("ab") as file:
        file.write(IMPLEMENTATION)
    with (package / "index.d.ts").open("ab") as file:
        file.write(DECLARATION)
    (mixed / "src/app.ts").write_bytes(QUERY.encode())
    (mixed / "src/tax.ts").write_bytes(CONSTRUCTOR.encode())
    return mixed


def test_type_query_migrates_while_constructor_is_deferred(tmp_path, ledger):
    before, out = tree(ledger), tmp_path / "out"
    plan = json.loads(migrate(ledger, out, MODE))
    assert (plan["applied"], plan["blockers"]) == (True, [])
    assert plan["declarations_match"] is True
    assert [item["path"] for item in plan["files"]] == ["src/app.ts"]
    assert [item["path"] for item in plan["deferred"]] == ["src/tax.ts"]
    assert any("Only type imports" in r for r in plan["deferred"][0]["reasons"])
    assert "(runtime)" in plan["dependency_blockers"][0]
    assert plan["npm"]["packages"][LIB]["role"] == "declarations"

    s0ma(out, "verify", ".")
    s0ma(out, "verify-host", *NODE, *JSON)
    assert tree(ledger) == before
    assert not list(out.rglob("*.node"))
    # The package writes this marker when it is evaluated.
    assert not (tmp_path / "ran").exists()


def test_constructor_alone_is_refused_without_side_effects(tmp_path, ledger):
    (ledger / "src/app.ts").write_bytes(
        CONSTRUCTOR.replace("balance", "opening").encode()
    )
    before = tree(tmp_path)
    migrate(ledger, tmp_path / "out", MODE, fails=True)
    assert tree(tmp_path) == before
