"""The plugin's two Windows commands finish a removal: the Python it had to leave.

On Windows ``s0ma-launch remove`` cannot delete the Python it runs on. It
leaves it in s0ma's ``python`` folder with ``launcher/remove-python`` beside
it, and ``scripts/s0ma-serve.cmd`` and ``bin/s0ma-launch.cmd`` delete it at a
moment no Python of theirs runs, in one block both carry.

Two kinds of test live here:

* **Everywhere:** the block's list of names, read out of the batch file and
  turned into Python's own regular expressions, accepts no name the
  launcher's ``is_uv_python_entry`` rejects, and accepts the names uv makes.
* **On Windows only:** ``findstr`` itself agrees with that reading, and the
  real batch files are run against a scratch s0ma folder: what uv made goes,
  everything else stays, a folder in use stays whole, a junction is removed
  as a link and what it points to is untouched, and nothing at all is deleted
  without the file, when the launcher says no, or when s0ma's folder, its
  ``launcher`` folder or its ``python`` folder is a junction.

Every Windows test moves ``HOME``, ``USERPROFILE`` and ``S0MA_HOME`` into its
own ``tmp_path`` and checks that before anything runs. No Python is
downloaded: the uv-like entries are built by hand, and uv is pointed at an
empty folder of its own so it never looks at them.
"""

from __future__ import annotations

import functools
import importlib.util
import json
import os
import re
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

#: The most a ``findstr`` regular expression may hold, in bytes.
FINDSTR_REGEX_LIMIT = 254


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


def block_variables(block: str) -> dict[str, str]:
    """What the block's plain ``set "name=value"`` lines leave, expanded as cmd.exe does.

    In a batch file ``%name%`` is replaced by the variable's value when the
    line is read, and by nothing when it is not set. Lines that start with
    ``if`` or ``for`` are not plain and are skipped.
    """
    values: dict[str, str] = {}
    for line in block.splitlines():
        found = re.fullmatch(r'set "([A-Za-z0-9_]+)=(.*)"', line)
        if found is None:
            continue
        name, raw = found.groups()
        value = re.sub(r"%([A-Za-z0-9_]+)%", lambda m: values.get(m.group(1), ""), raw)
        if value:
            values[name] = value
        else:
            values.pop(name, None)
    return values


def patterns(variable: str) -> list[str]:
    """The ``/c:"..."`` search strings in one of the block's variables."""
    return re.findall(r'/c:"([^"]*)"', block_variables(finish_block())[variable])


def findstr_to_python(pattern: str) -> re.Pattern[str]:
    """A ``findstr /r`` search string as Python's own expression, for ``/x`` use.

    Only what the block uses is taken: literal characters, ``\\x`` for a
    literal ``x``, ``*`` after a character or a class, and a class that lists
    its characters one by one. A range, a negated class, ``.``, ``^`` or ``$``
    fails here, because findstr reads ranges by its own collation, which
    makes ``[a-z]`` match capitals too.
    """
    out: list[str] = []
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == "[":
            end = pattern.index("]", index)
            body = pattern[index + 1 : end]
            assert body and not set(body) & set("-^\\.[]"), f"not a plain class: [{body}]"
            assert body.isascii()
            out.append("[" + "".join(re.escape(c) for c in body) + "]")
            index = end + 1
        elif char == "\\":
            out.append(re.escape(pattern[index + 1]))
            index += 2
        elif char == "*":
            assert out, "a * with nothing before it"
            out.append("*")
            index += 1
        else:
            assert char not in ".^$", f"{char!r} is not used by the block"
            out.append(re.escape(char))
            index += 1
    return re.compile("".join(out))


@functools.lru_cache(maxsize=None)
def compiled_patterns(variables: tuple[str, ...]) -> tuple[re.Pattern[str], ...]:
    return tuple(findstr_to_python(p) for v in variables for p in patterns(v))


