"""Black-box drift checks of locked npm dependencies. No network or symlinks are used."""

import json
import shutil
import subprocess

from test_dependencies import assert_host_accepts, assert_refused, build
from test_installed import JSON, NODE, change, s0ma, shop, tree  # noqa: F401
from test_npm_lock import HELPER, MONEY, lock

EXECUTED = "application executed"
RAW_VERIFY = """
import { pathToFileURL } from "node:url";
const [host, root] = process.argv.slice(1);
const { verify } = await import(pathToFileURL(host).href);
await verify(pathToFileURL(root + "/"));
"""


def raw_verify(root, fails=False):
    """Call the published host directly, without the s0ma command around it."""
    host = root / "build/host.mjs"
    result = subprocess.run(
        ["node", "--input-type=module", "-e", RAW_VERIFY, str(host), str(root / "build")],
        cwd=root.parent,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    output = result.stdout + result.stderr
    assert (result.returncode != 0) == fails, output
    return output


def assert_drift_refused(root):
    before = tree(root)
    s0ma(root, "verify", ".", fails=True)
    outputs = [raw_verify(root, fails=True)]
    for command in ("verify-host", "test"):
        outputs.append(s0ma(root, command, *NODE, fails=True))
    # Drift must be found before any package code gets a chance to run.
    assert all(EXECUTED not in output for output in outputs)
    assert tree(root) == before


def throw_on_load(helper):
    path = helper / "index.js"
    text = path.read_text(encoding="utf-8")
    path.write_bytes(f'throw Error("{EXECUTED}");\n{text}'.encode())


def set_helper_version(root, helper, version):
    """Keep the installed manifest and the lock in agreement with each other."""
    manifest = helper / "package.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["version"] = version
    manifest.write_bytes((json.dumps(data, indent=2) + "\n").encode())
    lockfile = root / "package-lock.json"
    data = json.loads(lockfile.read_text(encoding="utf-8"))
    data["packages"][helper.relative_to(root).as_posix()]["version"] = version
    lockfile.write_bytes((json.dumps(data, indent=2) + "\n").encode())


def test_nested_helper_works_until_it_is_removed(shop):  # noqa: F811
    helper = lock(shop, nested=True)
    sources = tree(shop)
    s0ma(shop, "check")
    assert tree(shop) == sources
    build(shop)
    s0ma(shop, "verify", ".")
    raw_verify(shop)
    assert_host_accepts(shop)
    after = tree(shop)
    assert {name: after[name] for name in sources} == sources
    shutil.rmtree(helper)
    assert_drift_refused(shop)


def test_changed_transitive_helper_is_refused_before_it_runs(shop):  # noqa: F811
    helper = lock(shop)
    build(shop)
    raw_verify(shop)
    original = (helper / "index.js").read_bytes()
    throw_on_load(helper)
    assert_drift_refused(shop)
    # Restoring the exact bytes is enough; nothing was rewritten meanwhile.
    (helper / "index.js").write_bytes(original)
    s0ma(shop, "verify", ".")
    raw_verify(shop)
    assert_host_accepts(shop)


def test_consistent_lock_must_still_satisfy_the_requested_range(shop):  # noqa: F811
    helper = lock(shop)
    # Another version inside ^2.0.0 is fine, so only the range can be at fault below.
    set_helper_version(shop, helper, "2.9.0")
    s0ma(shop, "check")
    set_helper_version(shop, helper, "3.0.0")
    assert_refused(shop, HELPER)


def test_shadow_added_after_build_is_refused(shop):  # noqa: F811
    helper = lock(shop)
    build(shop)
    raw_verify(shop)
    # Node would now prefer this copy, although every locked file is unchanged.
    nested = shop / "node_modules" / MONEY / "node_modules"
    shutil.copytree(helper, nested / HELPER)
    change(nested / HELPER / "index.js", "return price;", "return price + 1;")
    assert_drift_refused(shop)
    assert_refused(shop, HELPER)
    shutil.rmtree(nested)
    s0ma(shop, "verify", ".")
    raw_verify(shop)
    assert_host_accepts(shop)


def test_package_code_only_runs_on_explicit_execution(shop):  # noqa: F811
    throw_on_load(lock(shop))
    s0ma(shop, "check")
    build(shop)
    before = tree(shop)
    s0ma(shop, "verify", ".")
    s0ma(shop, "graph", ".", *JSON, "--detail", "full")
    for command in ("verify-host", "test"):
        assert EXECUTED in s0ma(shop, command, *NODE, fails=True)
    assert tree(shop) == before
