"""Black-box checks of --jsx components exported by name and by default. No network is used."""

import json
import shutil

import pytest
import test_migrate_jsx as jsx
from test_installed import tree
from test_project_migration import node, project, refuse

root = jsx.app
IDENTITY = """import { pathToFileURL } from "node:url";
const load = (path) => import(pathToFileURL(path).href);
const [facade, built] = await Promise.all(process.argv.slice(1).map(load));
const same = facade.default === facade.App && facade.App === built.App;
console.log(JSON.stringify([Object.keys(facade), typeof facade.default, same]));
"""
PAGE = """import { App } from "./app";

export function Page(): { html: string } {
  return <App PROPS />;
}
"""


def append(root, text):
    path = root / jsx.APP
    path.write_bytes(path.read_bytes() + f"\n{text}\n".encode())


def refuse_all(root):
    refuse(root, *jsx.ARGS)
    refuse(root, *jsx.ARGS, "--apply", "--output-dir", root.parent / "out")


def test_named_and_default_are_the_same_function(root):
    path = root / jsx.APP
    text = path.read_text().replace("props: { name: string }", "props: AppProps")
    path.write_text("interface AppProps { name: string }\n" + text)
    append(root, "export default App;")
    before, out = tree(root), root.parent / "out"
    plan = json.loads(project(root, *jsx.ARGS, "--apply", "--output-dir", out))
    assert plan["declarations_match"] is True and plan["blockers"] == []
    assert tree(root) == before
    assert "AppProps" not in (out / "compat/src/app.d.ts").read_text()
    shutil.rmtree(root)
    module = next(f["module"] for f in plan["files"] if f["path"] == jsx.APP)
    paths = (out / "compat/src/app.js", out / "build" / f"{module}.mjs")
    result = node(out, "--input-type=module", "-e", IDENTITY, *paths)
    assert result.returncode == 0, result.stderr
    # Any output besides this one line would be a side effect of loading the modules.
    assert json.loads(result.stdout) == [["App", "default"], "function", True]


def test_component_props_are_type_checked(root):
    append(root, "export default App;")
    page = root / "src/page.tsx"
    page.write_bytes(PAGE.replace("PROPS", 'name="Ada"').encode())
    assert json.loads(project(root, *jsx.ARGS))["declarations_match"] is True
    for props in ("name={1}", "", 'name="Ada" extra="no"'):
        page.write_bytes(PAGE.replace("PROPS", props).encode())
        refuse_all(root)


@pytest.mark.parametrize("value", [
    "(props: { name: string }) => App(props)", "Object.assign(App, {})",
    'App({ name: "Ada" })', "{ App }", "true ? App : App",
])
def test_default_expressions_fail_closed(root, value):
    append(root, f"export default {value};")
    refuse_all(root)


def test_default_function_with_a_local_import_alias(root):
    module = root / "src/greeting.tsx"
    module.write_text(module.read_text().replace("export function", "export default function"))
    page = root / jsx.APP
    page.write_text(page.read_text().replace("{ Greeting }", "Welcome").replace("<Greeting", "<Welcome"))
    out = root.parent / "draft"
    plan = json.loads(project(root, *jsx.ARGS, "--incremental", "--apply", "--output-dir", out))
    assert plan["deferred"] == [] and plan["declarations_match"]
    greeting = next(f for f in plan["files"] if f["path"] == "src/greeting.tsx")
    assert greeting["defaultExport"] == "Greeting" and greeting["defaultOnly"]
    assert (out / "compat/src/greeting.d.ts").read_text().startswith("export { Greeting as default }")
    shutil.rmtree(root)
    test = """import * as component from './compat/src/greeting.js';
import { App } from './compat/src/app.js';
console.log(Object.keys(component), App({ name: 'Kai' }).html);"""
    result = node(out, "--input-type=module", "-e", test)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[ 'default' ] <main id=\"shop\"><strong>Hello Kai</strong></main>"
