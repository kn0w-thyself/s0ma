"""Black-box checks of preinstalled npm dependencies. No network or symlinks are used."""

import json

import pytest
from test_installed import (  # noqa: F401
    CATALOG,
    JSON,
    NODE,
    RETURN,
    change,
    digest,
    report,
    s0ma,
    shop,
    tree,
)

REQUIRES = ("    requires: none", "    requires: [prices]")
WRAPPED = "return prices.identity(product.unit_price_cents * quantity);"


def install(root, name):
    package = root / "node_modules" / name
    package.mkdir(parents=True)
    manifest = {
        "name": name,
        "version": "1.0.0",
        "type": "module",
        "license": "MIT",
        "main": "./index.js",
        "types": "./index.d.ts",
    }
    for file, text in {
        "package.json": json.dumps(manifest),
        "index.js": "export function identity(price) {\n  return price;\n}\n",
        "index.d.ts": "export function identity(price: number): number;\n",
        "LICENSE": "Permission is hereby granted, free of charge, to test this fixture.\n",
    }.items():
        (package / file).write_bytes(text.encode())
    return package


def pin(root, version):
    path = root / "package.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    dependencies = data.setdefault("dependencies", {})
    dependencies.pop("prices", None)
    if version is not None:
        dependencies["prices"] = version
    path.write_bytes((json.dumps(data, indent=2) + "\n").encode())


@pytest.fixture
def priced(shop):  # noqa: F811
    install(shop, "prices")
    pin(shop, "1.0.0")
    change(shop / CATALOG, *REQUIRES)
    change(shop / CATALOG, RETURN, WRAPPED)
    return shop


def build(root):
    s0ma(root, "--project-root", root, "build")


def assert_host_accepts(root):
    assert len(report(root, "verify-host", *NODE, *JSON)["modules"]) >= 4
    assert len(report(root, "test", *NODE)["tests"]) == 3


def assert_refused(root, mention="prices"):
    before = tree(root)
    for command in ("check", "build"):
        error = s0ma(root, "--project-root", root, command, fails=True)
        assert mention in error
        assert tree(root) == before


def test_pinned_package_works(priced):
    sources = tree(priced)
    s0ma(priced, "check")
    assert tree(priced) == sources
    build(priced)
    s0ma(priced, "verify", ".")
    after = tree(priced)
    # The installed package and the sources are only ever read.
    assert {name: after[name] for name in sources} == sources
    assert_host_accepts(priced)
    assert tree(priced) == after


def test_changed_package_is_stale_until_rebuilt(priced):
    build(priced)
    first = digest(priced)
    change(
        priced / "node_modules/prices/index.js", "return price;", "return price + 0;"
    )
    s0ma(priced, "verify", ".", fails=True)
    before = tree(priced)
    for command in ("verify-host", "test"):
        assert "stale" in s0ma(priced, command, *NODE, fails=True).lower()
    assert tree(priced) == before
    build(priced)
    assert digest(priced) != first
    graph = json.loads(s0ma(priced, "graph", ".", *JSON, "--detail", "full"))
    assert graph["freshness"]["status"] == "fresh"
    assert_host_accepts(priced)


# 2.0.0 is exact but is not the installed version; None leaves the package unpinned.
@pytest.mark.parametrize(
    "version", ["^1.0.0", "~1.0.0", "1.x", "*", "latest", "", "2.0.0", None]
)
def test_only_the_exact_version_is_accepted(priced, version):
    pin(priced, version)
    assert_refused(priced)


def test_missing_license_is_refused(priced):
    (priced / "node_modules/prices/LICENSE").unlink()
    assert_refused(priced)


def test_transitive_import_is_refused(priced):
    # The second package is installed, so only the import itself can be at fault.
    install(priced, "rounding")
    change(
        priced / "node_modules/prices/index.js",
        "export function",
        'import "rounding";\nexport function',
    )
    assert_refused(priced, "rounding")


def test_use_without_requires_is_refused(priced):
    change(priced / CATALOG, *reversed(REQUIRES))
    assert_refused(priced)


def test_declarations_cannot_invent_value_exports(priced):
    change(
        priced / "node_modules/prices/index.js", "function identity", "function other"
    )
    assert_refused(priced, "identity")


def test_no_side_effects_in_static_build(priced):
    source = priced / "node_modules/prices/index.js"
    source.write_text('throw Error("application executed");\n' + source.read_text())
    s0ma(priced, "check")
    build(priced)
    s0ma(priced, "verify", ".")
    assert "application executed" in s0ma(priced, "verify-host", *NODE, fails=True)
