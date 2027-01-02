"""Black-box checks of s0ma migrate typescript --project on a whole workspace."""

import hashlib
import json
import subprocess

import pytest
from test_installed import JSON, NODE, change, report, s0ma, tree

ROSTER = ".s0ma/typescript-roster.json"
CUSTOM = ("--source-root", "lib", "--test-root", "checks")
EXPORTS = {
    "app.ts": ["quote"],
    "pricing/index.ts": ["priceCents"],
    "shipping/index.mts": ["freightCents"],
}
FILES = {
    "package.json": '{"private": true, "type": "module"}',
    "SRC/pricing/index.ts": """export function priceCents(cents: number, quantity: number): number {
  return cents * quantity;
}
""",
    "SRC/shipping/index.mts": """import { priceCents } from "../pricing/index.js";

export function freightCents(cents: number, quantity: number): number {
  return priceCents(cents, quantity) >= 5000 ? 0 : 400;
}
""",
    "SRC/app.ts": """import { priceCents } from "./pricing/index.js";
import { freightCents } from "./shipping/index.mjs";

export async function quote(cents: number, quantity: number): Promise<number> {
  return priceCents(cents, quantity) + freightCents(cents, quantity);
}
""",
    "TESTS/app.test.mjs": """import assert from "node:assert/strict";
import test from "node:test";
import { quote } from "../SRC/app.js";

test("quote adds freight", async () => assert.equal(await quote(250, 2), 900));
""",
    "TESTS/index.test.mjs": """import assert from "node:assert/strict";
import test from "node:test";
import { priceCents } from "../SRC/pricing/index.js";
import { freightCents } from "../SRC/shipping/index.mjs";

test("large orders ship free", () => {
  assert.deepEqual([priceCents(2500, 2), freightCents(2500, 2)], [5000, 0]);
});
""",
    # Outside both roots, so this invalid file must not matter.
    "scripts/tool.ts": "export class Broken {",
}
IDENTITY = """import { pathToFileURL } from "node:url";
const load = (path) => import(pathToFileURL(path).href);
const [facade, built] = await Promise.all(process.argv.slice(1).map(load));
const same = Object.keys(facade).map((name) => [name, facade[name] === built[name]]);
console.log(JSON.stringify(same));
"""


def create(root, src="src", tests="tests"):
    for name, text in FILES.items():
        path = root / name.replace("SRC", src).replace("TESTS", tests)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.replace("SRC", src).encode())
    return root


@pytest.fixture
def root(tmp_path):
    return create(tmp_path / "my workspace")


def project(root, *args, **options):
    args = ("migrate", "typescript", root, "--project", *args, *JSON)
    return s0ma(root.parent, *args, **options)


def refuse(root, *args):
    before = tree(root.parent)
    project(root, *args, fails=True)
    assert tree(root.parent) == before


def facts(output, root, src="src", tests="tests", applied=False):
    data = json.loads(output)
    assert data["applied"] is applied and data["declarations_match"] is True
    assert data["blockers"] == []
    # Original tests were not run, so no result may be claimed for them.
    assert not data.get("behavior_verified") and not data.get("tests")
    roster = data["roster"]
    assert (roster["source_root"], roster["test_root"]) == (src, tests)
    files = {f["path"]: f for f in roster["files"] if f["role"] in ("source", "test")}
    sources = {f"{src}/{name}" for name in EXPORTS}
    checks = {f"{tests}/{name}.test.mjs" for name in ("app", "index")}
    assert files.keys() == sources | checks
    assert ("scripts/tool.ts", "outside") in {(f["path"], f["role"]) for f in roster["files"]}
    for path, item in files.items():
        digest = hashlib.sha256((root / path).read_bytes()).hexdigest()
        assert item["sha256"].removeprefix("sha256:") == digest
    roles = [{files[path]["role"] for path in group} for group in (sources, checks)]
    assert len(roles[0]) == len(roles[1]) == 1 and roles[0] != roles[1]
    exports = {f["path"]: f["exports"] for f in data["files"]}
    assert exports == {f"{src}/{name}": names for name, names in EXPORTS.items()}
    assert len({f["module"] for f in data["files"]}) == len(EXPORTS)
    return data


def node(cwd, *args):
    options = {"capture_output": True, "text": True, "encoding": "utf-8"}
    return subprocess.run(["node", *args], cwd=cwd, timeout=60, **options)


