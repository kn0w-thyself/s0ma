"""Black-box checks of s0ma migrate typescript --project --bundler. No network is used."""

import json
import shutil

import pytest
from test_installed import s0ma, tree
from test_migrate_imports import package, write_json
from test_npm_lock import LOCK, install
from test_project_migration import node, project, refuse

OPTIONS = {
    "module": "ESNext", "moduleResolution": "Bundler", "target": "ES2022", "strict": True,
}
FILES = {
    "src/money.ts": """import { cents } from "money-lib";

export function price(amount: number): number {
  return cents(amount);
}
""",
    # Extensionless imports of a file and of a directory.
    "src/cart/index.ts": """import { price } from "../money";

export function subtotal(amount: number, quantity: number): number {
  return price(amount) * quantity;
}
""",
    "src/app.ts": """import { subtotal } from "./cart";

export function total(amount: number, quantity: number): number {
  return subtotal(amount, quantity);
}
""",
}
EXPORTS = {
    "src/money.ts": ["price"],
    "src/cart/index.ts": ["subtotal"],
    "src/app.ts": ["total"],
}
STORE = "src/store.ts"
CLASS = """import { total } from "./app";

export class Store {
  value(): number { return total(2, 3); }
}
"""
RUNTIME = 'console.log((await import("./compat/src/app.js")).total(2, 3));'


@pytest.fixture
def marker(tmp_path):
    """A file that appears as soon as the npm import is evaluated."""
    return tmp_path / "ran"


@pytest.fixture
def app(tmp_path, marker):
    root = tmp_path / "my app"
    for name, text in FILES.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
    library = {
        "index.js": (
            'import { writeFileSync } from "node:fs";\n'
            f'writeFileSync({json.dumps(str(marker))}, "");\n'
            "export function cents(value) {\n  return value * 100;\n}\n"
        ),
        "index.d.ts": "export declare function cents(value: number): number;\n",
    }
    location = "node_modules/money-lib"
    entry = install(root, location, package("money-lib", "module", "import"), library)
    identity = {"name": "my-app", "version": "1.0.0"}
    # There is deliberately no "type" here.
    shared = {**identity, "license": "MIT", "dependencies": {"money-lib": "^1.0.0"}}
    write_json(root / "package.json", shared)
    packages = {"": shared, location: entry}
    lock = {**identity, "lockfileVersion": 3, "requires": True, "packages": packages}
    write_json(root / LOCK, lock)
    write_json(root / "tsconfig.json", {"compilerOptions": OPTIONS})
    write_json(root / "base.json", {})
    return root


@pytest.mark.parametrize("incremental", [False, True])
def test_bundler_project_becomes_a_runnable_es_module(tmp_path, app, marker, incremental):
    refuse(app)  # Bundler resolution must be requested explicitly.
    args, deferred = ("--bundler",), []
    if incremental:
        (app / STORE).write_bytes(CLASS.encode())
        refuse(app, *args)
        args, deferred = (*args, "--incremental"), [STORE]
    before, out = tree(tmp_path), tmp_path / "draft"
    for applied in (False, True):
        extra = ("--apply", "--output-dir", out) if applied else ()
        plan = json.loads(project(app, *args, *extra))
        assert plan["applied"] is applied and plan["blockers"] == []
        assert {item["path"]: item["exports"] for item in plan["files"]} == EXPORTS
        assert [item["path"] for item in plan.get("deferred", [])] == deferred
        assert incremental or plan["declarations_match"] is True
        after = tree(tmp_path)
        assert {name: after[name] for name in before} == before
        # A marker file here would mean that project code was executed.
        added = {name.split("/")[0] for name in after.keys() - before.keys()}
        assert added == ({"draft"} if applied else set())
    assert json.loads((out / "compat/package.json").read_bytes())["type"] == "module"

    # Anything still pointing at the original project now fails to load.
    shutil.rmtree(app)
    result = node(out, "--input-type=module", "-e", RUNTIME)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "600"
    assert marker.exists()


@pytest.mark.parametrize("name, text", [
    ("src/legacy.cts", "export function one(): number { return 1; }\n"),
    ("src/legacy.ts", 'import money = require("money-lib");\n'
                      "export function one(): number { return money.cents(1); }\n"),
    ("src/legacy.ts", "declare const require: (name: string) => any;\n"
                      'export function one(): number { return require("money-lib").cents(1); }\n'),
    ("src/broken.ts", 'import { one } from "./missing";\n'
                      "export function two(): number { return one() * 2; }\n"),
    ("tsconfig.json", json.dumps(
        {"compilerOptions": {**OPTIONS, "customConditions": ["development"]}})),
    ("tsconfig.json", json.dumps({"extends": "./base.json", "compilerOptions": OPTIONS})),
], ids=["cts", "import-require", "require-call", "missing", "conditions", "extends"])
def test_incompatible_input_is_refused(tmp_path, app, name, text):
    project(app, "--bundler")  # Only the change below may cause the refusal.
    (app / name).write_bytes(text.encode())
    refuse(app, "--bundler")
    refuse(app, "--bundler", "--apply", "--output-dir", tmp_path / "draft")


