"""Black-box checks of tsconfig path aliases in s0ma migrate typescript --project --incremental."""

import json

import pytest
from test_installed import change, tree
from test_project_migration import node, project, refuse

MONEY, TOTAL, STORE = "src/lib/money/index.ts", "src/cart/total.ts", "src/store.ts"
ALIAS = "@/lib/money"
CENTS = "export function toCents(value: number): number {\n  return value * 100;\n}\n"
CONFIG = """{
  // Only the declared root mapping should apply.
  "compilerOptions": {
    "module": "esnext", "moduleResolution": "bundler", BASE
    "paths": {"@/*": ["src/*"]}, /* globs above are not comments */
    "plugins": [{"name": "./plugin.cjs"}],
  },
}
"""
FILES = {
    "package.json": '{"private": true, "type": "module"}',
    "plugin.cjs": 'require("node:fs").writeFileSync(MARKER, "");\n',
    "base.json": '{"compilerOptions": {"paths": {"@/*": ["src/*"]}}}',
    MONEY: CENTS,
    TOTAL: """import { toCents } from "@/lib/money";

export function total(price: number, quantity: number): number {
  return toCents(price) * quantity;
}
""",
    STORE: """import { total } from "@/cart/total";

export class Store {
  value(): number { return total(2, 3); }
}
""",
    # Real files outside the source root, so only their location can be refused.
    "scripts/lib/money/index.ts": CENTS,
    "../outside/lib/money/index.ts": CENTS,
}
RUNTIME = 'console.log((await import("./compat/src/cart/total.js")).total(2, 3));'


def paths(*targets):
    return json.dumps({"compilerOptions": {"paths": {"@/*": targets}}})


@pytest.fixture
def app(tmp_path):
    root = tmp_path / "my app"
    root.mkdir()
    for name, text in FILES.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.replace("MARKER", json.dumps(str(tmp_path / "ran"))).encode())
    return root


def facts(output, converted, deferred, applied=False):
    plan = json.loads(output)
    assert plan["applied"] is applied and plan["blockers"] == []
    assert {item["path"]: item["exports"] for item in plan["files"]} == converted
    assert sorted(item["path"] for item in plan["deferred"]) == sorted(deferred)
    assert all(item["reasons"] for item in plan["deferred"])
    return plan


@pytest.mark.parametrize("base", ["", '"baseUrl": ".",'])
def test_alias_is_rewritten_and_runs(tmp_path, app, base):
    (app / "tsconfig.json").write_bytes(CONFIG.replace("BASE", base).encode())
    refuse(app)  # Aliases are only resolved in incremental mode.
    before, out = tree(tmp_path), tmp_path / "draft"
    converted = {MONEY: ["toCents"], TOTAL: ["total"]}
    preview = facts(project(app, "--incremental"), converted, {STORE})
    assert tree(tmp_path) == before
    output = project(app, "--incremental", "--apply", "--output-dir", out)
    plan = facts(output, converted, {STORE}, applied=True)
    for rewrites in (preview["import_rewrites"], plan["import_rewrites"]):
        assert rewrites[TOTAL] == [{"from": ALIAS, "to": "../lib/money/index.js"}]
        assert not rewrites.get(MONEY)
    after = tree(tmp_path)
    assert {name: after[name] for name in before} == before
    # A marker file here would mean that the plugin was loaded.
    assert {name.split("/")[0] for name in after.keys() - before.keys()} == {"draft"}
    result = node(out, "--input-type=module", "-e", RUNTIME)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "600"


@pytest.mark.parametrize("config, specifier", [
    (None, ALIAS), (paths("src/*")[:-1], ALIAS), ('{"extends": "./base.json"}', ALIAS),
    (paths("src/*", "scripts/*"), ALIAS), (paths("scripts/*"), ALIAS),
    (paths("../outside/*"), ALIAS), (paths("src/*"), "@/missing"),
    (paths("src/*"), "@/../scripts/lib/money"),
])
def test_unresolved_alias_only_defers_its_importers(tmp_path, app, config, specifier):
    if config is not None:
        (app / "tsconfig.json").write_bytes(config.encode())
    change(app / TOTAL, f'"{ALIAS}"', f'"{specifier}"')
    before = tree(tmp_path)
    plan = facts(project(app, "--incremental"), {MONEY: ["toCents"]}, {TOTAL, STORE})
    assert not plan.get("import_rewrites", {}).get(TOTAL)
    assert tree(tmp_path) == before
