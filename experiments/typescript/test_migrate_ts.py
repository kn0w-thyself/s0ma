"""Black-box checks of s0ma migrate typescript. No compiler module is imported."""

import json
import os
import subprocess
from pathlib import Path

import pytest
from test_installed import JSON, NODE, report, s0ma, tree

MATH = """export interface Item {
  readonly price: number;
  readonly quantity: number;
}

function to_cents(value: number): number {
  return value * 100;
}

export function total(item: Item): number {
  return to_cents(item.price) * item.quantity;
}
"""
QUOTE = """import { total } from "./math.js";

export async function quote(price: number, quantity: number): Promise<number> {
  return total({ price, quantity });
}
"""
RUNTIME = """import { pathToFileURL } from "node:url";
const load = (path) => import(pathToFileURL(path).href);
const [math, app] = await Promise.all(process.argv.slice(1).map(load));
const pending = app.quote(2, 3);
const total = math.total({ price: 2, quantity: 4 });
console.log(JSON.stringify([total, pending instanceof Promise, await pending]));
"""


def migrate(cwd, src, *args, **options):
    return s0ma(cwd, "migrate", "typescript", src, *args, *JSON, **options)


def refuse(cwd, src, out):
    """Neither preview nor apply may succeed or change anything."""
    before = tree(cwd)
    for args in ((), ("--apply",)):
        migrate(cwd, src, "--output-dir", out, *args, fails=True)
        assert tree(cwd) == before


def facts(output, applied):
    data = json.loads(output)
    assert data["applied"] is applied
    assert data["blockers"] == []
    return {Path(item["path"]).name: item for item in data["files"]}


@pytest.fixture
def src(tmp_path):
    root = tmp_path / "my source"
    root.mkdir()
    (root / "math.ts").write_bytes(MATH.encode())
    (root / "quote.ts").write_bytes(QUOTE.encode())
    return root


def test_preview_is_read_only(tmp_path, src):
    before = tree(tmp_path)
    for args in ((), ("--output-dir", tmp_path / "out")):
        files = facts(migrate(tmp_path, src, *args), applied=False)
        assert files.keys() == {"math.ts", "quote.ts"}
        # The private helper is not part of the public API.
        assert sorted(files["math.ts"]["exports"]) == ["Item", "total"]
        assert files["quote.ts"]["exports"] == ["quote"]
        assert tree(tmp_path) == before


def test_apply_builds_a_working_and_honest_project(tmp_path, src):
    before = tree(tmp_path)
    out = tmp_path / "out"
    preview = facts(migrate(tmp_path, src, "--output-dir", out), applied=False)
    output = migrate(tmp_path, src, "--output-dir", out, "--apply")
    files = facts(output, applied=True)
    assert files == preview
    receipt = json.loads((out / "s0ma-migration.json").read_bytes())
    assert receipt == json.loads(output)
    assert receipt["declarations_match"] and not receipt["behavior_verified"]
    assert report(out, "score", ".", *JSON)["pending"]
    assert "pending" in s0ma(out, "build", "--mode", "strict", fails=True).lower()
    after = tree(tmp_path)
    assert {name: after[name] for name in before} == before
    assert {name.split("/")[0] for name in after.keys() - before.keys()} == {"out"}

    sources = [p.read_text(encoding="utf-8") for p in out.rglob("*.s0ma")]
    assert any("interface Item" in text for text in sources)
    nerves = [text for text in sources if "\nnerve " in text]
    assert nerves
    for text in nerves:
        assert "pending" in text.lower()
        # Nobody has stated these contracts, so none may be invented.
        for line in map(str.strip, text.splitlines()):
            if line.startswith(("expects:", "guarantees:")):
                assert line.endswith(": none") or "pending" in line.lower(), line

    s0ma(tmp_path, "--project-root", out, "build")
    report(out, "verify-host", *NODE, *JSON)
    built = [
        out / "build" / f"{files[name]['module']}.mjs" for name in ("math.ts", "quote.ts")
    ]
    result = subprocess.run(
        ["node", "--input-type=module", "-e", RUNTIME, *built],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [800, True, 600]


def test_single_mts_file(tmp_path):
    source = tmp_path / "only.mts"
    source.write_bytes(MATH.encode())
    files = facts(migrate(tmp_path, source), applied=False)
    assert sorted(files["only.mts"]["exports"]) == ["Item", "total"]
    script = source.rename(tmp_path / "only.js")
    refuse(tmp_path, script, tmp_path / "out")


def test_top_level_side_effects_never_run(tmp_path, src):
    marker = json.dumps(str(tmp_path / "ran"))
    for code in (
        f'import {{ writeFileSync }} from "node:fs";\nwriteFileSync({marker}, "");\n',
        f'(globalThis as any).process.getBuiltinModule("fs").writeFileSync({marker}, "");\n',
    ):
        (src / "effect.ts").write_bytes((code + MATH).encode())
        refuse(tmp_path, src, tmp_path / "out")


@pytest.mark.parametrize(
    "code",
    [
        "export class Counter { value = 0; }",
        "export enum Color { Red }",
        "export default function (): number { return 1; }",
        "export function broken(: number {",
        'export function wrong(): number { return "text"; }',
        'import { missing } from "./math.js";\nexport function f(): number { return missing(); }',
    ],
)
def test_unsupported_or_invalid_code_is_refused(tmp_path, src, code):
    (src / "bad.ts").write_bytes(code.encode())
    refuse(tmp_path, src, tmp_path / "out")


def test_existing_or_nested_destination_is_refused(tmp_path, src):
    out = tmp_path / "out"
    out.mkdir()
    args = ("--output-dir", out, "--apply")
    for name in (None, "keep.txt"):
        if name:
            (out / name).write_bytes(b"mine")
        before = tree(tmp_path)
        migrate(tmp_path, src, *args, fails=True)
        assert tree(tmp_path) == before
    refuse(tmp_path, src, src / "out")


@pytest.mark.skipif(os.name == "nt", reason="symlinks need extra privileges")
@pytest.mark.parametrize("kind", ["root", "file", "output"])
def test_symlinks_are_refused(tmp_path, src, kind):
    source, out = src, tmp_path / "out"
    if kind == "root":
        source = tmp_path / "linked"
        source.symlink_to(src, target_is_directory=True)
    elif kind == "file":
        outside = tmp_path / "outside.ts"
        outside.write_bytes(b"export function one(): number { return 1; }")
        (src / "linked.ts").symlink_to(outside)
    else:
        out.symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    before = tree(tmp_path)
    migrate(tmp_path, source, "--output-dir", out, "--apply", fails=True)
    assert tree(tmp_path) == before