def test_preview_then_register(root):
    before = tree(root.parent)
    preview = facts(project(root), root)
    assert tree(root.parent) == before
    assert facts(project(root, "--register"), root)["roster"] == preview["roster"]
    after = tree(root.parent)
    added = {f"{root.name}/{name}" for name in (".s0ma", ROSTER)}
    assert after.keys() - before.keys() == added
    assert {name: after[name] for name in before} == before
    saved = (root / ROSTER).read_text(encoding="utf-8")
    for item in preview["roster"]["files"]:
        assert item["path"] in saved and item["sha256"] in saved
    project(root, "--register")
    assert tree(root.parent) == after


@pytest.mark.parametrize("kind", ["changed", "added", "removed", "edited"])
def test_stale_or_edited_roster_is_refused(root, kind):
    roster = facts(project(root, "--register"), root)["roster"]
    if kind == "changed":
        change(root / "src/app.ts", "export async", "// later\nexport async")
    elif kind == "added":
        (root / "src/new.ts").write_bytes(b"export function one(): number { return 1; }")
    elif kind == "removed":
        (root / "tests/index.test.mjs").unlink()
    else:
        digest = roster["files"][0]["sha256"].removeprefix("sha256:")
        change(root / ROSTER, digest, "0" * 64)
    refuse(root, "--register")
    refuse(root, "--apply", "--output-dir", root.parent / "out")


@pytest.mark.parametrize("passing", [True, False])
@pytest.mark.parametrize("src, tests, args", [("src", "tests", ()), ("lib", "checks", CUSTOM)])
def test_apply_keeps_original_tests_usable(tmp_path, src, tests, args, passing):
    root, out = create(tmp_path / "my workspace", src, tests), tmp_path / "out"
    if args:
        refuse(root)  # The default roots do not exist here.
    if not passing:
        change(root / tests / "app.test.mjs", "900", "901")
    project(root, *args, "--register")
    before = tree(root)
    output = project(root, *args, "--apply", "--output-dir", out)
    data = facts(output, root, src, tests, applied=True)
    assert tree(root) == before
    assert {p.name for p in tmp_path.iterdir()} == {root.name, "out"}
    assert report(out, "score", ".", *JSON)["pending"]
    report(out, "verify-host", *NODE, *JSON)

    compat = out / "compat"
    facades = {f["path"].removesuffix("ts") + "js": f for f in data["files"]}
    originals = {name for name in before if name.endswith(".test.mjs")}
    scripts = {name for name in tree(compat) if name.endswith((".js", ".mjs"))}
    assert scripts == facades.keys() | originals
    for name in originals:
        assert (compat / name).read_bytes() == before[name]
    for name, item in facades.items():
        paths = (compat / name, out / "build" / f"{item['module']}.mjs")
        result = node(out, "--input-type=module", "-e", IDENTITY, *paths)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == [[name, True] for name in item["exports"]]
    result = node(out, "--test", *sorted((compat / tests).glob("*.test.mjs")))
    assert (result.returncode == 0) == passing, result.stdout + result.stderr
    assert "quote adds freight" in result.stdout


@pytest.mark.parametrize(
    "code",
    [
        'import { writeFileSync } from "node:fs";\nwriteFileSync(MARKER, "");',
        'import { tool } from "../../scripts/tool.js";\nexport function f(): number { return tool(); }',
        "export class Counter { value = 0; }",
        'export function wrong(): number { return "text"; }',
    ],
)
def test_blockers_never_run_or_write(root, code):
    path = root / "src/extra/index.ts"
    path.parent.mkdir()
    marker = json.dumps(str(root.parent / "ran"))
    path.write_bytes(code.replace("MARKER", marker).encode())
    refuse(root)
    refuse(root, "--apply", "--output-dir", root.parent / "out")


def test_unsafe_requests_are_refused(root):
    taken = root.parent / "taken"
    taken.mkdir()
    refuse(root, "--apply")
    refuse(root, "--register", "--apply", "--output-dir", root.parent / "out")
    for out in (taken, root / "src/out"):
        refuse(root, "--apply", "--output-dir", out)
    change(root / "package.json", '"module"', '"unknown"')
    refuse(root)


def test_inventory_is_independent_of_conversion(root):
    source = root / "src/app.ts"
    source.write_bytes(b"unsupported & broken!")
    before = tree(root.parent)
    data = json.loads(project(root, "--inventory"))
    assert data["roster"] and not data["registered"] and not data["declarations_match"]
    assert tree(root.parent) == before
    assert json.loads(project(root, "--inventory", "--register"))["registered"]
    refuse(root)
    refuse(root, "--inventory", "--apply", "--output-dir", root.parent / "out")
    for flag in ("--register", "--inventory", "--source-root=src", "--test-root=tests"):
        s0ma(root.parent, "migrate", "typescript", root, flag, fails=True)


