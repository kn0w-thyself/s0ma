"""Black-box checks of packages locked by npm. No network or symlinks are used."""

import json
import shutil

import pytest
from test_dependencies import REQUIRES, assert_host_accepts, assert_refused, build
from test_installed import (  # noqa: F401
    CATALOG,
    JSON,
    NODE,
    RETURN,
    change,
    digest,
    freshness,
    report,
    s0ma,
    shop,
    tree,
)

MONEY = "@fixture/money"
HELPER = "exact-cents"
LOCK = "package-lock.json"
WRAPPED = "return money.identity(product.unit_price_cents * quantity);"
MONEY_FILES = {
    "dist/round.js": 'export { identity } from "./identity.js";\n',
    "dist/round.d.ts": (
        'export { identity } from "./identity.js";\n'
        'export type { Cents } from "./identity.js";\n'
    ),
    "dist/identity.js": (
        f'import {{ keep }} from "{HELPER}";\n'
        "export function identity(price) {\n  return keep(price);\n}\n"
    ),
    "dist/identity.d.ts": (
        "export type Cents = number;\n"
        "export declare function identity(price: Cents): Cents;\n"
    ),
}


def install(root, folder, manifest, files):
    """Write one installed package and return its lock entry."""
    for file, text in {
        "package.json": json.dumps(manifest, indent=2) + "\n",
        "LICENSE": f"Licensed under {manifest['license']} to test this fixture.\n",
        **files,
    }.items():
        path = root / folder / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
    keys = ("version", "license", "dependencies")
    return {key: manifest[key] for key in keys if key in manifest}


def install_money(root):
    manifest = {
        "name": MONEY,
        "version": "1.0.0",
        "type": "module",
        "license": "Apache-2.0",
        "exports": {
            "./round": {"types": "./dist/round.d.ts", "import": "./dist/round.js"}
        },
        "dependencies": {HELPER: "^2.0.0"},
    }
    return install(root, f"node_modules/{MONEY}", manifest, MONEY_FILES)


def install_helper(root, folder, version, result):
    manifest = {
        "name": HELPER,
        "version": version,
        "type": "module",
        "license": "MIT",
        "exports": {".": {"types": "./index.d.ts", "import": "./index.js"}},
    }
    files = {
        "index.js": f"export function keep(price) {{\n  return {result};\n}}\n",
        "index.d.ts": "export declare function keep(price: number): number;\n",
    }
    return install(root, folder, manifest, files)


def set_json(path, keys, value):
    data = json.loads(path.read_text(encoding="utf-8"))
    target = data
    for key in keys[:-1]:
        target = target.setdefault(key, {})
    target[keys[-1]] = value
    path.write_bytes((json.dumps(data, indent=2) + "\n").encode())


def map_money(root, target):
    set_json(root / "package.json", ("s0ma", "imports"), {"money": target})


def lock(root, nested=False):
    """Install and lock both packages; return the folder of the helper in use."""
    dependencies = {MONEY: "^1.0.0"}
    folder = f"node_modules/{HELPER}"
    packages = {f"node_modules/{MONEY}": install_money(root)}
    if nested:
        # The hoisted version computes wrong prices, so resolving to it is noticed.
        dependencies[HELPER] = "^1.0.0"
        packages[folder] = install_helper(root, folder, "1.0.0", "price + 1")
        folder = f"node_modules/{MONEY}/node_modules/{HELPER}"
    packages[folder] = install_helper(root, folder, "2.1.0", "price")

    set_json(root / "package.json", ("dependencies",), dependencies)
    map_money(root, f"{MONEY}/round")
    manifest = json.loads((root / "package.json").read_text(encoding="utf-8"))
    keys = ("name", "version", "license", "dependencies", "devDependencies", "engines")
    project = {key: manifest[key] for key in keys if key in manifest}
    data = {
        **{key: manifest[key] for key in ("name", "version") if key in manifest},
        "lockfileVersion": 3,
        "requires": True,
        "packages": {"": project, **packages},
    }
    (root / LOCK).write_bytes((json.dumps(data, indent=2) + "\n").encode())

    change(root / CATALOG, REQUIRES[0], "    requires: [money]")
    change(root / CATALOG, RETURN, WRAPPED)
    return root / folder


