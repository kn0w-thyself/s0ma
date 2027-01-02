"""Black-box checks of s0ma migrate typescript --project --type-host. No network is used."""

import json
import shutil

import pytest
from test_installed import JSON, NODE, report, s0ma, tree
from test_migrate_imports import write_json
from test_npm_lock import LOCK, install, set_json
from test_migrate_workspace import hook, migrate, workspace  # noqa: F401
from test_project_migration import create, node, project, refuse

LIBS = {"node": ["ES2022"], "browser": ["ES2022", "DOM"]}
OPTIONS = {"module": "NodeNext", "target": "ES2022", "strict": True}
PAGE = "src/page.ts"
DOM = """export function title(): string { return document.title; }
export function label(element: HTMLElement): string { return element.title; }
"""
VERSION = "export function version(): string { return process.version; }\n"
ES2023 = "export function last(): number | undefined { return [1].findLast((n) => n > 0); }\n"


@pytest.fixture
def app(tmp_path):
    return create(tmp_path / "my workspace")


def standalone(app, host, script):
    """Apply, delete the original project, then rebuild and run the draft alone."""
    out, before = app.parent / "draft", tree(app)
    plan = json.loads(project(app, "--type-host", host, "--apply", "--output-dir", out))
    assert plan["applied"] and plan["declarations_match"] and plan["blockers"] == []
    assert tree(app) == before
    shutil.rmtree(app)
    s0ma(out, "check")
    s0ma(out.parent, "--project-root", out, "build")
    report(out, "verify-host", *NODE, *JSON)
    result = node(out, "--input-type=module", "-e", script)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_dom_globals_need_the_browser_host(app):
    (app / PAGE).write_bytes(DOM.encode())
    assert json.loads(project(app))["declarations_match"]
    refuse(app, "--type-host", "node")
    script = """globalThis.document = { title: "Shop" };
const { title, label } = await import("./compat/src/page.js");
console.log(title(), label({ title: "Cart" }));"""
    assert standalone(app, "browser", script) == "Shop Cart"


def test_node_globals_need_installed_types_and_the_node_host(app):
    (app / "src/version.ts").write_bytes(VERSION.encode())
    for host in LIBS:
        refuse(app, "--type-host", host)
    location = "node_modules/@types/node"
    manifest = {
        "name": "@types/node", "version": "1.0.0", "license": "MIT", "types": "index.d.ts",
    }
    types = {"index.d.ts": "declare const process: { readonly version: string };\n"}
    entry = install(app, location, manifest, types)
    identity = {"name": "my-app", "version": "1.0.0"}
    shared = {**identity, "devDependencies": {"@types/node": "^1.0.0"}}
    write_json(app / "package.json", {**shared, "private": True, "type": "module"})
    packages = {"": shared, location: {**entry, "dev": True}}
    lock = {**identity, "lockfileVersion": 3, "requires": True, "packages": packages}
    write_json(app / LOCK, lock)
    refuse(app, "--type-host", "browser")
    refuse(app, "--type-host", "neutral")
    expected = node(app.parent, "-p", "process.version").stdout.strip()
    script = 'console.log((await import("./compat/src/version.js")).version());'
    assert standalone(app, "node", script) == expected


@pytest.mark.parametrize("host, deferred", [("node", [PAGE]), ("browser", [])])
def test_incremental_defers_only_incompatible_files(app, host, deferred):
    (app / PAGE).write_bytes(DOM.encode())
    before = tree(app.parent)
    plan = json.loads(project(app, "--type-host", host, "--incremental"))
    assert [item["path"] for item in plan.get("deferred", [])] == deferred
    converted = {item["path"] for item in plan["files"]}
    assert "src/app.ts" in converted and (PAGE in converted) == (not deferred)
    assert tree(app.parent) == before


@pytest.mark.parametrize("host, other", [("node", "browser"), ("browser", "node")])
def test_configured_lib_must_match_the_type_host(app, host, other):
    config = app / "tsconfig.json"
    write_json(config, {"compilerOptions": {**OPTIONS, "lib": LIBS[host]}})
    assert json.loads(project(app, "--type-host", host))["declarations_match"]
    write_json(config, {"compilerOptions": {**OPTIONS, "lib": LIBS[other]}})
    refuse(app, "--type-host", host)
    refuse(app, "--type-host", host, "--apply", "--output-dir", app.parent / "draft")


def test_invalid_requests_and_newer_libraries_are_refused(app):
    refuse(app, "--type-host", "deno")
    before = tree(app.parent)
    s0ma(app.parent, "migrate", "typescript", app, "--type-host", "node", fails=True)
    assert tree(app.parent) == before
    (app / "src/last.ts").write_bytes(ES2023.encode())
    for host in LIBS:
        refuse(app, "--type-host", host)


def test_type_host_is_pinned_even_if_javascript_is_identical(app):
    out = app.parent / "draft"
    project(app, "--type-host", "node", "--apply", "--output-dir", out)
    s0ma(out, "verify", ".")
    write_json(out / "tsconfig.json", {"compilerOptions": {"lib": LIBS["browser"]}})
    s0ma(out, "verify", ".", fails=True)
    s0ma(out, "build")
    s0ma(out, "verify", ".")


def test_workspace_dev_types_are_locked_without_a_runtime_import(workspace):  # noqa: F811
    app = workspace / "packages/app"
    (app / "src/version.ts").write_text(VERSION)
    folder = "node_modules/@types/node"
    manifest = {"name": "@types/node", "version": "1.0.0", "license": "MIT", "types": "index.d.ts"}
    types = {"index.d.ts": "declare const process: { readonly version: string };\n"}
    entry = install(workspace, folder, manifest, types)
    set_json(workspace / LOCK, ("packages", folder), {**entry, "dev": True})
    for path, keys in [(app / "package.json", ()), (workspace / LOCK, ("packages", "packages/app"))]:
        set_json(path, (*keys, "devDependencies", "@types/node"), "^1.0.0")
    migrate(workspace, "--type-host", "neutral", fails=True)
    out = workspace.parent / "out"
    migrate(workspace, "--type-host", "node", "--apply", "--output-dir", out)
    s0ma(out, "verify", ".")
    (out / folder / "index.d.ts").write_text("declare const process: never;")
    s0ma(out, "verify", ".", fails=True)
    set_json(workspace / LOCK, ("packages", "packages/app", "devDependencies", "@types/node"), "*")
    migrate(workspace, "--type-host", "node", fails=True)
