"""M1 (studi0 v1) — the ``s0ma studi0`` launcher contract.

The transpiler must not depend on the viewer. ``s0ma studi0`` imports
``s0ma_studi0`` lazily, inside the handler, and hands it the parsed
arguments through the frozen ``launch(project_root, *, port,
open_browser) -> int`` signature (studi0 plan §3.3/§3.4). With no
``--port`` the CLI leaves ``port`` out of the call, so the viewer's own
default applies: studi0's address on a new viewer, and a port the
system assigns on one that predates it.

``s0ma_studi0`` is a workspace member, so it is importable while these
tests run. Absence is therefore simulated the way the interpreter itself
signals a blocked import: ``sys.modules["s0ma_studi0"] = None`` makes any
subsequent import raise ``ImportError``.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from typing import Any

import pytest

from s0ma_dsl.cli.main import EXIT_SUCCESS, EXIT_USAGE_ERROR, S0maCLI

STUDI0_MODULE = "s0ma_studi0"


class _LaunchRecorder:
    """A stand-in for ``s0ma_studi0.launch`` that records how it was called."""

    def __init__(self, exit_code: int = EXIT_SUCCESS) -> None:
        self.exit_code = exit_code
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> int:
        self.calls.append((args, kwargs))
        return self.exit_code


def _install_stub(
    monkeypatch: pytest.MonkeyPatch, exit_code: int = EXIT_SUCCESS
) -> _LaunchRecorder:
    """Put a stub ``s0ma_studi0`` in ``sys.modules`` for the test's duration."""
    recorder = _LaunchRecorder(exit_code)
    module = types.ModuleType(STUDI0_MODULE)
    module.launch = recorder  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, STUDI0_MODULE, module)
    return recorder


