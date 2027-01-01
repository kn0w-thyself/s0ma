"""Black-box checks of s0ma migrate typescript --project --incremental."""

import json

import pytest
from test_installed import JSON, NODE, report, tree
from test_project_migration import node, project, refuse

CONVERTED = {"src/money.ts": ["toCents"], "src/cart/total.ts": ["total"]}
DEFERRED = {"src/store.ts", "src/checkout.ts", "src/main.tsx"}
FILES = {
    "package.json": '{"private": true, "type": "module"}',
    # The workspace preset is deliberately not installed.
    "tsconfig.json": """{
  "extends": "@workspace/tsconfig/app.json",
  "compilerOptions": {"module": "esnext", "moduleResolution": "bundler", "jsx": "react-jsx"},
  "include": ["src"]
}
""",
    "src/money.ts": """export function toCents(value: number): number {
  return value * 100;
}
""",
    "src/cart/total.ts": """import { toCents } from "../money";

export function total(price: number, quantity: number): number {
  return toCents(price) * quantity;
}
""",
    "src/store.ts": """import { total } from "./cart/total";

export class Store {
  value(): number { return total(2, 3); }
}
""",
    # Convertible by itself, but it depends on a class that is not.
    "src/checkout.ts": """import { Store } from "./store";

export function checkout(): number {
  return new Store().value();
}
""",
    "src/main.tsx": """import { writeFileSync } from "node:fs";
import { checkout } from "./checkout";

writeFileSync(MARKER, "");
export const App = () => <p>{checkout()}</p>;
""",
    "tests/total.test.mjs": """import assert from "node:assert/strict";
import test from "node:test";
import { total } from "../src/cart/total.js";

test("total", () => assert.equal(total(2, 3), 600));
""",
}
RUNTIME = """import { pathToFileURL } from "node:url";
const load = (path) => import(pathToFileURL(path).href);
const [money, cart] = await Promise.all(process.argv.slice(1).map(load));
console.log(JSON.stringify([money.toCents(7), cart.total(2, 3), cart.total(5, 0)]));
"""


@pytest.fixture
def app(tmp_path):
    root = tmp_path / "my app"
    for name, text in FILES.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.replace("MARKER", json.dumps(str(tmp_path / "ran"))).encode())
    return root


def facts(output, applied):
    plan = json.loads(output)
    assert plan["applied"] is applied and plan["blockers"] == []
    assert plan["declarations_match"] is True and plan["behavior_verified"] is False
    assert len(plan["files"]) == len(CONVERTED)
    assert {item["path"]: item["exports"] for item in plan["files"]} == CONVERTED
    assert sorted(item["path"] for item in plan["deferred"]) == sorted(DEFERRED)
    for item in plan["deferred"]:
        assert item.keys() == {"path", "reasons"}
        assert isinstance(item["reasons"], list) and item["reasons"]
    return plan


def test_incremental_converts_only_the_closed_subset(tmp_path, app):
    before, out = tree(tmp_path), tmp_path / "draft"
    preview = facts(project(app, "--incremental"), applied=False)
    assert tree(tmp_path) == before
    output = project(app, "--incremental", "--apply", "--output-dir", out)
    plan = facts(output, applied=True)
    assert (plan["files"], plan["deferred"]) == (preview["files"], preview["deferred"])
    report(out, "verify-host", *NODE, *JSON)
    paths = [out / "compat" / name.replace(".ts", ".js") for name in CONVERTED]
    result = node(out, "--input-type=module", "-e", RUNTIME, *paths)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [700, 600, 0]

    after = tree(tmp_path)
    assert {name: after[name] for name in before} == before
    # A marker file here would mean that the application was executed.
    assert {name.split("/")[0] for name in after.keys() - before.keys()} == {"draft"}
    originals = {(app / name).read_bytes() for name in CONVERTED.keys() | DEFERRED}
    assert originals.isdisjoint(tree(out).values())
    scripts = {p for p in (out / "compat/src").rglob("*") if p.suffix in (".js", ".mjs")}
    assert scripts == set(paths)


def test_default_project_mode_still_refuses(tmp_path, app):
    refuse(app)
    refuse(app, "--apply", "--output-dir", tmp_path / "draft")


def test_nothing_convertible_is_refused(tmp_path, app):
    for name in CONVERTED:
        (app / name).write_bytes(b"export class Unsupported { value = 0; }\n")
    refuse(app, "--incremental")
    refuse(app, "--incremental", "--apply", "--output-dir", tmp_path / "draft")
