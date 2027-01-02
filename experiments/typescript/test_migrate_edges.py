"""Silent-loss checks for the subset that s0ma migrate typescript accepts."""

import json
import re
import subprocess
from pathlib import Path

import pytest
from test_installed import s0ma
from test_migrate_ts import facts, migrate, refuse

LOAD = """import { pathToFileURL } from "node:url";
const app = await import(pathToFileURL(process.argv[1]).href);
const names = Object.keys(app).filter((name) => name !== "__s0ma").sort();
"""
BASE = "export function one(): number {\n  return 1;\n}\n"


def write(tmp_path, sources):
    root = tmp_path / "source"
    for name, code in sources.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(code.encode())
    return root


def evaluate(tmp_path, sources, name, expression):
    """Migrate, rebuild, then return the facts, declarations and runtime value."""
    out = tmp_path / "out"
    root = write(tmp_path, sources)
    files = facts(migrate(tmp_path, root, "--output-dir", out, "--apply"), applied=True)
    s0ma(tmp_path, "--project-root", out, "build")
    built = out / "build" / f"{files[name]['module']}.mjs"
    script = f"{LOAD}console.log(JSON.stringify({expression}));"
    result = subprocess.run(
        ["node", "--input-type=module", "-e", script, built],
        cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return files, out / "build", json.loads(result.stdout)


def test_literal_constants_keep_values_and_visibility(tmp_path):
    code = r"""export const COUNT = -3;
export const BIG = 9007199254740993n;
export const LABEL: string = "a\nb";
export const ON = true;
export const NONE = null;
const RATE = 0.5;
export function scaled(): number { return COUNT * RATE; }
"""
    expression = (
        "[names, app.COUNT, String(app.BIG), app.LABEL, app.ON, app.NONE, app.scaled()]"
    )
    files, _, value = evaluate(tmp_path, {"values.ts": code}, "values.ts", expression)
    public = ["BIG", "COUNT", "LABEL", "NONE", "ON", "scaled"]
    assert sorted(files["values.ts"]["exports"]) == public
    assert value == [public, -3, "9007199254740993", "a\nb", True, None, -1.5]


def test_local_data_table_and_default_keep_their_runtime_shape(tmp_path):
    code = """export const STANDARD = "standard";
export const PLUS = "plus";
const rate = 125;
export const zones = Object.freeze({
  [STANDARD]: { rate, days: [3, 4] },
  [PLUS]: { rate: 320, days: [1] },
});
export const defaultZone = STANDARD;
export function quote(code: keyof typeof zones): number { return zones[code].rate; }
"""
    expression = (
        "[Object.isFrozen(app.zones), app.quote(app.defaultZone), "
        "app.quote(app.PLUS), app.zones.standard.days]"
    )
    _, _, result = evaluate(tmp_path, {"zones.ts": code}, "zones.ts", expression)
    assert result == [True, 125, 320, [3, 4]]


@pytest.mark.parametrize(
    "initializer",
    [
        "Object.freeze({ x: run() })",
        "Object.freeze({ get x() { return run(); } })",
        "Object.freeze({ [run()]: 1 })",
        "Object.freeze([1, run()])",
        "Object.freeze({ ...run() })",
        "run()",
    ],
)
def test_initializers_cannot_call_project_code(tmp_path, initializer):
    source = f"""function run(): any {{ return 1; }}
export const table = {initializer};
"""
    root = write(tmp_path, {"table.ts": source})
    data = json.loads(migrate(tmp_path, root, fails=True))
    assert "plain data" in str(data["blockers"])


def test_shadowed_freeze_is_not_a_data_initializer(tmp_path):
    source = """function factory(): number { return 1; }
const Object = { freeze: factory };
export const table = Object.freeze({foo: 2});
"""
    root = write(tmp_path, {"table.ts": source})
    data = json.loads(migrate(tmp_path, root, fails=True))
    assert any("line 3" in blocker and "plain data" in blocker for blocker in data["blockers"])


def test_aliases_type_imports_and_private_interfaces(tmp_path):
    shapes = """interface Hidden { readonly note: string; }
export interface Tag { readonly id: number; }
export interface Item { readonly price: number; readonly hidden: Hidden; }
export function total(item: Item): number { return item.price * 2; }
"""
    checkout = """import { total as sum, type Tag as Label } from "../shapes.js";
import type { Item } from "../shapes.js";
export function quote(item: Item, label: Label): number { return sum(item) + label.id; }
"""
    sources = {"shapes.ts": shapes, "sub/checkout.ts": checkout}
    expression = '[names, app.quote({price: 4, hidden: {note: "x"}}, {id: 1})]'
    files, build, value = evaluate(tmp_path, sources, "checkout.ts", expression)
    assert value == [["quote"], 9]
    assert sorted(files["shapes.ts"]["exports"]) == ["Item", "Tag", "total"]
    api = (build / f"{files['shapes.ts']['module']}.d.mts").read_text(encoding="utf-8")
    assert "interface Hidden" in api
    assert "export interface Hidden" not in api
    # Without an export list, TypeScript would implicitly export Hidden.
    lists = re.findall(r"^export\s*\{([^}]*)\}", api, re.MULTILINE)
    assert lists and "Hidden" not in " ".join(lists)


@pytest.mark.parametrize(
    "text",
    ["a\n\n\n  b\n", "a  \n   \nb\n", "a\n---\nb\n", "a\r\n\r\nb\r\n", "a\r\r\nb"],
    ids=["blank", "whitespace", "separator", "crlf", "cr-then-crlf"],
)
def test_template_text_is_preserved(tmp_path, text):
    code = f"export function banner(name: string): string {{\n  return `{text}${{name}}`;\n}}\n"
    _, _, value = evaluate(tmp_path, {"text.ts": code}, "text.ts", 'app.banner("x")')
    # JavaScript itself normalizes CRLF inside template literals.
    assert value == text.replace("\r\n", "\n").replace("\r", "\n") + "x"


@pytest.mark.parametrize(
    "prefix",
    [
        'import { join } from "node:path";',
        'import * as npm from "some-package";',
        "// @ts-nocheck",
        "// @ts-ignore",
        '/// <reference lib="es2022" />',
        '"use client";',
        "export { one as two };",
        "export type Id = MissingType;",
        "export const A = 1, B = 2;",
        "export function pick(x: string): string;\nexport function pick(x: any): any { return x; }",
    ],
)
def test_lossy_forms_are_refused(tmp_path, prefix):
    root = write(tmp_path, {"edge.ts": prefix + "\n" + BASE})
    refuse(tmp_path, root, tmp_path / "out")


def test_duplicate_component_names_block_migration(tmp_path):
    root = write(tmp_path, {"first.ts": BASE, "second.ts": BASE})
    report = json.loads(migrate(tmp_path, root, fails=True))
    assert "more than one module" in str(report["blockers"])
    assert not report["applied"]


def test_comparator_rejects_retargeted_types_and_changed_exports():
    # Identical signature text can still name a different Item.
    original = 'import type { Item } from "./cart.js";\nexport declare function fee(x: Item): number;'
    emitted = (
        'import type { Item } from "./cart.mjs";\ndeclare function fee(x: Item): number;\n'
        'export { fee };\nexport declare const __s0ma: { id: string; }[];'
    )
    pairs = [
        {"original": original, "generated": text, "path": name, "targets": {"./cart.js": "./cart.mjs"}}
        for name, text in (
            ("match", emitted),
            ("wrong provider", emitted.replace("cart.mjs", "other.mjs")),
            ("wrong return", emitted.replace("number", "string")),
            ("missing export", emitted.replace("{ fee }", "{}")),
        )
    ]
    result = subprocess.run(
        ["node", "migration.mjs"], cwd=Path(__file__).parent,
        input=json.dumps({"compare": pairs}), text=True, check=True, capture_output=True, timeout=30,
    )
    blockers = json.loads(result.stdout)["blockers"]
    assert [s.split(":")[0] for s in blockers] == ["wrong provider", "wrong return", "missing export"]


def test_regexp_literal_keeps_escapes_and_flags(tmp_path):
    source = r"""const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}t/i;

export function hasDate(text: string): boolean {
  return DATE_PATTERN.test(text);
}
"""
    files, _, values = evaluate(
        tmp_path, {"dates.ts": source}, "dates.ts",
        '[app.hasDate("2026-06-17T"), app.hasDate("xx-06-17T")]',
    )
    assert files["dates.ts"]["exports"] == ["hasDate"]
    assert values == [True, False]
