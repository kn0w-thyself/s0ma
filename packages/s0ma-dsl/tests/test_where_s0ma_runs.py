"""Where s0ma runs, and what ``doctor``, ``--help`` and ``new project`` say there.

Three places (:mod:`s0ma_dsl.cli.where`): under the s0ma plugin for Claude,
in Claude with no plugin, and in a terminal. The conftest starts every test
in a terminal; each test here sets the variables for its own place. What a
terminal sees is held by the doctor, help and new project tests that were
here before, which run unchanged.
"""

from __future__ import annotations

import hashlib
import json
import sys
from typing import TYPE_CHECKING, Any

import pytest

from s0ma_dsl.cli import doctor, new_project, where
from s0ma_dsl.cli.docs_commands import topic_index
from s0ma_dsl.cli.main import EXIT_SUCCESS, S0maCLI
from s0ma_dsl.cli.where import (
    CLAUDE_CODE_VALUE,
    CLAUDE_CODE_VARIABLE,
    CLAUDE_GUIDE,
    CLAUDE_NOTE,
    CLAUDE_NOTE_HEADING,
    CLAUDE_WITHOUT_PLUGIN,
    PLUGIN_VALUE,
    PLUGIN_VARIABLE,
    TERMINAL,
    UNDER_PLUGIN,
    where_s0ma_runs,
)
from s0ma_dsl.docs_model.bundle import INSTALLED, checkout_root, load_snapshot
from s0ma_dsl.docs_model.providers_cli import _walk
from s0ma_dsl.docs_model.resolve import resolve

if TYPE_CHECKING:
    from pathlib import Path

    from s0ma_dsl.cli.where import Place

#: Nothing s0ma prints or writes under the plugin may hold any of these. The
#: plugin's toolchain is on no PATH and needs no environment switched on.
NOT_UNDER_PLUGIN: tuple[str, ...] = ("claude mcp add", "PATH", "activate", ".venv")

#: The ``claude mcp add`` line. Under the plugin nothing names it; in Claude
#: with no plugin it is named only as one of two ways to an optional server,
#: beside the plugin, and never without "never both".
REGISTER = "claude mcp add"

#: What every hint in Claude with no plugin says, so that nobody connects the
#: server by hand beside the plugin's own.
NEVER_BOTH = "never both"


def _under_plugin(monkeypatch: pytest.MonkeyPatch) -> None:
    """The plugin's commands run inside Claude Code, so both are set."""
    monkeypatch.setenv(PLUGIN_VARIABLE, PLUGIN_VALUE)
    monkeypatch.setenv(CLAUDE_CODE_VARIABLE, CLAUDE_CODE_VALUE)


def _in_claude(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CLAUDE_CODE_VARIABLE, CLAUDE_CODE_VALUE)


def _held(text: str) -> list[str]:
    """The words from :data:`NOT_UNDER_PLUGIN` that *text* holds."""
    return [word for word in NOT_UNDER_PLUGIN if word in text]


def _run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = S0maCLI().run(argv)
    return code, capsys.readouterr().out


def _help(capsys: pytest.CaptureFixture[str], *argv: str) -> str:
    with pytest.raises(SystemExit) as exited:
        S0maCLI().run([*argv, "--help"])
    assert exited.value.code == 0
    return capsys.readouterr().out


