"""``s0ma check`` on a directory it may not read.

A path given to ``s0ma check`` whose ``pyproject.toml`` cannot be read ends
in one line on stderr and exit 2, with or without ``--format json`` and
inside a project or outside one. Before, the run left as ``Internal error``
and exit 3 in three of those four shapes.

A bare ``s0ma check`` that meets a directory under ``src`` it cannot read
skips it, as before, and now says so in one warning line on stderr. The
exit code and the JSON on stdout are what they would be without that
directory. The wording follows ``s0ma migrate grammar``.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from contextlib import contextmanager
from typing import TYPE_CHECKING

import pytest

from s0ma_dsl.cli.main import EXIT_USAGE_ERROR

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

_MODULE = """\
module sample_mod
    layer: DOMAIN
    version: 0.1.0
    intent: "A small module for the locked path tests."
    exports: [greet]

    requires: none
    uses: none
    soft_requires: none
    runtime_only_requires: none
    deferred_requires: none
    exports_helpers: none
nerve greet :: DOMAIN
    kind: FUNCTION
    visibility: PUBLIC
    intent: "Return a greeting."
    expects: "name: str"
    guarantees: "Returns a non-empty greeting string."
    forbids: none
    evaluates_at: FUNCTION_BOUNDARY
    provides: none
    returns: none
    raises: none
    interface: none
    latency_ms: none
    depends_on: none
    internal: none
    expected_exceptions: none
    consumes_via_dict: none
    declares_attributes: none
    covered_by: none
    ---
    def greet(name: str) -> str:
        return f"Hello, {name}!"
"""

_PYPROJECT = """\
[project]
name = "sample_project"
version = "0.0.1"

