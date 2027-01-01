"""Black-box check of two versions of one package in pnpm. No network is used."""

import json
import subprocess

import pytest
from test_installed import change, s0ma, tree
from test_migrate_imports import RUNTIME, package
from test_migrate_pnpm import LOCK, link, migrate, workspace  # noqa: F401
from test_migrate_pnpm_isolated import STORE, isolated  # noqa: F401
from test_npm_lock import install, set_json

NAME = "round-lib"
NEW_STORE = STORE.replace("1.0.0", "2.0.0")
# Unlike 1.0.0, this version requires a step, in both its types and its result.
NEW_FILES = {
    "index.js": (
        "module.exports = function round(value, step) {\n"
        "  return Math.round(value / step) * step;\n};\n"
    ),
    "index.d.ts": (
        "declare function round(value: number, step: number): number;\n"
        "export = round;\n"
    ),
}
LOCK_EDITS = (
    (
        "version: link:../math\n",
        "version: link:../math\n"
        "      round-lib:\n        specifier: 2.0.0\n        version: 2.0.0\n",
    ),
    (
        "snapshots:\n",
        "  round-lib@2.0.0:\n"
        "    resolution: {integrity: sha512-" + "Q" * 86 + "==}\n\nsnapshots:\n",
    ),
    (
        "  round-lib@1.0.0: {}\n",
        "  round-lib@1.0.0: {}\n\n  round-lib@2.0.0: {}\n",
    ),
)


@pytest.fixture
def versions(isolated):  # noqa: F811
    """The app uses round-lib 2.0.0 while its math helper keeps using 1.0.0."""
    app = isolated / "packages/app"
    manifest = {**package(NAME, "commonjs", "default"), "version": "2.0.0"}
    install(isolated, NEW_STORE, manifest, NEW_FILES)
    link(isolated / NEW_STORE, app / "node_modules" / NAME)
    set_json(app / "package.json", ("dependencies", NAME), "2.0.0")
    for old, new in LOCK_EDITS:
        change(isolated / LOCK, old, new)
    source = app / "src/app.ts"
    change(source, "\n\nexport", f'\nimport round from "{NAME}";\n\nexport')
    change(source, "return cents(amount) + 1;", "return round(cents(amount) + 1, 10);")
    return isolated


def test_each_importer_keeps_its_own_version(tmp_path, versions):
    before = tree(versions)
    plan = json.loads(migrate(versions, "out"))
    assert plan["applied"] is True and plan["declarations_match"] is True
    assert plan["blockers"] == []
    assert tree(versions) == before

    # Anything still pointing at the original workspace now fails to load.
    versions.rename(tmp_path / "moved")
    out = tmp_path / "out"
    s0ma(out, "verify", ".")
    args = ["node", "--input-type=module", "-e", RUNTIME, out / "compat/src/app.js"]
    options = {"capture_output": True, "text": True, "encoding": "utf-8", "timeout": 60}
    result = subprocess.run(args, cwd=tmp_path, **options)
    assert result.returncode == 0, result.stderr
    # 1.0.0 gives 234 in math, then 2.0.0 rounds 235 to 240 in the app.
    # Only 1.0.0 would give 235; 2.0.0 in math would give NaN, printed as null.
    assert json.loads(result.stdout) == 240
