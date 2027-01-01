"""Black-box checks of npm export and dependency surfaces. No network is used."""

from test_dependencies import assert_host_accepts, assert_refused, build
from test_installed import (  # noqa: F401
    CATALOG,
    change,
    s0ma,
    shop,
)
from test_npm_lock import (  # noqa: F401
    HELPER,
    LOCK,
    MONEY,
    WRAPPED,
    locked,
    set_json,
)

FOLDER = f"node_modules/{MONEY}"
ABSENT = "absent-cents"


def use_second(root, target, body):
    imports = {"money": f"{MONEY}/round", "second": target}
    set_json(root / "package.json", ("s0ma", "imports"), imports)
    change(root / CATALOG, "requires: [money]", "requires: [money, second]")
    change(root / CATALOG, WRAPPED, body)


def set_money(root, field, value):
    """Change a field of the installed package and of its lock entry alike."""
    set_json(root / FOLDER / "package.json", (field,), value)
    set_json(root / LOCK, ("packages", FOLDER, field), value)


def test_two_subpaths_of_one_package_work(locked):  # noqa: F811
    package = locked / FOLDER
    (package / "dist/half.js").write_bytes(
        b"export function half(price) {\n  return price / 2;\n}\n"
    )
    (package / "dist/half.d.ts").write_bytes(
        b"export declare function half(price: number): number;\n"
    )
    target = {"types": "./dist/half.d.ts", "import": "./dist/half.js"}
    set_json(package / "package.json", ("exports", "./half"), target)
    # The price is only right when both modules run.
    body = "return second.half(money.identity(product.unit_price_cents * quantity * 2));"
    use_second(locked, f"{MONEY}/half", body)
    build(locked)
    assert_host_accepts(locked)


def test_peer_and_absent_optional_dependencies_work(locked):  # noqa: F811
    set_money(locked, "dependencies", {})
    set_money(locked, "peerDependencies", {HELPER: "^2.0.0"})
    set_money(locked, "optionalDependencies", {ABSENT: "^1.0.0"})
    entry = {"version": "1.0.0", "license": "MIT", "optional": True}
    set_json(locked / LOCK, ("packages", f"node_modules/{ABSENT}"), entry)
    build(locked)
    assert_host_accepts(locked)


def test_missing_type_export_is_refused(locked):  # noqa: F811
    types = locked / FOLDER / "dist/round.d.ts"
    change(types, "export { identity }", "export { identity as other }")
    assert_refused(locked, "identity")


def test_missing_runtime_export_is_refused_during_static_link(locked):  # noqa: F811
    module = locked / FOLDER / "dist/identity.js"
    change(module, "function identity(", "function other(")
    assert_refused(locked, "identity")


def test_types_cannot_invent_a_runtime_export(locked):  # noqa: F811
    module = locked / FOLDER / "dist/round.js"
    change(module, "export { identity }", "export { identity as other }")
    assert_refused(locked, "identity")


def test_every_edge_must_satisfy_its_range(locked):  # noqa: F811
    set_json(locked / "package.json", ("dependencies", HELPER), "^2.0.0")
    set_json(locked / LOCK, ("packages", "", "dependencies", HELPER), "^2.0.0")
    body = "return second.keep(money.identity(product.unit_price_cents * quantity));"
    use_second(locked, HELPER, body)
    s0ma(locked, "check")
    # The project's own range still accepts the shared helper.
    set_money(locked, "dependencies", {HELPER: "^3.0.0"})
    assert_refused(locked, "satisfy")


def test_internal_import_map_can_target_a_builtin(locked):  # noqa: F811
    package = locked / FOLDER
    set_json(package / "package.json", ("imports",), {"#path": "path"})
    change(
        package / "dist/identity.js",
        "return keep(price);",
        'return basename("/price") === "price" ? keep(price) : -1;',
    )
    with (package / "dist/identity.js").open("ab") as script:
        script.write(b'import { basename } from "#path";\n')
    build(locked)
    assert_host_accepts(locked)
