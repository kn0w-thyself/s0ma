"""Black-box checks of two versions of one library in a workspace. No network is used."""

import json
import shutil
import subprocess

import pytest
from test_installed import change, s0ma, tree
from test_migrate_imports import RUNTIME
from test_migrate_workspace import (  # noqa: F401
    HELPER,
    assert_accepted,
    assert_refused,
    hook,
    migrate,
    workspace,
)
from test_npm_lock import HELPER as LIBRARY
from test_npm_lock import LOCK, install_helper, set_json

HOISTED = f"node_modules/{LIBRARY}"
NESTED = f"packages/helper/{HOISTED}"
# Each major version computes something else, so using the wrong one is noticed.
RESULTS = {"1": "price + 1", "2": "price * 2"}


def put(root, folder, version):
    """Install and lock one copy of the library, replacing any copy in the folder."""
    entry = install_helper(root, folder, version, RESULTS[version[0]])
    set_json(root / LOCK, ("packages", folder), entry)


def depend(root, member, wanted):
    keys = ("dependencies", LIBRARY)
    set_json(root / member / "package.json", keys, wanted)
    set_json(root / LOCK, ("packages", member, *keys), wanted)


@pytest.fixture
def versions(workspace):  # noqa: F811
    """The app uses version 1 directly and version 2 through the helper."""
    depend(workspace, "packages/app", "^1.0.0")
    depend(workspace, "packages/helper", "^2.0.0")
    put(workspace, HOISTED, "1.0.0")
    put(workspace, NESTED, "2.1.0")
    load = f'import {{ keep }} from "{LIBRARY}";\n'
    app = workspace / "packages/app/src/app.ts"
    first = f'import {{ cents }} from "{HELPER}";\n'
    change(app, first, first + load)
    change(app, "return cents(amount);", "return keep(cents(amount));")
    helper = workspace / "packages/helper/dist/index.js"
    change(helper, "export function", load + "export function")
    change(helper, "value * 100", "keep(value) * 100")
    return workspace


@pytest.mark.parametrize("flags", [(), ("--incremental",)])
def test_both_versions_work_without_the_workspace(tmp_path, versions, flags):
    before = tree(versions)
    expected = {
        version: (versions / folder / "index.js").read_bytes()
        for folder, version in ((HOISTED, "1.0.0"), (NESTED, "2.1.0"))
    }
    out = tmp_path.resolve() / "out"
    plan = json.loads(migrate(versions, *flags, "--apply", "--output-dir", out))
    assert plan["applied"] is True and plan["blockers"] == []
    assert plan["declarations_match"] is True
    assert tree(versions) == before

    # Anything still pointing at the workspace now fails to load.
    shutil.rmtree(versions)
    copies = {}
    for path in out.rglob("package.json"):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if manifest.get("name") == LIBRARY:
            copies[manifest["version"]] = path.with_name("index.js")
    assert {version: path.read_bytes() for version, path in copies.items()} == expected

    s0ma(out, "verify", ".")
    result = subprocess.run(
        ["node", "--input-type=module", "-e", RUNTIME, out / "compat/src/app.js"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    # Only version 1: 335. Only version 2: 938. Swapped: 668.
    assert json.loads(result.stdout) == 470

    # Verification covers each copy, not just one per package name.
    for path in copies.values():
        original = path.read_bytes()
        change(path, "return price", "return 1 + price")
        s0ma(out, "verify", ".", fails=True)
        path.write_bytes(original)
    s0ma(out, "verify", ".")


@pytest.mark.parametrize(
    ("member", "suitable", "wrong"),
    [("app", "1.0.1", "2.1.0"), ("helper", "2.1.1", "1.0.0")],
)
def test_wrong_nearer_version_is_refused(versions, member, suitable, wrong):
    folder = f"packages/{member}/{HOISTED}"
    put(versions, folder, suitable)
    assert_accepted(versions)
    # The lock and the installed copy agree, so only the range can be at fault.
    put(versions, folder, wrong)
    assert LIBRARY in migrate(versions, fails=True)
    assert_refused(versions)
