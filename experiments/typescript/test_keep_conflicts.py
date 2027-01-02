"""Black-box checks that repeated --keep-source resolves duplicate component names."""

import json

import pytest
import test_incremental_migration as incremental
from test_installed import JSON, NODE, report, tree
from test_keep_source import keep
from test_project_migration import create, node, project, refuse

app = incremental.app
# Every module exports the same name, but each one behaves differently.
FACTORS = {"card": 2, "form": 3, "nav": 4}
RUNTIME = """import { pathToFileURL } from "node:url";
const load = (path) => import(pathToFileURL(path).href);
const [source, layout] = await Promise.all(process.argv.slice(1, 3).map(load));
console.log(JSON.stringify([source.inset(10), layout[process.argv[3]](10)]));
"""


def source(name):
    return f"src/{name}.ts"


def layout(name):
    return f"src/{name}-layout.ts"


def write_source(root, name, export="inset"):
    text = f"""export function {export}(value: number): number {{
  return value * {FACTORS[name]};
}}
"""
    (root / source(name)).write_bytes(text.encode())


@pytest.fixture
def workspace(app):
    for name in FACTORS:
        write_source(app, name)
        text = f"""import {{ inset }} from "./{name}";

export function {name}Layout(value: number): number {{
  return inset(value) + 1;
}}
"""
        (app / layout(name)).write_bytes(text.encode())
    return app


@pytest.mark.parametrize("chosen, kept", [
    ("card", ["form", "nav"]),
    ("form", ["nav", "card"]),
    ("nav", ["card", "form"]),
])
def test_keeping_the_other_duplicates_converts_the_chosen_one(tmp_path, workspace, chosen, kept):
    before, out = tree(tmp_path), tmp_path / "draft"
    flags = keep(*map(source, kept))
    preview = json.loads(project(workspace, *flags))
    assert tree(tmp_path) == before
    applied = json.loads(project(workspace, *flags, "--apply", "--output-dir", out))
    assert (preview["applied"], applied["applied"]) == (False, True)
    assert preview["blockers"] == applied["blockers"] == []
    for key in ("files", "deferred", "kept_sources"):
        assert applied[key] == preview[key]
    assert applied["kept_sources"] == sorted(map(source, kept))

    # The public name stays as written, not qualified by its file.
    converted = {
        **incremental.CONVERTED,
        source(chosen): ["inset"],
        layout(chosen): [f"{chosen}Layout"],
    }
    assert len(applied["files"]) == len(converted)
    assert {item["path"]: item["exports"] for item in applied["files"]} == converted
    deferred = incremental.DEFERRED | {path(name) for name in kept for path in (source, layout)}
    assert sorted(item["path"] for item in applied["deferred"]) == sorted(deferred)
    reasons = {item["path"]: item["reasons"] for item in applied["deferred"]}
    assert all(reasons.values())
    for name in kept:
        assert "kept in source by --keep-source" in reasons[source(name)]

    after = tree(tmp_path)
    assert {name: after[name] for name in before} == before
    assert {name.split("/")[0] for name in after.keys() - before.keys()} == {"draft"}
    scripts = {p for p in (out / "compat/src").rglob("*") if p.suffix in (".js", ".mjs")}
    assert scripts == {out / "compat" / name.replace(".ts", ".js") for name in converted}
    report(out, "verify-host", *NODE, *JSON)
    paths = [out / "compat" / path(chosen).replace(".ts", ".js") for path in (source, layout)]
    result = node(out, "--input-type=module", "-e", RUNTIME, *paths, f"{chosen}Layout")
    assert result.returncode == 0, result.stderr
    expected = 10 * FACTORS[chosen]
    assert json.loads(result.stdout) == [expected, expected + 1]


def test_default_project_mode_refuses_duplicate_names(tmp_path):
    root = create(tmp_path / "my workspace")
    for name in FACTORS:
        write_source(root, name, f"{name}Inset")
    plan = json.loads(project(root))
    assert plan["blockers"] == []  # Only the shared name can be at fault below.
    assert set(map(source, FACTORS)) <= {item["path"] for item in plan["files"]}

    for name in FACTORS:
        write_source(root, name)
    refuse(root)
    refuse(root, "--apply", "--output-dir", tmp_path / "draft")
