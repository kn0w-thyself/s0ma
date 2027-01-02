"""Black-box checks of an isolated pnpm package with a peer. No network is used."""

import json
import shutil
import subprocess
import sys

import pytest
from test_installed import change, s0ma, tree
from test_migrate_imports import RUNTIME, package
from test_migrate_pnpm import (  # noqa: F401
    LOCK,
    MATH,
    WORKSPACE,
    link,
    migrate,
    refuse,
    workspace,
)
from test_npm_lock import install, set_json

NUMERICS = "node_modules/.pnpm/numerics@2.0.0/node_modules/numerics"
DEPENDENCY = "packages/math/node_modules/round-lib"
RESOLUTION = f"resolution: {{integrity: sha512-{'A' * 86}==}}"
LOCK_TEXT = f"""lockfileVersion: '9.0'

settings:
  autoInstallPeers: true
  excludeLinksFromLockfile: false

importers:

  .: {{}}

  packages/app:
    dependencies:
      '{MATH}':
        specifier: workspace:*
        version: link:../math

  packages/math:
    dependencies:
      numerics:
        specifier: 2.0.0
        version: 2.0.0
      round-lib:
        specifier: 1.0.0
        version: 1.0.0(numerics@2.0.0)

packages:

  numerics@2.0.0:
    {RESOLUTION}

  round-lib@1.0.0:
    {RESOLUTION}
    peerDependencies:
      numerics: 2.0.0

snapshots:

  numerics@2.0.0: {{}}

  round-lib@1.0.0(numerics@2.0.0):
    dependencies:
      numerics: 2.0.0
"""
TYPES = "declare function round(value: number): number;\nexport = round;\n"


def install_round(root, context):
    """Install round-lib under a peer context, always next to numerics 2.0.0."""
    modules = f"node_modules/.pnpm/round-lib@1.0.0_numerics@{context}/node_modules"
    manifest = package("round-lib", "commonjs", "default")
    manifest["peerDependencies"] = {"numerics": "2.0.0"}
    code = 'const nearest = require("numerics");\nmodule.exports = function round(value) {\n  return nearest(value);\n};\n'
    install(root, f"{modules}/round-lib", manifest, {"index.js": code, "index.d.ts": TYPES})
    link(root / NUMERICS, root / modules / "numerics")
    return root / modules / "round-lib"


@pytest.fixture
def peered(workspace):  # noqa: F811
    change(workspace / WORKSPACE, "nodeLinker: hoisted", "nodeLinker: isolated")
    (workspace / LOCK).write_bytes(LOCK_TEXT.encode())
    dependencies = {"numerics": "2.0.0", "round-lib": "1.0.0"}
    set_json(workspace / "packages/math/package.json", ("dependencies",), dependencies)
    shutil.rmtree(workspace / "node_modules/round-lib")
    manifest = {**package("numerics", "commonjs", "default"), "version": "2.0.0"}
    code = "module.exports = function round(value) {\n  return Math.round(value);\n};\n"
    install(workspace, NUMERICS, manifest, {"index.js": code, "index.d.ts": TYPES})
    link(workspace / NUMERICS, workspace / "packages/math/node_modules/numerics")
    link(install_round(workspace, "2.0.0"), workspace / DEPENDENCY)
    return workspace


def test_peer_from_the_parent_works_without_the_workspace(tmp_path, peered):
    before = tree(peered)
    plan = json.loads(migrate(peered, "out"))
    assert plan["applied"] is True and plan["declarations_match"] is True
    assert plan["blockers"] == []
    assert tree(peered) == before
    assert not (tmp_path / "ran").exists()

    # Anything still pointing at the original workspace now fails to load.
    shutil.rmtree(peered)
    s0ma(tmp_path / "out", "verify", ".")
    args = ["node", "--input-type=module", "-e", RUNTIME, tmp_path / "out/compat/src/app.js"]
    options = {"capture_output": True, "text": True, "encoding": "utf-8", "timeout": 60}
    result = subprocess.run(args, cwd=tmp_path, **options)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == 235


def test_snapshot_context_must_match_the_linked_store_key(peered):
    migrate(peered, "baseline")
    # The correct entry stays and the copy is identical, so only its key is wrong.
    path = peered / DEPENDENCY
    other = install_round(peered, "2.0.1")
    assert tree(other) == tree(path.resolve())
    path.rmdir() if sys.platform == "win32" else path.unlink()
    link(other, path)
    refuse(peered)


def test_peer_context_cannot_disagree_with_the_snapshot_dependencies(peered):
    # The link agrees with the new key, but the new key describes a different
    # peer version than the physical numerics package and the snapshot edge.
    lock = peered / LOCK
    lock.write_bytes(lock.read_bytes().replace(b"(numerics@2.0.0)", b"(numerics@2.0.1)"))
    path = peered / DEPENDENCY
    path.rmdir() if sys.platform == "win32" else path.unlink()
    link(install_round(peered, "2.0.1"), path)
    refuse(peered)


def test_peer_range_must_match_registry_metadata(peered):
    change(peered / LOCK, "    peerDependencies:\n      numerics: 2.0.0",
           "    peerDependencies:\n      numerics: ^3.0.0")
    refuse(peered)


def test_implicit_optional_wildcard_requires_manifest_metadata(peered, tmp_path):
    path = (peered / DEPENDENCY).resolve() / "package.json"
    manifest = json.loads(path.read_bytes())
    del manifest["peerDependencies"]
    path.write_bytes(json.dumps(manifest).encode())
    change(peered / LOCK, "    peerDependencies:\n      numerics: 2.0.0",
           "    peerDependencies:\n      numerics: '*'\n    peerDependenciesMeta:\n"
           "      numerics:\n        optional: true")
    refuse(peered)
    manifest["peerDependenciesMeta"] = {"numerics": {"optional": True}}
    path.write_bytes(json.dumps(manifest).encode())
    original = path.read_bytes()
    plan = json.loads(migrate(peered, "out"))
    assert plan["workspace"]["packages"]["round-lib"]["implicitOptionalPeers"] == ["numerics"]
    draft = tmp_path / "out"
    normal = json.loads((draft / "node_modules/round-lib/package.json").read_bytes())
    assert normal["peerDependencies"] == {"numerics": "*"}
    assert path.read_bytes() == original
    s0ma(draft, "verify", ".")


def test_hoisted_peer_can_have_its_own_peer_context():
    from s0ma_dsl.typescript.workspace import _check_pnpm_peers

    meta = {"peerDependencies": {"@scope/ui": "*"}}
    snapshot = {"dependencies": {"@scope/ui": "2.0.0(theme@1.0.0)"}}
    for suffix in ("", "(theme@1.0.0)"):
        key = f"1.0.0(@scope/ui@2.0.0{suffix})(nested@1.0.0(@scope/ui@3.0.0))"
        assert not _check_pnpm_peers(key, meta, snapshot, meta, "plugin")
    with pytest.raises(ValueError, match="differs from snapshot"):
        _check_pnpm_peers("1.0.0(@scope/ui@2.0.0(theme@2.0.0))", meta, snapshot, meta, "plugin")