@pytest.fixture
def locked(shop):  # noqa: F811
    lock(shop)
    return shop


def assert_stale(root):
    before = tree(root)
    s0ma(root, "verify", ".", fails=True)
    for command in ("verify-host", "test"):
        assert "stale" in s0ma(root, command, *NODE, fails=True).lower()
    assert tree(root) == before


@pytest.mark.parametrize("nested", [False, True])
def test_locked_packages_work(shop, nested):  # noqa: F811
    lock(shop, nested)
    sources = tree(shop)
    s0ma(shop, "check")
    assert tree(shop) == sources
    build(shop)
    s0ma(shop, "verify", ".")
    after = tree(shop)
    # The lock, the installed packages and the sources are only ever read.
    assert {name: after[name] for name in sources} == sources
    pin = ("--expected-build", "sha256:" + digest(shop))
    report(shop, "verify-host", *NODE, *pin, *JSON)
    assert len(report(shop, "test", *NODE, *pin)["tests"]) == 3
    assert tree(shop) == after


@pytest.mark.parametrize("nested", [False, True])
def test_changed_transitive_package_is_stale(shop, nested):  # noqa: F811
    helper = lock(shop, nested)
    build(shop)
    first = digest(shop)
    change(helper / "index.js", "return price;", "return price + 0;")
    assert_stale(shop)
    build(shop)
    assert digest(shop) != first
    assert freshness(shop)["status"] == "fresh"
    assert_host_accepts(shop)


@pytest.mark.parametrize("name", [MONEY, HELPER])
def test_extra_package_file_is_stale(locked, name):
    build(locked)
    (locked / "node_modules" / name / "extra.js").write_bytes(b"export {};\n")
    assert_stale(locked)


# Every range still accepts 1.0.0, so only the disagreement can be at fault.
@pytest.mark.parametrize(
    ("file", "keys", "value", "mention"),
    [
        ("package.json", ("dependencies", MONEY), "~1.0.0", "money"),
        (LOCK, ("packages", "", "dependencies", MONEY), "~1.0.0", "money"),
        (LOCK, ("packages", f"node_modules/{MONEY}", "version"), "1.0.1", "money"),
        (f"node_modules/{HELPER}/package.json", ("version",), "2.1.1", HELPER),
    ],
)
def test_lock_disagreement_is_refused(locked, file, keys, value, mention):
    set_json(locked / file, keys, value)
    assert_refused(locked, mention)


def test_missing_package_is_refused(locked):
    shutil.rmtree(locked / "node_modules" / HELPER)
    assert_refused(locked, HELPER)


def test_missing_module_is_refused(locked):
    (locked / "node_modules" / MONEY / "dist/identity.js").unlink()
    assert_refused(locked, "identity")


# The second file exists, but the package does not export it.
@pytest.mark.parametrize("subpath", ["/missing", "/dist/round.js", ""])
def test_unexported_subpath_is_refused(locked, subpath):
    map_money(locked, MONEY + subpath)
    assert_refused(locked, "money")


@pytest.mark.parametrize(
    ("target", "mention"),
    [
        ("@fixture/absent/round", "absent"),
        (f"./node_modules/{MONEY}/dist/round.js", "money"),
        (f"file:node_modules/{MONEY}/dist/round.js", "money"),
    ],
)
def test_invalid_package_mapping_is_refused(locked, target, mention):
    map_money(locked, target)
    assert_refused(locked, mention)


@pytest.mark.parametrize("nested", [False, True])
def test_plugin_peer_obeys_the_host_installation_and_range(shop, nested):  # noqa: F811
    lock(shop, nested)
    folder = f"node_modules/{MONEY}"
    for path, prefix in ((shop / folder / "package.json", ()), (shop / LOCK, ("packages", folder))):
        set_json(path, (*prefix, "dependencies"), {})
        set_json(path, (*prefix, "peerDependencies"), {HELPER: "^2.0.0"})
    if not nested:
        s0ma(shop, "check")
        for path, prefix in ((shop / "package.json", ()), (shop / LOCK, ("packages", ""))):
            set_json(path, (*prefix, "dependencies", HELPER), "^1.0.0")
    assert HELPER in s0ma(shop, "check", fails=True)
