"""Black-box checks of splitting re-exported npm types. No network is used."""

import json

import pytest
from test_installed import JSON, NODE, change, s0ma, tree
from test_migrate_imports import package, write_json
from test_migrate_type_deps import RUNTIME, migrate, node
from test_npm_lock import LOCK, install

MODE = ("--project", "--incremental", "--bundler", "--split-deps")
MONEY = "export interface Money {\n  readonly cents: number;\n}\n"
REEXPORT = 'export type { Money } from "units";\n'
UNITS = {"kind": "type", "from": "units", "name": "Money"}
SOURCES = {
    "app": """import type { Money as M } from "facade";

export function total(price: M, quantity: number): number {
  return price.cents * quantity;
}
""",
    "direct": """import type { Money as Price } from "units";

export function cents(price: Price): number {
  return price.cents;
}
""",
    "label": """import { label } from "facade";

export function show(cents: number): string {
  return label(cents);
}
""",
}
FACADE = f"""import type {{ Broken }} from "broken";
{REEXPORT}export declare const unrelated: Broken;
export declare function label(cents: number): string;
"""
PACKAGES = {
    "facade": (FACADE, {"units": "^1.0.0", "broken": "^1.0.0"}),
    "units": (MONEY, {}),
    # The name is never declared, so checking this file always fails.
    "broken": ("export type Broken = NeverDeclared;\n", {}),
}


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "my app"
    (root / "src").mkdir(parents=True)
    for name, text in SOURCES.items():
        (root / f"src/{name}.ts").write_bytes(text.encode())
    identity = {"name": "my-app", "version": "1.0.0"}
    direct = {"facade": "^1.0.0", "units": "^1.0.0"}
    shared = {**identity, "license": "MIT", "dependencies": direct}
    packages = {"": shared}
    for name, (types, dependencies) in PACKAGES.items():
        manifest = package(name, "module", "import")
        if dependencies:
            manifest["dependencies"] = dependencies
        files = {
            "index.js": 'throw new Error("package was evaluated");\n',
            "index.d.ts": types,
        }
        folder = f"node_modules/{name}"
        packages[folder] = install(root, folder, manifest, files)
    write_json(root / "package.json", {**shared, "type": "module"})
    lock = {"lockfileVersion": 3, "requires": True, "packages": packages}
    write_json(root / LOCK, {**identity, **lock})
    return root


def split(project, out, migrated):
    """Migrate, check which files were deferred and return the mapped imports."""
    before = tree(project)
    plan = json.loads(migrate(project, out, MODE))
    assert plan["applied"] is True
    assert plan["declarations_match"] is True
    if "app" in migrated:
        route, = plan["import_rewrites"]["src/app.ts"]
        assert (route["from"], route["to"], route["typeOnly"]) == ("facade", "units", True)
        for key in ("viaDeclaration", "providerDeclaration"):
            assert route[key + "Hash"].startswith("sha256:")
    assert tree(project) == before
    for name in SOURCES:
        compat = out / f"compat/src/{name}.js"
        assert compat.is_file() == (name in migrated), name
        if name not in migrated:
            assert f"src/{name}.ts" in json.dumps(plan)
    manifest = json.loads((out / "package.json").read_text(encoding="utf-8"))
    return manifest["s0ma"]["imports"]


def test_type_reexport_is_redirected_to_its_owner(tmp_path, project):
    out = tmp_path / "out"
    imports = split(project, out, {"app", "direct"})
    assert imports == {"M": UNITS, "Price": UNITS}

    # Anything still pointing at the original project now fails to load.
    project.rename(tmp_path / "moved")
    s0ma(out, "verify", ".")
    s0ma(out, "verify-host", *NODE, *JSON)
    app = out / "compat/src/app.js"
    result = node(tmp_path, "--input-type=module", "-e", RUNTIME, app)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == 750


def test_type_declared_by_the_facade_is_not_redirected(tmp_path, project):
    # The shape is identical, so only the declaring package tells them apart.
    change(project / "node_modules/facade/index.d.ts", REEXPORT, MONEY)
    assert split(project, tmp_path / "out", {"direct"}) == {"Price": UNITS}


