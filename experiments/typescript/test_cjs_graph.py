"""Black-box checks of mixed ESM and CommonJS graphs. No network or symlinks are used."""

import pytest
from test_commonjs import (
    CALLABLE,
    CONDITIONS,
    DEFAULT,
    FOLDER,
    LIB,
    REQUIRE,
    assert_works,
    lock,
    prepend,
)
from test_dependencies import assert_refused
from test_npm_lock import LOCK, set_json
from test_installed import change, shop  # noqa: F401

ESM_ONLY = {"exports": {".": CONDITIONS["import"]}}
REEXPORTED = {
    "index.mjs": (
        'import { identity } from "./facade.cjs";\n'
        "export function viaImport(price) { return identity(price); }\n"
    ),
    "index.d.mts": "export declare function viaImport(price: number): number;\n",
    "facade.cjs": "module.exports = require('./a.cjs');\n",
    "a.cjs": "exports.identity = function (price) { return price; };\n",
}
# b.cjs sees a.cjs half loaded, and only uses it once a price is computed.
CYCLE = {
    "index.cjs": "module.exports = require('./a.cjs');\n",
    "index.d.cts": "export declare function identity(price: number): number;\n",
    "a.cjs": (
        "exports.base = function (price) { return price; };\n"
        "exports.identity = require('./b.cjs').identity;\n"
    ),
    "b.cjs": (
        "const a = require('./a.cjs');\n"
        "exports.identity = function (price) { return a.base(price); };\n"
    ),
}
MODULE_REQUIRE = {
    **CALLABLE,
    "index.cjs": (
        "const { keep } = module.require('./keep.cjs');\n"
        "module.exports = function identity(price) { return keep(price); };\n"
    ),
    "keep.cjs": "exports.keep = function (price) { return price; };\n",
}


def test_esm_imports_names_through_a_commonjs_reexport(shop):  # noqa: F811
    lock(shop, LIB, "money.viaImport", REEXPORTED, ESM_ONLY)
    assert_works(shop)
    # The declarations stay valid, so only the runtime link can notice this.
    change(shop / FOLDER / "index.mjs", "{ identity }", "{ absent as identity }")
    assert_refused(shop, "absent")


@pytest.mark.parametrize("target", [LIB, REQUIRE])
def test_commonjs_cycle_works(shop, target):  # noqa: F811
    lock(shop, target, "money.identity", CYCLE)
    assert_works(shop)


def test_literal_module_require_works(shop):  # noqa: F811
    lock(shop, DEFAULT, "money", MODULE_REQUIRE)
    assert_works(shop)


# Except for the missing file, every target exists, so only the alias is at fault.
@pytest.mark.parametrize(
    ("code", "mention"),
    [
        ("module.require('./missing.cjs');\n", "missing"),
        ("const load = require;\nload('./keep.cjs');\n", LIB),
        ("const load = module.require;\nload('./keep.cjs');\n", LIB),
        ("const { require: load } = module;\nload('./keep.cjs');\n", LIB),
        ("module.constructor._load('./keep.cjs', module);\n", LIB),
        (
            "const { createRequire: make } = require('node:module');\n"
            "make(__filename)('./keep.cjs');\n",
            LIB,
        ),
    ],
)
def test_untraceable_loads_are_refused(shop, code, mention):  # noqa: F811
    lock(shop, DEFAULT, "money", MODULE_REQUIRE)
    prepend(shop / FOLDER / "index.cjs", code)
    assert_refused(shop, mention)


@pytest.mark.parametrize("guarded", [True, False])
def test_missing_optional_requires_a_real_catch(shop, guarded):  # noqa: F811
    optional = {"s0ma-optional-fixture": "^1.0.0"}
    lock(shop, REQUIRE, "money", CALLABLE)
    set_json(shop / FOLDER / "package.json", ("optionalDependencies",), optional)
    set_json(shop / LOCK, ("packages", FOLDER, "optionalDependencies"), optional)
    attempt = 'require("s0ma-optional-fixture");'
    code = "try { " + attempt + " } catch {}"
    if not guarded:
        code += "\ntry { const later = () => { " + attempt + " }; } catch {}"
    prepend(shop / FOLDER / "index.cjs", code + "\n")
    if guarded:
        assert_works(shop)
    else:
        assert_refused(shop, "s0ma-optional-fixture")


def test_builtin_reexport_does_not_create_named_esm_exports(shop):  # noqa: F811
    files = {
        "index.cjs": "module.exports = require('node:events');",
        "index.d.cts": "export declare function EventEmitter(value: number): number;",
    }
    named = {"kind": "named", "from": LIB, "name": "EventEmitter"}
    lock(shop, named, "money", files)
    assert_refused(shop, "missing JS export EventEmitter")


def test_esm_syntax_detection_only_when_package_type_is_absent(shop):  # noqa: F811
    files = {
        "index.js": "export function identity(value) { return value; }",
        "index.d.mts": "export declare function identity(value: number): number;",
    }
    named = {"kind": "named", "from": LIB, "name": "identity"}
    lock(shop, named, "money", files, {"main": "index.js", "types": "index.d.mts"})
    assert_works(shop)
    set_json(shop / FOLDER / "package.json", ("type",), "commonjs")
    assert_refused(shop, "SyntaxError")
