"""Black-box checks of class migration order, edges and refusals."""

import json

import pytest
from test_installed import JSON, NODE, report, s0ma, tree
from test_project_migration import node, project, refuse

FLAGS = ("--classes", "--allow-initializers")
# Only class bodies call scale or read RATE, so those graph edges must come from them.
MODEL = """export const RATE: number = 3;

export function scale(value: number): number {
  return value * 2;
}

export interface Price { total(): number; }

export class Base implements Price {
  static zulu: number = 1;
  static alpha: number = 2;
  readonly value: number;
  constructor(value: number) {
    this.value = scale(value) + RATE;
  }
  total(): number {
    return scale(this.value) * RATE;
  }
  next(): Base {
    return new Base(this.value);
  }
}

export const shared: Base = new Base(1);

export class Derived extends Base {
  static origin: number = shared.value;
  total(): number {
    return super.total() + shared.value;
  }
}
"""
CHECKS = """import assert from "node:assert/strict";
import test from "node:test";
import { Base, Derived, shared } from "../src/model.js";

test("classes keep their order and behavior", () => {
  assert.deepEqual(Object.entries(Base), [["zulu", 1], ["alpha", 2]]);
  assert.ok(shared instanceof Base);
  assert.equal(Derived.origin, 5);
  assert.deepEqual([shared.value, shared.total(), shared.next().value], [5, 30, 13]);
  const derived = new Derived(2);
  assert.ok(derived instanceof Base);
  assert.deepEqual([derived.value, derived.total()], [7, 47]);
});
"""


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "my classes"
    for name, text in {
        "package.json": '{"private": true, "type": "module"}',
        "src/model.ts": MODEL,
        "tests/model.test.mjs": CHECKS,
    }.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
    return root


def test_classes_keep_order_behavior_and_edges(root):
    before, out = tree(root), root.parent / "out"
    data = json.loads(project(root, *FLAGS, "--apply", "--output-dir", out))
    assert data["applied"] and data["declarations_match"] and data["blockers"] == []
    assert tree(root) == before
    report(out, "verify-host", *NODE, *JSON)
    result = node(out, "--test", "compat/tests/model.test.mjs")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "classes keep their order and behavior" in result.stdout
    graph = s0ma(out, "graph", ".", *JSON, "--detail", "full")
    for kind in ("CALLS", "READS"):
        assert f'"{kind}"' in graph, graph


@pytest.mark.parametrize("code", [
    'export class Bad { [["a", "b"].join("")](): number { return 1; } }',
    "export class Bad { static n: number = 1; static { Bad.n = 2; } }",
    "export class Bad extends (RATE > 2 ? Base : Derived) {}",
], ids=["computed-key", "static-block", "extends-expression"])
def test_unsupported_class_forms_are_refused(root, code):
    (root / "src/model.ts").write_bytes(f"{MODEL}\n{code}\n".encode())
    refuse(root, *FLAGS)
    refuse(root, *FLAGS, "--apply", "--output-dir", root.parent / "out")
