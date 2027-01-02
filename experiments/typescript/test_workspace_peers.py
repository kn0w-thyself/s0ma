"""Black-box checks of peers declared by a workspace member. No network is used."""

import json
import shutil
import subprocess

import pytest
from test_installed import change, s0ma, tree
from test_migrate_imports import RUNTIME, package
from test_migrate_workspace import (  # noqa: F401
    HELPER,
    LINK,
    assert_accepted,
    assert_refused,
    hook,
    migrate,
    workspace,
)
from test_npm_lock import LOCK, install, set_json

PEER = "round-lib"
FOLDER = f"node_modules/{PEER}"
MEMBER = "packages/helper"
PEER_FILES = {
    "index.js": "export function round(value) {\n  return Math.round(value);\n}\n",
    "index.d.ts": "export declare function round(value: number): number;\n",
}
USES_PEER = (
    f'import {{ round }} from "{PEER}";\n\n'
    "export function cents(value) {\n  return round(value * 100);\n}\n"
)


def set_both(root, folder, key, value):
    """Set a field in a package manifest and in its root lock entry."""
    set_json(root / folder / "package.json", (key,), value)
    set_json(root / LOCK, ("packages", folder, key), value)


def declare(root, optional=False):
    """Let the helper declare the peer without installing it."""
    set_both(root, MEMBER, "peerDependencies", {PEER: "^1.0.0"})
    if optional:
        set_both(root, MEMBER, "peerDependenciesMeta", {PEER: {"optional": True}})


def supply(root, version):
    """Install the peer as a dependency of the workspace root and use it."""
    manifest = {**package(PEER, "module", "import"), "version": version}
    entry = install(root, FOLDER, manifest, PEER_FILES)
    set_json(root / LOCK, ("packages", FOLDER), entry)
    set_both(root, "", "dependencies", {PEER: f"^{version}"})
    (root / MEMBER / "dist/index.js").write_bytes(USES_PEER.encode())


def assert_migrates(root):
    """Migrate, remove the workspace, then verify and run the output."""
    before = tree(root)
    out = root.parent.resolve() / "out"
    plan = json.loads(migrate(root, "--apply", "--output-dir", out))
    assert plan["applied"] is True and plan["blockers"] == []
    assert tree(root) == before
    for path in out.rglob("*"):
        assert path.resolve() == path, "the output must not contain links"

    # Anything still pointing at the workspace now fails to load.
    shutil.rmtree(root)
    s0ma(out, "verify", ".")
    result = subprocess.run(
        ["node", "--input-type=module", "-e", RUNTIME, out / "compat/src/app.js"],
        cwd=out.parent,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == 234
    return out


def test_required_peer_from_the_root_works(workspace):  # noqa: F811
    declare(workspace)
    supply(workspace, "1.0.0")
    out = assert_migrates(workspace)
    assert (out / LINK / "dist/index.js").read_bytes() == USES_PEER.encode()
    for name, text in PEER_FILES.items():
        assert (out / FOLDER / name).read_bytes() == text.encode()
    # The peer is part of what gets verified.
    change(out / FOLDER / "index.js", "Math.round", "Math.ceil")
    s0ma(out, "verify", ".", fails=True)


def test_absent_required_peer_is_refused(workspace):  # noqa: F811
    assert_accepted(workspace)
    # The helper never imports the peer, so only its declaration can be at fault.
    declare(workspace)
    assert_refused(workspace)


def test_absent_optional_peer_is_allowed(workspace):  # noqa: F811
    declare(workspace, optional=True)
    out = assert_migrates(workspace)
    assert not (out / FOLDER).exists()


@pytest.mark.parametrize("optional", [False, True])
def test_incompatible_peer_is_refused(workspace, optional):  # noqa: F811
    declare(workspace, optional)
    supply(workspace, "1.0.0")
    assert_accepted(workspace)
    # The root and its lock agree on 2.0.0; only the helper's range rejects it.
    supply(workspace, "2.0.0")
    assert_refused(workspace)


@pytest.mark.parametrize("problem", ["identity", "range"])
def test_declared_app_peer_is_checked_even_without_a_direct_import(workspace, problem):  # noqa: F811
    declare(workspace)
    supply(workspace, "1.0.0")
    app = "packages/app"
    set_both(workspace, app, "dependencies", {HELPER: "^1.0.0", PEER: "^1.0.0"})
    assert_accepted(workspace)
    if problem == "identity":
        # Both copies satisfy both ranges. They are different instances.
        folder = f"{app}/{FOLDER}"
        manifest = {**package(PEER, "module", "import"), "version": "1.0.0"}
        entry = install(workspace, folder, manifest, PEER_FILES)
        set_json(workspace / LOCK, ("packages", folder), entry)
    else:
        set_both(workspace, app, "dependencies", {HELPER: "^1.0.0", PEER: "^2.0.0"})
    assert_refused(workspace)