def wrapper_accepts(name: str, variables: tuple[str, ...] = ("s0ma_uv", "s0ma_gone")) -> bool:
    return any(c.fullmatch(name) for c in compiled_patterns(variables))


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


def test_every_search_string_is_short_enough_for_findstr() -> None:
    found = patterns("s0ma_uv") + patterns("s0ma_gone")
    assert len(found) == 18
    for pattern in found:
        assert len(pattern.encode("ascii")) <= FINDSTR_REGEX_LIMIT, pattern
        findstr_to_python(pattern)


def test_the_block_takes_what_uv_makes(launcher: ModuleType) -> None:
    for name in UV_NAMES:
        assert wrapper_accepts(name, ("s0ma_uv",)), name
        assert not wrapper_accepts(name, ("s0ma_gone",)), name
        assert wrapper_accepts(name + ".removing", ("s0ma_gone",)), name
        assert not wrapper_accepts(name + ".removing", ("s0ma_uv",)), name
        assert launcher.is_uv_python_entry(name) and launcher.is_uv_python_entry(name + ".removing")


def test_the_block_takes_no_name_the_launcher_refuses(launcher: ModuleType) -> None:
    for name in every_name():
        if wrapper_accepts(name):
            assert launcher.is_uv_python_entry(name), f"the batch files would take {name!r}"
    taken = sorted(n for n in every_name() if wrapper_accepts(n))
    assert taken == sorted([*UV_NAMES, *(n + ".removing" for n in UV_NAMES)])


def test_no_one_character_change_makes_it_wider(launcher: ModuleType) -> None:
    """Every name one character away from one uv makes, checked both ways."""
    tricky = "-._+#~ AZaz09\u00e9\u0430\u2024\uff41/\\:"
    seen = 0
    for base in (*UV_NAMES, *(n + ".removing" for n in UV_NAMES)):
        for index in range(len(base) + 1):
            for char in tricky:
                for name in (base[:index] + char + base[index:], base[:index] + char + base[index + 1 :]):
                    seen += 1
                    if wrapper_accepts(name):
                        assert launcher.is_uv_python_entry(name), name
            if index < len(base):
                dropped = base[:index] + base[index + 1 :]
                if wrapper_accepts(dropped):
                    assert launcher.is_uv_python_entry(dropped), dropped
    assert seen > 10000


# ---------------------------------------------------------------------------
# Windows: findstr agrees, and the real batch files run.
# ---------------------------------------------------------------------------


def _inside(child: Path, parent: Path) -> bool:
    try:
        Path(os.path.realpath(child)).relative_to(os.path.realpath(parent))
    except ValueError:
        return False
    return True


def run_cmd_file(path: Path, env: dict[str, str], *args: str, stdin: str = "", cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - this repository's own batch file
        [str(path), *args],
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        cwd=str(cwd) if cwd else None,
        timeout=TIMEOUT,
        check=False,
    )