def test_published_entry_and_original_out_dir(root):
    package = {
        "name": "quote-app", "type": "module", "main": "./dist/app.js", "types": "./dist/app.d.ts",
        "exports": {".": {"types": "./dist/app.d.ts", "require": "./dist/app.js",
                          "default": "./dist/pricing/index.js"}},
    }
    (root / "package.json").write_bytes(json.dumps(package).encode())
    config = {
        "include": ["./src/**/*"],
        "compilerOptions": {
            "module": "nodenext", "target": "es2022", "strict": True,
            "rootDir": "./src", "outDir": "dist", "declaration": True,
        },
    }
    (root / "tsconfig.json").write_bytes(json.dumps(config).encode())
    change(root / "tests/app.test.mjs", "../src/app.js", "../dist/app.js")
    out = root.parent / "draft"
    project(root, "--apply", "--output-dir", out)
    assert (out / "compat/dist/app.d.ts").is_file()
    assert json.loads((out / "compat/package.json").read_bytes()) == dict(package, private=True)
    result = node(out, "--test", "compat/tests/app.test.mjs")
    assert result.returncode == 0, result.stderr
    result = node(out / "compat", "-p", 'typeof require("quote-app").quote')
    assert result.stdout.strip() == "function", result.stderr
    result = node(out, "-p", 'require("./compat").quote === require("./build/app.mjs").quote')
    assert result.stdout.strip() == "true", result.stderr


@pytest.mark.parametrize("options", [
    {"outDir": "dist"}, {"rootDir": "src", "outDir": "../../escape"},
    {"rootDir": "src", "outDir": "node_modules/pkg"}, {"rootDir": "src", "outDir": "tests"},
    {"plugins": [{"name": "untrusted"}]}, {"rootDir": "other"}, {"target": "es5"},
])
def test_project_rejects_unsafe_or_incompatible_config(root, options):
    (root / "tsconfig.json").write_bytes(json.dumps({"compilerOptions": options}).encode())
    refuse(root, "--apply", "--output-dir", root.parent / "draft")


def test_unmapped_package_entry_refuses_publication(root):
    (root / "package.json").write_bytes(b'{"type":"module","main":"dist/missing.js"}')
    refuse(root, "--apply", "--output-dir", root.parent / "draft")


def test_config_allows_jsonc(root):
    (root / "tsconfig.json").write_bytes("""\ufeff{
        // Keep the glob intact.
        "include": ["src/**/*", /* comment */ ],
        "compilerOptions": {"rootDir": "src",}, // trailing
    }""".encode())
    assert json.loads(project(root))["declarations_match"]


@pytest.mark.parametrize("text", [
    '{"compilerOptions":{},"compilerOptions":{}}',
    '{"include":["src",,]}',
    '{/* unclosed }',
    '{"include": ["src"], "compilerOptions": {"strict":true,"str\\u0069ct":false}}',
])
def test_malformed_config_fails_closed(root, text):
    (root / "tsconfig.json").write_bytes(text.encode())
    refuse(root)


def test_same_stem_require_entry_shares_the_esm_instance(root):
    package = {
        "name": "quote-app", "type": "module", "main": "./src/index.cjs",
        "exports": {
            ".": {"import": "./src/index.js", "require": "./src/index.cjs"},
            "./price": {"import": "./src/pricing/index.js", "require": "./src/pricing/index.cjs"},
        },
    }
    (root / "src/index.ts").write_bytes(b'export * from "./app.js";\n')
    (root / "package.json").write_bytes(json.dumps(package).encode())
    out = root.parent / "draft"
    plan = json.loads(project(root, "--apply", "--output-dir", out))
    paths = {entry["path"] for entry in plan["compatibility"]}
    assert {"compat/src/index.cjs", "compat/src/pricing/index.cjs"} <= paths
    script = """import {createRequire} from "node:module";
import assert from "node:assert/strict";
const require = createRequire(import.meta.url);
for (const [path, name] of [["quote-app", "quote"], ["quote-app/price", "priceCents"]]) {
  const imported = await import(path);
  assert.deepEqual(Object.keys(require(path)), [name]);
  assert.equal(imported[name], require(path)[name]);
}
assert.equal(await require("./").quote(100, 2), 600);"""
    result = node(out / "compat", "--input-type=module", "-e", script)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("wrong", ["./src/other.cjs", "../src/app.cjs", "./src/app.mjs"])
def test_require_entry_must_match_an_existing_esm_entry(root, wrong):
    package = {"type": "module", "exports": {"import": "./src/app.js", "require": wrong}}
    (root / "package.json").write_bytes(json.dumps(package).encode())
    refuse(root)