def test_bundler_requires_project(tmp_path, app):
    before = tree(tmp_path)
    s0ma(tmp_path, "migrate", "typescript", app, "--bundler", fails=True)
    assert tree(tmp_path) == before


def test_compiler_resolves_overlapping_aliases_fallbacks_and_files_before_indexes(tmp_path, app):
    paths = {
        "@app/*": ["./src/missing/*", "./src/*"],
        "@app/price": ["./src/money.ts"],
        "#cart": ["./src/cart/index.ts"],
    }
    write_json(app / "tsconfig.json", {"compilerOptions": {**OPTIONS, "paths": paths}})
    (app / "src/price.ts").write_text(
        "export function wrong(): number { return 0; }\n", encoding="utf-8"
    )
    (app / "src/cart.ts").write_text(
        "export function cartNumber(): number { return 2; }\n", encoding="utf-8"
    )
    (app / "src/app.ts").write_text(
        'import { price } from "@app/price";\n'
        'import { subtotal } from "#cart";\n'
        'import { cartNumber } from "@app/cart";\n'
        'export function total(n: number): number { return subtotal(n, cartNumber()) + price(n); }\n',
        encoding="utf-8",
    )
    out = tmp_path / "result"
    plan = json.loads(project(app, "--bundler", "--apply", "--output-dir", out))
    assert plan["moduleResolution"] == "bundler"
    assert plan["import_rewrites"]["src/app.ts"] == [
        {"from": "@app/price", "to": "./money.js"},
        {"from": "#cart", "to": "./cart/index.js"},
        {"from": "@app/cart", "to": "./cart.js"},
    ]
    result = node(out, "--input-type=module", "-e", RUNTIME)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "600"


@pytest.mark.parametrize("target", ["../outside/*", "./src/../outside/*", "./src/node_modules/*"])
def test_mapping_cannot_extend_the_source_inventory(app, target):
    options = {**OPTIONS, "paths": {"@app/*": [target]}}
    write_json(app / "tsconfig.json", {"compilerOptions": options})
    refuse(app, "--bundler")
    refuse(app, "--incremental", "--bundler")


def test_type_imports_from_multiple_providers_keep_local_names(app, tmp_path):
    sources = {
        "src/key.ts": "export type Key = string;\n",
        "src/product.ts": "export class Product { price = 1; }\n",
        "src/unsupported.ts": "export default class Unsupported {}\n",
        "src/all.ts": """export { type Key as Identifier } from "./key";
export * from "./product";
export * from "./unsupported";
""",
        "src/catalog.ts": """import type { Identifier as Id, Product } from "./all";
export function lookup(id: Id, item: Product): number { return id ? item.price : 0; }
""",
        "src/live.ts": """import { Product } from "./all";
export function make(): Product { return new Product(); }
""",
    }
    for name, text in sources.items():
        (app / name).write_text(text, encoding="utf-8")
    out = tmp_path / "draft"
    plan = json.loads(project(app, "--incremental", "--classes", "--bundler", "--apply",
                              "--output-dir", out))
    assert {row["path"] for row in plan["deferred"]} == {
        "src/unsupported.ts", "src/all.ts", "src/live.ts"
    }
    redirects = plan["import_rewrites"]["src/catalog.ts"]
    assert [r["to"] for r in redirects if r.get("typeOnly")] == ["./key.js", "./product.js"]
    assert "Id" in (out / "build/catalog.d.mts").read_text(encoding="utf-8")
    result = node(out, "--input-type=module", "-e",
                  'import {lookup} from "./compat/src/catalog.js"; console.log(lookup("a",{price:7}));')
    assert (result.returncode, result.stdout.strip()) == (0, "7")


@pytest.mark.parametrize("kind", ["ES2015", "ES2020", "ES2022", "Preserve"])
def test_bundler_honors_esm_module_kinds(app, kind):
    write_json(app / "tsconfig.json", {"compilerOptions": {**OPTIONS, "module": kind.lower()}})
    result = json.loads(project(app, "--bundler"))
    assert result["sourceModule"] == kind
    assert result["declarations_match"]
