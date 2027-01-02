"""Planned behavior: module-local helpers and declared exceptions."""

import json

import pytest
from probe import build
from run import execute
from test_experiment import fixture
from test_installed import change, s0ma
from test_strict import CATALOG, strict
from test_strict import build as build_project

HELPER = """
helper line_total :: DOMAIN
    intent: "Multiply a unit price by a quantity."
    ---
    function line_total(unit: number, quantity: number): number {
      return unit * quantity;
    }
"""

HELPER_IMPORT = """
example helper_import
    intent: "Try to import a module-local helper."
    demonstrates: [nerve::price_of]
    runs_in: standalone
    ---
    import { line_total } from "./catalog_domain.mjs";
    console.log(line_total(250, 3));
"""

EXCEPTION = """
cell QuantityError :: DOMAIN
    kind: EXCEPTION
    visibility: PUBLIC
    intent: "Reject a quantity below one."
    schema: "message: string"
    invariants: none
    covered_by: none
    ---
    class QuantityError extends Error {}

example quantity_rejected
    intent: "Catch the declared exception."
    demonstrates: [nerve::price_of]
    runs_in: standalone
    ---
    import { price_of, QuantityError } from "./catalog_domain.mjs";
    try {
      price_of({ sku: "a", name: "A", unit_price_cents: 250 }, 0);
      throw Error("expected rejection");
    } catch (error) {
      if (!(error instanceof QuantityError)) throw error;
    }
    console.log("quantity rejected");
"""


def append(path, text):
    with path.open("a", encoding="utf-8") as f:
        f.write(text)


def add_exception(root):
    source = root / CATALOG
    change(
        source,
        "exports: [Product, price_of]",
        "exports: [Product, price_of, QuantityError]",
    )
    change(source, "    raises: none", "    raises: [QuantityError]")
    # The undeclared RangeError must not produce an edge.
    change(
        source,
        'throw new RangeError("quantity must be at least 1");',
        'throw new QuantityError("quantity must be at least 1");\n'
        '      if (!Number.isInteger(quantity)) throw new RangeError("not whole");',
    )
    append(source, EXCEPTION)
    return source


def test_local_helper_is_callable_but_not_registered(tmp_path):
    root, dest = fixture(tmp_path), tmp_path / "built"
    change(
        root / CATALOG,
        "return product.unit_price_cents * quantity;",
        "return line_total(product.unit_price_cents, quantity);",
    )
    append(root / CATALOG, HELPER)
    build(root, dest)
    report = execute("verify-host", dest, "node")
    assert report["registrations"]
    assert "line_total" not in json.dumps(report["registrations"])
    example = execute("example", dest, "node", example="app_map::place_order")
    assert example["stdout"].strip() == "750"


def test_local_helper_name_must_match(tmp_path):
    root = strict(tmp_path, "shop")
    append(root / CATALOG, HELPER)
    s0ma(root, "check")
    change(root / CATALOG, "function line_total(", "function other_total(")
    assert "line_total" in s0ma(root, "check", fails=True)


def test_local_helper_cannot_be_imported(tmp_path):
    root = strict(tmp_path, "shop")
    append(root / CATALOG, HELPER)
    s0ma(root, "check")
    append(root / CATALOG, HELPER_IMPORT)
    assert "line_total" in s0ma(root, "check", fails=True)


def test_declared_exception_is_thrown_and_linked(tmp_path):
    root = strict(tmp_path, "shop")
    add_exception(root)
    s0ma(root, "check")
    build_project(root)
    output = s0ma(root, "examples", "run", "src", "quantity_rejected", "--node", "node")
    assert "quantity rejected" in output
    graph = json.loads(s0ma(root, "graph", ".", "--detail", "full", "--format", "json"))
    edges = [edge for edge in graph["edges"]["derived"] if "RAISES" in edge.values()]
    assert len(edges) == 1
    ends = [str(value) for value in edges[0].values()]
    assert any(value.endswith("price_of") for value in ends)
    assert any(value.endswith("QuantityError") for value in ends)


@pytest.mark.parametrize(
    ("old", "new", "named"),
    [
        ("raises: [QuantityError]", "raises: [MissingError]", "MissingError"),
        ("raises: [QuantityError]", "raises: [Product]", "Product"),
        ("class QuantityError extends", "class OtherError extends", "QuantityError"),
        ("class QuantityError extends Error", "class QuantityError", "TS2554"),
        (
            "class QuantityError extends Error {}",
            "class QuantityError extends Error { code=2; }",
            "QuantityError",
        ),
    ],
    ids=[
        "undeclared",
        "not-an-exception",
        "name-mismatch",
        "not-an-error",
        "extra-member",
    ],
)
def test_invalid_exception_is_rejected(tmp_path, old, new, named):
    root = strict(tmp_path, "shop")
    source = add_exception(root)
    s0ma(root, "check")
    change(source, old, new)
    assert named in s0ma(root, "check", fails=True)
