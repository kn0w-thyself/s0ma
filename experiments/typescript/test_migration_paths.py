"""Black-box checks of real-world import layouts in s0ma migrate typescript --project."""

import json

import pytest
from test_installed import change, tree
from test_project_migration import node, project, refuse

COMMENTS = ("/*! Licensed under Example-1.0. */", "/** Shared arithmetic helpers. */")
DOUBLE = "export function double(value: number): number {\n  return value * 2;\n}\n"
FILES = {
    "package.json": '{"private": true, "type": "module"}',
    "src/main.ts": "\n".join(COMMENTS)
    + """
import { double } from "./helpers";
import { shift } from "./shift.ts";

export function answer(value: number): number {
  return shift(double(value));
}
""",
    "src/helpers/index.ts": DOUBLE,
    "src/shift.ts": "export function shift(value: number): number {\n  return value + 2;\n}\n",
    "tests/main.test.mjs": """import assert from "node:assert/strict";
import test from "node:test";
import { answer } from "../src/main.js";

test("answer", () => assert.equal(answer(20), 42));
""",
    # Real files outside the source root, so only their location can be refused.
    "scripts/tool.ts": DOUBLE,
    "../outside.ts": DOUBLE,
}
RUNTIME = 'console.log((await import("./compat/src/main.js")).answer(20));'


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "my workspace"
    root.mkdir()
    for name, text in FILES.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
    return root


def test_index_and_ts_imports_run_and_keep_comments(root):
    before, out = tree(root), root.parent / "out"
    data = json.loads(project(root, "--apply", "--output-dir", out))
    assert data["applied"] and data["declarations_match"] and data["blockers"] == []
    assert {f["path"]: f["exports"] for f in data["files"]} == {
        "src/main.ts": ["answer"],
        "src/helpers/index.ts": ["double"],
        "src/shift.ts": ["shift"],
    }
    assert tree(root) == before

    drafts = [p.read_text(encoding="utf-8") for p in out.rglob("*.s0ma") if p.is_file()]
    assert any(all(comment in text for comment in COMMENTS) for text in drafts)

    result = node(out, "--input-type=module", "-e", RUNTIME)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "42"


@pytest.mark.parametrize(
    "specifier",
    [
        "../../outside",
        "../../outside.ts",
        "../scripts/tool.ts",
        "./missing",
        "./missing.ts",
        "unknown-package",
    ],
)
def test_escaping_or_unknown_imports_are_refused(root, specifier):
    change(root / "src/main.ts", '"./helpers"', f'"{specifier}"')
    refuse(root)
    refuse(root, "--apply", "--output-dir", root.parent / "out")
