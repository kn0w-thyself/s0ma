"""Black-box checks of migrating a project with npm imports. No network is used."""

import json
import shutil
import subprocess

import pytest
from test_installed import JSON, s0ma, tree
from test_npm_lock import LOCK, install

SCRIPT = "do-not-inherit"
APP = """import { cents as price } from "money-lib";
import round from "round-lib";

export function total(amount: number): number {
  return round(price(amount));
}
"""
RUNTIME = """import { pathToFileURL } from "node:url";
const app = await import(pathToFileURL(process.argv[1]).href);
console.log(JSON.stringify(app.total(2.344)));
"""


def package(name, kind, condition):
    return {
        "name": name,
        "version": "1.0.0",
        "type": kind,
        "license": "MIT",
        "exports": {".": {"types": "./index.d.ts", condition: "./index.js"}},
    }


def write_json(path, data):
    path.write_bytes((json.dumps(data, indent=2) + "\n").encode())


def migrate(root, out, **options):
    args = ("--project", "--apply", "--output-dir", out, *JSON)
    return s0ma(root.parent, "migrate", "typescript", root, *args, **options)


@pytest.fixture
def marker(tmp_path):
    """A file that appears as soon as the application's imports are evaluated."""
    return tmp_path / "ran"


@pytest.fixture
def project(tmp_path, marker):
    root = tmp_path / "my app"
    (root / "src").mkdir(parents=True)
    (root / "src/app.ts").write_bytes(APP.encode())
    money = {
        "index.js": (
            'import { writeFileSync } from "node:fs";\n'
            f'writeFileSync({json.dumps(str(marker))}, "");\n'
            "export function cents(value) {\n  return value * 100;\n}\n"
        ),
        "index.d.ts": "export declare function cents(value: number): number;\n",
    }
    rounding = {
        "index.js": (
            "module.exports = function round(value) {\n"
            "  return Math.round(value);\n};\n"
        ),
        "index.d.ts": (
            "declare function round(value: number): number;\nexport = round;\n"
        ),
    }
    packages = {
        f"node_modules/{manifest['name']}": install(
            root, f"node_modules/{manifest['name']}", manifest, files
        )
        for manifest, files in (
            (package("money-lib", "module", "import"), money),
            (package("round-lib", "commonjs", "default"), rounding),
        )
    }
    identity = {"name": "my-app", "version": "1.0.0"}
    shared = {
        **identity,
        "license": "MIT",
        "dependencies": {"money-lib": "^1.0.0", "round-lib": "^1.0.0"},
    }
    scripts = {name: f"node {SCRIPT}.js" for name in ("build", "test")}
    write_json(
        root / "package.json", {**shared, "type": "module", "scripts": scripts}
    )
    write_json(
        root / LOCK,
        {
            **identity,
            "lockfileVersion": 3,
            "requires": True,
            "packages": {"": shared, **packages},
        },
    )
    return root


def test_project_imports_work_without_the_original(tmp_path, project, marker):
    before = tree(project)
    out = tmp_path / "out"
    plan = json.loads(migrate(project, out))
    assert plan["applied"] is True
    assert plan["blockers"] == []
    assert plan["declarations_match"] is True
    assert not marker.exists()
    assert tree(project) == before
    assert (out / "package.json").is_file()
    for manifest in out.rglob("package.json"):
        assert SCRIPT not in manifest.read_text(encoding="utf-8"), manifest

    # Anything still pointing at the original project now fails to load.
    shutil.rmtree(project)
    result = subprocess.run(
        ["node", "--input-type=module", "-e", RUNTIME, out / "compat/src/app.js"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    # The result is only right when both packages are called.
    assert json.loads(result.stdout) == 234
    # The marker does work, so its absence above was meaningful.
    assert marker.exists()


def test_project_without_lock_is_refused(tmp_path, project):
    (project / LOCK).unlink()
    before = tree(tmp_path)
    assert "package-lock" in migrate(project, tmp_path / "out", fails=True)
    assert tree(tmp_path) == before
