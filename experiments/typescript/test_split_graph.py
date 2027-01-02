"""Black-box checks of splitting type-only npm graphs from runtime ones. No network is used."""

import json

from test_installed import JSON, NODE, change, s0ma, tree
from test_migrate_imports import package
from test_migrate_type_deps import (  # noqa: F401
    LIB,
    RUNTIME,
    SIGNATURE,
    migrate,
    node,
    project,
)
from test_npm_lock import LOCK, install, set_json

UNITS = "units"
TOOL = "build-tool"
UNIT = f'import("{UNITS}").Unit'
UNIT_TYPE = "export type Unit = number;\n"
LIB_MARK = "type-only package was evaluated"  # Thrown by the shared fixture.
UNITS_MARK = "units was evaluated"
TOOL_MARK = "unreferenced tool payload"


def add(root, name, files, **extra):
    """Install and lock one more package."""
    folder = f"node_modules/{name}"
    manifest = {**package(name, "module", "import"), **extra}
    set_json(root / LOCK, ("packages", folder), install(root, folder, manifest, files))


def depend(root, *names):
    """Make the library use the transitive type and declare its dependencies."""
    folder = f"node_modules/{LIB}"
    dependencies = {name: "^1.0.0" for name in names}
    set_json(root / folder / "package.json", ("dependencies",), dependencies)
    set_json(root / LOCK, ("packages", folder, "dependencies"), dependencies)
    change(root / folder / "index.d.ts", "number", UNIT)


def contents(root):
    return [path.read_bytes() for path in root.rglob("*") if path.is_file()]


def split(root, out):
    """Migrate, take the original project away, and return the computed total."""
    before = tree(root)
    plan = json.loads(migrate(root, out, ("--project", "--split-deps")))
    assert (plan["applied"], plan["blockers"]) == (True, [])
    assert tree(root) == before
    declarations = [p.read_text(encoding="utf-8") for p in out.rglob("*.d.*ts")]
    assert any(SIGNATURE in text for text in declarations)

    root.rename(root.with_name("moved"))
    s0ma(out, "verify", ".")
    s0ma(out, "verify-host", *NODE, *JSON)
    app = out / "compat/src/app.js"
    result = node(root.parent, "--input-type=module", "-e", RUNTIME, app)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout), plan


def test_type_graph_keeps_only_declarations(tmp_path, project):  # noqa: F811
    script = f'throw new Error("{UNITS_MARK}");\n'
    add(project, UNITS, {"index.js": script, "index.d.ts": UNIT_TYPE})
    tool = {
        "index.js": f"// {TOOL_MARK}\nexport {{}};\n",
        "index.d.ts": f"// {TOOL_MARK}\nexport {{}};\n",
        "tool.node": f"\0{TOOL_MARK}\0",
    }
    add(project, TOOL, tool, description=TOOL_MARK)
    depend(project, UNITS, TOOL)
    marks = [mark.encode() for mark in (LIB_MARK, UNITS_MARK, TOOL_MARK)]
    # Every marker is installed, so its absence from the output is meaningful.
    installed = contents(project)
    assert all(any(mark in data for data in installed) for mark in marks)

    out = tmp_path / "out"
    value, plan = split(project, out)
    assert value == 750
    pins = plan["npm"]["packages"]
    assert set(pins) == {LIB, UNITS}
    assert pins[LIB]["omittedDependencies"] == [TOOL]
    assert all(pin["role"] == "declarations" and pin["bytes"] > 0 for pin in pins.values())
    migrated = contents(out)
    assert any(UNIT_TYPE.strip().encode() in data for data in migrated)
    assert not any(mark in data for data in migrated for mark in marks)
    paths = [path.relative_to(out).as_posix() for path in out.rglob("*")]
    assert not [path for path in paths if TOOL in path or path.endswith(".node")]
    assert not (tmp_path / "ran").exists()


def test_value_import_keeps_the_runtime_graph(tmp_path, project):  # noqa: F811
    script = "export const factor = 2;\n"
    types = UNIT_TYPE + "export declare const factor: number;\n"
    add(project, UNITS, {"index.js": script, "index.d.ts": types})
    depend(project, UNITS)
    folder = project / "node_modules" / LIB
    (folder / "index.js").write_bytes(
        f'import {{ factor }} from "{UNITS}";\n'.encode()
        + b"export function scale(cents) {\n  return cents * factor;\n}\n"
    )
    with (folder / "index.d.ts").open("ab") as file:
        file.write(f"export declare function scale(cents: {UNIT}): {UNIT};\n".encode())
    app = project / "src/app.ts"
    value = f'\nimport {{ scale }} from "{LIB}";\n\nexport function'
    change(app, "\n\nexport function", value)
    change(app, "price.cents", "scale(price.cents)")
    # Only the code of both packages together doubles the price.
    value, plan = split(project, tmp_path / "out")
    assert value == 1500
    assert {p["role"] for p in plan["npm"]["packages"].values()} == {"runtime"}


def test_declaration_edges_allow_escapes_and_directives():
    from s0ma_dsl.typescript import locked
    from s0ma_dsl.typescript.workspace import _type_edges

    declared = {"tool": "*", "units": "*", "@types/ambient": "*", "plugin": "*"}
    meta = {"dependencies": declared, "peerDependencies": {"plugin": "^1"}}

    def selected(text):
        return _type_edges({"a.d.ts": text}, declared, locked._ranges(meta, "test"), meta)

    assert selected(br'/** C:\Libraries\Code */') == {"plugin", "@types/ambient"}
    for reference in (
        br'/// <reference types="units" />',
        br'export type V = import("units/subpath").Unit',
        br'import type { Unit } from "un\its"',
        br'import type { Unit } from "\u0075nits"',
        b'import type { Unit } from "un\\\nits"',
    ):
        assert "units" in selected(reference)