def _doctor(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> tuple[str, dict[str, Any]]:
    """Doctor's text and its JSON, for *root*."""
    code, text = _run(["--project-root", str(root), "doctor"], capsys)
    assert code == EXIT_SUCCESS
    code, raw = _run(["--project-root", str(root), "doctor", "--format", "json"], capsys)
    assert code == EXIT_SUCCESS
    return text, json.loads(raw)


@pytest.fixture
def work(tmp_path: Path) -> Path:
    """A folder that is not a s0ma project."""
    folder = tmp_path / "work"
    folder.mkdir()
    return folder


def _server_on_path(monkeypatch: pytest.MonkeyPatch, *, found: bool) -> None:
    """Make the shared ``s0ma-mcp`` lookup answer *found*, whatever is installed.

    ``PATH`` finds the server or not, and nothing is beside the running
    Python, so ``PATH`` alone answers.
    """
    real_which = where.shutil.which

    def which(command: str, *args: Any, **kwargs: Any) -> str | None:
        if command != where.SERVER_COMMAND:
            return real_which(command, *args, **kwargs)
        return "/somewhere/bin/s0ma-mcp" if found else None

    monkeypatch.setattr(where.shutil, "which", which)
    monkeypatch.setattr(where, "server_beside_python", lambda: None)


def _new_project(target: Path, template: str | None) -> list[str]:
    argv = ["new", "project", str(target)]
    return argv if template is None else [*argv, "--template", template]


def _step_4(out: str) -> str:
    """What step 4 of the next steps says, after its label."""
    lines = [line for line in out.splitlines() if "4. Agent authoring over MCP:" in line]
    assert len(lines) == 1
    return lines[0].split(":", 1)[1].strip()


def _toolchain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, server: bool, name: str = "toolchain"
) -> Path:
    """A toolchain folder whose Python runs doctor, with the server beside it or not.

    Nothing finds ``s0ma-mcp`` on the PATH, so only the folder can answer.
    """
    folder = tmp_path / name / "bin"
    folder.mkdir(parents=True)
    python = folder / ("python.exe" if sys.platform == "win32" else "python")
    python.write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "executable", str(python))
    monkeypatch.setattr(where.shutil, "which", lambda *_args, **_kwargs: None)
    program = folder / ("s0ma-mcp.exe" if sys.platform == "win32" else "s0ma-mcp")
    if server:
        program.write_text("#!/bin/sh\n", encoding="utf-8")
        program.chmod(0o755)
    return program


def _without_mcp_package(monkeypatch: pytest.MonkeyPatch) -> None:
    """Report s0ma-lang-mcp as absent, leaving every other lookup real."""
    installed = doctor._dist_version
    monkeypatch.setattr(
        doctor,
        "_dist_version",
        lambda name: None if name == "s0ma-lang-mcp" else installed(name),
    )


def _remediations(report: dict[str, Any], section: str) -> list[str]:
    return [
        str(item.get("remediation"))
        for item in report["findings"]
        if item["section"] == section
    ]


# ---------------------------------------------------------------------------
# Which place this is
# ---------------------------------------------------------------------------