@windows_only
def test_findstr_reads_the_names_as_this_file_does(tmp_path: Path) -> None:  # pragma: no cover - Windows only
    names = tmp_path / "names.txt"
    listed = [n for n in every_name() if n.isascii()]
    names.write_bytes("".join(n + "\r\n" for n in listed).encode("ascii"))
    sets = [line for line in finish_block().splitlines() if line.startswith('set "s0ma_')]
    harness = tmp_path / "names.cmd"
    harness.write_text(
        "@echo off\nsetlocal\n"
        + "\n".join(sets)
        + '\nfindstr /r /x %s0ma_uv% %s0ma_gone% "%~dp0names.txt"\n',
        encoding="ascii",
        newline="\n",
    )
    done = subprocess.run(  # noqa: S603 - a fixed, local command
        ["cmd.exe", "/d", "/c", str(harness)], capture_output=True, timeout=TIMEOUT, check=False
    )
    assert done.stderr == b"", done.stderr
    printed = sorted(done.stdout.decode("ascii").splitlines())
    assert printed == sorted(n for n in listed if wrapper_accepts(n))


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
            and key.upper() not in {"VIRTUAL_ENV", "HOME", "USERPROFILE", "PATH"}
        }
        env["PATH"] = os.pathsep.join([str(Path(uv).parent), str(Path(sys.executable).parent), str(system)])
        env["HOME"] = str(self.person)
        env["USERPROFILE"] = str(self.person)
        env["S0MA_HOME"] = str(s0ma_home)
        # The person's own setting: uv keeps to it and never looks at the
        # entries built by hand below, and the batch files never use it.
        env["UV_PYTHON_INSTALL_DIR"] = str(tmp_path / "pythons of the person")
        env["CLAUDE_PROJECT_DIR"] = str(self.project)
        for name in ("HOME", "USERPROFILE", "S0MA_HOME"):
            if not _inside(Path(env[name]), tmp_path):
                pytest.fail(f"{name} is {env[name]}, outside the test folder")
        self.env = env

    @property
    def python(self) -> Path:
        return self.home / "python"

    @property
    def trigger(self) -> Path:
        return self.home / "launcher" / "remove-python"

    def leave_trigger(self, launcher: ModuleType) -> None:
        self.trigger.parent.mkdir(parents=True, exist_ok=True)
        self.trigger.write_text(launcher.REMOVE_PYTHON_TEXT, encoding="utf-8", newline="\n")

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


def victim(tmp_path: Path) -> Path:
    """A folder outside s0ma's, with a file and a uv-like entry, that must not be touched."""
    folder = tmp_path / "victim"
    (folder / "cpython-3.12.12-windows-x86_64-none" / "Lib").mkdir(parents=True)
    (folder / "cpython-3.12.12-windows-x86_64-none" / "python.exe").write_bytes(b"theirs")
    (folder / "keep.txt").write_text("theirs\n", encoding="utf-8")
    return folder


def run_wrapper(which: str, machine: Machine) -> subprocess.CompletedProcess[str]:
    if which == "s0ma-serve.cmd":
        return run_cmd_file(SERVER_CMD, machine.env, cwd=machine.project)
    return run_cmd_file(LAUNCH_CMD, machine.env, "status", cwd=machine.project)


WRAPPERS = ("s0ma-serve.cmd", "s0ma-launch.cmd")


@windows_only
@needs_uv
@pytest.mark.parametrize("which", WRAPPERS)
@pytest.mark.parametrize("folder", ("s0ma home", "s0ma (x) & y"))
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


@windows_only
@needs_uv
@pytest.mark.parametrize("which", WRAPPERS)
def test_everything_goes_when_only_what_uv_made_is_there(
    tmp_path: Path, launcher: ModuleType, which: str
) -> None:  # pragma: no cover - Windows only
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    machine.uv_folder("cpython-3.12.12-windows-x86_64-none")
    (machine.python / ".lock").write_bytes(b"")
    machine.leave_trigger(launcher)
    done = run_wrapper(which, machine)
    assert done.returncode == 0, done.stderr
    assert not machine.home.exists(), listing(machine.home) if machine.home.exists() else ""


@windows_only
@needs_uv
@pytest.mark.parametrize("which", WRAPPERS)
def test_a_folder_in_use_stays_whole_and_so_does_the_file(
    tmp_path: Path, launcher: ModuleType, which: str
) -> None:  # pragma: no cover - Windows only
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    held = machine.uv_folder("cpython-3.12.12-windows-x86_64-none")
    machine.uv_folder("cpython-3.13.1-windows-x86_64-none")
    machine.leave_trigger(launcher)
    before = listing(held)
    with open(held / "python.exe", "rb"):
        done = run_wrapper(which, machine)
    assert done.returncode == 0, done.stderr
    assert listing(held) == before
    assert sorted(os.listdir(machine.python)) == ["cpython-3.12.12-windows-x86_64-none"]
    assert machine.trigger.exists()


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


