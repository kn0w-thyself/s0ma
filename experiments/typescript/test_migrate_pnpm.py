"""Black-box checks of migrating a pnpm workspace member. No network is used."""

import json
import os
import shutil
import subprocess
import sys

import pytest
from test_installed import JSON, change, s0ma, tree
from test_migrate_imports import RUNTIME, package, write_json
from test_npm_lock import install

MATH = "@local/math"
LINK = f"packages/app/node_modules/{MATH}"
LOCK = "pnpm-lock.yaml"
WORKSPACE = "pnpm-workspace.yaml"
APP = f"""import {{ cents }} from "{MATH}";

export function total(amount: number): number {{
  return cents(amount) + 1;
}}
"""
LOCK_TEXT = f"""lockfileVersion: '9.0'

settings:
  autoInstallPeers: true
  excludeLinksFromLockfile: false

importers:

  .: {{}}

  packages/app:
    dependencies:
      '{MATH}':
        specifier: workspace:*
        version: link:../math

  packages/math:
    dependencies:
      round-lib:
        specifier: 1.0.0
        version: 1.0.0

packages:

  round-lib@1.0.0:
    resolution: {{integrity: sha512-{'A' * 86}==}}

snapshots:

  round-lib@1.0.0: {{}}
"""


def link(target, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(path))
    else:
        path.symlink_to(os.path.relpath(target, path.parent), target_is_directory=True)


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "my workspace"
    app = root / "packages/app"
    (app / "src").mkdir(parents=True)
    (app / "src/app.ts").write_bytes(APP.encode())
    identity = {"version": "1.0.0", "private": True, "license": "MIT"}
    write_json(root / "package.json", {"name": "fixture-workspace", **identity})
    dependencies = {MATH: "workspace:*"}
    manifest = {"name": "app", **identity, "type": "module", "dependencies": dependencies}
    write_json(app / "package.json", manifest)
    (root / WORKSPACE).write_bytes(b"packages: ['packages/*']\nnodeLinker: hoisted\n")
    (root / LOCK).write_bytes(LOCK_TEXT.encode())

    math = package(MATH, "module", "import")
    math["exports"] = {".": {"types": "./dist/index.d.ts", "import": "./dist/index.js"}}
    math["dependencies"] = {"round-lib": "1.0.0"}
    install(root, "packages/math", math, {
        "dist/index.js": (
            'import { writeFileSync } from "node:fs";\nimport round from "round-lib";\n'
            f'writeFileSync({json.dumps(str(tmp_path / "ran"))}, "");\n'
            "export function cents(value) {\n  return round(value * 100);\n}\n"
        ),
        "dist/index.d.ts": "export declare function cents(value: number): number;\n",
    })
    install(root, "node_modules/round-lib", package("round-lib", "commonjs", "default"), {
        "index.js": "module.exports = function round(value) {\n  return Math.round(value);\n};\n",
        "index.d.ts": "declare function round(value: number): number;\nexport = round;\n",
    })
    link(root / "packages/math", root / LINK)
    return root


def migrate(root, name, **options):
    args = ("--project", "--workspace-root", root, "--apply", "--output-dir", root.parent / name)
    return s0ma(root.parent, "migrate", "typescript", root / "packages/app", *args, *JSON, **options)


def refuse(root):
    before = tree(root.parent)
    migrate(root, "out", fails=True)
    assert tree(root.parent) == before


def test_direct_and_transitive_imports_work(tmp_path, workspace):
    before = tree(workspace)
    plan = json.loads(migrate(workspace, "out"))
    assert plan["applied"] is True and plan["declarations_match"] is True
    assert plan["blockers"] == []
    assert tree(workspace) == before
    assert not (tmp_path / "ran").exists()

    # Anything still pointing at the original workspace now fails to load.
    shutil.rmtree(workspace)
    args = ["node", "--input-type=module", "-e", RUNTIME, tmp_path / "out/compat/src/app.js"]
    options = {"capture_output": True, "text": True, "encoding": "utf-8", "timeout": 60}
    result = subprocess.run(args, cwd=tmp_path, **options)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == 235
    assert (tmp_path / "ran").exists()


@pytest.mark.parametrize(("file", "old", "new"), [
    (LOCK, "link:../math", "link:../other"),
    (LOCK, "version: 1.0.0", "version: 1.0.1"),
    (LOCK, "specifier: workspace:*", "specifier: workspace:^"),
    ("packages/math/package.json", '"round-lib": "1.0.0"', '"round-lib": "1.0.1"'),
    ("node_modules/round-lib/package.json", '"version": "1.0.0"', '"version": "1.0.1"'),
    (WORKSPACE, "packages/*", "others/*"),
    (WORKSPACE, "nodeLinker: hoisted", 'nodeLinker: hoisted\n"node\\u004cinker": hoisted'),
    (LOCK, "importers:\n", "importers: {}\nimporters:\n"),
    (LOCK, "version: link:../math", "version: link:../math\n        version: link:../math"),
])
def test_disagreement_or_duplicate_is_refused(workspace, file, old, new):
    # The untouched workspace migrates, so only the edit can be at fault.
    migrate(workspace, "baseline")
    change(workspace / file, old, new)
    refuse(workspace)


def test_link_to_another_folder_is_refused(tmp_path, workspace):
    migrate(workspace, "baseline")
    shutil.copytree(workspace / "packages/math", tmp_path / "elsewhere")
    path = workspace / LINK
    path.rmdir() if sys.platform == "win32" else path.unlink()
    link(tmp_path / "elsewhere", workspace / LINK)
    refuse(workspace)
