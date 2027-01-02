"""Black-box checks of deferring peers of a dropped npm package. No network is used."""

import json

from test_installed import JSON, NODE, s0ma, tree
from test_migrate_imports import package, write_json
from test_migrate_type_deps import RUNTIME, migrate, node
from test_npm_lock import LOCK, install

MODE = (
    "--project", "--incremental", "--bundler", "--split-deps", "--type-host", "browser",
)
THROWS = 'throw new Error("package was evaluated");\n'
SOURCES = {
    "good": """import type { Money as Price } from "good";

export function total(price: Price, quantity: number): number {
  return price.cents * quantity;
}
""",
    "plugin": """import type { Plugin } from "plugin";

export function size(plugin: Plugin): number {
  return plugin.size;
}
""",
    "engine": """import type { Engine } from "engine";

export function power(engine: Engine): number {
  return engine.power;
}
""",
}
GOOD = "export interface Money {\n  readonly cents: number;\n}\n"
# Valid on its own: only the types of its peer can be at fault.
PLUGIN = """import type { Engine } from "engine";
export interface Plugin {
  readonly engine: Engine;
  readonly size: number;
}
"""
# The name is never declared, so checking this file always fails.
ENGINE = """export interface Engine {
  readonly power: number;
  readonly broken: NeverDeclared;
}
"""


def create_project(root):
    """Write a standalone project whose engine is typed only by a broken companion."""
    (root / "src").mkdir(parents=True)
    for name, text in SOURCES.items():
        (root / f"src/{name}.ts").write_bytes(text.encode())

    peers = {"engine": "^1.0.0"}
    plugin = {**package("plugin", "module", "import"), "peerDependencies": peers}
    engine = {
        "name": "engine",
        "version": "1.0.0",
        "type": "module",
        "license": "MIT",
        "exports": {".": "./index.js"},
    }
    companion = {
        "name": "@types/engine",
        "version": "1.0.0",
        "license": "MIT",
        "types": "index.d.ts",
    }
    installed = (
        (package("good", "module", "import"), {"index.js": THROWS, "index.d.ts": GOOD}),
        (plugin, {"index.js": THROWS, "index.d.ts": PLUGIN}),
        (engine, {"index.js": THROWS}),
        (companion, {"index.d.ts": ENGINE}),
    )
    packages = {}
    for manifest, files in installed:
        folder = f"node_modules/{manifest['name']}"
        packages[folder] = install(root, folder, manifest, files)
    packages["node_modules/plugin"]["peerDependencies"] = peers
    packages["node_modules/@types/engine"]["dev"] = True

    identity = {"name": "my-app", "version": "1.0.0"}
    shared = {
        **identity,
        "license": "MIT",
        "dependencies": {name: "^1.0.0" for name in SOURCES},
        "devDependencies": {"@types/engine": "^1.0.0"},
    }
    write_json(root / "package.json", {**shared, "type": "module"})
    lock = {"lockfileVersion": 3, "requires": True, "packages": {"": shared, **packages}}
    write_json(root / LOCK, {**identity, **lock})
    return root


def test_dropped_engine_also_defers_its_plugin(tmp_path):
    project = create_project(tmp_path / "my app")
    out = tmp_path / "out"
    before = tree(project)
    plan = json.loads(migrate(project, out, MODE))
    assert tree(project) == before
    assert plan["applied"] is True
    assert plan["declarations_match"] is True

    assert (out / "compat/src/good.js").is_file()
    for name in ("plugin", "engine"):
        assert not (out / f"compat/src/{name}.js").exists(), name
        assert f"src/{name}.ts" in json.dumps(plan)
    manifest = json.loads((out / "package.json").read_text(encoding="utf-8"))
    assert manifest["s0ma"]["imports"] == {
        "Price": {"kind": "type", "from": "good", "name": "Money"},
    }

    # Anything still pointing at the original project now fails to load.
    project.rename(tmp_path / "moved")
    s0ma(out, "verify", ".")
    s0ma(out, "verify-host", *NODE, *JSON)
    good = out / "compat/src/good.js"
    result = node(tmp_path, "--input-type=module", "-e", RUNTIME, good)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == 750
