"""Black-box checks of lock v2, npm aliases and @types packages. No network is used."""

import base64
import hashlib
import json

import pytest
from test_dependencies import REQUIRES, assert_host_accepts, assert_refused, build
from test_installed import (  # noqa: F401
    CATALOG,
    RETURN,
    change,
    digest,
    freshness,
    s0ma,
    shop,
    tree,
)
from test_npm_lock import (  # noqa: F401
    HELPER,
    LOCK,
    MONEY,
    assert_stale,
    install,
    locked,
    set_json,
)

ALIAS = "money-lib"
REAL = "real-money"
PLAIN = "plain-money"
TYPES = f"@types/{PLAIN}"
SCRIPT = "export function cents(price) {\n  return price;\n}\n"
DECLARATION = "export declare function cents(price: number): number;\n"


def use_cents(root, package, packages):
    """Lock the installed packages and call the named export of one of them."""
    target = {"from": package, "kind": "named", "name": "cents"}
    set_json(root / "package.json", ("s0ma", "imports"), {"money": target})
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
    change(root / CATALOG, RETURN, "return money(product.unit_price_cents * quantity);")


def assert_works(root):
    sources = tree(root)
    s0ma(root, "check")
    assert tree(root) == sources
    build(root)
    s0ma(root, "verify", ".")
    assert_host_accepts(root)
    after = tree(root)
    assert {name: after[name] for name in sources} == sources


def assert_drift(root, path, before, after):
    """A harmless change makes the build stale until the project is rebuilt."""
    build(root)
    first = digest(root)
    change(path, before, after)
    assert_stale(root)
    build(root)
    assert digest(root) != first
    assert freshness(root)["status"] == "fresh"
    assert_host_accepts(root)


@pytest.fixture
def legacy(locked):  # noqa: F811
    """Rewrite the lock as npm 7 did, with both tables and registry metadata."""
    path = locked / LOCK
    data = json.loads(path.read_text(encoding="utf-8"))
    data["lockfileVersion"] = 2
    data["dependencies"] = {}
    for folder, entry in data["packages"].items():
        if not folder:
            continue
        name = folder.removeprefix("node_modules/")
        file = f"{name.split('/')[-1]}-{entry['version']}.tgz"
        entry["resolved"] = f"https://registry.npmjs.org/{name}/-/{file}"
        checksum = hashlib.sha512(file.encode()).digest()
        entry["integrity"] = "sha512-" + base64.b64encode(checksum).decode()
        old = {key: entry[key] for key in ("version", "resolved", "integrity")}
        if "dependencies" in entry:
            old["requires"] = entry["dependencies"]
        data["dependencies"][name] = old
    path.write_bytes((json.dumps(data, indent=2) + "\n").encode())
    return locked


@pytest.fixture
def aliased(shop):  # noqa: F811
    folder = f"node_modules/{ALIAS}"
    manifest = {
        "name": REAL,
        "version": "1.0.0",
        "type": "module",
        "license": "MIT",
        "exports": {".": {"types": "./index.d.ts", "import": "./index.js"}},
    }
    files = {"index.js": SCRIPT, "index.d.ts": DECLARATION}
    entry = {"name": REAL, **install(shop, folder, manifest, files)}
    dependencies = {ALIAS: f"npm:{REAL}@^1.0.0"}
    set_json(shop / "package.json", ("dependencies",), dependencies)
    use_cents(shop, ALIAS, {folder: entry})
    return shop


@pytest.fixture
def typed(shop):  # noqa: F811
    """Install a package without declarations next to its @types package."""
    common = {"type": "module", "license": "MIT"}
    plain = {
        "name": PLAIN,
        "version": "1.0.0",
        **common,
        "exports": {".": {"import": "./index.js"}},
    }
    types = {"name": TYPES, "version": "1.0.3", **common, "types": "index.d.ts"}
    packages = {
        f"node_modules/{PLAIN}": install(
            shop, f"node_modules/{PLAIN}", plain, {"index.js": SCRIPT}
        ),
        f"node_modules/{TYPES}": {
            **install(
                shop, f"node_modules/{TYPES}", types, {"index.d.ts": DECLARATION}
            ),
            "dev": True,
        },
    }
    set_json(shop / "package.json", ("dependencies",), {PLAIN: "^1.0.0"})
    set_json(shop / "package.json", ("devDependencies", TYPES), "^1.0.0")
    use_cents(shop, PLAIN, packages)
    return shop


def test_lock_v2_works(legacy):
    assert_works(legacy)


def test_lock_v2_detects_package_drift(legacy):
    script = legacy / "node_modules" / HELPER / "index.js"
    assert_drift(legacy, script, "return price;", "return price + 0;")


def test_lock_v2_disagreement_is_refused(legacy):
    keys = ("packages", f"node_modules/{MONEY}", "version")
    set_json(legacy / LOCK, keys, "1.0.1")
    assert_refused(legacy, "money")


def test_alias_with_named_import_works(aliased):
    assert_works(aliased)


def test_alias_detects_package_drift(aliased):
    script = aliased / "node_modules" / ALIAS / "index.js"
    assert_drift(aliased, script, "return price;", "return price + 0;")


# Versions and ranges still agree, so only the package identity can be at fault.
@pytest.mark.parametrize(
    "changes",
    [
        [(f"node_modules/{ALIAS}/package.json", ("name",), "other-money")],
        [(LOCK, ("packages", f"node_modules/{ALIAS}", "name"), "other-money")],
        [
            ("package.json", ("dependencies", ALIAS), "npm:other-money@^1.0.0"),
            (
                LOCK,
                ("packages", "", "dependencies", ALIAS),
                "npm:other-money@^1.0.0",
            ),
        ],
    ],
    ids=["installed", "locked", "requested"],
)
def test_wrong_alias_identity_is_refused(aliased, changes):
    for file, keys, value in changes:
        set_json(aliased / file, keys, value)
    assert_refused(aliased, "money")


def test_companion_types_work(typed):
    assert_works(typed)


def test_companion_types_detect_drift(typed):
    types = typed / "node_modules" / TYPES / "index.d.ts"
    assert_drift(typed, types, "price: number", "value: number")


def test_companion_types_must_match_the_lock(typed):
    manifest = typed / "node_modules" / TYPES / "package.json"
    set_json(manifest, ("version",), "1.0.4")
    assert_refused(typed, PLAIN)


def test_explicit_node_types_do_not_make_require_available_in_esm(typed):
    manifest = {"name": "@types/node", "version": "22.0.0", "license": "Apache-2.0"}
    declaration = (
        "declare namespace NodeJS { type Cents = number; }\n"
        "declare function require(name: string): number;\n"
    )
    folder = "node_modules/@types/node"
    entry = install(typed, folder, manifest, {"index.d.ts": declaration})
    set_json(typed / LOCK, ("packages", folder), entry)
    keys = ("devDependencies", "@types/node")
    set_json(typed / LOCK, ("packages", "", *keys), "^22.0.0")
    set_json(typed / "package.json", keys, "^22.0.0")
    types = typed / "node_modules" / TYPES / "index.d.ts"
    change(types, "price: number", "price: NodeJS.Cents")
    s0ma(typed, "check")
    change(typed / CATALOG, "return money(", 'return require("oops") + money(')
    assert_refused(typed, "unavailable CommonJS global")
