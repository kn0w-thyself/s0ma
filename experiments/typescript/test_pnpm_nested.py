"""Black-box checks of nested peer contexts in isolated pnpm. No network is used."""

import hashlib
import json
import re
import shutil
import subprocess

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
from test_pnpm_peer_context import RESOLUTION, TYPES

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
      base:
        specifier: 3.0.0
        version: 3.0.0
      numerics:
        specifier: 2.0.0
        version: 2.0.0(base@3.0.0)
      round-lib:
        specifier: 1.0.0
        version: 1.0.0(numerics@2.0.0(base@3.0.0))

packages:

  base@3.0.0:
    {RESOLUTION}

  numerics@2.0.0:
    {RESOLUTION}
    peerDependencies:
      base: 3.0.0

  round-lib@1.0.0:
    {RESOLUTION}
    peerDependencies:
      numerics: 2.0.0

snapshots:

  base@3.0.0: {{}}

  numerics@2.0.0(base@3.0.0):
    dependencies:
      base: 3.0.0

  round-lib@1.0.0(numerics@2.0.0(base@3.0.0)):
    dependencies:
      numerics: 2.0.0(base@3.0.0)
"""


def modules(key):
    folder = re.sub(r"\)\(|[()]", "_", key.removesuffix(")"))
    return f"node_modules/.pnpm/{folder}/node_modules"


def add(root, key, setup, call, peers):
    """Install one store entry, its peer links and the link from the math package."""
    name, version = key.split("(")[0].split("@")
    manifest = {**package(name, "commonjs", "default"), "version": version}
    if peers:
        manifest["peerDependencies"] = {peer: wanted for peer, (wanted, _) in peers.items()}
    code = f"{setup}module.exports = function round(value) {{\n  return {call}(value);\n}};\n"
    path = root / modules(key) / name
    install(root, f"{modules(key)}/{name}", manifest, {"index.js": code, "index.d.ts": TYPES})
    for peer, (_, target) in peers.items():
        link(target, path.parent / peer)
    link(path, root / "packages/math/node_modules" / name)
    return path


def install_chain(root, inner="3.0.0", outer="3.0.0"):
    """Rebuild the store; only the base version in the peer contexts can vary."""
    shutil.rmtree(root / "packages/math/node_modules", ignore_errors=True)
    shutil.rmtree(root / "node_modules")
    base = add(root, "base@3.0.0", "", "Math.round", {})
    setup = 'const nearest = require("base");\n'
    key = f"numerics@2.0.0(base@{inner})"
    numerics = add(root, key, setup, "nearest", {"base": ("3.0.0", base)})
    setup = 'const nearest = require("numerics");\n'
    key = f"round-lib@1.0.0(numerics@2.0.0(base@{outer}))"
    add(root, key, setup, "nearest", {"numerics": ("2.0.0", numerics)})


@pytest.fixture
def nested(workspace):  # noqa: F811
    change(workspace / WORKSPACE, "nodeLinker: hoisted", "nodeLinker: isolated")
    (workspace / LOCK).write_bytes(LOCK_TEXT.encode())
    dependencies = {"base": "3.0.0", "numerics": "2.0.0", "round-lib": "1.0.0"}
    set_json(workspace / "packages/math/package.json", ("dependencies",), dependencies)
    install_chain(workspace)
    return workspace


def test_nested_peers_work_in_a_fresh_copy(tmp_path, nested):
    before = tree(nested)
    plan = json.loads(migrate(nested, "out"))
    assert plan["applied"] is True and plan["declarations_match"] is True
    assert plan["blockers"] == []
    assert tree(nested) == before
    assert not (tmp_path / "ran").exists()

    # Anything still pointing at the workspace or the first output now fails to load.
    fresh = tmp_path / "fresh copy"
    shutil.copytree(tmp_path / "out", fresh)
    shutil.rmtree(tmp_path / "out")
    shutil.rmtree(nested)
    s0ma(fresh, "verify", ".")
    args = ["node", "--input-type=module", "-e", RUNTIME, fresh / "compat/src/app.js"]
    options = {"capture_output": True, "text": True, "encoding": "utf-8", "timeout": 60}
    result = subprocess.run(args, cwd=tmp_path, **options)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == 235


# Links and keys agree, so only a snapshot's dependency contradicts its context.
@pytest.mark.parametrize(("end", "inner"), [(b")", "3.0.1"), (b"))", "3.0.0")],
                         ids=["numerics-snapshot", "round-lib-snapshot"])
def test_nested_context_must_match_the_snapshot(nested, end, inner):
    migrate(nested, "baseline")
    lock = nested / LOCK
    lock.write_bytes(lock.read_bytes().replace(b"(base@3.0.0" + end, b"(base@3.0.1" + end))
    install_chain(nested, inner, "3.0.1")
    refuse(nested)


def test_shortening_the_store_key_uses_the_escaped_name():
    from s0ma_dsl.typescript.workspace import _store_key

    version = "1.0.0(@scope/plugin@2.0.0(base@3.0.0))(utils@4.0.0)"
    plain = "@scope+app@1.0.0_@scope+plugin@2.0.0_base@3.0.0__utils@4.0.0"
    assert _store_key("@scope/app", version) == plain
    suffix = hashlib.sha256(plain.encode()).hexdigest()[:32]
    assert _store_key("@scope/app", version, 50) == plain[:17] + "_" + suffix
    for invalid in ("(base@link:../other)", "(base@3.0.0)(base@3.0.0)", "(patch_hash=abc)"):
        with pytest.raises(ValueError):
            _store_key("plugin", f"1.0.0(dep@1.0.0{invalid})")


def test_shortened_peer_list_requires_exact_reconstruction():
    from s0ma_dsl.typescript.workspace import _check_pnpm_peers

    context = "@lib/plugin@2.0.0(other@3.0.0))(theme@4.0.0"
    suffix = hashlib.sha256(context.encode()).hexdigest()[:32]
    meta = {"peerDependencies": {"theme": "^4", "@lib/plugin": "^2"}}
    deps = {"theme": "4.0.0", "@lib/plugin": "2.0.0(other@3.0.0)"}
    args = (f"1.0.0({suffix})", meta, {"dependencies": deps}, meta, "example")
    assert not _check_pnpm_peers(*args)
    deps["theme"] = "4.0.1"
    with pytest.raises(ValueError, match="shortened pnpm peer"):
        _check_pnpm_peers(*args)


def test_optional_extension_needs_both_registry_and_snapshot_evidence():
    from s0ma_dsl.typescript.workspace import _check_pnpm_peers

    meta = {"peerDependencies": {"color": "*"},
            "peerDependenciesMeta": {"color": {"optional": True}}}
    args = ("1.0.0(color@2.0.0)", meta, {"optionalDependencies": {"color": "2.0.0"}})
    assert _check_pnpm_peers(*args, {}, "debug") == {"color"}
    with pytest.raises(ValueError, match="peer ranges differ"):
        _check_pnpm_peers("1.0.0", *args[1:], {}, "debug")
    with pytest.raises(ValueError, match="peer ranges differ"):
        _check_pnpm_peers(*args, {"peerDependenciesMeta": {"color": {"optional": False}}}, "debug")
