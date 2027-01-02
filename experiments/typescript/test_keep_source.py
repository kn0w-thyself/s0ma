"""Black-box checks of s0ma migrate typescript --project --incremental --keep-source."""

import json

import pytest
import test_incremental_migration as incremental
from test_installed import JSON, NODE, report, tree
from test_project_migration import create, node, project, refuse

app = incremental.app
MONEY, TOTAL, STORE = "src/money.ts", "src/cart/total.ts", "src/store.ts"
EXTRA = {
    # Convertible, and two imports away from money.ts.
    "src/invoice.ts": """import { total } from "./cart/total";

export function invoice(price: number): number {
  return total(price, 1);
}
""",
    # Independent of every other module, so it always converts.
    "src/double.ts": "export function double(value: number): number {\n  return value * 2;\n}\n",
}
EXPORTS = {**incremental.CONVERTED, "src/invoice.ts": ["invoice"], "src/double.ts": ["double"]}
RUNTIME = """import { pathToFileURL } from "node:url";
console.log((await import(pathToFileURL(process.argv[1]).href)).double(21));
"""


@pytest.fixture
def workspace(app):
    for name, text in EXTRA.items():
        (app / name).write_bytes(text.encode())
    return app


def keep(*paths):
    return ["--incremental", *(arg for path in paths for arg in ("--keep-source", path))]


@pytest.mark.parametrize("kept, deferred", [
    ([MONEY], {MONEY, TOTAL, "src/invoice.ts"}),
    ([TOTAL], {TOTAL, "src/invoice.ts"}),
    ([STORE, TOTAL, STORE], {TOTAL, "src/invoice.ts"}),
    ([STORE], set()),
])
def test_kept_sources_and_their_importers_are_deferred(tmp_path, workspace, kept, deferred):
    before, out = tree(tmp_path), tmp_path / "draft"
    preview = json.loads(project(workspace, *keep(*kept)))
    assert tree(tmp_path) == before
    output = project(workspace, *keep(*kept), "--apply", "--output-dir", out)
    applied = json.loads(output)
    assert (preview["applied"], applied["applied"]) == (False, True)
    for key in ("files", "deferred", "kept_sources"):
        assert applied[key] == preview[key]
    assert applied["kept_sources"] == sorted(set(kept))
    converted = {name: names for name, names in EXPORTS.items() if name not in deferred}
    assert {item["path"]: item["exports"] for item in applied["files"]} == converted
    deferred = deferred | incremental.DEFERRED
    assert sorted(item["path"] for item in applied["deferred"]) == sorted(deferred)
    assert all(item["reasons"] for item in applied["deferred"])
    for item in applied["deferred"]:
        if item["path"] in kept:
            assert "kept in source by --keep-source" in item["reasons"]

    after = tree(tmp_path)
    assert {name: after[name] for name in before} == before
    assert {name.split("/")[0] for name in after.keys() - before.keys()} == {"draft"}
    scripts = {p for p in (out / "compat/src").rglob("*") if p.suffix in (".js", ".mjs")}
    assert scripts == {out / "compat" / name.replace(".ts", ".js") for name in converted}
    report(out, "verify-host", *NODE, *JSON)
    result = node(out, "--input-type=module", "-e", RUNTIME, out / "compat/src/double.js")
    assert (result.returncode, result.stdout.strip()) == (0, "42"), result.stderr


@pytest.mark.parametrize("path", [
    "src/missing.ts", "src/*.ts", "ROOT/src/money.ts", "../my app/src/money.ts",
    "src/../src/money.ts", "./src/money.ts", "tests/total.test.mjs",
])
def test_inexact_or_unsafe_paths_are_refused(tmp_path, workspace, path):
    path = path.replace("ROOT", workspace.as_posix())
    refuse(workspace, *keep(path))
    # A valid path must not hide an invalid one.
    refuse(workspace, *keep(STORE, path), "--apply", "--output-dir", tmp_path / "draft")


def test_keep_source_requires_incremental(tmp_path):
    root = create(tmp_path / "my workspace")
    assert json.loads(project(root))["blockers"] == []  # Only the flag can be at fault.
    refuse(root, "--keep-source", "src/app.ts")
    refuse(root, "--keep-source", "src/app.ts", "--apply", "--output-dir", tmp_path / "draft")