def _block_import(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make ``import s0ma_studi0`` raise ImportError, as if it were not installed."""
    monkeypatch.setitem(sys.modules, STUDI0_MODULE, None)


# ---------------------------------------------------------------------------
# Parser contract
# ---------------------------------------------------------------------------


def test_parser_defaults() -> None:
    """``project_root`` is optional; no ``--port`` is "no port given"."""
    args = S0maCLI().build_parser().parse_args(["studi0"])
    assert args.command == "studi0"
    assert args.project_root is None
    assert args.port is None
    assert args.no_open is False


def test_parser_keeps_port_zero_distinct_from_no_port() -> None:
    """``--port 0`` still asks for a port the system assigns."""
    args = S0maCLI().build_parser().parse_args(["studi0", "--port", "0"])
    assert args.port == 0


def test_parser_accepts_port_and_no_open() -> None:
    args = S0maCLI().build_parser().parse_args([
        "studi0", "some/project", "--port", "8123", "--no-open",
    ])
    assert args.project_root == "some/project"
    assert args.port == 8123
    assert args.no_open is True


# ---------------------------------------------------------------------------
# Package absent
# ---------------------------------------------------------------------------


def test_missing_package_prints_one_hint_block(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Absence is a usage error carrying exactly one actionable hint block."""
    _block_import(monkeypatch)

    rc = S0maCLI().run(["studi0", str(tmp_path)])
    assert rc == EXIT_USAGE_ERROR

    err = capsys.readouterr().err
    # Exactly one block: one statement of the problem, one remediation.
    assert err.count("is not importable in this environment") == 1
    assert err.count("Remediation:") == 1
    assert err.count("Install `s0ma-lang-studi0` next to the other s0ma packages") == 1
    # The remediation names the PyPI route, and names it first: all four
    # packages are published there (PRD NFR-8), so it is the route most
    # readers of this hint arrived by.
    assert "pip install s0ma-lang-studi0" in err
    assert err.index("pip install s0ma-lang-studi0") < err.index("source checkout")
    # No route the product does not offer is named (PRD section 7.5's note).
    assert "installer" not in err
    assert "not on PyPI" not in err
    assert "s0ma studi0: the optional `s0ma-lang-studi0` package" in err
    # It says what studi0 is, not merely that something failed.
    assert "component graph" in err
    # A hint, never a traceback.
    assert "Traceback" not in err
    assert "Internal error" not in err


def test_missing_package_does_not_crash_without_a_positional(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The cwd default is resolved before the import is attempted."""
    _block_import(monkeypatch)
    monkeypatch.chdir(tmp_path)

    assert S0maCLI().run(["studi0"]) == EXIT_USAGE_ERROR
    err = capsys.readouterr().err
    assert "Install `s0ma-lang-studi0` next to the other s0ma packages" in err
    # The hint names the directory it would have served.
    assert str(Path.cwd()) in err


# ---------------------------------------------------------------------------
# Package present
# ---------------------------------------------------------------------------


def test_launch_receives_parsed_args(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Parsed arguments reach ``launch`` through the frozen signature."""
    recorder = _install_stub(monkeypatch)

    rc = S0maCLI().run([
        "studi0", str(tmp_path), "--port", "8123", "--no-open",
    ])

    assert rc == EXIT_SUCCESS
    assert len(recorder.calls) == 1
    args, kwargs = recorder.calls[0]
    assert args == (Path(tmp_path),)
    assert kwargs == {"port": 8123, "open_browser": False}


def test_launch_defaults_to_cwd_and_opens_a_browser(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No positional and no ``--port``: the cwd, the viewer's default, browser on.

    ``port`` is left out rather than passed as ``None``, so a viewer
    whose ``launch`` predates the default address still accepts the
    call and keeps its own default.
    """
    recorder = _install_stub(monkeypatch)
    monkeypatch.chdir(tmp_path)

    assert S0maCLI().run(["studi0"]) == EXIT_SUCCESS

    args, kwargs = recorder.calls[0]
    assert args == (Path.cwd(),)
    assert kwargs == {"open_browser": True}


def test_port_zero_reaches_launch_as_zero(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``--port 0`` is passed through: a port the system assigns."""
    recorder = _install_stub(monkeypatch)

    assert S0maCLI().run(["studi0", str(tmp_path), "--port", "0"]) == EXIT_SUCCESS

    _, kwargs = recorder.calls[0]
    assert kwargs == {"port": 0, "open_browser": True}


def test_a_launch_that_predates_the_default_still_starts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A viewer whose ``launch`` requires ``port`` to be an int still runs.

    Stands in for an older viewer package: its ``port`` defaults to 0,
    and the call the CLI makes with no ``--port`` lands on that default.
    """
    seen: list[int] = []

    def _older_launch(
        project_root: Path, *, port: int = 0, open_browser: bool = True
    ) -> int:
        assert isinstance(port, int)
        seen.append(port)
        return EXIT_SUCCESS

    module = types.ModuleType(STUDI0_MODULE)
    module.launch = _older_launch  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, STUDI0_MODULE, module)

    assert S0maCLI().run(["studi0", str(tmp_path), "--no-open"]) == EXIT_SUCCESS
    assert seen == [0]


def test_launch_exit_code_is_the_command_exit_code(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The viewer owns its own outcome; the CLI passes it through."""
    _install_stub(monkeypatch, exit_code=7)
    assert S0maCLI().run(["studi0", str(tmp_path)]) == 7


def test_studi0_is_not_imported_by_other_commands(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The lazy import is real: an unrelated command runs with the import blocked."""
    _block_import(monkeypatch)
    # ``graph`` against an empty directory: a usage error from the graph
    # path, which proves the CLI imported and dispatched fine without
    # ever touching s0ma_studi0.
    assert S0maCLI().run(["graph", str(tmp_path)]) == EXIT_USAGE_ERROR


# ---------------------------------------------------------------------------
# --sample: s0ma's own sample, built in a temporary folder
# ---------------------------------------------------------------------------

_SAMPLE_LINE = (
    "example: support-agent, a customer support agent with one guardrail: "
    "it must never promise a refund to a customer. A reply that would "
    "promise one goes to a person instead.\n"
)


def _sample_setup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[Path, Path]:
    """Send temporary folders to ``temps`` and run from ``here``, not a project."""
    temps = tmp_path / "temps"
    here = tmp_path / "here"
    temps.mkdir()
    here.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temps))
    monkeypatch.chdir(here)
    return temps, here


def test_parser_sample_defaults_to_off() -> None:
    args = S0maCLI().build_parser().parse_args(["studi0"])
    assert args.sample is False
    args = S0maCLI().build_parser().parse_args(["studi0", "--sample"])
    assert args.sample is True


def test_sample_with_a_folder_is_refused(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    recorder = _install_stub(monkeypatch)
    temps, here = _sample_setup(monkeypatch, tmp_path)

    assert S0maCLI().run(["studi0", "--sample", str(here)]) == EXIT_USAGE_ERROR

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        "s0ma studi0: --sample shows s0ma's own sample and takes no folder.\n"
    )
    assert recorder.calls == []
    assert list(temps.iterdir()) == []
    assert list(here.iterdir()) == []


def test_sample_without_studi0_prints_the_hint_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _block_import(monkeypatch)
    temps, here = _sample_setup(monkeypatch, tmp_path)

    assert S0maCLI().run(["studi0", "--sample"]) == EXIT_USAGE_ERROR

    err = capsys.readouterr().err
    assert "Install `s0ma-lang-studi0` next to the other s0ma packages" in err
    assert "Then re-run `s0ma studi0 --sample`." in err
    assert list(temps.iterdir()) == []
    assert list(here.iterdir()) == []


def test_sample_launches_on_the_built_sample_and_removes_it(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """One line names the example, then studi0 opens on the built sample."""
    temps, here = _sample_setup(monkeypatch, tmp_path)
    seen: dict[str, Any] = {}

    def _launch(project_root: Path, **kwargs: Any) -> int:
        seen["root"] = project_root
        seen["kwargs"] = kwargs
        seen["out"] = capsys.readouterr().out
        seen["built"] = (
            project_root.is_dir()
            and (project_root / "pyproject.toml").is_file()
            and any((project_root / "build").rglob("*.s0ma.json"))
        )
        return EXIT_SUCCESS

    module = types.ModuleType(STUDI0_MODULE)
    module.launch = _launch  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, STUDI0_MODULE, module)

    rc = S0maCLI().run(["studi0", "--sample", "--no-open", "--port", "0"])

    assert rc == EXIT_SUCCESS
    root = seen["root"]
    assert root.name == "support-agent"
    assert root.parent.parent == temps
    assert root.parent.name.startswith("s0ma-sample-")
    assert seen["built"] is True
    assert seen["kwargs"] == {
        "open_browser": False,
        "port": 0,
        "fragment": "view=start-here&part=keep_the_rules",
    }
    # Only the example line: nothing from laying down the sample, and no
    # warning about the folder the command ran in.
    assert seen["out"] == _SAMPLE_LINE
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""
    assert list(temps.iterdir()) == []
    assert list(here.iterdir()) == []


def test_sample_folder_is_removed_after_ctrl_c(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    temps, _ = _sample_setup(monkeypatch, tmp_path)
    roots: list[Path] = []

    def _launch(project_root: Path, **kwargs: Any) -> int:
        roots.append(project_root)
        assert project_root.is_dir()
        raise KeyboardInterrupt

    module = types.ModuleType(STUDI0_MODULE)
    module.launch = _launch  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, STUDI0_MODULE, module)

    with pytest.raises(KeyboardInterrupt):
        S0maCLI().run(["studi0", "--sample", "--no-open"])

    assert len(roots) == 1
    assert not roots[0].exists()
    assert list(temps.iterdir()) == []


def test_sample_opens_on_a_studi0_without_fragment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An older studi0 whose ``launch`` has no ``fragment`` still opens it."""
    temps, _ = _sample_setup(monkeypatch, tmp_path)
    calls: list[tuple[Path, bool]] = []

    def _older_launch(
        project_root: Path, *, port: int | None = None, open_browser: bool = True
    ) -> int:
        calls.append((project_root, open_browser))
        return EXIT_SUCCESS

    module = types.ModuleType(STUDI0_MODULE)
    module.launch = _older_launch  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, STUDI0_MODULE, module)

    assert S0maCLI().run(["studi0", "--sample", "--no-open"]) == EXIT_SUCCESS
    assert len(calls) == 1
    assert calls[0][0].name == "support-agent"
    assert calls[0][1] is False
    assert capsys.readouterr().out == _SAMPLE_LINE
    assert list(temps.iterdir()) == []


_SIGTERM_CHILD = """
import sys, time, types
from s0ma_dsl.cli.main import S0maCLI

def launch(project_root, **kwargs):
    print("launched", project_root, flush=True)
    while True:
        time.sleep(0.1)

module = types.ModuleType("s0ma_studi0")
module.launch = launch
sys.modules["s0ma_studi0"] = module
sys.exit(S0maCLI().run(["studi0", "--sample", "--no-open"]))
"""


@pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM is POSIX")
def test_sample_folder_is_removed_on_sigterm(tmp_path: Path) -> None:
    """An agent stops a background command with SIGTERM; the folder still goes."""
    temps = tmp_path / "temps"
    here = tmp_path / "here"
    temps.mkdir()
    here.mkdir()
    env = {**os.environ, "TMPDIR": str(temps)}
    child = subprocess.Popen(
        [sys.executable, "-c", _SIGTERM_CHILD],
        cwd=here,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().startswith("example: support-agent, ")
        line = child.stdout.readline()
        assert line.startswith("launched "), line
        root = Path(line.split(" ", 1)[1].strip())
        assert root.is_dir()
        child.send_signal(signal.SIGTERM)
        assert child.wait(timeout=60) == 128 + signal.SIGTERM
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
    assert not root.exists()
    assert list(temps.iterdir()) == []
    assert list(here.iterdir()) == []
