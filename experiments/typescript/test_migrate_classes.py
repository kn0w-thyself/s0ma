"""Black-box checks of s0ma migrate typescript --project --classes."""

import json
import subprocess
from pathlib import Path

import pytest
from test_installed import JSON, NODE, report, s0ma, tree
from test_project_migration import IDENTITY, node, project, refuse

PACKAGE = {"package.json": '{"private": true, "type": "module"}'}
EXPORTS = {
    "src/app.ts": ["open"],
    "src/cart.ts": ["Cart"],
    "src/repository.ts": ["Item", "Repository"],
}
FILES = PACKAGE | {
    "src/repository.ts": """const FIRST = "base field";

export interface Item { readonly id: string; readonly price: number; }

export class Repository<T extends Item> {
  #items: T[] = [];
  readonly trace: string[] = [FIRST];
  readonly name: string;
  constructor(name: string) {
    this.name = name;
    this.trace.push("base body");
  }
  add(item: T): this { this.#items.push(item); return this; }
  all(): readonly T[] { return this.#items; }
  label(): string { return this.name; }
}
""",
    "src/cart.ts": """import { Repository, type Item } from "./repository.js";

export class Cart<T extends Item> extends Repository<T> {
  readonly step: number = this.trace.push("child field");
  constructor(name: string) {
    super(name);
    this.trace.push("child body");
  }
  total(): number { return this.all().reduce<number>((sum, item) => sum + item.price, 0); }
  override label(): string { return `cart ${super.label()}`; }
}
""",
    "src/app.ts": """import { Cart } from "./cart.js";
import type { Item } from "./repository.js";

export function open(name: string): Cart<Item> { return new Cart<Item>(name); }
""",
    "tests/cart.test.mjs": """import assert from "node:assert/strict";
import test from "node:test";
import { open } from "../src/app.js";
import { Cart } from "../src/cart.js";
import { Repository } from "../src/repository.js";

test("classes keep their behavior", () => {
  const cart = open("main");
  assert.ok(cart instanceof Cart && cart instanceof Repository);
  assert.deepEqual(cart.trace, ["base field", "base body", "child field", "child body"]);
  assert.equal(cart.step, 3);
  assert.equal(cart.add({ id: "a", price: 2 }).add({ id: "b", price: 5 }), cart);
  assert.deepEqual([cart.total(), cart.label(), open("other").total()], [7, "cart main", 0]);
  assert.deepEqual(Object.keys(cart).sort(), ["name", "step", "trace"]);
  assert.throws(() => Repository.prototype.all.call({}), TypeError);
});
""",
}
UNSUPPORTED = {
    "src/method.ts": """function trace(fn: Function, context: ClassMethodDecoratorContext) {}
export class Method { @trace read(): number { return 1; } }
""",
    "src/shape.ts": "export abstract class Shape { static {} abstract area(): number; }",
    "src/tagged.ts": """function mark(target: unknown, context: unknown): void {}
@mark
export class Tagged { value(): number { return 1; } }
""",
    "src/main.ts": "export default class Main { value(): number { return 1; } }",
}
PLAIN = {"src/plain.ts": "export function one(): number { return 1; }"}
SERVICES = {
    "src/clock.ts": "export class Clock { now(): number { return 7; } }",
    "src/reader.ts": """import { Clock } from "./clock.js";
export function read(): number { return new Clock().now(); }
""",
}
# Supported by itself, but its base class is not.
DEPENDENT = {"src/square.ts": """import { Shape } from "./shape.js";
export class Square extends Shape { area(): number { return 4; } }
"""}
# May be converted or deferred, but must never run during migration.
EAGER = {"src/eager.ts": """export class Eager {
  static ready: unknown = (globalThis as any).process
    .getBuiltinModule("node:fs").writeFileSync(MARKER, "");
}
"""}


def create(tmp_path, files):
    root = tmp_path / "my app"
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.replace("MARKER", json.dumps(str(tmp_path / "ran"))).encode())
    return root


def facts(output, applied=False):
    plan = json.loads(output)
    assert plan["applied"] is applied and plan["blockers"] == []
    assert plan["declarations_match"] is True and not plan.get("behavior_verified")
    return {item["path"]: item for item in plan["files"]}, plan.get("deferred", [])


