"""Black-box check of splitting a peer used only by a helper. No network is used."""

import json

from test_installed import s0ma, tree
from test_migrate_workspace import (  # noqa: F401
    HELPER,
    assert_accepted,
    hook,
    migrate,
    workspace,
)
from test_npm_lock import LOCK, install, set_json
from test_workspace_peers import PEER, PEER_FILES, declare, set_both, supply

APP = "packages/app"
TYPES = f"@types/{PEER}"
SPLIT = ("--split-deps", "--type-host", "browser")


def install_types(root):
    """Install the declarations of the peer as a development dependency of the app."""
    folder = f"node_modules/{TYPES}"
    manifest = {
        "name": TYPES,
        "version": "1.0.0",
        "license": "MIT",
        "types": "./index.d.ts",
    }
    files = {"index.d.ts": PEER_FILES["index.d.ts"]}
    entry = install(root, folder, manifest, files)
    set_json(root / LOCK, ("packages", folder), {**entry, "dev": True})
    set_both(root, APP, "devDependencies", {TYPES: "^1.0.0"})


def test_split_indirect_peer_does_not_invent_a_companion(tmp_path, workspace):  # noqa: F811
    declare(workspace)
    supply(workspace, "1.0.0")
    # Only the helper imports the peer, so the app never probes its types.
    set_both(workspace, APP, "dependencies", {HELPER: "^1.0.0", PEER: "^1.0.0"})
    install_types(workspace)
    assert_accepted(workspace)

    before = tree(workspace)
    out = tmp_path.resolve() / "out"
    plan = json.loads(migrate(workspace, *SPLIT, "--apply", "--output-dir", out))
    assert plan["applied"] is True and plan["blockers"] == []
    assert tree(workspace) == before
    assert not any(TYPES in path.as_posix() for path in out.rglob("*"))

    # Anything still pointing at the workspace now fails to load.
    workspace.rename(tmp_path / "moved")
    s0ma(out, "verify", ".")