[tool.s0ma]
source_roots = ["src"]
test_roots = ["tests"]
build_dir = "build"
bootstrap_files = []
mode = "dev"
"""


def _mode_change_cannot_lock() -> str | None:
    """Why a mode change cannot make a directory unreadable here, if it cannot."""

    if sys.platform == "win32":
        return "a mode change does not make a directory unreadable on Windows"
    if os.geteuid() == 0:
        return "a run as root reads a directory whatever its mode"
    return None


_needs_lock = pytest.mark.skipif(
    _mode_change_cannot_lock() is not None,
    reason=_mode_change_cannot_lock() or "",
)


@contextmanager
def _mode(path: Path, mode: int) -> Iterator[None]:
    original = stat.S_IMODE(path.stat().st_mode)
    path.chmod(mode)
    try:
        yield
    finally:
        path.chmod(original)


def _run_s0ma(argv: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-m", "s0ma_dsl", *argv],
        cwd=cwd,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


def _project(root: Path) -> Path:
    """A project with one readable module under ``src``."""

    (root / "src").mkdir(parents=True)
    (root / "src" / "sample_mod.s0ma").write_text(_MODULE, encoding="utf-8")
    (root / "pyproject.toml").write_text(_PYPROJECT, encoding="utf-8")
    return root


def _add_locked_folder(project: Path) -> Path:
    locked = project / "src" / "locked"
    locked.mkdir()
    (locked / "other.s0ma").write_text("", encoding="utf-8")
    return locked


def _add_root_under_a_locked_folder(project: Path) -> Path:
    """A second source root, ``vendor/mods``; returns ``vendor`` to lock."""

    parent = project / "vendor"
    (parent / "mods").mkdir(parents=True)
    (parent / "mods" / "other.s0ma").write_text("", encoding="utf-8")
    pyproject = project / "pyproject.toml"
    pyproject.write_text(
        pyproject.read_text(encoding="utf-8").replace(
            'source_roots = ["src"]', 'source_roots = ["src", "vendor/mods"]',
        ),
        encoding="utf-8",
    )
    return parent


def _error_line(pyproject: Path) -> str:
    return (
        f"Cannot read {pyproject.resolve().as_posix()} (Permission denied) "
        f"while resolving the project; nothing ran."
    )


def _warning_line(relative: str) -> str:
    return (
        f"warning: s0ma check: cannot read directory {relative} "
        f"(Permission denied); it was skipped, so no .s0ma file under it "
        f"was checked."
    )


def _assert_one_plain_line(
    proc: subprocess.CompletedProcess[str], pyproject: Path,
) -> None:
    assert "Internal error" not in proc.stdout + proc.stderr
    assert proc.stdout == ""
    assert proc.stderr.splitlines() == [_error_line(pyproject)]
    assert proc.returncode == EXIT_USAGE_ERROR


# ---------------------------------------------------------------------------
# A locked path given to check ends in one line and exit 2
# ---------------------------------------------------------------------------


@_needs_lock
def test_a_locked_folder_outside_a_project_with_json_ends_in_one_line(
    tmp_path: Path,
) -> None:
    locked = tmp_path / "locked"
    locked.mkdir()
    (locked / "a.s0ma").write_text("", encoding="utf-8")
    with _mode(locked, 0):
        proc = _run_s0ma(["check", "locked", "--format", "json"], cwd=tmp_path)
    _assert_one_plain_line(proc, locked / "pyproject.toml")


@_needs_lock
def test_a_locked_folder_inside_a_project_ends_in_one_line(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path / "proj")
    locked = _add_locked_folder(project)
    with _mode(locked, 0):
        proc = _run_s0ma(["check", "src/locked"], cwd=project)
    _assert_one_plain_line(proc, locked / "pyproject.toml")


@_needs_lock
def test_a_locked_folder_inside_a_project_with_json_ends_in_one_line(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path / "proj")
    locked = _add_locked_folder(project)
    with _mode(locked, 0):
        proc = _run_s0ma(
            ["check", "src/locked", "--format", "json"], cwd=project,
        )
    _assert_one_plain_line(proc, locked / "pyproject.toml")


@_needs_lock
def test_deferred_surface_on_a_locked_folder_inside_a_project_ends_in_one_line(
    tmp_path: Path,
) -> None:
    """``s0ma deferred-surface`` resolves the project from its path as check does."""

    project = _project(tmp_path / "proj")
    locked = _add_locked_folder(project)
    with _mode(locked, 0):
        proc = _run_s0ma(["deferred-surface", "src/locked"], cwd=project)
    _assert_one_plain_line(proc, locked / "pyproject.toml")


# ---------------------------------------------------------------------------
# A bare check skips a locked folder under src with one warning
# ---------------------------------------------------------------------------


@_needs_lock
@pytest.mark.parametrize(
    "lock_mode",
    [0, stat.S_IRUSR],
    ids=["no-access", "listable-but-not-searchable"],
)
def test_a_bare_check_warns_about_a_locked_folder_and_keeps_its_exit_code(
    tmp_path: Path, lock_mode: int,
) -> None:
    plain = _project(tmp_path / "plain")
    project = _project(tmp_path / "proj")
    locked = _add_locked_folder(project)
    expected = _run_s0ma(["check"], cwd=plain)
    with _mode(locked, lock_mode):
        proc = _run_s0ma(["check"], cwd=project)
    assert proc.stderr.splitlines() == [_warning_line("src/locked")]
    assert "Internal error" not in proc.stdout
    assert proc.stdout == expected.stdout
    assert proc.returncode == expected.returncode


@_needs_lock
def test_a_bare_check_with_json_warns_on_stderr_and_keeps_its_json(
    tmp_path: Path,
) -> None:
    plain = _project(tmp_path / "plain")
    project = _project(tmp_path / "proj")
    locked = _add_locked_folder(project)
    expected = _run_s0ma(["check", "--format", "json"], cwd=plain)
    with _mode(locked, 0):
        proc = _run_s0ma(["check", "--format", "json"], cwd=project)
    assert proc.stderr.splitlines() == [_warning_line("src/locked")]
    assert json.loads(proc.stdout) == json.loads(expected.stdout)
    assert proc.returncode == expected.returncode


@_needs_lock
def test_a_bare_check_warns_about_a_root_under_a_locked_folder_and_keeps_its_exit_code(
    tmp_path: Path,
) -> None:
    """A configured root that cannot be looked at is skipped with the same warning.

    Before, Python 3.11 to 3.13 left as ``Internal error`` and exit 3, and
    from 3.14 the root was passed over without a word.
    """

    plain = _project(tmp_path / "plain")
    project = _project(tmp_path / "proj")
    locked = _add_root_under_a_locked_folder(project)
    expected = _run_s0ma(["check"], cwd=plain)
    with _mode(locked, 0):
        proc = _run_s0ma(["check"], cwd=project)
    assert proc.stderr.splitlines() == [_warning_line("vendor/mods")]
    assert "Internal error" not in proc.stdout
    assert proc.stdout == expected.stdout
    assert proc.returncode == expected.returncode


def test_a_bare_check_without_a_locked_folder_prints_no_warning(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path / "proj")
    proc = _run_s0ma(["check"], cwd=project)
    assert "warning: s0ma check:" not in proc.stderr