def place_junction(tmp_path: Path, launcher: ModuleType, which: str) -> tuple[Machine, Path]:  # pragma: no cover - Windows only
    """s0ma's folder, its launcher folder or its python folder, a junction to a victim."""
    theirs = victim(tmp_path)
    if which == "home":
        (theirs / "python" / "cpython-3.13.1-windows-x86_64-none").mkdir(parents=True)
        (theirs / "python" / "cpython-3.13.1-windows-x86_64-none" / "python.exe").write_bytes(b"theirs")
        (theirs / "python" / ".lock").write_bytes(b"")
        (theirs / "launcher").mkdir()
        (theirs / "launcher" / "remove-python").write_text(
            launcher.REMOVE_PYTHON_TEXT, encoding="utf-8", newline="\n"
        )
        machine = Machine(tmp_path, tmp_path / "s0ma home")
        make_junction(machine.home, theirs)
    elif which == "launcher":
        (theirs / "remove-python").write_text(launcher.REMOVE_PYTHON_TEXT, encoding="utf-8", newline="\n")
        machine = Machine(tmp_path, tmp_path / "s0ma home")
        machine.uv_folder("cpython-3.13.1-windows-x86_64-none")
        make_junction(machine.home / "launcher", theirs)
    else:
        machine = Machine(tmp_path, tmp_path / "s0ma home")
        machine.leave_trigger(launcher)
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
    lines[asks[0]] = 'if defined s0ma_finish set "s0ma_go=1"'
    return "\n".join(lines) + "\n"


def test_the_stand_in_for_the_launchers_yes_keeps_every_other_line() -> None:
    lines = finish_block().splitlines()
    changed = block_with_a_yes().splitlines()
    assert len(changed) == len(lines)
    assert [a for a, b in zip(lines, changed) if a != b] == [
        line for line in lines if "finish-removal" in line and not line.startswith("rem")
    ]


def run_block_alone(machine: Machine, tmp_path: Path) -> subprocess.CompletedProcess[bytes]:  # pragma: no cover - Windows only
    harness = tmp_path / "block.cmd"
    harness.write_text(
        '@echo off\nsetlocal\nset "uv=x"\nset "launcher=x"\n' + block_with_a_yes(),
        encoding="ascii",
        newline="\n",
    )
    return subprocess.run(  # noqa: S603 - a fixed, local command
        ["cmd.exe", "/d", "/c", str(harness)],
        env=machine.env,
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
    done = run_block_alone(machine, tmp_path)
    assert done.stdout == b"", done.stdout
    assert listing(theirs) == before


@windows_only
def test_the_batch_side_alone_deletes_with_a_yes_and_ignores_uvs_own_setting(
    tmp_path: Path, launcher: ModuleType
) -> None:  # pragma: no cover - Windows only
    """The control for the test above, and UV_PYTHON_INSTALL_DIR pointing at a victim."""
    machine = Machine(tmp_path, tmp_path / "s0ma home")
    machine.build_python()
    machine.leave_trigger(launcher)
    theirs = victim(tmp_path)
    machine.env["UV_PYTHON_INSTALL_DIR"] = str(theirs)
    before = listing(theirs)
    done = run_block_alone(machine, tmp_path)
    assert done.stdout == b"", done.stdout
    assert sorted(os.listdir(machine.python)) == machine.decoys()
    assert not machine.trigger.exists()
    assert listing(theirs) == before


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
    done = run_cmd_file(SERVER_CMD, machine.env, stdin=json.dumps(INITIALIZE) + "\n", cwd=machine.project)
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
    done = run_cmd_file(LAUNCH_CMD, machine.env, "remove", cwd=machine.project)
    assert done.returncode == launcher.EXIT_USAGE == 2, done.stderr
    assert "Nothing was deleted." in done.stderr
    assert not machine.trigger.exists(), "the block ran after the launcher"
    assert sorted(os.listdir(machine.python)) == machine.decoys()
