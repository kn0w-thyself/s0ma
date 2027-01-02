"""Black-box checks of migrating one npm workspace member. No network is used."""

import json
import os
import shutil
import subprocess

import pytest
from test_installed import JSON, change, s0ma, tree
from test_migrate_imports import RUNTIME, write_json
from test_npm_lock import LOCK, install, set_json

APP = "@local/app"
HELPER = "@local/helper"
LINK = f"node_modules/{HELPER}"
APP_FILES = {
    "src/app.ts": (
        f'import {{ cents }} from "{HELPER}";\n\n'
        "export function total(amount: number): number {\n  return cents(amount);\n}\n"
    ),
}
DIST = {
    "dist/index.js": (
        "export function cents(value) {\n  return Math.round(value * 100);\n}\n"
    ),
    "dist/index.d.ts": "export declare function cents(value: number): number;\n",
}
# These belong to the helper, but must not be copied.
PRIVATE = {"src/index.ts": "export {};\n", "notes.txt": "Not published.\n"}


def link(path, target):
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        import _winapi  # Junctions need no special privilege.

        _winapi.CreateJunction(str(target), str(path))
    else:
        relative = os.path.relpath(target, path.parent)
        path.symlink_to(relative, target_is_directory=True)


def migrate(root, *args, **options):
    args = ("--project", "--workspace-root", root, *args, *JSON)
    member = root / "packages/app"
    return s0ma(root.parent, "migrate", "typescript", member, *args, **options)


def assert_accepted(root):
    """Show that only the change made afterwards can cause a refusal."""
    assert json.loads(migrate(root))["blockers"] == []


def assert_refused(root):
    before = tree(root.parent)
    migrate(root, fails=True)
    migrate(root, "--apply", "--output-dir", root.parent / "out", fails=True)
    assert tree(root.parent) == before


@pytest.fixture
def hook(tmp_path):
    """The program behind every package script; it leaves a file named ran."""
    path = tmp_path / "hook.cjs"
    marker = json.dumps(str(tmp_path / "ran"))
    path.write_bytes(f'require("node:fs").writeFileSync({marker}, "");\n'.encode())
    return path


@pytest.fixture
def workspace(tmp_path, hook):
    root = tmp_path / "my workspace"
    command = f'node "{hook.as_posix()}"'
    scripts = {name: command for name in ("build", "prepack", "test")}
    shared = {"version": "1.0.0", "type": "module", "license": "MIT", "scripts": scripts}
    exports = {".": {"types": "./dist/index.d.ts", "import": "./dist/index.js"}}
    members = {
        "packages/app": (
            {"name": APP, **shared, "dependencies": {HELPER: "^1.0.0"}},
            APP_FILES,
        ),
        "packages/helper": (
            {"name": HELPER, **shared, "exports": exports},
            {**DIST, **PRIVATE},
        ),
    }
    packages = {}
    for folder, (manifest, files) in members.items():
        name = manifest["name"]
        packages[folder] = {"name": name, **install(root, folder, manifest, files)}
        packages[f"node_modules/{name}"] = {"resolved": folder, "link": True}
        link(root / "node_modules" / name, root / folder)
    identity = {"name": "my-workspace", "version": "1.0.0"}
    top = {**identity, "workspaces": ["packages/*"]}
    write_json(root / "package.json", {**top, "private": True, "scripts": scripts})
    lock = {"lockfileVersion": 3, "requires": True, "packages": {"": top, **packages}}
    write_json(root / LOCK, {**identity, **lock})
    return root


def test_member_works_without_the_workspace(tmp_path, workspace, hook):
    before = tree(workspace)
    out = tmp_path.resolve() / "out"
    plan = json.loads(migrate(workspace, "--apply", "--output-dir", out))
    assert plan["applied"] is True and plan["blockers"] == []
    assert plan["declarations_match"] is True
    assert tree(workspace) == before

    copy = out / LINK
    assert tree(copy).keys() == {"package.json", "LICENSE", "dist", *DIST}
    for name in ("LICENSE", *DIST):
        source = workspace / "packages/helper" / name
        assert (copy / name).read_bytes() == source.read_bytes()
    for path in out.rglob("*"):
        assert path.resolve() == path, "the output must not contain links"

    # Anything still pointing at the workspace now fails to load.
    shutil.rmtree(workspace)
    s0ma(out, "verify", ".")
    result = subprocess.run(
        ["node", "--input-type=module", "-e", RUNTIME, out / "compat/src/app.js"],
        cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == 234
    change(copy / "dist/index.js", "* 100", "* 101")
    s0ma(out, "verify", ".", fails=True)

    assert not (tmp_path / "ran").exists()
    # The hook does work, so the absence of its file above was meaningful.
    subprocess.run(["node", hook], check=True, timeout=60)
    assert (tmp_path / "ran").exists()


@pytest.mark.parametrize(
    ("keys", "value"),
    [
        ((LINK, "resolved"), "packages/app"),
        ((LINK, "link"), False),
        (("packages/helper", "version"), "1.0.1"),
        (("packages/app", "dependencies", HELPER), "~1.0.0"),
    ],
)
def test_root_lock_mismatch_is_refused(workspace, keys, value):
    assert_accepted(workspace)
    set_json(workspace / LOCK, ("packages", *keys), value)
    assert_refused(workspace)


@pytest.mark.parametrize("name", [LINK, "packages/helper", "packages/helper/dist"])
def test_link_escaping_the_workspace_is_refused(tmp_path, workspace, name):
    assert_accepted(workspace)
    # The outside copy is identical, so only its location can be at fault.
    path, outside = workspace / name, tmp_path / "outside"
    shutil.copytree(path, outside)
    if name == LINK:
        path.rmdir() if os.name == "nt" else path.unlink()
    else:
        shutil.rmtree(path)
    link(path, outside)
    assert_refused(workspace)


def test_workspace_asset_cannot_disappear_silently(workspace):
    (workspace / "packages/helper/dist/template.html").write_bytes(b"<p>Hello</p>")
    assert_refused(workspace)
