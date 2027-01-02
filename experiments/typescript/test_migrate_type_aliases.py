"""Black-box checks that type aliases migrate as type-only MODEL cells."""

import json
import re

import pytest
from test_installed import JSON, NODE, report, s0ma, tree
from test_project_migration import node, project, refuse

FILES = {
    "package.json": '{"private": true, "type": "module"}',
    "src/types.ts": """export type Status = "open" | "done";

export type Row<T> = { readonly value: T };

export function label(status: Status): string {
  return "status: " + status;
}
""",
    "src/app.ts": """import type { Row, Status } from "./types.js";

export function finish(row: Row<Status>): Row<Status> {
  return row.value === "done" ? row : { value: "done" };
}
""",
    "tests/app.test.mjs": """import assert from "node:assert/strict";
import test from "node:test";
import { finish } from "../src/app.js";

test("finish closes a row", () => assert.equal(finish({ value: "open" }).value, "done"));
""",
}
EXPORTS = {"src/types.ts": ["Row", "Status", "label"], "src/app.ts": ["finish"]}
RUNTIME = """import { pathToFileURL } from "node:url";
const load = (path) => import(pathToFileURL(path).href);
const [types, app] = await Promise.all(process.argv.slice(1).map(load));
const done = app.finish({ value: "open" });
const keys = [Object.keys(types), Object.keys(app)];
console.log(JSON.stringify([...keys, done, types.label(done.value)]));
"""


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "my workspace"
    for name, text in FILES.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
    return root


def test_aliases_become_type_only_models(root):
    before, out = tree(root), root.parent / "out"
    for args in ((), ("--apply", "--output-dir", out)):
        data = json.loads(project(root, *args))
        assert data["applied"] is bool(args)
        assert data["declarations_match"] is True and data["blockers"] == []
        assert {f["path"]: sorted(f["exports"]) for f in data["files"]} == EXPORTS
        assert tree(root) == before

    text = "\n".join(p.read_text(encoding="utf-8") for p in out.rglob("*.s0ma"))
    for name in ("Status", "Row"):
        # The alias must sit in a model cell, with no nerve header in between.
        cell = rf"^cell {name} :: DOMAIN\n    kind: MODEL\b(?:(?!^(?:cell|nerve)\b).)*?\btype {name}\b"
        assert re.search(cell, text, re.M | re.S | re.I), name
        assert not re.search(rf"^nerve {name}\b", text, re.M | re.I), name

    s0ma(out, "check")
    report(out, "verify-host", *NODE, *JSON)
    paths = [out / "compat/src" / name for name in ("types.js", "app.js")]
    result = node(out, "--input-type=module", "-e", RUNTIME, *paths)
    assert result.returncode == 0, result.stderr
    expected = [["label"], ["finish"], {"value": "done"}, "status: done"]
    assert json.loads(result.stdout) == expected
    result = node(out, "--test", out / "compat/tests/app.test.mjs")
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    "code",
    [
        "export type Bad = Missing;",
        "export type string = number;",
        'export type Twin = "a";\nexport type Twin = "b";',
        # Legal TypeScript, but one name cannot be both a model and a nerve.
        'export type Twin = string;\nexport function Twin(): string { return "x"; }',
        'import type { Status } from "./types.js";\n'
        "export function leak(): unknown { return Status; }",
    ],
)
def test_invalid_or_duplicate_names_are_refused(root, code):
    (root / "src/bad.ts").write_bytes(code.encode())
    refuse(root)
    refuse(root, "--apply", "--output-dir", root.parent / "out")
