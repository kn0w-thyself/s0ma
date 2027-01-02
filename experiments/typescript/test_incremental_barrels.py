"""Black-box checks of pure re-export barrels in --project --incremental."""

import json

import pytest
from test_incremental_migration import FILES
from test_installed import JSON, NODE, report, tree
from test_project_migration import node, project

BASE = {name: FILES[name] for name in ("package.json", "tsconfig.json", "src/money.ts")} | {
    "src/main.ts": """import { toCents } from "./index";

export class App {
  value(): number { return toCents(2); }
}
""",
    "tests/money.test.mjs": 'import { toCents } from "../src/money.js";\ntoCents(1);\n',
}
CHAIN = {
    "src/cart/total.ts": FILES["src/cart/total.ts"],
    "src/cart/index.ts": 'export { total } from "./total";\nexport * from "../money";\n',
    "src/index.ts": 'export * from "./cart/index";\n',
}
EXPORTS = {
    "src/money.ts": ["toCents"],
    "src/cart/total.ts": ["total"],
    "src/cart/index.ts": ["toCents", "total"],
    "src/index.ts": ["toCents", "total"],
}
BARREL = 'export * from "./other";\nexport * from "./money";\n'
RUNTIME = """import { pathToFileURL } from "node:url";
const load = (path) => import(pathToFileURL(path).href);
const [money, cart, inner, index] = await Promise.all(process.argv.slice(1).map(load));
const same = [inner, index].every((m) => m.toCents === money.toCents && m.total === cart.total);
console.log(JSON.stringify([Object.keys(index).sort(), index.toCents(7), index.total(2, 3), same]));
"""


def migrate(tmp_path, files):
    root, out = tmp_path / "my app", tmp_path / "draft"
    for name, text in (BASE | files).items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
    before = tree(tmp_path)
    preview = json.loads(project(root, "--incremental"))
    assert tree(tmp_path) == before
    plan = json.loads(project(root, "--incremental", "--apply", "--output-dir", out))
    after = tree(tmp_path)
    assert {name: after[name] for name in before} == before
    assert (plan["files"], plan["deferred"]) == (preview["files"], preview["deferred"])
    assert plan["applied"] is True and plan["blockers"] == []
    assert all(item["reasons"] for item in plan["deferred"])
    report(out, "verify-host", *NODE, *JSON)
    return out, plan, sorted(item["path"] for item in plan["deferred"])


def test_barrel_chain_is_emitted_and_runs(tmp_path):
    out, plan, deferred = migrate(tmp_path, CHAIN)
    assert deferred == ["src/main.ts"]
    assert len(plan["files"]) == len(EXPORTS)
    files = {item["path"]: item for item in plan["files"]}
    assert {name: sorted(item["exports"]) for name, item in files.items()} == EXPORTS
    for name, item in files.items():
        assert (item["module"] is None) == name.endswith("index.ts")
        assert (out / "compat" / name.replace(".ts", ".d.ts")).is_file()
    assert files["src/index.ts"]["compatibility"] == "compat/src/index.js"
    paths = [out / files[name]["compatibility"] for name in EXPORTS]
    result = node(out, "--input-type=module", "-e", RUNTIME, *paths)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [["toCents", "total"], 700, 600, True]


@pytest.mark.parametrize("other", [
    "export class Store { value = 0; }\n", 'export * from "./index";\n',
], ids=["rejected", "cycle"])
def test_unsupported_barrel_is_deferred(tmp_path, other):
    out, plan, deferred = migrate(tmp_path, {"src/other.ts": other, "src/index.ts": BARREL})
    assert deferred == ["src/index.ts", "src/main.ts", "src/other.ts"]
    assert [item["path"] for item in plan["files"]] == ["src/money.ts"]
    assert {p.name for p in (out / "compat/src").rglob("*.js")} == {"money.js"}


def test_only_erased_type_import_can_skip_a_partial_barrel(tmp_path):
    out, plan, deferred = migrate(tmp_path, {
        "src/other.ts": "export class Store {}\n",
        "src/types.ts": "export interface Group { price: number; }\n",
        "src/index.ts": BARREL + 'export * from "./types";\n',
        "src/consumer.ts": """import type { Group as Row } from "./index";

export function amount(row: Row): number {
  return row.price;
}
""",
        "src/live.ts": """import { toCents } from "./index";

export function amountInCents(value: number): number {
  return toCents(value);
}
""",
    })
    assert deferred == ["src/index.ts", "src/live.ts", "src/main.ts", "src/other.ts"]
    assert {"from": "./index.js", "to": "./types.js", "typeOnly": True} in (
        plan["import_rewrites"]["src/consumer.ts"]
    )
    assert "./types.mjs" in (out / "build/consumer.d.mts").read_text(encoding="utf-8")
    assert not (out / "compat/src/index.js").exists()


def test_registry_does_not_expose_private_types(tmp_path):
    out, plan, _ = migrate(tmp_path, {
        "src/types.ts": "export type Rate = number;\n",
        "src/convert.ts": """import type { Rate } from "./types.js";

interface Settings { rate: Rate; }

const settings: Settings = { rate: 2 };

export function convert(amount: number): number {
  return settings.rate * amount;
}
""",
    })
    assert plan["declarations_match"]
    declaration = (out / "build/convert.d.mts").read_text(encoding="utf-8")
    assert "Settings" not in declaration and "Rate" not in declaration
    assert "convert" in declaration
