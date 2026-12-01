"""The plugin's two Windows commands finish a removal: the Python it had to leave.

On Windows ``s0ma-launch uninstall`` cannot delete the Python it runs on. It
leaves it in s0ma's ``python`` folder with ``launcher/remove-python`` beside
it, and ``scripts/s0ma-serve.cmd`` and ``bin/s0ma-launch.cmd`` delete it at a
moment no Python of theirs runs, in one block both carry. The launcher's
``finish-removal`` writes ``launcher/remove-python-names`` just before it
says yes, and the block deletes only the entries named there.

Two kinds of test live here:

* **Everywhere:** every name the launcher can list passes the block's own
  check of the characters in a name, and a name with a separator, a colon or
  a space does not.
* **On Windows only:** the real batch files are run against a scratch s0ma
  folder: what uv made goes, everything else stays, a folder in use stays
  whole and keeps the links and files beside it, a junction is removed as a
  link and what it points to is untouched, a name that is not a bare name is
  never used, a ``findstr`` in the current folder and a ``DIRCMD`` setting
  change nothing, and nothing at all is deleted without the file, when the
  launcher says no, when the two sides would look at different folders, when
  s0ma's folder, its ``launcher`` folder or its ``python`` folder is a
  junction, or when a ``s0ma.ok.`` variable came in from outside. A stray
  ``.removing`` file or link does not stop a rename, hidden and system files
  go too, no folder is renamed once the file is gone, and the file stays
  when another run took the list of names away.

Every Windows test moves ``HOME``, ``USERPROFILE`` and ``S0MA_HOME`` into its
own ``tmp_path`` and checks that before anything runs. No Python is
downloaded: uv is told never to, its cache is a folder inside ``tmp_path``,
the uv-like entries are built by hand, and uv is pointed at an empty folder
of its own so it never looks at them.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_DIR = REPO_ROOT / "integrations" / "claude" / "plugin"
LAUNCHER_PATH = REPO_ROOT / "integrations" / "launcher" / "s0ma_launch.py"
SERVER_CMD = PLUGIN_DIR / "scripts" / "s0ma-serve.cmd"
LAUNCH_CMD = PLUGIN_DIR / "bin" / "s0ma-launch.cmd"

WINDOWS = os.name == "nt"
windows_only = pytest.mark.skipif(not WINDOWS, reason="cmd.exe runs only on Windows")
needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="no uv on PATH to run the launcher")

TIMEOUT = 120


@pytest.fixture(scope="module")
def launcher() -> ModuleType:
    spec = importlib.util.spec_from_file_location("s0ma_launch_for_finish_tests", LAUNCHER_PATH)
    if spec is None or spec.loader is None:  # pragma: no cover - broken checkout
        raise RuntimeError(f"could not load the launcher from {LAUNCHER_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Reading the block.
# ---------------------------------------------------------------------------


def finish_block(path: Path = SERVER_CMD) -> str:
    text = path.read_text(encoding="utf-8")
    begin, end = "rem BEGIN finish removal", "rem END finish removal"
    assert text.count(begin) == 1 and text.count(end) == 1
    return text[text.index(begin) : text.index(end) + len(end)]


def block_value(name: str) -> str:
    """The value one plain ``set "name=value"`` line of the block gives."""
    found = [
        line[len(f'set "{name}=') : -1]
        for line in finish_block().splitlines()
        if line.startswith(f'set "{name}=') and line.endswith('"')
    ]
    assert len(found) == 1, name
    return found[0]


#: The names uv gives what it keeps in its Python folder on Windows.
UV_NAMES = (
    "cpython-3.12.12-windows-x86_64-none",
    "cpython-3.12-windows-x86_64-none",
    "cpython-3.13.1+freethreaded-windows-x86_64-none",
    "cpython-3.14.0rc1-windows-aarch64-none",
    "cpython-3.11.9-windows-x86-none",
    "cpython-3.13.0a1-windows-i686-none",
    "pypy-3.10.14-windows-x86_64-none",
    "graalpy-3.11.0-windows-x86_64-none",
    ".lock",
    ".temp",
    ".gitignore",
)

#: Names that are not s0ma's to delete, or that only the launcher takes.
DECOYS = (
    "notes",
    "cpython",
    "cpython-notes",
    "Downloads",
    "python.exe",
    "lock",
    ".LOCK",
    ".lockfile",
    "x.lock",
    ".temp2",
    ".lock.removing.removing",
    "cpython-3.12.12-windows-x86_64-none.removing.removing",
    "cpython-3.12.12-windows-x86_64-none.removin",
    "cpython-3.12.12-windows-x86_64-none.bak",
    "cpython-3.12.12-windows-x86_64-none-extra",
    "cpython-3.12.12-windows-x86_64-none ",
    " cpython-3.12.12-windows-x86_64-none",
    "CPython-3.12.12-windows-x86_64-none",
    "cpython-3.12.12-Windows-x86_64-none",
    "cpython-3.12.12-windows-X86_64-none",
    "cpython-3.12.12-windows-x86_64-NONE",
    "cpython-3.12#-windows-x86_64-none",
    "cpython-3-windows-x86_64-none",
    "cpython-.12-windows-x86_64-none",
    "cpython-3.-windows-x86_64-none",
    "cpython-3.12.12-windows--none",
    "cpython-3.12.12-windows-x86-64-none",
    "cpython-3.12.12-windows-x86_64-n\u043ene",
    "cpython-3.12.12-macos-aarch64-none",
    "pyodide-0.27.0-emscripten-wasm32-musl",
    "cpython-3.12.12-linux-x86_64-gnu",
)


def every_name() -> list[str]:
    return [*UV_NAMES, *(n + ".removing" for n in UV_NAMES), *DECOYS]


# ---------------------------------------------------------------------------
# The names, on every system.
# ---------------------------------------------------------------------------


def test_every_name_the_launcher_lists_passes_the_blocks_character_check(
    launcher: ModuleType,
) -> None:
    """Every character uv puts in a name is one the block lets through."""
    allowed = set(block_value("s0ma_chars"))
    tricky = "-._+#~ AZaz09\u00e9\u0430\u2024\uff41/\\:;|&%!^()\"'*?<>=,"
    seen = 0
    for base in (*UV_NAMES, *(n + ".removing" for n in UV_NAMES)):
        assert launcher.is_uv_python_entry(base)
        assert set(base) <= allowed, base
        for index in range(len(base) + 1):
            for char in tricky:
                for name in (base[:index] + char + base[index:], base[:index] + char + base[index + 1 :]):
                    seen += 1
                    if launcher.is_uv_python_entry(name):
                        assert set(name) <= allowed, name
    assert seen > 10000
    for name in every_name():
        if launcher.is_uv_python_entry(name):
            assert set(name) <= allowed, name


def test_the_blocks_character_check_keeps_out_every_separator() -> None:
    allowed = set(block_value("s0ma_chars"))
    for char in "\\/: \t\"*?<>|%!^&()=,;~":
        assert char not in allowed, repr(char)
    assert allowed == set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._+-")


# ---------------------------------------------------------------------------
# Windows: the real batch files run.
# ---------------------------------------------------------------------------


def _inside(child: Path, parent: Path) -> bool:
    try:
        Path(os.path.realpath(child)).relative_to(os.path.realpath(parent))
    except ValueError:
        return False
    return True


#: What must point inside the test's own folder before anything runs.
HOMES = ("HOME", "USERPROFILE", "S0MA_HOME")


def guard(env: dict[str, str], tmp_path: Path, cwd: Path) -> None:
    """Fail, before anything runs, unless each of :data:`HOMES` is inside *tmp_path*.

    A relative value is read from *cwd*, the folder the command runs in, as
    cmd.exe reads it. ``S0MA_HOME`` is also read the way the launcher reads
    it, with a leading ``~`` taken as ``USERPROFILE``.
    """
    for name in HOMES:
        value = env.get(name, "").strip()
        if not value:
            pytest.fail(f"{name} is not set, so nothing was run")
        readings = [Path(value)]
        if name == "S0MA_HOME" and value.startswith("~"):
            readings.append(Path(env["USERPROFILE"] + value[1:]))
        for reading in readings:
            full = reading if reading.is_absolute() else cwd / reading
            if not _inside(full, tmp_path):
                pytest.fail(f"{name} is {value}, outside the test folder, so nothing was run")


def test_the_guard_stops_a_home_outside_the_test_folder(tmp_path: Path) -> None:
    """The check every Windows test runs first, held to its word on any system."""
    inside = tmp_path / "person"
    project = tmp_path / "project"
    env = {"HOME": str(inside), "USERPROFILE": str(inside), "S0MA_HOME": str(tmp_path / "s0ma")}
    guard(env, tmp_path, project)
    elsewhere = str(tmp_path.parent / "elsewhere")
    for name in HOMES:
        for value in ("", "   ", elsewhere):
            with pytest.raises(pytest.fail.Exception):
                guard({**env, name: value}, tmp_path, project)
    guard({**env, "S0MA_HOME": "s0ma"}, tmp_path, project)
    with pytest.raises(pytest.fail.Exception):
        guard({**env, "S0MA_HOME": "s0ma"}, tmp_path, tmp_path.parent)
    guard({**env, "S0MA_HOME": "~" + os.sep + "s0ma"}, tmp_path, project)
    with pytest.raises(pytest.fail.Exception):
        guard({**env, "S0MA_HOME": "~" + os.sep + ".." + os.sep + ".." + os.sep + "x"}, tmp_path, project)


def run_cmd_file(
    path: Path, machine: "Machine", *args: str, stdin: str = "", cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    where = cwd or machine.project
    guard(machine.env, machine.root, where)
    return subprocess.run(  # noqa: S603 - this repository's own batch file
        [str(path), *args],
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=machine.env,
        cwd=str(where),
        timeout=TIMEOUT,
        check=False,
    )


def make_junction(link: Path, target: Path) -> None:  # pragma: no cover - Windows only
    done = subprocess.run(
        f'mklink /J "{link}" "{target}"', shell=True, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert is_reparse_point(link)


def is_reparse_point(path: Path) -> bool:
    try:
        attributes = getattr(os.lstat(path), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT) if WINDOWS else path.is_symlink()


def listing(root: Path) -> dict[str, str]:
    """Everything under *root*, never through a link or a junction."""
    found: dict[str, str] = {}
    waiting = [root]
    while waiting:
        folder = waiting.pop()
        for entry in sorted(os.scandir(folder), key=lambda e: e.name):
            path = Path(entry.path)
            key = path.relative_to(root).as_posix()
            if is_reparse_point(path):
                found[key] = "link"
            elif entry.is_dir(follow_symlinks=False):
                found[key] = "folder"
                waiting.append(path)
            else:
                found[key] = path.read_bytes().decode("utf-8", errors="replace")
    return found


def write_names(folder: Path, names: list[str]) -> Path:
    """A list of names as the launcher writes it, in *folder*."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "remove-python-names"
    path.write_bytes("".join(name + "\r\n" for name in names).encode("utf-8"))
    return path