@pytest.mark.parametrize("replacement", [
    'export * from "units";\n',
    REEXPORT + 'declare module "units" { interface Money { extra: string } }\n',
    REEXPORT + 'declare global { interface Registry { extra: string } }\n',
])
def test_no_redirect_through_ambiguous_or_augmented_types(tmp_path, project, replacement):
    change(project / "node_modules/facade/index.d.ts", REEXPORT, replacement)
    assert split(project, tmp_path / "out", {"direct"}) == {"Price": UNITS}


def test_distinct_nested_provider_cannot_stand_in_for_the_root(tmp_path, project):
    from test_npm_lock import set_json

    folder = "node_modules/facade/node_modules/units"
    other = {**package("units", "module", "import"), "version": "1.0.1"}
    entry = install(project, folder, other, {"index.d.ts": MONEY, "index.js": "export {};"})
    set_json(project / LOCK, ("packages", folder), entry)
    assert split(project, tmp_path / "out", {"direct"}) == {"Price": UNITS}


def test_unrelated_dropped_package_cannot_change_a_reexport(tmp_path, project):
    from test_npm_lock import set_json

    # This type keeps its symbol identity even if losing an augmentation
    # changes the meaning of "keyof Registry".
    change(project / "node_modules/units/index.d.ts", MONEY,
           "declare global { interface Registry { a: true } }\n"
           "export type Money = { cents: number, key: keyof Registry };\n")
    folder = "node_modules/plugin"
    entry = install(project, folder, package("plugin", "module", "import"), {
        "index.js": "export {};",
        "index.d.ts": "declare global { interface Registry { b: true } }\n"
                      "export type Added = NeverDeclared;\n",
    })
    set_json(project / LOCK, ("packages", folder), entry)
    set_json(project / LOCK, ("packages", "", "dependencies", "plugin"), "^1.0.0")
    set_json(project / "package.json", ("dependencies", "plugin"), "^1.0.0")
    (project / "src/use.ts").write_text(
        'import type { Added } from "plugin";\n'
        'export function get(a: Added): Added { return a; }\n', encoding="utf-8",
    )
    assert split(project, tmp_path / "out", {"direct"}) == {"Price": UNITS}


@pytest.mark.parametrize("affects_type", [False, True])
def test_app_companion_global_is_not_owned_by_the_facade(tmp_path, project, affects_type):
    from test_npm_lock import set_json

    # The app's separate import selects a companion for a shared dependency.
    # An unrelated ambient must not block the rewrite. An augmentation
    # that changes the provider's type must still block it.
    if affects_type:
        change(project / "node_modules/units/index.d.ts", MONEY,
               "declare global { interface Registry { entry: number } }\n"
               "export type Money = { cents: number, key: keyof Registry };\n")
    for name, files in (
        ("engine", {"index.js": "export {};"}),
        ("@types/engine", {"index.d.ts": (
            "declare global { interface Registry { key: string } }\n"
            "export interface Tag { text: string }\n"
        )}),
    ):
        folder = f"node_modules/{name}"
        manifest = {"name": name, "version": "1.0.0", "license": "MIT"}
        entry = install(project, folder, manifest, files)
        field = "devDependencies" if name.startswith("@") else "dependencies"
        if field == "devDependencies":
            entry["dev"] = True
            set_json(project / LOCK, ("packages", "", field), {})
            set_json(project / "package.json", (field,), {})
        set_json(project / LOCK, ("packages", folder), entry)
        set_json(project / LOCK, ("packages", "", field, name), "^1.0.0")
        set_json(project / "package.json", (field, name), "^1.0.0")
    set_json(project / LOCK, ("packages", "node_modules/facade", "dependencies", "engine"), "^1.0.0")
    set_json(project / "node_modules/facade/package.json", ("dependencies", "engine"), "^1.0.0")
    (project / "src/engine.ts").write_text(
        'import type { Tag } from "engine";\n'
        'export function title(tag: Tag): string { return tag.text; }\n', encoding="utf-8",
    )
    selected = {"direct"} if affects_type else {"app", "direct"}
    imports = split(project, tmp_path / "out", selected)
    assert ("M" in imports) is not affects_type
    assert imports["Tag"]["from"] == "engine"
