"""``s0ma examples run`` finds the project's build, as ``s0ma test`` does.

Each example runs in a child interpreter in a temporary directory, with a
copy of the caller's environment. An example that imports a built module
used to fail with ``ModuleNotFoundError`` unless the caller set
``PYTHONPATH`` to the absolute path of the build folder by hand: with
``PYTHONPATH`` unset there was nothing to find the module on, and a relative
``PYTHONPATH=build`` pointed into the temporary directory.

The command now puts the resolved project's ``build_dir`` first on the
child's ``PYTHONPATH``, made absolute, and keeps whatever the caller set
after it. With no project, or no build folder yet, the child's
``PYTHONPATH`` is the caller's, as before.

These tests run the real command, in its own process, on a project
``s0ma new project`` made and ``s0ma build src`` built.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from pathlib import Path

#: Two examples appended to the starter module. One imports the starter
#: nerve from the build; the other reports the ``PYTHONPATH`` it was given.
_EXAMPLES = """
example imports_a_built_module
    intent: "Shows that describe_self returns one readable line."
    demonstrates: [nerve::describe_self]
    runs_in: standalone
    ---
    from core_domain import describe_self
    print(describe_self())

example reports_its_python_path
    intent: "Shows the PYTHONPATH an example runs with."
    demonstrates: [nerve::describe_self]
    runs_in: standalone
    ---
    import os
    print(os.environ.get("PYTHONPATH", "<unset>"))
"""


def _env(tmp_path: Path, pythonpath: str | None) -> dict[str, str]:
    env = dict(
        os.environ,
        S0MA_HOME=str(tmp_path / "s0ma-home"),
        PYTHONIOENCODING="utf-8",
    )
    env.pop("PYTHONPATH", None)
    if pythonpath is not None:
        env["PYTHONPATH"] = pythonpath
    return env


def _s0ma(
    argv: list[str], cwd: Path, env: dict[str, str],
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-m", "s0ma_dsl", *argv],
        cwd=cwd,
        env=env,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


def _run_examples(
    cwd: Path, env: dict[str, str],
) -> tuple[int, dict[str, dict[str, Any]]]:
    ran = _s0ma(["examples", "run", "src", "--format", "json"], cwd, env)
    assert ran.returncode in (0, 1), ran.stdout + ran.stderr
    return ran.returncode, {r["name"]: r for r in json.loads(ran.stdout)}


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A project ``s0ma new project`` made, with two examples, built."""
    home = tmp_path_factory.mktemp("examples-run")
    env = _env(home, None)
    project = home / "shop"
    made = _s0ma(["new", "project", str(project), "--quiet"], home, env)
    assert made.returncode == 0, made.stdout + made.stderr

    source = project / "src" / "core" / "core_domain.s0ma"
    source.write_text(
        source.read_text(encoding="utf-8") + _EXAMPLES,
        encoding="utf-8",
        newline="\n",
    )
    rebuilt = _s0ma(["build", "src"], project, env)
    assert rebuilt.returncode == 0, rebuilt.stdout + rebuilt.stderr
    assert (project / "build" / "core_domain.py").is_file()
    return project


@pytest.mark.parametrize(
    ("caller_pythonpath", "after_build"),
    [
        pytest.param(None, None, id="unset"),
        pytest.param("build", "build", id="relative-build"),
    ],
)
def test_an_example_imports_the_build(
    built: Path,
    tmp_path: Path,
    caller_pythonpath: str | None,
    after_build: str | None,
) -> None:
    returncode, results = _run_examples(built, _env(tmp_path, caller_pythonpath))

    imported = results["imports_a_built_module"]
    assert imported["passed"] is True, imported["stderr"]
    assert imported["stdout"].strip() == (
        "A s0ma starter component that maintains a model of itself."
    )
    assert returncode == 0

    build_dir = str((built / "build").resolve())
    expected = build_dir if after_build is None else os.pathsep.join(
        [build_dir, after_build]
    )
    assert results["reports_its_python_path"]["stdout"].strip() == expected


def test_an_absolute_build_path_still_works(built: Path, tmp_path: Path) -> None:
    """The old workaround keeps working, with the build folder listed twice."""
    build_dir = str((built / "build").resolve())
    returncode, results = _run_examples(built, _env(tmp_path, build_dir))
    assert returncode == 0
    assert results["imports_a_built_module"]["passed"] is True
    assert results["reports_its_python_path"]["stdout"].strip() == os.pathsep.join(
        [build_dir, build_dir]
    )


def test_no_build_folder_leaves_the_python_path_alone(
    built: Path, tmp_path: Path,
) -> None:
    project = tmp_path / "shop"
    shutil.copytree(built, project)
    shutil.rmtree(project / "build")

    returncode, results = _run_examples(project, _env(tmp_path, "caller-entry"))
    assert returncode == 1
    assert results["reports_its_python_path"]["stdout"].strip() == "caller-entry"
    imported = results["imports_a_built_module"]
    assert imported["passed"] is False
    assert "ModuleNotFoundError" in imported["stderr"]


def test_no_project_leaves_the_python_path_alone(
    built: Path, tmp_path: Path,
) -> None:
    """Sources outside any ``[tool.s0ma]`` project run as they always did."""
    loose = tmp_path / "loose"
    shutil.copytree(built / "src", loose / "src")

    returncode, results = _run_examples(loose, _env(tmp_path, None))
    assert returncode == 1
    assert results["reports_its_python_path"]["stdout"].strip() == "<unset>"
    assert results["imports_a_built_module"]["passed"] is False
