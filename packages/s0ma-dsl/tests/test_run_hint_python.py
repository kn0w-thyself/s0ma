"""Step 3 of ``s0ma new project`` names a Python that works where the person is.

A project's bootstrap imports s0ma. After ``uv tool install s0ma-lang`` the
``python`` on ``PATH`` is not the Python s0ma lives in, so the printed
``python bootstrap/main.py`` would fail; ``uv run python bootstrap/main.py``
works. :func:`s0ma_dsl.cli.where.python_command` decides which to print and
:func:`s0ma_dsl.cli.new_project.run_hint_here` puts it into the hint. Every
test here pins ``UV``, ``PATH`` and the running Python, so the suite reads the
same under ``uv run pytest`` and plain ``pytest``.
"""

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING

import pytest

from s0ma_dsl.cli.main import EXIT_SUCCESS, S0maCLI
from s0ma_dsl.cli.new_project import run_hint_here
from s0ma_dsl.cli.templates import TEMPLATE_CHOICES, get_archetype
from s0ma_dsl.cli.where import (
    PLAIN_PYTHON,
    UV_RUN_PYTHON,
    UV_VARIABLE,
    python_command,
)

if TYPE_CHECKING:
    from pathlib import Path

posix_only = pytest.mark.skipif(
    sys.platform == "win32", reason="builds POSIX executables and links"
)

#: Where every next-steps command starts, counted from the step's label.
COMMAND_COLUMN = len("Validate:                     ")


