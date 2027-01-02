"""Black-box checks of keeping only the types of a dependency. No network is used."""

import json

import pytest
import test_migrate_type_deps as deps
from test_installed import JSON, NODE, change, s0ma, tree

STRICT = ("--project",)
SPLIT = (*STRICT, "--split-deps")
FOLDER = f"node_modules/{deps.LIB}"
KEPT = ("package.json", "LICENSE", "index.d.ts")
NATIVE = ("addon.node", "bin/compiler")
# Not text in any encoding the tool could reasonably expect.
PAYLOAD = b"\x00\xff\xfeopaque native payload\x00"

project = deps.project


@pytest.fixture
def native(project):
    """The type-only project, whose package now also ships native binaries."""
    package = project / FOLDER
    (package / "LICENSE").write_bytes(b"MIT License\n")
    (package / "bin").mkdir()
    for name in NATIVE:
        (package / name).write_bytes(PAYLOAD)
    return project


def copies(out):
    """Every folder in the output that holds the dependency."""
    found = [
        path.parent
        for path in out.rglob("package.json")
        if json.loads(path.read_text(encoding="utf-8")).get("name") == deps.LIB
    ]
    assert found
    return found


def test_split_keeps_only_types_and_verifies_alone(tmp_path, native):
    before = tree(native)
    out = tmp_path / "out"
    # Where permissions are enforced, reading a payload now fails the migration.
    try:
        for name in NATIVE:
            (native / FOLDER / name).chmod(0)
        plan = json.loads(deps.migrate(native, out, SPLIT))
    finally:
        for name in NATIVE:
            (native / FOLDER / name).chmod(0o644)
    assert (plan["applied"], plan["blockers"]) == (True, [])
    assert plan["declarations_match"] is True
    assert tree(native) == before

    expected = {name: before[f"{FOLDER}/{name}"] for name in KEPT}
    for folder in copies(out):
        files = {k: v for k, v in tree(folder).items() if v is not None}
        assert files == expected
    # Dropped files must not reappear elsewhere under another name.
    dropped = {before[f"{FOLDER}/{name}"] for name in ("index.js", *NATIVE)}
    assert dropped.isdisjoint(tree(out).values())

    # Anything still pointing at the original project now fails to load.
    native.rename(tmp_path / "moved")
    s0ma(out, "verify", ".")
    s0ma(out, "verify-host", *NODE, *JSON)
    app = out / "compat/src/app.js"
    result = deps.node(tmp_path, "--input-type=module", "-e", deps.RUNTIME, app)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == 750
    assert not (tmp_path / "ran").exists()


def test_declaration_drift_is_rejected(tmp_path, native):
    out = tmp_path / "out"
    deps.migrate(native, out, SPLIT)
    s0ma(out, "verify", ".")
    # The edit still type-checks, so only comparing declarations can catch it.
    for folder in copies(out):
        change(folder / "index.d.ts", "cents: number", "cents: any")
    s0ma(out, "verify", ".", fails=True)


def test_native_package_is_refused_without_the_flag(tmp_path, native):
    before = tree(tmp_path)
    deps.migrate(native, tmp_path / "out", STRICT, fails=True)
    assert tree(tmp_path) == before


def test_runtime_import_of_native_package_fails_closed(tmp_path, native):
    app, package = native / "src/app.ts", native / FOLDER
    value = f'import {{ cents }} from "{deps.LIB}";\n'
    change(app, "import type", value + "import type")
    change(app, "return price.cents", "return cents(price.cents)")
    declared = "export declare function cents(value: number): number;\n"
    change(package / "index.d.ts", "export interface", declared + "export interface")
    (package / "index.js").write_bytes(
        b"export function cents(value) {\n  return value;\n}\n"
    )
    before = tree(tmp_path)
    for mode in (SPLIT, STRICT):
        deps.migrate(native, tmp_path / "out", mode, fails=True)
        assert tree(tmp_path) == before
    # Without the binaries the import is fine, so they alone caused the refusal.
    for name in NATIVE:
        (package / name).unlink()
    plan = json.loads(deps.migrate(native, tmp_path / "out", STRICT))
    assert (plan["applied"], plan["blockers"]) == (True, [])