class TestWhichPlace:
    @pytest.mark.parametrize(
        ("env", "place"),
        [
            ({}, TERMINAL),
            ({"CLAUDECODE": "1"}, CLAUDE_WITHOUT_PLUGIN),
            ({"S0MA_PLUGIN": "claude"}, UNDER_PLUGIN),
            ({"S0MA_PLUGIN": "claude", "CLAUDECODE": "1"}, UNDER_PLUGIN),
            ({"S0MA_PLUGIN": "other", "CLAUDECODE": "1"}, CLAUDE_WITHOUT_PLUGIN),
            ({"S0MA_PLUGIN": "Claude"}, TERMINAL),
            ({"S0MA_PLUGIN": ""}, TERMINAL),
            ({"CLAUDECODE": "0"}, TERMINAL),
            ({"CLAUDECODE": "true"}, TERMINAL),
        ],
    )
    def test_each_environment_is_one_place(self, env: dict[str, str], place: str) -> None:
        assert where_s0ma_runs(env) == place

    def test_the_names_are_the_ones_the_plugin_and_claude_code_set(self) -> None:
        assert (PLUGIN_VARIABLE, PLUGIN_VALUE) == ("S0MA_PLUGIN", "claude")
        assert (CLAUDE_CODE_VARIABLE, CLAUDE_CODE_VALUE) == ("CLAUDECODE", "1")

    def test_with_no_environment_given_it_reads_this_process(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        assert where_s0ma_runs() == TERMINAL
        _in_claude(monkeypatch)
        assert where_s0ma_runs() == CLAUDE_WITHOUT_PLUGIN
        _under_plugin(monkeypatch)
        assert where_s0ma_runs() == UNDER_PLUGIN


# ---------------------------------------------------------------------------
# Under the plugin
# ---------------------------------------------------------------------------


class TestUnderThePlugin:
    def test_doctor_finds_the_server_beside_its_python(
        self,
        work: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _under_plugin(monkeypatch)
        program = _toolchain(tmp_path, monkeypatch, server=True)

        text, report = _doctor(work, capsys)

        mcp = report["mcp"]
        assert mcp["found"] is True
        assert mcp["server_executable"] == str(program)
        assert mcp["registration_hint"] == doctor.PLUGIN_HINT
        assert f"  s0ma-mcp    found at {program}" in text
        assert f"  register    {doctor.PLUGIN_HINT}" in text
        assert _remediations(report, "mcp") == []
        assert _held(text) == []
        assert _held(json.dumps(report)) == []
        # The JSON keeps its shape, and the text still ends where the
        # plugin's doctor skill says it does.
        assert "claude_note" not in report
        assert text.rstrip("\n").splitlines()[-1].startswith("ok")

    def test_doctor_with_no_server_sends_the_reader_to_setup(
        self,
        work: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _under_plugin(monkeypatch)
        _toolchain(tmp_path, monkeypatch, server=False)

        text, report = _doctor(work, capsys)

        assert report["mcp"]["found"] is False
        assert report["mcp"]["server_executable"] is None
        assert report["mcp"]["registration_hint"] == doctor.PLUGIN_HINT
        (finding,) = [f for f in report["findings"] if f["section"] == "mcp"]
        assert finding["message"] == "this s0ma install is missing its server, s0ma-mcp"
        assert finding["remediation"] == "Run /s0ma:setup."
        assert "  s0ma-mcp    missing from this s0ma install" in text
        assert "      -> Run /s0ma:setup." in text
        assert _held(text) == []
        assert _held(json.dumps(report)) == []

    def test_a_missing_server_package_also_sends_the_reader_to_setup(
        self,
        work: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _under_plugin(monkeypatch)
        _toolchain(tmp_path, monkeypatch, server=False)
        _without_mcp_package(monkeypatch)

        text, report = _doctor(work, capsys)

        assert _remediations(report, "versions")[0] == "Run /s0ma:setup."
        assert _held(text) == []
        assert _held(json.dumps(report)) == []

    def test_new_project_says_the_plugin_starts_the_server(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _under_plugin(monkeypatch)
        target = tmp_path / "app"

        code, out = _run(["new", "project", str(target)], capsys)

        assert code == EXIT_SUCCESS
        assert (
            "  4. Agent authoring over MCP:                 "
            "the s0ma plugin for Claude starts the s0ma server; nothing to register"
        ) in out
        assert _held(out) == []
        agents = (target / "AGENTS.md").read_text(encoding="utf-8")
        assert new_project.AGENTS_CLAUDE_LINE in agents
        assert _held(agents) == []

    def test_new_project_json_holds_the_same_words(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        code, terminal = _run(
            ["new", "project", str(tmp_path / "one"), "--format", "json"], capsys
        )
        assert code == EXIT_SUCCESS
        _under_plugin(monkeypatch)
        code, out = _run(["new", "project", str(tmp_path / "two"), "--format", "json"], capsys)

        assert code == EXIT_SUCCESS
        report = json.loads(out)
        assert report["next_steps"]["mcp_hint"] == new_project.PLUGIN_MCP_HINT
        assert set(report) == set(json.loads(terminal))
        assert set(report["next_steps"]) == set(json.loads(terminal)["next_steps"])
        assert _held(out) == []
        assert _held((tmp_path / "two" / "AGENTS.md").read_text(encoding="utf-8")) == []

    def test_a_template_project_says_it_too(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _under_plugin(monkeypatch)
        target = tmp_path / "shop"

        code, out = _run(["new", "project", str(target), "--template", "service"], capsys)

        assert code == EXIT_SUCCESS
        assert (
            "  4. Agent authoring over MCP:     "
            "the s0ma plugin for Claude starts the s0ma server; nothing to register"
        ) in out
        assert _held(out) == []
        assert _held((target / "AGENTS.md").read_text(encoding="utf-8")) == []

        argv = ["new", "project", str(tmp_path / "shop2"), "--template", "service"]
        code, out = _run([*argv, "--format", "json"], capsys)
        assert code == EXIT_SUCCESS
        assert json.loads(out)["next_steps"]["mcp_hint"] == new_project.PLUGIN_MCP_HINT
        assert _held(out) == []

    def test_the_help_reads_as_in_a_terminal(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        terminal = _help(capsys)
        _under_plugin(monkeypatch)

        under_plugin = _help(capsys)

        assert under_plugin == terminal
        assert _held(under_plugin) == []


# ---------------------------------------------------------------------------
# Claude with no plugin
# ---------------------------------------------------------------------------


class TestClaudeWithoutThePlugin:
    def test_doctor_ends_with_the_passage_and_calls_the_server_optional(
        self, work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _in_claude(monkeypatch)
        _server_on_path(monkeypatch, found=True)

        text, report = _doctor(work, capsys)

        lines = text.rstrip("\n").splitlines()
        assert lines[-3:] == ["", CLAUDE_NOTE_HEADING, f"  {CLAUDE_NOTE}"]
        assert report["claude_note"] == CLAUDE_NOTE
        assert report["mcp"]["registration_hint"] == (
            "Optional. In a terminal, `claude mcp add s0ma -- s0ma-mcp` "
            "connects the server; the s0ma plugin for Claude starts its own. "
            "One or the other, never both."
        )
        assert f"  register    {doctor.OPTIONAL_SERVER_HINT}" in text

    def test_the_passage_says_the_command_is_enough_and_never_both(self) -> None:
        assert CLAUDE_NOTE == (
            "In Claude Code and in the Code mode of the Claude Desktop app, "
            "s0ma works through the `s0ma` command, and nothing more needs "
            "setting up. The s0ma server is optional. It gives Claude s0ma's "
            "own tools, and it comes with the s0ma plugin or from `s0ma-mcp` "
            "connected by hand: one or the other, never both. The steps are "
            "in `s0ma docs show doc:guide/claude-integration`."
        )
        assert "plugin" in CLAUDE_NOTE
        assert NEVER_BOTH in CLAUDE_NOTE

    def test_a_missing_server_is_not_a_problem_to_fix(
        self, work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _in_claude(monkeypatch)
        _server_on_path(monkeypatch, found=False)
        _without_mcp_package(monkeypatch)

        text, report = _doctor(work, capsys)

        assert doctor.OPTIONAL_SERVER_FIX == (
            "The server is optional here. Install s0ma-lang-mcp for it, or add "
            "the s0ma plugin for Claude, which brings its own."
        )
        assert _remediations(report, "mcp") == [doctor.OPTIONAL_SERVER_FIX]
        assert _remediations(report, "versions")[0] == doctor.OPTIONAL_SERVER_FIX
        # The only place the register line appears is the hint that says
        # the server is optional and never both.
        assert text.count(REGISTER) == 1
        assert json.dumps(report).count(REGISTER) == 1
        assert NEVER_BOTH in report["mcp"]["registration_hint"]

    def test_the_top_level_help_ends_with_the_passage(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        terminal = _help(capsys)
        _in_claude(monkeypatch)

        printed = _help(capsys)

        assert printed == f"{terminal}\n{CLAUDE_NOTE}\n"

    def test_a_subcommands_help_does_not_carry_it(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        terminal = _help(capsys, "doctor")
        _in_claude(monkeypatch)

        assert _help(capsys, "doctor") == terminal

    def test_new_project_calls_the_server_optional(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _in_claude(monkeypatch)
        _server_on_path(monkeypatch, found=True)
        target = tmp_path / "app"

        code, out = _run(["new", "project", str(target)], capsys)

        assert code == EXIT_SUCCESS
        assert (
            "  4. Agent authoring over MCP:                 "
            "optional: the `s0ma` command does the same work here. To connect "
            "the server, `claude mcp add s0ma -- s0ma-mcp` or the s0ma plugin "
            "for Claude, never both"
        ) in out
        agents = (target / "AGENTS.md").read_text(encoding="utf-8")
        assert new_project.AGENTS_CLAUDE_LINE in agents
        assert REGISTER not in agents

        code, out = _run(["new", "project", str(tmp_path / "two"), "--format", "json"], capsys)
        assert code == EXIT_SUCCESS
        assert json.loads(out)["next_steps"]["mcp_hint"] == new_project.OPTIONAL_MCP_HINT

    def test_agents_md_says_never_both_and_names_the_commands(self) -> None:
        assert new_project.AGENTS_CLAUDE_LINE == (
            "In Claude Code and in the Code mode of the Claude Desktop app, "
            "this server comes with the s0ma plugin, or from `s0ma-mcp` "
            "connected by hand: one or the other, never both. If the "
            "server's tools are missing, do the same work with the `s0ma` "
            "command in a terminal: `s0ma check`, `s0ma build .`, "
            "`s0ma inspect` and `s0ma docs show <topic>`."
        )

    @pytest.mark.parametrize(
        ("authoring", "digest"),
        [
            ("on", "8b53645b72070fc21bcd9f1504dac9b63b40a45e709051aef71b3f46c3c7f5c8"),
            ("off", "e900833f6dbf51a13fa7df57aaca59bebeb62fc878f9d53e3eb050962732a15c"),
        ],
    )
    def test_claude_guide_is_unchanged_with_or_without_plugin(
        self, authoring: str, digest: str
    ) -> None:
        # Full UTF-8 output from 21f1b1c1, before the terminal-only CLI guidance.
        args = ("demo", "core", "core_domain", authoring)
        guide = new_project._agents_md(*args, place=CLAUDE_WITHOUT_PLUGIN)
        assert guide == new_project._agents_md(*args, place=UNDER_PLUGIN)
        assert hashlib.sha256(guide.encode()).hexdigest() == digest


# ---------------------------------------------------------------------------
# A terminal
# ---------------------------------------------------------------------------


class TestATerminal:
    def test_doctor_keeps_its_hint_and_its_shape(
        self, work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _server_on_path(monkeypatch, found=True)

        text, report = _doctor(work, capsys)

        assert report["mcp"]["registration_hint"] == doctor.MCP_HINT
        assert "claude_note" not in report
        assert CLAUDE_NOTE not in text
        assert text.rstrip("\n").splitlines()[-1].startswith("ok")

    @pytest.mark.parametrize("authoring", ["on", "off"])
    def test_agents_md_works_without_mcp(self, authoring: str) -> None:
        args = ("demo", "core", "core_domain", authoring)
        agents = new_project._agents_md(*args)
        assert agents == new_project._agents_md(*args, place=TERMINAL)
        assert REGISTER not in agents
        assert "install s0ma-lang-mcp" not in agents
        assert new_project.AGENTS_CLAUDE_LINE not in agents
        cli, rest = agents.split("### If the MCP server is connected")
        mcp, shared = rest.split("### With or without the MCP server")
        for command in ("s0ma docs show", "s0ma inspect --all", "s0ma check", "s0ma build ."):
            assert command in cli
        assert "MCP server is optional" in cli
        assert "project_status" not in cli
        assert "project_status" in mcp and "scaffold_module" in mcp
        assert (new_project.AUTHORING_HANDSHAKE in mcp) == (authoring == "on")
        assert "If connected, read `s0ma://guide/self-prompting`" in shared
        assert "to every MCP tool call" in shared
        assert "s0ma feedback --help" in shared
        assert "Authoring discipline" in shared
        assert "never hand-edit" in shared

    def test_agents_md_does_not_depend_on_the_server_being_installed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        args = ("demo", "core", "core_domain", "on")
        _server_on_path(monkeypatch, found=True)
        with_server = new_project._agents_md(*args)
        _server_on_path(monkeypatch, found=False)
        assert new_project._agents_md(*args) == with_server

    @pytest.mark.parametrize("template", [None, "service"])
    def test_step_4_leads_with_the_install_when_the_server_is_missing(
        self,
        template: str | None,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _server_on_path(monkeypatch, found=False)

        code, out = _run(_new_project(tmp_path / "app", template), capsys)

        assert code == EXIT_SUCCESS
        assert _step_4(out) == (
            "install s0ma-lang-mcp, then claude mcp add s0ma -- s0ma-mcp"
        )
        code, out = _run(
            [*_new_project(tmp_path / "two", template), "--format", "json"], capsys
        )
        assert code == EXIT_SUCCESS
        assert json.loads(out)["next_steps"]["mcp_hint"] == (
            new_project.INSTALL_MCP_HINT
        )

    @pytest.mark.parametrize("template", [None, "service"])
    def test_step_4_is_the_register_line_when_the_server_is_there(
        self,
        template: str | None,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _server_on_path(monkeypatch, found=True)

        code, out = _run(_new_project(tmp_path / "app", template), capsys)

        assert code == EXIT_SUCCESS
        assert _step_4(out) == "claude mcp add s0ma -- s0ma-mcp"
        code, out = _run(
            [*_new_project(tmp_path / "two", template), "--format", "json"], capsys
        )
        assert code == EXIT_SUCCESS
        assert json.loads(out)["next_steps"]["mcp_hint"] == new_project.MCP_HINT

    @pytest.mark.parametrize("found", [True, False])
    def test_new_project_and_doctor_agree_on_the_server(
        self,
        found: bool,
        work: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _server_on_path(monkeypatch, found=found)

        _text, report = _doctor(work, capsys)

        assert report["mcp"]["found"] is found
        assert (new_project._mcp_hint(TERMINAL) == new_project.MCP_HINT) is found

    @pytest.mark.parametrize("found", [True, False])
    @pytest.mark.parametrize(
        ("place", "hint"),
        [
            (UNDER_PLUGIN, new_project.PLUGIN_MCP_HINT),
            (CLAUDE_WITHOUT_PLUGIN, new_project.OPTIONAL_MCP_HINT),
        ],
    )
    def test_claude_places_read_the_same_whether_path_finds_the_server_or_not(
        self, found: bool, place: Place, hint: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _server_on_path(monkeypatch, found=found)

        assert new_project._mcp_hint(place) == hint


# ---------------------------------------------------------------------------
# The server beside s0ma's Python, and not on PATH
# ---------------------------------------------------------------------------


class TestTheServerBesideThePythonOnly:
    """After ``uv tool install s0ma-lang``, before uv's tool folder is on PATH.

    The server is there, beside s0ma's own Python, so nothing tells the
    reader to install it; the registration line names it by its full path,
    because the bare name would not resolve.
    """

    def test_doctor_in_a_terminal_finds_it_and_names_it_by_path(
        self,
        work: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        program = _toolchain(tmp_path, monkeypatch, server=True)

        text, report = _doctor(work, capsys)

        mcp = report["mcp"]
        assert sorted(mcp) == ["found", "registration_hint", "server_executable"]
        assert mcp["found"] is True
        assert mcp["server_executable"] == str(program)
        assert mcp["registration_hint"] == f"claude mcp add s0ma -- {program}"
        assert _remediations(report, "mcp") == []
        assert f"  s0ma-mcp    found at {program} (not on PATH)" in text
        assert f"  register    claude mcp add s0ma -- {program}" in text

    def test_doctor_in_claude_names_it_by_path_in_the_optional_hint(
        self,
        work: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _in_claude(monkeypatch)
        program = _toolchain(tmp_path, monkeypatch, server=True)

        text, report = _doctor(work, capsys)

        hint = (
            f"Optional. In a terminal, `claude mcp add s0ma -- {program}` "
            "connects the server; the s0ma plugin for Claude starts its own. "
            "One or the other, never both."
        )
        assert report["mcp"]["found"] is True
        assert report["mcp"]["registration_hint"] == hint
        assert _remediations(report, "mcp") == []
        assert f"  s0ma-mcp    found at {program} (not on PATH)" in text
        assert f"  register    {hint}" in text

    def test_a_path_with_a_space_is_quoted(
        self,
        work: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        program = _toolchain(tmp_path, monkeypatch, server=True, name="tool chain")

        text, report = _doctor(work, capsys)

        assert report["mcp"]["server_executable"] == str(program)
        assert report["mcp"]["registration_hint"] == (
            f'claude mcp add s0ma -- "{program}"'
        )
        assert f"  s0ma-mcp    found at {program} (not on PATH)" in text

    @pytest.mark.parametrize("template", [None, "service"])
    def test_new_project_in_a_terminal_agrees_with_doctor(
        self,
        template: str | None,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        program = _toolchain(tmp_path, monkeypatch, server=True)

        code, out = _run(_new_project(tmp_path / "app", template), capsys)

        assert code == EXIT_SUCCESS
        assert _step_4(out) == f"claude mcp add s0ma -- {program}"
        code, out = _run(
            [*_new_project(tmp_path / "two", template), "--format", "json"], capsys
        )
        assert code == EXIT_SUCCESS
        assert json.loads(out)["next_steps"]["mcp_hint"] == (
            f"claude mcp add s0ma -- {program}"
        )

    def test_new_project_in_claude_agrees_with_doctor(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _in_claude(monkeypatch)
        program = _toolchain(tmp_path, monkeypatch, server=True)

        code, out = _run(["new", "project", str(tmp_path / "app"), "--format", "json"], capsys)

        assert code == EXIT_SUCCESS
        assert json.loads(out)["next_steps"]["mcp_hint"] == (
            "optional: the `s0ma` command does the same work here. To connect "
            f"the server, `claude mcp add s0ma -- {program}` or the s0ma plugin "
            "for Claude, never both"
        )

    def test_found_nowhere_in_a_terminal_reads_as_before(
        self,
        work: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _toolchain(tmp_path, monkeypatch, server=False)

        text, report = _doctor(work, capsys)

        assert report["mcp"] == {
            "found": False,
            "server_executable": None,
            "registration_hint": doctor.MCP_HINT,
        }
        (finding,) = [f for f in report["findings"] if f["section"] == "mcp"]
        assert finding["message"] == "the s0ma-mcp server executable is not on PATH"
        assert finding["remediation"] == (
            "Install s0ma-lang-mcp, then register it: "
            "`claude mcp add s0ma -- s0ma-mcp`."
        )
        assert "  s0ma-mcp    not found on PATH" in text
        assert f"  register    {doctor.MCP_HINT}" in text

    def test_on_path_reads_as_before(
        self,
        work: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _toolchain(tmp_path, monkeypatch, server=True)
        _server_on_path(monkeypatch, found=True)

        text, report = _doctor(work, capsys)

        assert report["mcp"] == {
            "found": True,
            "server_executable": "/somewhere/bin/s0ma-mcp",
            "registration_hint": doctor.MCP_HINT,
        }
        assert "  s0ma-mcp    found at /somewhere/bin/s0ma-mcp\n" in text
        assert f"  register    {doctor.MCP_HINT}" in text


# ---------------------------------------------------------------------------
# What is generated does not move
# ---------------------------------------------------------------------------


class TestWhatIsGeneratedDoesNotMove:
    """The documentation reads the parser, so the parser reads the same everywhere."""

    def test_the_parser_text_is_the_same_in_every_place(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        terminal = S0maCLI().build_parser().format_help()
        terminal_walk = _walk(S0maCLI().build_parser())
        _in_claude(monkeypatch)
        assert S0maCLI().build_parser().format_help() == terminal
        assert _walk(S0maCLI().build_parser()) == terminal_walk
        _under_plugin(monkeypatch)
        assert S0maCLI().build_parser().format_help() == terminal
        assert _walk(S0maCLI().build_parser()) == terminal_walk


# ---------------------------------------------------------------------------
# The guide the passage names
# ---------------------------------------------------------------------------


class TestThePassageNamesAGuideThatShips:
    def test_the_installed_snapshot_answers_it(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Read the way an installed s0ma reads it: no checkout around."""
        assert f"`s0ma docs show {CLAUDE_GUIDE}`" in CLAUDE_NOTE
        outside = tmp_path / "elsewhere"
        outside.mkdir()
        assert checkout_root(outside) is None
        monkeypatch.chdir(outside)

        found = load_snapshot()

        assert found.origin == INSTALLED
        assert resolve(topic_index(found), CLAUDE_GUIDE).topic is not None

    def test_docs_show_opens_it(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        outside = tmp_path / "elsewhere"
        outside.mkdir()
        monkeypatch.chdir(outside)

        code, out = _run(["docs", "show", CLAUDE_GUIDE], capsys)

        assert code == EXIT_SUCCESS
        assert "s0ma in Claude" in out
