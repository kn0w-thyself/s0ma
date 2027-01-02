"""Compare loaded registries across runtimes, each in a fresh child process."""

import json
import sys

import pytest
from probe import build
from test_experiment import CATALOG, CLI, RETURN, change, fixture, read, run

PRICE = "catalog_domain::price_of"
PRODUCT = "catalog_domain::Product"
# Unit price, quantity and expected total, shared by both runtimes.
CASES = [(250, 1, 250), (250, 3, 750), (199, 4, 796)]

PYTHON_CHILD = """
import json
import sys

from s0ma import get_registry
from s0ma.bootstrap import bootstrap_imports

build, names, cases = sys.argv[1], json.loads(sys.argv[2]), json.loads(sys.argv[3])
modules = bootstrap_imports(build)
assert set(modules) == set(names)
snapshot = get_registry().snapshot()


def scalar(value):
    value = getattr(value, "name", value)
    return None if value is None else str(value).upper()


records = {}
for spec in snapshot.components.values():
    if spec.is_framework:
        continue
    module, name = spec.module_path, spec.name
    key = f"{module}::{name}"
    assert key not in records, key
    value = getattr(modules[module], name)
    kind = getattr(spec, "kind", None) or getattr(spec, "declaration_type", None)
    records[key] = {
        "kind": scalar(kind),
        "layer": scalar(getattr(spec, "layer", None)),
        "is_class": isinstance(value, type),
        "callable": callable(value),
    }

catalog = modules["catalog_domain"]
prices = [
    catalog.price_of(
        catalog.Product(sku="W1", name="Widget", unit_price_cents=unit), quantity
    )
    for unit, quantity, _ in cases
]
print(json.dumps({"keys": list(snapshot.components), "records": records, "prices": prices}))
"""

NODE_CHILD = """
const host = process.argv[1];
const cases = JSON.parse(process.argv[2]);
const { start, verify } = await import(host);
const { registry } = await start();
const { byName } = verify();
const components = new Map([...byName.values()].flatMap(
  ({ doc }) => doc.components.map(c => [c.canonical_id, c])));
const records = {};
for (const [id, { kind, value }] of registry) {
  const [module, name] = id.split("::");
  const namespace = await import(new URL(byName.get(module).entry.output, host));
  records[id] = {
    kind,
    layer: components.get(id).layer ?? null,
    value: typeof value,
    exported: Object.hasOwn(namespace, name),
  };
}
const price = registry.get("catalog_domain::price_of").value;
const prices = cases.map(([unit_price_cents, quantity]) =>
  price({ sku: "W1", name: "Widget", unit_price_cents }, quantity));
console.log(JSON.stringify({ records, prices }));
"""


def last_json(output):
    # Tolerate application or framework output before the child's answer.
    return json.loads(output.splitlines()[-1])


def source_docs(dest):
    from s0ma_dsl.ir.inspection import inspection_model

    return {
        entry["name"]: inspection_model(read(dest / entry["ir"]))
        for entry in read(dest / "build.s0ma.json")["modules"]
        if entry["role"] == "source"
    }


def ir_records(docs):
    return {
        c["canonical_id"]: {
            "kind": c.get("kind") or c["declaration_type"].upper(),
            "layer": c.get("layer"),
        }
        for doc in docs.values()
        for c in doc["components"]
    }


def python_runtime(dest):
    names = json.dumps(list(source_docs(dest)))
    return last_json(
        run(sys.executable, "-c", PYTHON_CHILD, dest, names, json.dumps(CASES))
    )


def node_runtime(dest):
    return last_json(
        run(
            "node",
            "--input-type=module",
            "-e",
            NODE_CHILD,
            (dest / "host.mjs").as_uri(),
            json.dumps(CASES),
        )
    )


def check_prices(runtime):
    expected = [total for _, _, total in CASES]
    assert runtime["prices"] == expected, "shared price result differs"


def test_loaded_registries_match(tmp_path):
    project = tmp_path / "python" / "shop"
    project.parent.mkdir()
    run(CLI, "new", "project", project, "--template", "service", PATH=str(CLI.parent))
    py = project / "build"
    root = fixture(tmp_path)
    ts = root / "build"
    build(root, ts)

    py_docs, ts_docs = source_docs(py), source_docs(ts)
    assert set(py_docs) == set(ts_docs)
    expected = ir_records(ts_docs)
    assert ir_records(py_docs) == expected
    assert {PRICE, PRODUCT} <= set(expected)

    python, node = python_runtime(py), node_runtime(ts)
    # Python keys may be bare. Compare the registered module and name together.
    assert set(python["records"]) == set(expected), (
        f"unexpected Python registry IDs: {python['keys']}"
    )
    assert set(node["records"]) == set(expected)

    for key, component in expected.items():
        p, n = python["records"][key], node["records"][key]
        assert p["kind"] == n["kind"] == component["kind"], key
        assert n["layer"] == component["layer"], key
        if p["layer"] is not None and n["layer"] is not None:
            assert p["layer"] == n["layer"].upper(), key
        if component["kind"] == "MODEL":
            assert p["is_class"], key
            assert n["value"] == "undefined" and not n["exported"], key
        elif component["kind"] != "CONSTANT":
            assert p["callable"] and n["value"] == "function", key

    # Product is a public interface with no JavaScript binding.
    assert expected[PRODUCT]["kind"] == "MODEL"
    assert "Product" in ts_docs["catalog_domain"]["exports"]["value"]

    check_prices(python)
    check_prices(node)


def test_price_mutation_is_only_visible_in_results(tmp_path):
    root = fixture(tmp_path)
    good, bad = root / "build", root / "mutant"
    build(root, good)
    change(root / CATALOG, RETURN, RETURN.replace("* quantity", "* quantity + 1"))
    build(root, bad)

    original, mutated = source_docs(good), source_docs(bad)
    assert set(original) == set(mutated)
    for name, doc in original.items():
        for key in ("components", "edges", "exports"):
            assert doc[key] == mutated[name][key], (name, key)

    before, after = node_runtime(good), node_runtime(bad)
    assert before["records"] == after["records"]
    check_prices(before)
    with pytest.raises(AssertionError, match="shared price result differs"):
        check_prices(after)
    # The failure is the intended off-by-one, not an unrelated defect.
    assert after["prices"] == [total + 1 for _, _, total in CASES]