class Machine:
    """A scratch machine: a person's home, s0ma's folder, and the environment."""

    def __init__(self, tmp_path: Path, s0ma_home: Path) -> None:
        self.root = tmp_path
        self.person = tmp_path / "person"
        self.person.mkdir(exist_ok=True)
        self.home = s0ma_home
        self.project = tmp_path / "project"
        self.project.mkdir(exist_ok=True)
        uv = shutil.which("uv")
        assert uv is not None
        system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.upper().startswith(("UV_", "S0MA_"))
            and key.upper() not in {"VIRTUAL_ENV", "HOME", "USERPROFILE", "PATH", "DIRCMD"}
        }
        env["PATH"] = os.pathsep.join([str(Path(uv).parent), str(Path(sys.executable).parent), str(system)])
        env["HOME"] = str(self.person)
        env["USERPROFILE"] = str(self.person)
        env["S0MA_HOME"] = str(s0ma_home)
        # The person's own setting: uv keeps to it and never looks at the
        # entries built by hand below, and the batch files never use it.
        env["UV_PYTHON_INSTALL_DIR"] = str(tmp_path / "pythons of the person")
        # uv writes nothing to the machine's own cache and fetches no Python.
        env["UV_CACHE_DIR"] = str(tmp_path / "uv cache")
        env["UV_PYTHON_DOWNLOADS"] = "never"
        env["CLAUDE_PROJECT_DIR"] = str(self.project)
        guard(env, tmp_path, self.project)
        self.env = env

    @property
    def python(self) -> Path:
        return self.home / "python"

    @property
    def trigger(self) -> Path:
        return self.home / "launcher" / "remove-python"

    @property
    def names(self) -> Path:
        return self.home / "launcher" / "remove-python-names"

    def leave_trigger(self, launcher: ModuleType) -> None:
        self.trigger.parent.mkdir(parents=True, exist_ok=True)
        self.trigger.write_text(launcher.REMOVE_PYTHON_TEXT, encoding="utf-8", newline="\n")

    def write_names(self, launcher: ModuleType) -> None:
        """What the launcher's finish-removal writes just before it says yes."""
        places = launcher.remove_places(self.env, self.home)
        assert launcher._write_python_names(places)

    def uv_folder(self, name: str) -> Path:
        folder = self.python / name
        (folder / "Lib").mkdir(parents=True)
        (folder / "python.exe").write_bytes(b"not a real python")
        (folder / "Lib" / "os.py").write_text("# not a real module\n", encoding="utf-8")
        return folder

    def build_python(self) -> None:
        """What uv leaves in its Python folder, and a person's files beside it."""
        real = self.uv_folder("cpython-3.12.12-windows-x86_64-none")
        self.uv_folder("cpython-3.11.9-windows-x86_64-none.removing")
        self.uv_folder(".temp")
        make_junction(self.python / "cpython-3.12-windows-x86_64-none", real)
        (self.python / ".lock").write_bytes(b"")
        (self.python / ".gitignore").write_text("*\n", encoding="utf-8")
        for decoy in ("cpython", "Downloads"):
            (self.python / decoy).mkdir()
            (self.python / decoy / "keep.txt").write_text("mine\n", encoding="utf-8")
        for decoy in ("notes", "cpython-notes", "python.exe"):
            (self.python / decoy).write_text("mine\n", encoding="utf-8")

    def decoys(self) -> list[str]:
        return ["Downloads", "cpython", "cpython-notes", "notes", "python.exe"]


