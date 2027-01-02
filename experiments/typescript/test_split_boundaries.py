"""Black-box boundary checks of splitting re-exported npm types. No network is used."""

import json

import pytest
import test_split_reexports as reexports
from test_installed import change, s0ma, tree
from test_migrate_type_deps import RUNTIME, migrate, node
from test_split_reexports import MODE, MONEY, REEXPORT, SOURCES, UNITS, split

project = reexports.project  # Registers the shared fixture in this module.

IMPORT = 'import type { Money as M } from "facade";\n'
RATE = "export interface Rate {\n  readonly percent: number;\n}\n"
PAIR_IMPORT = 'import type { Money as M, Rate as R } from "facade";\n'
PERCENT = """
export function percent(rate: R): number {
  return rate.percent;
}
"""
SHOW = """
export function show(price: M): string {
  return label(price.cents);
}
"""


def write_app(project, imports, extra=""):
    text = SOURCES["app"]
    assert text.count(IMPORT) == 1
    text = text.replace(IMPORT, imports) + extra
    (project / "src/app.ts").write_bytes(text.encode("utf-8"))


def check_total(tmp_path, out):
    s0ma(out, "verify", ".")
    app = out / "compat/src/app.js"
    result = node(tmp_path, "--input-type=module", "-e", RUNTIME, app)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == 750


@pytest.mark.parametrize("prefix", [
    "// caf\u00e9 \U0001f4b6\n",
    # On the same line, both the offset and the column depend on the encoding.
    "/* caf\u00e9 \U0001f4b6 */ ",
], ids=["line above", "same line"])
def test_non_ascii_text_before_the_import(tmp_path, project, prefix):
    write_app(project, prefix + IMPORT)
    out = tmp_path / "out"
    assert split(project, out, {"app", "direct"}) == {"M": UNITS, "Price": UNITS}
    check_total(tmp_path, out)


def test_reexported_type_alias_is_redirected_to_its_owner(tmp_path, project):
    change(project / "node_modules/units/index.d.ts", MONEY,
           "export type Money = { readonly cents: number };\n")
    out = tmp_path / "out"
    assert split(project, out, {"app", "direct"}) == {"M": UNITS, "Price": UNITS}
    check_total(tmp_path, out)


def test_type_alias_declared_by_the_facade_is_not_redirected(tmp_path, project):
    # The alias means the same type, but the facade is what declares it.
    change(project / "node_modules/facade/index.d.ts", REEXPORT,
           'import type { Money as Base } from "units";\nexport type Money = Base;\n')
    assert split(project, tmp_path / "out", {"direct"}) == {"Price": UNITS}


@pytest.mark.parametrize("imports", [
    'import { label, type Money as M } from "facade";\n',
    IMPORT + 'import { label } from "facade";\n',
], ids=["one clause", "two declarations"])
def test_value_import_keeps_the_file_on_the_facade(tmp_path, project, imports):
    # Redirecting the type cannot remove the runtime need for the facade.
    write_app(project, imports, SHOW)
    assert split(project, tmp_path / "out", {"direct"}) == {"Price": UNITS}


def test_all_named_types_are_redirected_to_their_owner(tmp_path, project):
    change(project / "node_modules/units/index.d.ts", MONEY, MONEY + RATE)
    change(project / "node_modules/facade/index.d.ts", REEXPORT,
           'export type { Money, Rate } from "units";\n')
    write_app(project, PAIR_IMPORT, PERCENT)
    before = tree(project)
    out = tmp_path / "out"
    plan = json.loads(migrate(project, out, MODE))
    assert plan["applied"] is True
    assert plan["declarations_match"] is True
    assert tree(project) == before
    # Whether routes are listed per declaration or per name is not fixed here.
    routes = plan["import_rewrites"]["src/app.ts"]
    assert {(r["from"], r["to"], r["typeOnly"]) for r in routes} == {
        ("facade", "units", True)
    }
    manifest = json.loads((out / "package.json").read_text(encoding="utf-8"))
    assert manifest["s0ma"]["imports"] == {
        "M": UNITS, "R": {**UNITS, "name": "Rate"}, "Price": UNITS,
    }
    check_total(tmp_path, out)


def test_one_facade_type_prevents_redirecting_its_siblings(tmp_path, project):
    change(project / "node_modules/facade/index.d.ts", REEXPORT, REEXPORT + RATE)
    write_app(project, PAIR_IMPORT, PERCENT)
    assert split(project, tmp_path / "out", {"direct"}) == {"Price": UNITS}
