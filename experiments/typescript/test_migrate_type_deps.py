"""Black-box checks of migrating type-only npm imports. No network is used."""

import json
import subprocess

import pytest
from test_installed import JSON, NODE, change, s0ma, tree
from test_migrate_imports import package, write_json
from test_npm_lock import LOCK, install

LIB = "type-lib"
SIGNATURE = "total(price: Price, quantity: number): number"
APP = f"""import type {{ Money as Price }} from "{LIB}";

export function {SIGNATURE} {{
  return price.cents * quantity;
}}
"""
RUNTIME = """import { pathToFileURL } from "node:url";
const app = await import(pathToFileURL(process.argv[1]).href);
console.log(JSON.stringify(app.total({ cents: 250 }, 3)));
"""
MODES = pytest.mark.parametrize(
    "mode", [("--project",), ("--project", "--incremental")], ids=" ".join
)


def migrate(root, out, mode, **options):
    args = (*mode, "--apply", "--output-dir", out, *JSON)
    return s0ma(root.parent, "migrate", "typescript", root, *args, **options)


def node(cwd, *args):
    return subprocess.run(
        ["node", *args], cwd=cwd, capture_output=True, encoding="utf-8", timeout=60
    )


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "my app"
    (root / "src").mkdir(parents=True)
    (root / "src/app.ts").write_bytes(APP.encode())
    files = {
        # Evaluation leaves a file behind, even if the error is swallowed.
        "index.js": (
            'import { writeFileSync } from "node:fs";\n'
            f'writeFileSync({json.dumps(str(tmp_path / "ran"))}, "");\n'
            'throw new Error("type-only package was evaluated");\n'
        ),
        "index.d.ts": "export interface Money {\n  readonly cents: number;\n}\n",
    }
    folder = f"node_modules/{LIB}"
    entry = install(root, folder, package(LIB, "module", "import"), files)
    identity = {"name": "my-app", "version": "1.0.0"}
    shared = {**identity, "license": "MIT", "dependencies": {LIB: "^1.0.0"}}
    write_json(root / "package.json", {**shared, "type": "module"})
    packages = {"": shared, folder: entry}
    lock = {"lockfileVersion": 3, "requires": True, "packages": packages}
    write_json(root / LOCK, {**identity, **lock})
    return root


@MODES
def test_type_import_never_loads_the_package(tmp_path, project, mode):
    before = tree(project)
    out = tmp_path / "out"
    plan = json.loads(migrate(project, out, mode))
    assert (plan["applied"], plan["blockers"]) == (True, [])
    assert plan["declarations_match"] is True
    assert tree(project) == before
    manifest = json.loads((out / "package.json").read_text(encoding="utf-8"))
    expected = {"kind": "type", "from": LIB, "name": "Money"}
    assert manifest["s0ma"]["imports"] == {"Price": expected}
    declarations = [p.read_text(encoding="utf-8") for p in out.rglob("*.d.*ts")]
    assert any(SIGNATURE in text for text in declarations)

    # Anything still pointing at the original project now fails to load.
    moved = project.rename(tmp_path / "moved")
    s0ma(out, "verify", ".")
    s0ma(out, "verify-host", *NODE, *JSON)
    app = out / "compat/src/app.js"
    result = node(tmp_path, "--input-type=module", "-e", RUNTIME, app)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == 750
    assert not (tmp_path / "ran").exists()
    # The package does throw, so its silence above was meaningful.
    assert node(tmp_path, moved / f"node_modules/{LIB}/index.js").returncode != 0
    assert (tmp_path / "ran").exists()


@MODES
def test_missing_type_is_refused_without_side_effects(tmp_path, project, mode):
    change(project / "src/app.ts", "Money", "Missing")
    before = tree(tmp_path)
    assert "Missing" in migrate(project, tmp_path / "out", mode, fails=True)
    assert tree(tmp_path) == before


def test_inline_only_clause_needs_an_initialization_decision(tmp_path, project):
    change(project / "src/app.ts", "import type { Money", "import { type Money")
    response = migrate(project, tmp_path / "out", ("--project",), fails=True)
    assert "initialization" in response
    assert not (tmp_path / "ran").exists()