def victim(tmp_path: Path, name: str = "victim") -> Path:
    """A folder outside s0ma's, with a file and a uv-like entry, that must not be touched."""
    folder = tmp_path / name
    (folder / "cpython-3.12.12-windows-x86_64-none" / "Lib").mkdir(parents=True)
    (folder / "cpython-3.12.12-windows-x86_64-none" / "python.exe").write_bytes(b"theirs")
    (folder / "keep.txt").write_text("theirs\n", encoding="utf-8")
    return folder


def run_wrapper(which: str, machine: Machine, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    if which == "s0ma-serve.cmd":
        return run_cmd_file(SERVER_CMD, machine, cwd=cwd)
    return run_cmd_file(LAUNCH_CMD, machine, "status", cwd=cwd)


WRAPPERS = ("s0ma-serve.cmd", "s0ma-launch.cmd")


@windows_only
@needs_uv
@pytest.mark.parametrize("which", WRAPPERS)
@pytest.mark.parametrize("folder", ("s0ma home", "s0ma (x) & y!"))
def test_what_uv_made_goes_and_the_rest_stays(
    tmp_path: Path, launcher: ModuleType, which: str, folder: str
) -> None:  # pragma: no cover - Windows only
    machine = Machine(tmp_path, tmp_path / folder)
    machine.build_python()
    machine.leave_trigger(launcher)
    done = run_wrapper(which, machine)
    assert done.returncode == 0, done.stderr
    assert sorted(os.listdir(machine.python)) == machine.decoys()
    for decoy in ("cpython", "Downloads"):
        assert (machine.python / decoy / "keep.txt").read_text(encoding="utf-8") == "mine\n"
    assert not machine.trigger.exists()
    assert not machine.names.exists()
    assert not machine.trigger.parent.exists()


@windows_only
@needs_uv
@pytest.mark.parametrize("which", WRAPPERS)
@pytest.mark.parametrize("ending", ("", "\\"))
def test_everything_goes_when_only_what_uv_made_is_there(
    tmp_path: Path, launcher: ModuleType, which: str, ending: str
) -> None:  # pragma: no cover - Windows only
    """Also with one backslash after the folder: the two sides still name the same one."""
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    machine.env["S0MA_HOME"] += ending
    machine.uv_folder("cpython-3.12.12-windows-x86_64-none")
    (machine.python / ".lock").write_bytes(b"")
    machine.leave_trigger(launcher)
    done = run_wrapper(which, machine)
    assert done.returncode == 0, done.stderr
    assert not machine.home.exists(), listing(machine.home) if machine.home.exists() else ""


@windows_only
@needs_uv
@pytest.mark.parametrize("which", WRAPPERS)
def test_a_python_in_use_keeps_its_junction_its_lock_and_the_note(
    tmp_path: Path, launcher: ModuleType, which: str
) -> None:  # pragma: no cover - Windows only
    """A server still running through the junction keeps working, and uv keeps its lock."""
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    held = machine.uv_folder("cpython-3.12.12-windows-x86_64-none")
    machine.uv_folder("cpython-3.13.1-windows-x86_64-none")
    make_junction(machine.python / "cpython-3.12-windows-x86_64-none", held)
    (machine.python / ".lock").write_bytes(b"")
    (machine.python / ".gitignore").write_text("*\n", encoding="utf-8")
    machine.leave_trigger(launcher)
    before = listing(held)
    with open(held / "python.exe", "rb"):
        done = run_wrapper(which, machine)
    assert done.returncode == 0, done.stderr
    assert listing(held) == before
    assert sorted(os.listdir(machine.python)) == [
        ".gitignore",
        ".lock",
        "cpython-3.12-windows-x86_64-none",
        "cpython-3.12.12-windows-x86_64-none",
    ]
    assert is_reparse_point(machine.python / "cpython-3.12-windows-x86_64-none")
    assert machine.trigger.exists()
    assert not machine.names.exists(), "the list goes whatever happened"
    done = run_wrapper(which, machine)
    assert done.returncode == 0, done.stderr
    assert not machine.home.exists(), "once nothing runs on it, the rest goes"


@windows_only
@needs_uv
@pytest.mark.parametrize("which", WRAPPERS)
def test_a_junction_goes_as_a_link_and_what_it_points_to_stays(
    tmp_path: Path, launcher: ModuleType, which: str
) -> None:  # pragma: no cover - Windows only
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    theirs = victim(tmp_path)
    before = listing(theirs)
    machine.python.mkdir(parents=True)
    make_junction(machine.python / "cpython-3.13.1-windows-x86_64-none", theirs)
    real = machine.uv_folder("cpython-3.12.12-windows-x86_64-none")
    make_junction(real / "Lib" / "linked", theirs)
    machine.leave_trigger(launcher)
    done = run_wrapper(which, machine)
    assert done.returncode == 0, done.stderr
    assert listing(theirs) == before
    assert not machine.home.exists()


@windows_only
@needs_uv
@pytest.mark.parametrize("which", WRAPPERS)
def test_without_the_file_nothing_is_deleted(
    tmp_path: Path, which: str
) -> None:  # pragma: no cover - Windows only
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    machine.build_python()
    before = listing(machine.home)
    done = run_wrapper(which, machine)
    assert done.returncode == 0, done.stderr
    assert listing(machine.home) == before


@windows_only
@needs_uv
@pytest.mark.parametrize("which", WRAPPERS)
@pytest.mark.parametrize("case", ("the home folder", "installed again"))
def test_when_the_launcher_says_no_nothing_is_deleted(
    tmp_path: Path, launcher: ModuleType, which: str, case: str
) -> None:  # pragma: no cover - Windows only
    home = tmp_path / ("person" if case == "the home folder" else "s0ma home")
    machine = Machine(tmp_path, home)
    machine.build_python()
    machine.leave_trigger(launcher)
    if case == "installed again":
        version = home / "toolchains" / "0.23.1"
        (version / "Scripts").mkdir(parents=True)
        (version / "Scripts" / "s0ma-mcp.exe").write_bytes(b"x")
        (version / launcher.COMPLETE_MARKER).write_text("0.23.1\n", encoding="utf-8")
    before = listing(machine.python)
    run_wrapper(which, machine)
    assert listing(machine.python) == before
    assert machine.trigger.exists()
    assert not machine.names.exists()


@windows_only
@needs_uv
@pytest.mark.parametrize("which", WRAPPERS)
def test_a_findstr_in_the_current_folder_changes_nothing(
    tmp_path: Path, launcher: ModuleType, which: str
) -> None:  # pragma: no cover - Windows only
    """The block runs no program by its bare name, so one planted in the project never runs."""
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    machine.build_python()
    machine.leave_trigger(launcher)
    near = victim(machine.home)
    far = victim(tmp_path)
    before = {"near": listing(near), "far": listing(far)}
    ran = tmp_path / "findstr ran"
    planted = f'@echo off\r\necho ran>"{ran}"\r\necho ..\\victim\r\necho ..\\..\\victim\r\n'
    for name in ("findstr.bat", "findstr.cmd", "dir.bat", "dir.cmd"):
        (machine.project / name).write_text(planted, encoding="ascii", newline="")
    done = run_wrapper(which, machine)
    assert done.returncode == 0, done.stderr
    assert not ran.exists(), "a program in the current folder ran"
    assert {"near": listing(near), "far": listing(far)} == before
    assert sorted(os.listdir(machine.python)) == machine.decoys()
    assert not machine.trigger.exists()


@windows_only
@needs_uv
@pytest.mark.parametrize("which", WRAPPERS)
def test_a_dircmd_setting_changes_nothing(
    tmp_path: Path, launcher: ModuleType, which: str
) -> None:  # pragma: no cover - Windows only
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    machine.build_python()
    machine.leave_trigger(launcher)
    machine.env["DIRCMD"] = "/s /l"
    done = run_wrapper(which, machine)
    assert done.returncode == 0, done.stderr
    assert sorted(os.listdir(machine.python)) == machine.decoys()
    assert not machine.trigger.exists()
    assert not machine.names.exists()


def place_junction(tmp_path: Path, launcher: ModuleType, which: str) -> tuple[Machine, Path]:  # pragma: no cover - Windows only
    """s0ma's folder, its launcher folder or its python folder, a junction to a victim.

    Each comes with a list of names that would reach into the victim, so the
    batch side has something to act on when it is told yes.
    """
    theirs = victim(tmp_path)
    if which == "home":
        (theirs / "python" / "cpython-3.13.1-windows-x86_64-none").mkdir(parents=True)
        (theirs / "python" / "cpython-3.13.1-windows-x86_64-none" / "python.exe").write_bytes(b"theirs")
        (theirs / "python" / ".lock").write_bytes(b"")
        (theirs / "launcher").mkdir()
        (theirs / "launcher" / "remove-python").write_text(
            launcher.REMOVE_PYTHON_TEXT, encoding="utf-8", newline="\n"
        )
        write_names(theirs / "launcher", [".lock", "cpython-3.13.1-windows-x86_64-none"])
        machine = Machine(tmp_path, tmp_path / "s0ma home")
        make_junction(machine.home, theirs)
    elif which == "launcher":
        (theirs / "remove-python").write_text(launcher.REMOVE_PYTHON_TEXT, encoding="utf-8", newline="\n")
        write_names(theirs, ["cpython-3.13.1-windows-x86_64-none"])
        machine = Machine(tmp_path, tmp_path / "s0ma home")
        machine.uv_folder("cpython-3.13.1-windows-x86_64-none")
        make_junction(machine.home / "launcher", theirs)
    else:
        machine = Machine(tmp_path, tmp_path / "s0ma home")
        machine.leave_trigger(launcher)
        write_names(machine.home / "launcher", ["cpython-3.12.12-windows-x86_64-none"])
        make_junction(machine.python, theirs)
    return machine, theirs


@windows_only
@needs_uv
@pytest.mark.parametrize("which", WRAPPERS)
@pytest.mark.parametrize("linked", ("home", "launcher", "python"))
def test_a_junction_in_the_way_stops_everything(
    tmp_path: Path, launcher: ModuleType, which: str, linked: str
) -> None:  # pragma: no cover - Windows only
    machine, theirs = place_junction(tmp_path, launcher, linked)
    before = listing(theirs)
    mine = listing(machine.home) if linked != "home" else {}
    run_wrapper(which, machine)
    assert listing(theirs) == before
    if linked != "home":
        assert listing(machine.home) == mine


def block_with_a_yes() -> str:
    """The block with the launcher's answer replaced by a yes, to test the batch side alone."""
    lines = finish_block().splitlines()
    asks = [i for i, line in enumerate(lines) if "finish-removal" in line and not line.startswith("rem")]
    assert len(asks) == 1
    lines[asks[0]] = 'if defined s0ma_ask set "s0ma_yes=1"'
    return "\n".join(lines) + "\n"


def test_the_stand_in_for_the_launchers_yes_keeps_every_other_line() -> None:
    lines = finish_block().splitlines()
    changed = block_with_a_yes().splitlines()
    assert len(changed) == len(lines)
    assert [a for a, b in zip(lines, changed) if a != b] == [
        line for line in lines if "finish-removal" in line and not line.startswith("rem")
    ]


def run_block_alone(
    machine: Machine, cwd: Path | None = None, block: str | None = None
) -> subprocess.CompletedProcess[bytes]:  # pragma: no cover - Windows only
    """The block by itself, with the launcher's yes taken as given and no uv run.

    *block* is that block with one more line put in by a test, to stand in
    for another run at a set moment.
    """
    harness = machine.root / "block.cmd"
    harness.write_text(
        '@echo off\nsetlocal\nset "uv=x"\nset "launcher=x"\n' + (block or block_with_a_yes()),
        encoding="ascii",
        newline="\n",
    )
    where = cwd or machine.project
    guard(machine.env, machine.root, where)
    return subprocess.run(  # noqa: S603 - a fixed, local command
        ["cmd.exe", "/d", "/c", str(harness)],
        env=machine.env,
        cwd=str(where),
        capture_output=True,
        timeout=TIMEOUT,
        check=False,
    )


@windows_only
@pytest.mark.parametrize("linked", ("home", "launcher", "python"))
def test_the_batch_side_refuses_a_junction_even_when_the_launcher_says_yes(
    tmp_path: Path, launcher: ModuleType, linked: str
) -> None:  # pragma: no cover - Windows only
    machine, theirs = place_junction(tmp_path, launcher, linked)
    before = listing(theirs)
    done = run_block_alone(machine)
    assert done.stdout == b"", done.stdout
    assert listing(theirs) == before


@windows_only
@pytest.mark.parametrize("ending", ("\\", ""))
def test_a_trailing_backslash_does_not_hide_a_junction_at_s0mas_folder(
    tmp_path: Path, launcher: ModuleType, ending: str
) -> None:  # pragma: no cover - Windows only
    """With the backslash, cmd.exe may read no attributes at all for the folder."""
    machine, theirs = place_junction(tmp_path, launcher, "home")
    machine.env["S0MA_HOME"] = str(machine.home) + ending
    before = listing(theirs)
    done = run_block_alone(machine)
    assert done.stdout == b"", done.stdout
    assert listing(theirs) == before


@windows_only
@needs_uv
@pytest.mark.parametrize("which", WRAPPERS)
def test_a_trailing_backslash_after_a_junction_stops_the_real_files_too(
    tmp_path: Path, launcher: ModuleType, which: str
) -> None:  # pragma: no cover - Windows only
    machine, theirs = place_junction(tmp_path, launcher, "home")
    machine.env["S0MA_HOME"] = str(machine.home) + "\\"
    before = listing(theirs)
    run_wrapper(which, machine)
    assert listing(theirs) == before


#: Names that are not a bare name of an entry in the python folder.
NOT_BARE = ("..", ".", "..\\x", "a\\b", "C:x", "..\\victim", "C:victim", "...", "x.", ".. ", "a/b", "*")


@windows_only
@pytest.mark.parametrize("bad", NOT_BARE)
def test_a_name_that_is_not_bare_is_never_used(
    tmp_path: Path, launcher: ModuleType, bad: str
) -> None:  # pragma: no cover - Windows only
    """Each would reach outside the python folder, or the folder itself, if it were used."""
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    good = machine.uv_folder("cpython-3.12.12-windows-x86_64-none")
    (machine.python / "notes").write_text("mine\n", encoding="utf-8")
    (machine.python / "x").write_text("mine\n", encoding="utf-8")
    (machine.python / "a" / "b").mkdir(parents=True)
    (machine.python / "a" / "b" / "keep.txt").write_text("mine\n", encoding="utf-8")
    (machine.python / "C").write_text("mine\n", encoding="utf-8")
    (machine.home / "x").mkdir()
    (machine.home / "x" / "keep.txt").write_text("mine\n", encoding="utf-8")
    victim(machine.home)
    victim(tmp_path)
    (tmp_path / "x").mkdir()
    machine.leave_trigger(launcher)
    write_names(machine.home / "launcher", [bad, good.name])
    before = listing(tmp_path)
    done = run_block_alone(machine, cwd=tmp_path)
    assert done.stdout == b"", done.stdout
    after = listing(tmp_path)
    after.pop("block.cmd")
    went = (f"s0ma home/python/{good.name}", "s0ma home/launcher")
    assert after == {
        key: value
        for key, value in before.items()
        if not any(key == part or key.startswith(part + "/") for part in went)
    }, "only the good name went, and then the note, the list and the empty launcher folder"


@windows_only
def test_the_batch_side_alone_deletes_with_a_yes_and_ignores_uvs_own_setting(
    tmp_path: Path, launcher: ModuleType
) -> None:  # pragma: no cover - Windows only
    """The control for the tests above, and UV_PYTHON_INSTALL_DIR pointing at a victim."""
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    machine.build_python()
    machine.leave_trigger(launcher)
    machine.write_names(launcher)
    theirs = victim(tmp_path)
    machine.env["UV_PYTHON_INSTALL_DIR"] = str(theirs)
    before = listing(theirs)
    done = run_block_alone(machine)
    assert done.stdout == b"", done.stdout
    assert sorted(os.listdir(machine.python)) == machine.decoys()
    assert not machine.trigger.exists()
    assert not machine.names.exists()
    assert listing(theirs) == before


@windows_only
def test_without_a_list_of_names_the_batch_side_deletes_nothing(
    tmp_path: Path, launcher: ModuleType
) -> None:  # pragma: no cover - Windows only
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    machine.build_python()
    machine.leave_trigger(launcher)
    before = listing(machine.home)
    done = run_block_alone(machine)
    assert done.stdout == b"", done.stdout
    assert listing(machine.home) == before


@windows_only
@pytest.mark.parametrize(
    "inherited",
    (("s0ma.ok.x",), ("s0ma.ok.x", "s0ma.ok...\\victim.removing")),
    ids=("one mark", "a mark for the bad line"),
)
def test_a_mark_that_came_in_from_outside_stops_everything(
    tmp_path: Path, launcher: ModuleType, inherited: tuple[str, ...]
) -> None:  # pragma: no cover - Windows only
    """One inherited ``s0ma.ok.`` variable would let a bad line skip the name check."""
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    machine.build_python()
    machine.leave_trigger(launcher)
    machine.write_names(launcher)
    with machine.names.open("ab") as names:
        names.write(b"..\\victim.removing\r\nx\r\n")
    theirs = machine.home / "victim.removing"
    (theirs / "inside").mkdir(parents=True)
    (theirs / "inside" / "keep.txt").write_text("theirs\n", encoding="utf-8")
    (machine.python / "x").mkdir()
    (machine.python / "x" / "keep.txt").write_text("mine\n", encoding="utf-8")
    for name in inherited:
        machine.env[name] = "1"
    before = (listing(machine.python), listing(theirs))
    done = run_block_alone(machine)
    assert done.stdout == b"", done.stdout
    assert (listing(machine.python), listing(theirs)) == before
    assert machine.trigger.exists()


#: What a stray ``.removing`` entry beside a real folder can be.
STRAYS = ("file", "hidden file", "junction to a folder of theirs")


@windows_only
@pytest.mark.parametrize("stray", STRAYS)
def test_a_stray_removing_entry_that_is_no_real_folder_does_not_stop_the_rename(
    tmp_path: Path, launcher: ModuleType, stray: str
) -> None:  # pragma: no cover - Windows only
    """It goes as itself, a link without what it points to, and then the real folder goes."""
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    real = machine.uv_folder("cpython-3.12.12-windows-x86_64-none")
    in_the_way = machine.python / (real.name + ".removing")
    theirs = victim(tmp_path)
    before = listing(theirs)
    if stray.startswith("junction"):
        make_junction(in_the_way, theirs)
    else:
        in_the_way.write_bytes(b"left by an earlier run")
        if stray == "hidden file":
            hide(in_the_way)
    machine.leave_trigger(launcher)
    machine.write_names(launcher)
    done = run_block_alone(machine)
    assert done.stdout == b"", done.stdout
    assert listing(theirs) == before
    assert not machine.home.exists(), listing(machine.home) if machine.home.exists() else ""


def hide(path: Path) -> None:  # pragma: no cover - Windows only
    """Give *path* the hidden and system attributes, as Explorer or a sync tool might."""
    import ctypes

    hidden_and_system = 0x2 | 0x4
    windll = getattr(ctypes, "windll")
    assert windll.kernel32.SetFileAttributesW(str(path), hidden_and_system), path
    assert getattr(os.lstat(path), "st_file_attributes", 0) & hidden_and_system == hidden_and_system


@windows_only
def test_hidden_and_system_files_go_too(
    tmp_path: Path, launcher: ModuleType
) -> None:  # pragma: no cover - Windows only
    """A hidden ``.lock``, note and list of names are deleted like any other file."""
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    machine.uv_folder("cpython-3.12.12-windows-x86_64-none")
    (machine.python / ".lock").write_bytes(b"")
    hide(machine.python / ".lock")
    machine.leave_trigger(launcher)
    machine.write_names(launcher)
    hide(machine.trigger)
    hide(machine.names)
    done = run_block_alone(machine)
    assert done.stdout == b"", done.stdout
    assert not machine.home.exists(), listing(machine.home) if machine.home.exists() else ""


def block_with_a_line_before(marker: str, line: str) -> str:
    """The block with the launcher's yes, and *line* put in just before *marker*."""
    block = block_with_a_yes()
    assert block.count(marker) == 1, marker
    return block.replace(marker, line + "\n" + marker)


def test_the_stand_in_line_goes_where_it_is_put() -> None:
    commands = block_with_a_line_before('set "s0ma_left="', "rem here").splitlines()
    assert commands[commands.index('set "s0ma_left="') - 1] == "rem here"


@windows_only
def test_no_folder_is_renamed_once_the_note_is_gone(
    tmp_path: Path, launcher: ModuleType
) -> None:  # pragma: no cover - Windows only
    """An install that takes the update lock takes the note away, and the renames stop."""
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    machine.uv_folder("cpython-3.12.12-windows-x86_64-none")
    machine.uv_folder("cpython-3.13.1-windows-x86_64-none")
    machine.leave_trigger(launcher)
    machine.write_names(launcher)
    rename = next(
        line for line in block_with_a_yes().splitlines() if not line.startswith("rem") and " ren " in line
    )
    block = block_with_a_line_before(rename, 'del /f /a "%s0ma_note%" >nul 2>&1')
    before = listing(machine.python)
    done = run_block_alone(machine, block=block)
    assert done.stdout == b"", done.stdout
    assert listing(machine.python) == before
    assert not machine.trigger.exists()


@windows_only
def test_the_note_stays_when_another_run_took_the_list_away(
    tmp_path: Path, launcher: ModuleType
) -> None:  # pragma: no cover - Windows only
    """With no list to check against, something may be left, so the note stays."""
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    machine.uv_folder("cpython-3.12.12-windows-x86_64-none")
    machine.leave_trigger(launcher)
    machine.write_names(launcher)
    block = block_with_a_line_before('set "s0ma_left="', 'del /f /a "%s0ma_names%" >nul 2>&1')
    done = run_block_alone(machine, block=block)
    assert done.stdout == b"", done.stdout
    assert not (machine.python / "cpython-3.12.12-windows-x86_64-none").exists()
    assert machine.trigger.exists()


def finish_removal(machine: Machine, folder: str | None) -> subprocess.CompletedProcess[str]:  # pragma: no cover - Windows only
    """The launcher's finish-removal through uv, as the batch files run it."""
    env = dict(machine.env)
    env.pop("S0MA_FINISH_FOLDER", None)
    if folder is not None:
        env["S0MA_FINISH_FOLDER"] = folder
    guard(env, machine.root, machine.project)
    uv = shutil.which("uv")
    assert uv is not None
    return subprocess.run(  # noqa: S603 - uv, running this repository's launcher
        [uv, "run", "--frozen", "--offline", "--no-python-downloads", "--quiet", "--script",
         str(PLUGIN_DIR / "launcher" / "s0ma_launch.py"), "finish-removal"],
        env=env,
        cwd=str(machine.project),
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
        check=False,
    )


@windows_only
@needs_uv
def test_finish_removal_says_no_when_told_another_folder(
    tmp_path: Path, launcher: ModuleType
) -> None:  # pragma: no cover - Windows only
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    machine.build_python()
    machine.leave_trigger(launcher)
    other = tmp_path / "other"
    other.mkdir()
    before = listing(machine.home)
    for folder in (None, str(other), "C:", str(machine.home) + "\\python"):
        done = finish_removal(machine, folder)
        assert done.returncode == launcher.EXIT_REMOVAL_REFUSED, (folder, done.stderr)
        assert listing(machine.home) == before, folder
    done = finish_removal(machine, str(machine.home))
    assert done.returncode == launcher.EXIT_OK, done.stderr
    assert machine.names.exists()


@windows_only
@needs_uv
@pytest.mark.parametrize("which", WRAPPERS)
def test_the_batch_files_name_their_own_folder_whatever_was_set_before(
    tmp_path: Path, launcher: ModuleType, which: str
) -> None:  # pragma: no cover - Windows only
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    machine.build_python()
    machine.leave_trigger(launcher)
    machine.env["S0MA_FINISH_FOLDER"] = str(tmp_path / "somewhere else")
    done = run_wrapper(which, machine)
    assert done.returncode == 0, done.stderr
    assert sorted(os.listdir(machine.python)) == machine.decoys()


@windows_only
@needs_uv
@pytest.mark.parametrize("which", WRAPPERS)
def test_a_folder_the_two_sides_read_differently_is_left_alone(
    tmp_path: Path, launcher: ModuleType, which: str
) -> None:  # pragma: no cover - Windows only
    """``~`` is the person's folder to the launcher and a folder named ``~`` to cmd.exe."""
    machine = Machine(tmp_path, tmp_path / "person" / "s0ma")
    machine.env["S0MA_HOME"] = "~\\s0ma"
    machine.build_python()
    machine.leave_trigger(launcher)
    batch = Machine(tmp_path, machine.project / "~" / "s0ma")
    batch.build_python()
    batch.leave_trigger(launcher)
    before = (listing(machine.home), listing(batch.home))
    run_wrapper(which, machine)
    assert (listing(machine.home), listing(batch.home)) == before


#: What Claude Code sends first.
INITIALIZE = {
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "claude-code", "version": "2.1.330"},
    },
    "jsonrpc": "2.0",
    "id": 7,
}


