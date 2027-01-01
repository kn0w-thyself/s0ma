"""Black-box checks of installed CommonJS packages. No network or symlinks are used."""

import json
import subprocess

import pytest
from test_dependencies import REQUIRES, assert_host_accepts, assert_refused, build
from test_installed import CATALOG, NODE, RETURN, change, s0ma, shop  # noqa: F401
from test_npm_lock import LOCK, assert_stale, install, set_json

LIB = "money-lib"
HELPER = "exact-cents"
FOLDER = f"node_modules/{LIB}"
NESTED = f"{FOLDER}/node_modules/{HELPER}"
DEFAULT = {"from": LIB, "kind": "default"}
REQUIRE = {"from": LIB, "kind": "require"}
MAIN = {"main": "./index.cjs", "types": "./index.d.cts"}
CALLABLE = {
    "index.cjs": "module.exports = function identity(price) { return price; };\n",
    "index.d.cts": (
        "declare function identity(price: number): number;\nexport = identity;\n"
    ),
}
CHAINED = {
    **CALLABLE,
    "index.cjs": (
        'const { round } = require("./lib/round.js");\n'
        "module.exports = function identity(price) { return round(price); };\n"
    ),
    "lib/round.js": (
        'const { factor } = require("../rate.json");\n'
        f'const {{ keep }} = require("{HELPER}");\n'
        "exports.round = (price) => keep(price * factor);\n"
    ),
    "rate.json": '{ "factor": 1 }\n',
}
# Each condition has its own export, so mixing up types or runtime is noticed.
DUAL = {
    "index.mjs": "export function viaImport(price) { return price; }\n",
    "index.d.mts": "export declare function viaImport(price: number): number;\n",
    "index.cjs": "exports.viaRequire = function (price) { return price; };\n",
    "index.d.cts": "export declare function viaRequire(price: number): number;\n",
}
CONDITIONS = {
    "import": {"types": "./index.d.mts", "default": "./index.mjs"},
    "require": {"types": "./index.d.cts", "default": "./index.cjs"},
}
# An unhandled rejection makes Node exit with an error.
CONSUMER = """\
require('./build/host.mjs').start({ tests: true }).then(async ({ registry }) => {
  const tests = [...registry.values()].filter(({ kind }) => kind === 'TEST');
  for (const { value } of tests) await value();
  console.log(tests.length);
});
"""


def lock(root, target, call, files, fields=MAIN, nested=False):
    """Install and lock the library, then route the line price through it."""
    dependencies = {LIB: "^1.0.0"}
    packages = {}
    if nested:
        fields = {**fields, "dependencies": {HELPER: "^2.0.0"}}
        dependencies[HELPER] = "^1.0.0"
        # The hoisted version computes wrong prices, so resolving to it is noticed.
        for folder, version, result in (
            (f"node_modules/{HELPER}", "1.0.0", "price + 1"),
            (NESTED, "2.1.0", "price"),
        ):
            helper = {"name": HELPER, "version": version, "license": "MIT"}
            source = {"index.js": f"exports.keep = (price) => {result};\n"}
            packages[folder] = install(root, folder, helper, source)
    library = {"name": LIB, "version": "1.0.0", "license": "MIT", **fields}
    packages[FOLDER] = install(root, FOLDER, library, files)

    path = root / "package.json"
    set_json(path, ("dependencies",), dependencies)
    set_json(path, ("s0ma", "imports"), {"money": target})
    manifest = json.loads(path.read_text(encoding="utf-8"))
    keys = ("name", "version", "license", "dependencies", "devDependencies", "engines")
    data = {
        **{key: manifest[key] for key in ("name", "version") if key in manifest},
        "lockfileVersion": 3,
        "requires": True,
        "packages": {"": {k: manifest[k] for k in keys if k in manifest}, **packages},
    }
    (root / LOCK).write_bytes((json.dumps(data, indent=2) + "\n").encode())
    change(root / CATALOG, REQUIRES[0], "    requires: [money]")
    price = RETURN.removeprefix("return ").removesuffix(";")
    change(root / CATALOG, RETURN, f"return {call}({price});")


def prepend(path, text):
    path.write_bytes(text.encode() + path.read_bytes())


@pytest.fixture
def chained(shop):  # noqa: F811
    lock(shop, DEFAULT, "money", CHAINED, nested=True)
    return shop


def assert_works(root):
    s0ma(root, "check")
    build(root)
    s0ma(root, "verify", ".")
    assert_host_accepts(root)


@pytest.mark.parametrize("target", [DEFAULT, REQUIRE])
def test_callable_module_exports(shop, target):  # noqa: F811
    lock(shop, target, "money", CALLABLE)
    assert_works(shop)


def test_named_exports_through_a_namespace(shop):  # noqa: F811
    files = {
        "index.cjs": "exports.identity = function (price) { return price; };\n",
        "index.d.cts": "export declare function identity(price: number): number;\n",
    }
    lock(shop, LIB, "money.identity", files)
    assert_works(shop)


@pytest.mark.parametrize(
    ("target", "used", "other"),
    [(LIB, "viaImport", "viaRequire"), (REQUIRE, "viaRequire", "viaImport")],
)
def test_conditions_select_types_and_runtime(shop, target, used, other):  # noqa: F811
    lock(shop, target, f"money.{used}", DUAL, {"exports": {".": CONDITIONS}})
    assert_works(shop)
    change(shop / CATALOG, f"money.{used}", f"money.{other}")
    assert_refused(shop, other)


def test_nested_requires_and_json(chained):
    assert_works(chained)


@pytest.mark.parametrize(
    ("code", "mention"),
    [
        ('require("./missing.cjs");\n', "missing"),
        ('require("absent-lib");\n', "absent-lib"),
        # The file exists, so only the computed name can be at fault.
        ('const file = "./rate.json";\nrequire(file);\n', LIB),
    ],
)
def test_unresolvable_require_is_refused(chained, code, mention):
    prepend(chained / FOLDER / "index.cjs", code)
    assert_refused(chained, mention)


def test_static_commands_never_execute_packages(chained):
    prepend(chained / FOLDER / "index.cjs", 'throw Error("application executed");\n')
    s0ma(chained, "check")
    build(chained)
    s0ma(chained, "verify", ".")
    assert "application executed" in s0ma(chained, "verify-host", *NODE, fails=True)


@pytest.mark.parametrize(
    "file", [f"{FOLDER}/lib/round.js", f"{FOLDER}/rate.json", f"{NESTED}/index.js"]
)
def test_drift_is_refused_until_rebuilt(chained, file):
    build(chained)
    prepend(chained / file, "\n")
    assert_stale(chained)
    build(chained)
    assert_host_accepts(chained)


def test_commonjs_consumer_calls_the_shop(chained):
    build(chained)
    (chained / "consumer.cjs").write_bytes(CONSUMER.encode())
    command = ["node", "consumer.cjs"]
    options = {"cwd": chained, "capture_output": True, "text": True, "timeout": 60}
    result = subprocess.run(command, **options)
    assert (result.returncode, result.stdout.strip()) == (0, "3"), result.stderr
    prepend(chained / FOLDER / "index.cjs", "\n")
    result = subprocess.run(command, **options)
    assert result.returncode != 0 and "package drift" in result.stderr
