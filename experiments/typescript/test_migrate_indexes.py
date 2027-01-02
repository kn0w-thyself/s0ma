"""Black-box checks of s0ma migrate typescript --project --checked-indexes."""

import json

import pytest
from test_installed import JSON, NODE, change, digest, report, s0ma, tree
from test_project_migration import project, refuse

FLAG = "--checked-indexes"
CHECKED = {"noUncheckedIndexedAccess": True}
INFERRED = "export function first(values: number[]) {\n  return values[0];\n}\n"
UNSAFE = INFERRED.replace(") {", "): number {")
SAFE = INFERRED.replace(") {", "): number | undefined {")
TEST = """import assert from "node:assert/strict";
import test from "node:test";
import { first } from "../src/first.js";

test("first", () => assert.deepEqual([first([7]), first([])], [7, undefined]));
"""


def write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())


def configure(root, extra=(), **options):
    options = {"strict": True, **options}
    config = {**dict(extra), "include": ["src"], "compilerOptions": options}
    write(root, "tsconfig.json", json.dumps(config))


@pytest.fixture
def app(tmp_path):
    root = tmp_path / "my app"
    write(root, "package.json", '{"private": true, "type": "module"}')
    write(root, "tests/first.test.mjs", TEST)
    configure(root)
    return root


def apply(root, *args):
    before, out = tree(root), root.parent / "draft"
    plan = json.loads(project(root, *args, "--apply", "--output-dir", out))
    assert plan["applied"] is True and plan["declarations_match"] is True
    assert [(f["path"], f["exports"]) for f in plan["files"]] == [("src/first.ts", ["first"])]
    assert tree(root) == before
    staged = json.loads((out / "tsconfig.json").read_bytes())
    assert staged == {"compilerOptions": CHECKED}
    s0ma(out, "verify", ".")
    report(out, "verify-host", *NODE, *JSON)
    return out, plan


@pytest.mark.parametrize("args, options", [((FLAG,), {}), ((), CHECKED)])
def test_full_mode_checks_indexes_from_flag_or_config(app, args, options):
    write(app, "src/first.ts", UNSAFE)
    # Without the option, this unsafe signature is valid TypeScript.
    assert json.loads(project(app))["declarations_match"] is True
    configure(app, **options)
    refuse(app, *args)
    write(app, "src/first.ts", SAFE)
    apply(app, *args)


def test_incremental_draft_tracks_the_checked_setting(app):
    write(app, "src/first.ts", INFERRED)
    write(app, "src/store.ts", "export class Store { value = 0; }\n")
    # The workspace preset is deliberately not installed.
    extends = {"extends": "@workspace/tsconfig/app.json"}
    configure(app, extends, module="esnext", moduleResolution="bundler")
    out, plan = apply(app, "--incremental", FLAG)
    assert [item["path"] for item in plan["deferred"]] == ["src/store.ts"]
    emitted = [path.read_text(encoding="utf-8") for path in out.rglob("*.d.*ts")]
    assert any("number | undefined" in text for text in emitted)

    first = digest(out)
    change(out / "tsconfig.json", "true", "false")
    s0ma(out, "verify", ".", fails=True)
    s0ma(out, "verify-host", *NODE, *JSON, fails=True)
    # A plain build must not reuse results cached under the old setting.
    s0ma(out, "build")
    assert digest(out) != first
    s0ma(out, "verify", ".")


def test_incremental_detects_local_option_without_loading_preset(app):
    write(app, "src/first.ts", UNSAFE)
    configure(app, {"extends": "./not-installed.json"}, **CHECKED)
    refuse(app, "--incremental")
