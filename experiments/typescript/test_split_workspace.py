"""Black-box checks of --split-deps on a type-only workspace member. No network is used."""

import json
import os
import shutil
import subprocess

import pytest
from test_installed import change, s0ma, tree
from test_migrate_imports import RUNTIME
from test_migrate_pnpm import LINK as PNPM_LINK
from test_migrate_pnpm import LOCK as PNPM_LOCK
from test_migrate_pnpm import MATH
from test_migrate_pnpm import workspace as pnpm_workspace  # noqa: F401
from test_migrate_workspace import HELPER, LINK, link, migrate
from test_migrate_workspace import hook  # noqa: F401
from test_migrate_workspace import workspace as npm_workspace  # noqa: F401
from test_npm_lock import LOCK, set_json

TYPES = "dist/index.d.ts"
APP = """import type {{ cents }} from "{name}";

export function total(amount: number): ReturnType<typeof cents> {{
  return Math.round(amount * 100);
}}
"""


@pytest.fixture(params=["npm", "pnpm"])
def split(request):
    """The workspace root, the imported member's name and the link to it."""
    root = request.getfixturevalue(f"{request.param}_workspace")
    name, path = (HELPER, LINK) if request.param == "npm" else (MATH, PNPM_LINK)
    (root / "packages/app/src/app.ts").write_bytes(APP.format(name=name).encode())
    (root / path / "dist/template.html").write_bytes(b"<p>Hello</p>")
    return root, name, root / path


def apply(root, out, **options):
    return migrate(root, "--split-deps", "--apply", "--output-dir", out, **options)


def assert_refused(root):
    before = tree(root.parent)
    migrate(root, "--split-deps", fails=True)
    apply(root, root.parent / "out", fails=True)
    assert tree(root.parent) == before


def test_type_only_member_keeps_only_declarations(tmp_path, split):
    root, name, member = split
    before, types = tree(root), (member / TYPES).read_bytes()
    out = tmp_path.resolve() / "out"
    plan = json.loads(apply(root, out))
    assert plan["applied"] is True and plan["blockers"] == []
    assert plan["declarations_match"] is True
    assert tree(root) == before

    copy = out / "node_modules" / name
    assert tree(copy / "dist").keys() == {"index.d.ts"}
    assert (copy / TYPES).read_bytes() == types
    for path in out.rglob("*"):
        assert path.resolve() == path, "the output must not contain links"

    # Anything still pointing at the original workspace now fails to load.
    s0ma(out, "verify", ".")
    root.rename(tmp_path / "moved")
    s0ma(out, "verify", ".")
    result = subprocess.run(
        ["node", "--input-type=module", "-e", RUNTIME, out / "compat/src/app.js"],
        cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == 234
    assert not (tmp_path / "ran").exists()
    change(copy / TYPES, "cents(value", "cents(other")
    s0ma(out, "verify", ".", fails=True)


@pytest.mark.parametrize("fault", ["lock", "link"])
def test_mismatch_is_still_refused(tmp_path, split, fault):
    root, _, member = split
    # The untouched workspace is accepted, so only the edit can be at fault.
    assert json.loads(migrate(root, "--split-deps"))["blockers"] == []
    if fault == "link":
        shutil.copytree(member, tmp_path / "outside")
        member.rmdir() if os.name == "nt" else member.unlink()
        link(member, tmp_path / "outside")
    elif (root / PNPM_LOCK).exists():
        change(root / PNPM_LOCK, "link:../math", "link:../other")
    else:
        set_json(root / LOCK, ("packages", LINK, "resolved"), "packages/app")
    assert_refused(root)