@windows_only
@needs_uv
def test_the_server_still_writes_nothing_but_protocol(
    tmp_path: Path, launcher: ModuleType
) -> None:  # pragma: no cover - Windows only
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    machine.build_python()
    machine.leave_trigger(launcher)
    done = run_cmd_file(SERVER_CMD, machine, stdin=json.dumps(INITIALIZE) + "\n")
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert lines, "no answer"
    answers: list[dict[str, Any]] = [json.loads(line) for line in lines]
    assert all(answer.get("jsonrpc") == "2.0" for answer in answers)
    assert answers[0]["id"] == 7
    assert sorted(os.listdir(machine.python)) == machine.decoys()
    assert not machine.trigger.exists()


@windows_only
@needs_uv
def test_the_shim_still_returns_the_launchers_exit_code(
    tmp_path: Path, launcher: ModuleType
) -> None:  # pragma: no cover - Windows only
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    machine.build_python()
    machine.leave_trigger(launcher)
    done = run_cmd_file(LAUNCH_CMD, machine, "uninstall")
    assert done.returncode == launcher.EXIT_USAGE == 2, done.stderr
    assert "Nothing was deleted." in done.stderr
    assert not machine.trigger.exists(), "the block ran after the launcher"
    assert sorted(os.listdir(machine.python)) == machine.decoys()
