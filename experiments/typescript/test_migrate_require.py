"""Black-box checks of migrating CommonJS import-require syntax. No network is used."""

import json
import shutil
import subprocess

from test_installed import tree
from test_migrate_imports import migrate, write_json
from test_npm_lock import LOCK, install

LIB = "price-lib"
FOLDER = f"node_modules/{LIB}"
APP = f"""import api = require("{LIB}");

export function cents(price: number): number {{
  return api.round(price);
}}
"""
# The conditions disagree, so mixing up types or runtime is noticed.
FILES = {
    "index.mjs": "export function round(price) { return `${price}!`; }\n",
    "index.d.mts": "export declare function round(price: string): string;\n",
    "index.cjs": "exports.round = (price) => Math.round(price * 100);\n",
    "index.d.cts": "export declare function round(price: number): number;\n",
}
IMPORT = {"import": {"types": "./index.d.mts", "default": "./index.mjs"}}
REQUIRE = {"require": {"types": "./index.d.cts", "default": "./index.cjs"}}
RUNTIME = 'console.log(require("./compat/src/money.cjs").cents(2.344));'


def create(root, conditions):
    """Write a CommonJS project with the library installed and locked."""
    (root / "src").mkdir(parents=True)
    (root / "src/money.cts").write_bytes(APP.encode())
    library = {
        "name": LIB,
        "version": "1.0.0",
        "license": "MIT",
        "exports": {".": conditions},
    }
    entry = install(root, FOLDER, library, FILES)
    identity = {"name": "my-app", "version": "1.0.0"}
    shared = {**identity, "license": "MIT", "dependencies": {LIB: "^1.0.0"}}
    write_json(root / "package.json", {**shared, "type": "commonjs"})
    write_json(
        root / LOCK,
        {
            **identity,
            "lockfileVersion": 3,
            "requires": True,
            "packages": {"": shared, FOLDER: entry},
        },
    )
    return root


def test_import_require_uses_the_require_condition(tmp_path):
    project = create(tmp_path / "my app", {**IMPORT, **REQUIRE})
    before = tree(project)
    out = tmp_path / "out"
    plan = json.loads(migrate(project, out))
    assert plan["applied"] is True
    assert plan["blockers"] == []
    assert plan["declarations_match"] is True
    assert tree(project) == before

    # Anything still pointing at the original project now fails to load.
    shutil.rmtree(project)
    result = subprocess.run(
        ["node", "--input-type=commonjs", "-e", RUNTIME],
        cwd=out,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert (result.returncode, result.stdout) == (0, "234\n"), result.stderr


def test_missing_require_condition_is_refused(tmp_path):
    # The CommonJS files exist, but the package does not export them.
    project = create(tmp_path / "my app", IMPORT)
    before = tree(tmp_path)
    assert LIB in migrate(project, tmp_path / "out", fails=True)
    assert tree(tmp_path) == before
