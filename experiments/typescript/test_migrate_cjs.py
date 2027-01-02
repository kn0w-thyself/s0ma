"""Black-box checks of migrating CommonJS projects. No network is used."""

import json
import subprocess

import pytest
from test_installed import JSON, NODE, report, tree
from test_migrate_ts import migrate

HELPER = "export function double(value: number): number {\n  return value * 2;\n}\n"
APP = """import { double } from "./helper.js";

export function quadruple(value: number): number {
  return double(double(value));
}
"""
# Printing every exported name also reveals leaked __s0ma internals.
BEHAVIOR = """const helper = require("../src/helper.js");
const app = require("../src/app.cjs");
const names = (module) =>
  Object.getOwnPropertyNames(module).filter((name) => name !== "__esModule");
const values = [helper.double(4), app.quadruple(3)];
console.log(JSON.stringify([names(helper), names(app), values]));
"""
ONE = "export function one(): number { return 1; }\n"


@pytest.fixture(params=["commonjs", None], ids=["commonjs", "absent"])
def project(tmp_path, request):
    root = tmp_path / "my project"
    manifest = {"name": "cjs-fixture", "version": "1.0.0", "private": True}
    if request.param:
        manifest["type"] = request.param
    for name, text in {
        "package.json": json.dumps(manifest, indent=2) + "\n",
        "src/helper.ts": HELPER,
        "src/app.cts": APP,
        "tests/behavior.cjs": BEHAVIOR,
    }.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
    return root


def test_commonjs_callers_keep_working(tmp_path, project):
    before = tree(project)
    out = tmp_path / "out"
    args = ("--project", "--apply", "--output-dir", out)
    data = json.loads(migrate(tmp_path, project, *args))
    assert data["applied"] is True
    assert data["blockers"] == []
    assert tree(project) == before
    report(out, "verify-host", *NODE, *JSON)

    assert (out / "compat/src/helper.js").is_file()
    assert (out / "compat/src/app.cjs").is_file()
    behavior = out / "compat/tests/behavior.cjs"
    assert behavior.read_bytes() == BEHAVIOR.encode()
    result = subprocess.run(
        ["node", behavior],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [["double"], ["quadruple"], [8, 12]]


# The declarations keep missing Node types from being the reason for refusal.
@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("legacy.cjs", "exports.one = () => 1;\n"),
        ("legacy.cts", f"declare const module: any;\n{ONE}module.exports = {{ one }};\n"),
        ("legacy.cts", f'declare const require: any;\n{ONE}require("./helper.js");\n'),
    ],
    ids=["untyped", "module-exports", "raw-require"],
)
def test_raw_commonjs_is_refused(tmp_path, project, name, code):
    (project / "src" / name).write_bytes(code.encode())
    before = tree(tmp_path)
    args = ("--project", "--output-dir", tmp_path / "out")
    for apply in ((), ("--apply",)):
        assert name in migrate(tmp_path, project, *args, *apply, fails=True)
        assert tree(tmp_path) == before
