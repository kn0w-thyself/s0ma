"""Black-box checks of incremental migration with initializers. No network is used."""

import json
import subprocess

import pytest
from test_installed import JSON, s0ma, tree
from test_migrate_imports import package, write_json
from test_npm_lock import LOCK, install

PLAIN = "export function one(): number {\n  return 1;\n}\n"
SOURCES = {
    "price.ts": """import rounding from "round-lib";

export const PRICE = rounding(12.3);
""",
    "plain.ts": PLAIN,
    "counter.ts": "export class Counter { value = 0; }\n",
}
RUNTIME = """import { pathToFileURL } from "node:url";
const app = await import(pathToFileURL(process.argv[1]).href);
console.log(JSON.stringify(app.PRICE));
"""


def migrate(root, *args, **options):
    args = ("--project", "--apply", "--output-dir", root.parent / "out", *args, *JSON)
    return s0ma(root.parent, "migrate", "typescript", root, *args, **options)


def converted(plan):
    return {item["path"] for item in plan["files"]}


@pytest.fixture
def marker(tmp_path):
    """A file that appears as soon as the npm package is evaluated."""
    return tmp_path / "ran"


@pytest.fixture
def project(tmp_path, marker):
    root = tmp_path / "my app"
    (root / "src").mkdir(parents=True)
    for name, code in SOURCES.items():
        (root / "src" / name).write_bytes(code.encode())
    files = {
        "index.js": (
            'import { writeFileSync } from "node:fs";\n'
            f'writeFileSync({json.dumps(str(marker))}, "");\n'
            "export default function rounding(value) {\n  return Math.round(value);\n}\n"
        ),
        "index.d.ts": "export default function rounding(value: number): number;\n",
    }
    folder = "node_modules/round-lib"
    entry = install(root, folder, package("round-lib", "module", "import"), files)
    identity = {"name": "my-app", "version": "1.0.0"}
    shared = {**identity, "license": "MIT", "dependencies": {"round-lib": "^1.0.0"}}
    write_json(root / "package.json", {**shared, "type": "module"})
    packages = {"": shared, folder: entry}
    write_json(
        root / LOCK,
        {**identity, "lockfileVersion": 3, "requires": True, "packages": packages},
    )
    return root


def test_allowed_initializer_runs_only_on_import(project, marker):
    before = tree(project)
    plan = json.loads(migrate(project, "--incremental", "--allow-initializers"))
    assert plan["applied"] is True
    found = [(item["path"], item["name"], item["line"]) for item in plan["initializers"]]
    assert found == [("src/price.ts", "PRICE", 3)]
    assert converted(plan) == {"src/price.ts", "src/plain.ts"}
    assert "src/counter.ts" in json.dumps(plan["deferred"])
    assert "src/price.ts" not in json.dumps(plan["deferred"])
    assert tree(project) == before
    assert not marker.exists()

    facade = project.parent / "out/compat/src/price.js"
    result = subprocess.run(
        ["node", "--input-type=module", "-e", RUNTIME, facade],
        cwd=project.parent, capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == 12
    assert marker.exists()


def test_initializer_is_not_converted_without_permission(project, marker):
    plan = json.loads(migrate(project, "--incremental"))
    assert converted(plan) == {"src/plain.ts"}
    for name in ("src/price.ts", "src/counter.ts"):
        assert name in json.dumps(plan["deferred"])
    assert not marker.exists()


def test_initializer_blocks_a_complete_migration(project):
    # Only the initializer is left to cause the refusal.
    (project / "src/counter.ts").unlink()
    before = tree(project.parent)
    assert "price.ts" in migrate(project, fails=True)
    assert tree(project.parent) == before


def test_allow_initializers_requires_project(tmp_path):
    source = tmp_path / "plain.mts"
    source.write_bytes(PLAIN.encode())
    before = tree(tmp_path)
    args = ("migrate", "typescript", source, *JSON)
    s0ma(tmp_path, *args)
    s0ma(tmp_path, *args, "--allow-initializers", fails=True)
    assert tree(tmp_path) == before


def test_invalid_ambient_declarations_only_defer_npm_consumers(project, marker):
    path = project / "node_modules/round-lib/index.d.ts"
    path.write_bytes(path.read_bytes() + b"export type Missing = UnknownType;\n")
    plan = json.loads(migrate(project, "--incremental", "--allow-initializers"))
    assert converted(plan) == {"src/plain.ts"}
    assert "TS2304" in str(plan["dependency_blockers"])
    assert not marker.exists()


def test_invalid_package_does_not_exclude_an_independent_locked_import(project, marker):
    path = project / "src/other.ts"
    path.write_bytes(
        b'import { other } from "broken";\nexport function two(): number { return other; }\n'
    )
    folder = "node_modules/broken"
    entry = install(project, folder, package("broken", "module", "import"), {
        "index.js": "export const other = 2;\n",
        "index.d.ts": "export declare const other: UnknownType;\n",
    })
    lock = json.loads((project / LOCK).read_bytes())
    lock["packages"][folder] = entry
    lock["packages"][""]["dependencies"]["broken"] = "1.0.0"
    write_json(project / LOCK, lock)
    write_json(project / "package.json", {**lock["packages"][""], "type": "module"})
    plan = json.loads(migrate(project, "--incremental", "--allow-initializers"))
    assert "TS2304" in str(plan["dependency_blockers"])
    assert converted(plan) == {"src/plain.ts", "src/price.ts"}
    assert not (project.parent / "out" / folder).exists()
    assert not marker.exists()
