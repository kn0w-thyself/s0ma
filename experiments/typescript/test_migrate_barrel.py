"""Black-box checks of migrating a project with a barrel. No compiler is imported."""

import json
import re
import subprocess

import pytest
from test_installed import s0ma, tree
from test_migrate_ts import migrate

FILES = {
    "package.json": '{"type":"module"}\n',
    "src/a.ts": """export interface Model {
  readonly price: number;
  readonly quantity: number;
}

export function total(item: Model): number {
  return item.price * item.quantity;
}

export function internal(): number {
  return 1;
}
""",
    "src/other.ts": """export function twice(value: number): number {
  return value * 2;
}
""",
    "src/index.ts": """export { total as orderTotal, type Model } from './a.js';
export * from './other.js';
""",
}
RUNTIME = """import { pathToFileURL } from "node:url";
const load = (path) => import(pathToFileURL(path).href);
const [api, ...built] = await Promise.all(process.argv.slice(1).map(load));
const converted = new Set(built.flatMap((module) => Object.values(module)));
const same = Object.values(api).every((value) => converted.has(value));
const results = [api.orderTotal({ price: 2, quantity: 3 }), api.twice(4)];
console.log(JSON.stringify([Object.keys(api), same, results]));
"""


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "my project"
    (root / "src").mkdir(parents=True)
    for name, text in FILES.items():
        (root / name).write_bytes(text.encode())
    return root


def test_barrel_keeps_the_public_api(tmp_path, project):
    before = tree(tmp_path)
    out = tmp_path / "out"
    args = ("--project", "--output-dir", out)
    migrate(tmp_path, project, *args)
    assert tree(tmp_path) == before
    migrate(tmp_path, project, *args, "--apply")
    after = tree(tmp_path)
    assert {name: after[name] for name in before} == before
    s0ma(tmp_path, "--project-root", out, "build")

    types = (out / "compat/src/index.d.ts").read_text(encoding="utf-8")
    assert re.search(r"\bModel\b", types)
    assert "__s0ma" not in types
    built = sorted((out / "build").rglob("*.mjs"))
    barrel = out / "compat/src/index.js"
    result = subprocess.run(
        ["node", "--input-type=module", "-e", RUNTIME, barrel, *built],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [["orderTotal", "twice"], True, [6, 8]]


@pytest.mark.parametrize(
    "code",
    [
        "export { missing } from './a.js';",
        "export * from './missing.js';",
        "(globalThis as any).process.getBuiltinModule('fs').writeFileSync(MARKER, '');",
        "export function local(): number { return 1; }",
    ],
    ids=["missing-name", "missing-module", "side-effect", "mixed-code"],
)
def test_impure_or_invalid_barrel_is_refused(tmp_path, project, code):
    marker = json.dumps(str(tmp_path / "ran"))
    text = FILES["src/index.ts"] + code.replace("MARKER", marker) + "\n"
    (project / "src/index.ts").write_bytes(text.encode())
    before = tree(tmp_path)
    args = ("--project", "--output-dir", tmp_path / "out")
    for extra in ((), ("--apply",)):
        migrate(tmp_path, project, *args, *extra, fails=True)
        # An executed side effect would leave its marker in this tree.
        assert tree(tmp_path) == before
