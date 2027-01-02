"""Black-box checks of --incremental --split-deps with a native npm package."""

import json

import pytest
from test_installed import JSON, NODE, s0ma, tree
from test_migrate_type_deps import LIB, migrate, project  # noqa: F401

MODE = ("--project", "--incremental", "--split-deps")
VALUE = f"""import {{ rate }} from "{LIB}";

export function tax(value: number): number {{
  return value * rate;
}}
"""


@pytest.fixture
def mixed(project):  # noqa: F811
    package = project / "node_modules" / LIB
    (package / "addon.node").write_bytes(b"\x00native addon\x00")
    with (package / "index.js").open("ab") as file:
        file.write(b"export const rate = 2;\n")
    with (package / "index.d.ts").open("ab") as file:
        file.write(b"export declare const rate: number;\n")
    (project / "src/tax.ts").write_bytes(VALUE.encode())
    return project


def test_only_the_value_import_is_deferred(tmp_path, mixed):
    before, out = tree(mixed), tmp_path / "out"
    plan = json.loads(migrate(mixed, out, MODE))
    assert (plan["applied"], plan["blockers"]) == (True, [])
    assert plan["declarations_match"] is True
    assert [item["path"] for item in plan["files"]] == ["src/app.ts"]
    assert [item["path"] for item in plan["deferred"]] == ["src/tax.ts"]
    assert any("Only type imports" in r for r in plan["deferred"][0]["reasons"])
    assert "(runtime)" in plan["dependency_blockers"][0]
    assert plan["npm"]["packages"][LIB]["role"] == "declarations"

    s0ma(out, "verify", ".")
    s0ma(out, "verify-host", *NODE, *JSON)
    assert tree(mixed) == before
    assert not list(out.rglob("*.node"))
    # The package writes this marker when it is evaluated.
    assert not (tmp_path / "ran").exists()


def test_all_runtime_imports_are_refused_without_side_effects(tmp_path, mixed):
    (mixed / "src/app.ts").write_bytes(VALUE.replace("tax", "fee").encode())
    before = tree(tmp_path)
    migrate(mixed, tmp_path / "out", MODE, fails=True)
    assert tree(tmp_path) == before
