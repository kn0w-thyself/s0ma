"""Black-box checks of migrating an isolated pnpm workspace. No network is used."""

import json
import shutil
import subprocess
import sys

import pytest
from test_installed import change, s0ma, tree
from test_migrate_imports import RUNTIME
from test_migrate_pnpm import WORKSPACE, link, migrate, refuse, workspace  # noqa: F401

STORE = "node_modules/.pnpm/round-lib@1.0.0/node_modules/round-lib"
WRONG_KEY = "node_modules/.pnpm/round-lib@1.0.1/node_modules/round-lib"
DEPENDENCY = "packages/math/node_modules/round-lib"


# Isolated is also what pnpm uses when nodeLinker is absent.
@pytest.fixture(params=["nodeLinker: isolated\n", ""], ids=["isolated", "default"])
def isolated(request, workspace):  # noqa: F811
    change(workspace / WORKSPACE, "nodeLinker: hoisted\n", request.param)
    store = workspace / STORE
    store.parent.mkdir(parents=True)
    (workspace / "node_modules/round-lib").rename(store)
    link(store, workspace / DEPENDENCY)
    return workspace


def test_isolated_member_works_without_the_workspace(tmp_path, isolated):
    before = tree(isolated)
    plan = json.loads(migrate(isolated, "out"))
    assert plan["applied"] is True and plan["declarations_match"] is True
    assert plan["blockers"] == []
    assert tree(isolated) == before
    assert not (tmp_path / "ran").exists()

    out = tmp_path.resolve() / "out"
    for path in out.rglob("*"):
        assert path.resolve() == path, "the output must not contain links"

    # Anything still pointing at the original workspace now fails to load.
    shutil.rmtree(isolated)
    s0ma(out, "verify", ".")
    args = ["node", "--input-type=module", "-e", RUNTIME, out / "compat/src/app.js"]
    options = {"capture_output": True, "text": True, "encoding": "utf-8", "timeout": 60}
    result = subprocess.run(args, cwd=tmp_path, **options)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == 235


@pytest.mark.parametrize("target", [WRONG_KEY, f"../outside/{STORE}"], ids=["key", "outside"])
def test_link_to_an_identical_copy_is_refused(isolated, target):
    migrate(isolated, "baseline")
    # The correct store entry stays, so only the link's target can be at fault.
    copy = (isolated / target).resolve()
    shutil.copytree(isolated / STORE, copy)
    path = isolated / DEPENDENCY
    path.rmdir() if sys.platform == "win32" else path.unlink()
    link(copy, path)
    assert tree(path.resolve()) == tree(isolated / STORE)
    refuse(isolated)