def test_classes_become_services_with_the_same_api_and_behavior(tmp_path):
    root, out = create(tmp_path, FILES), tmp_path / "draft"
    before = tree(tmp_path)
    preview, _ = facts(project(root, "--classes"))
    assert tree(tmp_path) == before
    files, _ = facts(project(root, "--classes", "--apply", "--output-dir", out), applied=True)
    for found in (preview, files):
        assert {path: sorted(item["exports"]) for path, item in found.items()} == EXPORTS
    after = tree(tmp_path)
    assert {name: after[name] for name in before} == before
    report(out, "verify-host", *NODE, *JSON)

    paths = [p for p in out.rglob("*") if p.is_file()]
    sources = [p for p in paths if p.relative_to(out).parts[0] not in ("build", "compat")]
    texts = [p.read_bytes() for p in sources]
    for name in (b"Repository", b"Cart"):
        assert any(b"SERVICE" in text and b"class " + name in text for text in texts)

    api = {}
    for path, item in files.items():
        built = out / "build" / f"{item['module']}.mjs"
        api[path] = " ".join(built.with_suffix(".d.mts").read_text(encoding="utf-8").split())
        facade = (out / "compat" / path).with_suffix(".js")
        result = node(out, "--input-type=module", "-e", IDENTITY, facade, built)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == [[n, True] for n in item["exports"] if n != "Item"]
    base, cart = api["src/repository.ts"], api["src/cart.ts"]
    for text in ("class Repository<T extends Item>", "#private;", "add(item: T): this;",
                 "all(): readonly T[];", "constructor(name: string);"):
        assert text in base
    assert "#items" not in base
    assert "class Cart<T extends Item> extends Repository<T>" in cart
    assert "total(): number;" in cart
    result = node(out, "--test", "compat/tests/cart.test.mjs")
    assert result.returncode == 0, result.stdout + result.stderr


def test_classes_are_opt_in_and_need_project(tmp_path):
    root = create(tmp_path, FILES)
    refuse(root)
    refuse(root, "--apply", "--output-dir", tmp_path / "draft")
    s0ma(tmp_path, "migrate", "typescript", root / "src", "--classes", fails=True)


@pytest.mark.parametrize("name", UNSUPPORTED)
def test_unsupported_class_blocks_the_whole_project(tmp_path, name):
    refuse(create(tmp_path, FILES | {name: UNSUPPORTED[name]}), "--classes")


def test_incremental_converts_only_closed_named_services(tmp_path):
    root = create(tmp_path, PACKAGE | PLAIN | SERVICES | UNSUPPORTED | DEPENDENT | EAGER)
    (root / "tests").mkdir()
    out, before = tmp_path / "draft", tree(tmp_path)
    files, _ = facts(project(root, "--incremental"))
    assert files.keys() == PLAIN.keys()
    output = project(root, "--incremental", "--classes", "--apply", "--output-dir", out)
    files, deferred = facts(output, applied=True)
    skipped = {item["path"] for item in deferred}
    assert all(item["reasons"] for item in deferred)
    assert files.keys() - EAGER.keys() == PLAIN.keys() | SERVICES.keys()
    assert skipped - EAGER.keys() == UNSUPPORTED.keys() | DEPENDENT.keys()
    assert ("src/eager.ts" in files) != ("src/eager.ts" in skipped)
    after = tree(tmp_path)
    assert {name: after[name] for name in before} == before
    # A marker file here would mean that a static initializer was executed.
    assert {name.split("/")[0] for name in after.keys() - before.keys()} == {"draft"}
    script = 'import { read } from "./compat/src/reader.js"; console.log(read());'
    result = node(out, "--input-type=module", "-e", script)
    assert (result.returncode, result.stdout.strip()) == (0, "7"), result.stderr


@pytest.mark.parametrize("abstract", [True, False])
def test_base_class_construction_rules(tmp_path, abstract):
    base = ("export abstract class Shape { abstract area(): number; }" if abstract
            else "export class Shape { area(): number { return 1; } }")
    root = create(tmp_path, PACKAGE | {"src/shape.ts": base} | DEPENDENT)
    out = tmp_path / "draft"
    files, _ = facts(project(root, "--classes", "--apply", "--output-dir", out), applied=True)
    module = files["src/shape.ts"]["module"]
    api = (out / "build" / f"{module}.d.mts").read_text(encoding="utf-8")
    assert ("abstract class Shape" in api) == abstract
    assert ("abstract area()" in api) == abstract
    script = """import { Square } from "./compat/src/square.js";
import { Shape } from "./compat/src/shape.js";
const s = new Square();
console.log(s instanceof Shape, s.area());
"""
    result = node(out, "--input-type=module", "-e", script)
    assert (result.returncode, result.stdout.strip()) == (0, "true 4"), result.stderr
    if abstract:
        (root / "src/new.ts").write_text(
            'import { Shape } from "./shape.js";\nexport function bad() { return new Shape(); }\n',
            encoding="utf-8",
        )
        assert "TS2511" in project(root, "--classes", fails=True)

def test_declaration_check_detects_a_changed_abstract_modifier():
    before = "export declare abstract class Shape {}"
    after = "export declare class Shape {}"
    registry = "export declare const __s0ma: {}[];"
    comparisons = [{"path": "shape.ts", "targets": {}, "original": before,
                    "generated": decl + "\n" + registry} for decl in (before, after)]
    result = subprocess.run(
        ["node", Path(__file__).with_name("migration.mjs")],
        input=json.dumps({"compare": comparisons}), capture_output=True, text=True,
        encoding="utf-8", timeout=60, check=True,
    )
    assert json.loads(result.stdout)["blockers"] == [
        "shape.ts: Shape differs in the generated declaration"
    ]
