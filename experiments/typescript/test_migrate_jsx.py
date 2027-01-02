"""Black-box checks of s0ma migrate typescript --project --bundler --jsx. No network is used."""

import json
import shutil

import pytest
from test_installed import change, s0ma, tree
from test_migrate_imports import write_json
from test_npm_lock import LOCK, install
from test_project_migration import node, project, refuse

ARGS = ("--bundler", "--jsx")
OPTIONS = {
    "module": "ESNext", "moduleResolution": "Bundler", "target": "ES2022", "strict": True,
    "jsx": "react-jsx",
}
APP = "src/app.tsx"
FILES = {
    "src/greeting.tsx": """export function Greeting(props: { name: string }): { html: string } {
  return <strong>Hello {props.name}</strong>;
}
""",
    APP: """import { Greeting } from "./greeting";

export function App(props: { name: string }): { html: string } {
  return <main id="shop"><Greeting name={props.name} /></main>;
}
""",
}
EXPORTS = {"src/greeting.tsx": ["Greeting"], APP: ["App"]}
# A tiny stand-in for React that renders straight to HTML.
REACT = {
    "name": "react",
    "version": "19.0.0",
    "type": "module",
    "license": "MIT",
    "exports": {
        "./jsx-runtime": {"types": "./jsx-runtime.d.ts", "import": "./jsx-runtime.js"}
    },
}
REACT_FILES = {
    "jsx-runtime.js": """export function jsx(type, props) {
  if (typeof type === "function") return type(props);
  const { children, ...rest } = props;
  const attributes = Object.entries(rest).map(([key, value]) => ` ${key}="${value}"`).join("");
  const content = [children].flat().map((child) => child?.html ?? child).join("");
  return { html: `<${type}${attributes}>${content}</${type}>` };
}
export { jsx as jsxs };
""",
    "jsx-runtime.d.ts": """export declare namespace JSX {
  interface Element { html: string; }
  interface IntrinsicElements {
    main: { id: string; children?: unknown };
    strong: { children?: unknown };
  }
}
export declare function jsx(type: unknown, props: unknown, key?: string): JSX.Element;
export declare function jsxs(type: unknown, props: unknown, key?: string): JSX.Element;
""",
}
RUNTIME = """import { jsx } from "react/jsx-runtime";
import { App } from "./compat/src/app.js";
console.log(jsx(App, { name: "Ada" }).html);
"""
COMPONENT = "<Greeting name={props.name} />"


@pytest.fixture
def app(tmp_path):
    root = tmp_path / "my app"
    for name, text in FILES.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
    location = "node_modules/react"
    entry = install(root, location, REACT, REACT_FILES)
    identity = {"name": "my-app", "version": "1.0.0"}
    # There is deliberately no "type" here.
    shared = {**identity, "license": "MIT", "dependencies": {"react": "^19.0.0"}}
    write_json(root / "package.json", shared)
    packages = {"": shared, location: entry}
    lock = {**identity, "lockfileVersion": 3, "requires": True, "packages": packages}
    write_json(root / LOCK, lock)
    write_json(root / "tsconfig.json", {"compilerOptions": OPTIONS})
    return root


def assert_refused_without_writes(tmp_path, app, *args):
    before = tree(tmp_path)
    refuse(app, *args)
    refuse(app, *args, "--apply", "--output-dir", tmp_path / "draft")
    assert tree(tmp_path) == before


def test_jsx_project_renders_without_the_original(tmp_path, app):
    before, out = tree(tmp_path), tmp_path / "draft"
    for applied in (False, True):
        extra = ("--apply", "--output-dir", out) if applied else ()
        plan = json.loads(project(app, *ARGS, *extra))
        assert plan["applied"] is applied and plan["blockers"] == []
        assert {item["path"]: item["exports"] for item in plan["files"]} == EXPORTS
        assert plan["declarations_match"] is True
        after = tree(tmp_path)
        assert {name: after[name] for name in before} == before
        added = {name.split("/")[0] for name in after.keys() - before.keys()}
        assert added == ({"draft"} if applied else set())

    # Anything still pointing at the original project now fails to load.
    shutil.rmtree(app)
    result = node(out, "--input-type=module", "-e", RUNTIME)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == '<main id="shop"><strong>Hello Ada</strong></main>'


def test_jsx_must_be_requested_explicitly(tmp_path, app):
    project(app, *ARGS)  # Only the missing option may cause the refusal.
    assert_refused_without_writes(tmp_path, app, "--bundler")


@pytest.mark.parametrize("old, new", [
    (COMPONENT, "<Greeting name={42} />"),
    (COMPONENT, "<Greeting />"),
    ('id="shop"', "id={42}"),
    ('id="shop"', 'id="shop" colour="red"'),
], ids=["component-type", "component-missing", "intrinsic-type", "intrinsic-unknown"])
def test_wrong_props_are_refused(tmp_path, app, old, new):
    project(app, *ARGS)  # Only the change below may cause the refusal.
    change(app / APP, old, new)
    assert_refused_without_writes(tmp_path, app, *ARGS)


def test_jsx_javascript_and_tsx_share_one_runtime(tmp_path, app):
    (app / "src/banner.jsx").write_text(
        'import { App } from "./app";\n'
        'export function Banner() { return <App name="Ada" />; }\n'
    )
    out = tmp_path / "mixed"
    project(app, *ARGS, "--apply", "--output-dir", out)
    s0ma(out, "verify", ".")
    result = node(out, "--input-type=module", "-e",
                  'import { Banner } from "./compat/src/banner.js"; console.log(Banner().html);')
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == '<main id="shop"><strong>Hello Ada</strong></main>'
    mapping = json.loads((out / "build/banner.mjs.map").read_bytes())
    assert mapping["file"] == "banner.mjs"
    assert (out / "build/banner.mjs").read_text().rstrip().endswith("sourceMappingURL=banner.mjs.map")
    change(app / "src/banner.jsx", 'name="Ada"', "name={42}")
    refuse(app, *ARGS)
    change(out / "node_modules/react/jsx-runtime.js", "return type(props)", "return null")
    s0ma(out, "verify", ".", fails=True)


def test_jsx_rejects_unavailable_helper_even_with_declarations(app):
    change(app / "node_modules/react/jsx-runtime.js", "export function jsx(", "function jsx(")
    refuse(app, *ARGS)


@pytest.mark.parametrize("options", [
    {"jsx": "preserve"}, {"jsxImportSource": "other"},
    {"paths": {"react/*": ["./src/*"]}}, {"jsxFactory": "h"},
])
def test_unsupported_jsx_profile_is_not_inferred(app, options):
    write_json(app / "tsconfig.json", {"compilerOptions": {**OPTIONS, **options}})
    refuse(app, *ARGS)


def test_jsx_disallows_shadowed_output_and_unpinned_factories(app):
    (app / "src/app.ts").write_text("export function Other() { return 1; }\n")
    refuse(app, *ARGS, "--incremental")
    (app / "src/app.ts").unlink()
    change(app / APP, COMPONENT, '<Greeting {...props} key="first" />')
    refuse(app, *ARGS)
    change(app / APP, '<Greeting {...props} key="first" />', COMPONENT)
    (app / APP).write_text("/** @jsxImportSource other */\n" + (app / APP).read_text())
    refuse(app, *ARGS)