def _program(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    program = folder / name
    program.write_text("#!/bin/sh\n", encoding="utf-8")
    program.chmod(0o755)
    return program


@posix_only
class TestPythonCommand:
    def test_uv_started_s0ma_so_the_command_goes_through_uv(self, tmp_path: Path) -> None:
        bin_dir = tmp_path / "bin"
        _program(bin_dir, "python")
        env = {UV_VARIABLE: "/somewhere/uv", "PATH": str(bin_dir)}
        assert python_command(env, str(bin_dir / "python3")) == UV_RUN_PYTHON

    def test_the_python_on_path_is_beside_s0mas_own(self, tmp_path: Path) -> None:
        bin_dir = tmp_path / "venv" / "bin"
        _program(bin_dir, "python")
        env = {"PATH": str(bin_dir)}
        assert python_command(env, str(bin_dir / "python3")) == PLAIN_PYTHON

    def test_an_empty_uv_variable_is_not_uv(self, tmp_path: Path) -> None:
        bin_dir = tmp_path / "venv" / "bin"
        _program(bin_dir, "python")
        env = {UV_VARIABLE: "", "PATH": str(bin_dir)}
        assert python_command(env, str(bin_dir / "python3")) == PLAIN_PYTHON

    def test_the_python_on_path_is_another_one(self, tmp_path: Path) -> None:
        _program(tmp_path / "other", "python")
        mine = _program(tmp_path / "tools" / "s0ma-lang" / "bin", "python3")
        env = {"PATH": str(tmp_path / "other")}
        assert python_command(env, str(mine)) == UV_RUN_PYTHON

    def test_no_python_on_path(self, tmp_path: Path) -> None:
        mine = _program(tmp_path / "tools" / "s0ma-lang" / "bin", "python3")
        (tmp_path / "empty").mkdir()
        env = {"PATH": str(tmp_path / "empty")}
        assert python_command(env, str(mine)) == UV_RUN_PYTHON

    def test_a_link_to_s0mas_python_in_another_folder_is_another_python(
        self, tmp_path: Path
    ) -> None:
        """A virtual environment's ``python`` links to its base interpreter.

        Resolving the link would call it s0ma's own Python, though s0ma is
        not installed in that environment. The folders differ, so it is not.
        """
        base = _program(tmp_path / "base" / "bin", "python3")
        venv_bin = tmp_path / "venv" / "bin"
        venv_bin.mkdir(parents=True)
        (venv_bin / "python").symlink_to(base)
        env = {"PATH": str(venv_bin)}
        assert python_command(env, str(base)) == UV_RUN_PYTHON

    def test_with_nothing_given_it_reads_this_process(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        bin_dir = tmp_path / "bin"
        _program(bin_dir, "python")
        monkeypatch.delenv(UV_VARIABLE, raising=False)
        monkeypatch.setenv("PATH", str(bin_dir))
        monkeypatch.setattr(sys, "executable", str(bin_dir / "python3"))
        assert python_command() == PLAIN_PYTHON
        monkeypatch.setenv(UV_VARIABLE, "/somewhere/uv")
        assert python_command() == UV_RUN_PYTHON


class TestRunHintHere:
    @pytest.mark.parametrize("python", [PLAIN_PYTHON, UV_RUN_PYTHON])
    @pytest.mark.parametrize("template", ["service", "cli", "agent"])
    def test_the_command_names_the_python_and_keeps_its_column(
        self, template: str, python: str
    ) -> None:
        hint = get_archetype(template).run_hint
        here = run_hint_here(hint, python)
        label, _, rest = hint.partition(":")
        command = rest.lstrip(" ")
        assert command.startswith(f"{PLAIN_PYTHON} ")
        assert here == (f"{label}:".ljust(COMMAND_COLUMN) + python + command[len(PLAIN_PYTHON) :])

    @pytest.mark.parametrize("python", [PLAIN_PYTHON, UV_RUN_PYTHON])
    def test_the_library_import_line_is_not_a_command(self, python: str) -> None:
        hint = get_archetype("library").run_hint
        assert run_hint_here(hint, python) == hint

    def test_every_hint_starts_in_the_column_of_the_other_steps(self) -> None:
        for name in TEMPLATE_CHOICES:
            hint = get_archetype(name).run_hint
            if hint:
                label, _, rest = hint.partition(":")
                lead = len(label) + 1 + len(rest) - len(rest.lstrip(" "))
                assert lead == COMMAND_COLUMN, name


def _step_3(out: str) -> str:
    (line,) = [line for line in out.splitlines() if line.startswith("  3. ")]
    return line


class TestStep3AsPrinted:
    @posix_only
    def test_where_the_python_on_path_is_s0mas_own(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.delenv(UV_VARIABLE, raising=False)
        bin_dir = tmp_path / "bin"
        _program(bin_dir, "python")
        monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
        monkeypatch.setattr(
            "s0ma_dsl.cli.new_project.python_command",
            lambda: python_command(executable=str(bin_dir / "python3")),
        )

        code = S0maCLI().run(["new", "project", str(tmp_path / "shop"), "--template", "service"])

        assert code == EXIT_SUCCESS
        assert _step_3(capsys.readouterr().out) == (
            "  3. Run the wired service:        python bootstrap/main.py"
        )

    def test_where_uv_started_s0ma(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setenv(UV_VARIABLE, "/somewhere/uv")

        code = S0maCLI().run(["new", "project", str(tmp_path / "shop"), "--template", "service"])

        assert code == EXIT_SUCCESS
        assert _step_3(capsys.readouterr().out) == (
            "  3. Run the wired service:        uv run python bootstrap/main.py"
        )

    def test_the_sample_says_it_the_same_way(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setenv(UV_VARIABLE, "/somewhere/uv")

        code = S0maCLI().run(["new", "project", str(tmp_path / "agent"), "--sample", "--step", "1"])

        assert code == EXIT_SUCCESS
        assert _step_3(capsys.readouterr().out) == (
            "  3. Ask the agent something:      uv run python bootstrap/main.py "
            '"Can I still change the address on order A5678?"'
        )

    def test_nothing_written_into_the_project_changes(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setenv(UV_VARIABLE, "/somewhere/uv")
        target = tmp_path / "agent"

        code = S0maCLI().run(["new", "project", str(target), "--sample"])

        assert code == EXIT_SUCCESS
        capsys.readouterr()
        pyproject = (target / "pyproject.toml").read_text(encoding="utf-8")
        assert 'health_command = "python bootstrap/main.py"' in pyproject
        for path in target.rglob("*"):
            if path.is_file() and "build" not in path.relative_to(target).parts:
                assert UV_RUN_PYTHON not in path.read_text(encoding="utf-8", errors="replace")
