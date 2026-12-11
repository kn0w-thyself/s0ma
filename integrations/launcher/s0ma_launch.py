# /// script
# requires-python = ">=3.11,<3.14"
# dependencies = []
# ///
"""s0ma-launch - the one small program that decides which s0ma runs, and starts it.

Claude Code (through the plugin) and Claude Desktop (through the extension)
both start s0ma by running this file:

    uv run --script s0ma_launch.py serve

Nothing else about s0ma is baked into either host. This file finds a copy of
s0ma to run, hands control to it, and - in later pieces of the work - installs
and updates copies of its own.

Design rules this file keeps (plan ``beta-prep-2-claude``, section 3.1):

* **Standard library only.** No third-party import, ever. The PEP 723 header
  above declares an empty dependency list so ``uv run --script`` never resolves
  anything.
* **Windows is a first-class target.** No ``os.execv`` on Windows, no
  ``/bin/sh``, both ``bin/`` and ``Scripts/`` virtual-environment layouts, and
  every path that reaches a human is printed with forward slashes.
* **Text is for people, not for programmers.** Say what happened and what to do
  next.
* **A license key is never printed, logged, put on a command line or in a URL.**
  The only thing this file ever says about a key is whether there is one and
  what its last four characters are.
* **ASCII only in anything printed.** A Windows console that is not running in
  UTF-8 mode can refuse anything else, and a launcher that cannot print is a
  launcher that cannot explain itself.

The file is organised in sections, and each one says at its head what it is for.
Reading order, roughly: the state directory, then which copy of s0ma runs here,
then ``status`` and ``serve``, then the built-in stub server - the one this file
speaks itself when there is no s0ma to start - then everything that talks to the
control plane and looks after installed copies: install, update, pin and
activate. A machine with a license key installs from the control plane; a
machine without one installs the launcher's own version through uv, from the
package index, and the launcher itself contacts nobody.

Beside the project section sit two readers that never write: a project's own
preferences file (``.s0ma/preferences.json``, which Claude writes on a skill's
instruction) and whether a folder is a s0ma project. ``set`` stores the
machine's preferences, ``prefs`` reports both, and ``session-hint`` tells
Claude what they add up to. ``before-edit`` and ``after-edit`` answer the
plugin's two edit hooks: no edits under a s0ma project's build folder, and
what ``s0ma check`` finds in a ``.s0ma`` file Claude has just edited.
``uninstall`` takes s0ma off the machine again: by name, never the whole
folder, and only on the person's yes.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import importlib
import ipaddress
import json
import os
import queue
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import Any

# ---------------------------------------------------------------------------
# Names, codes and constants.
# ---------------------------------------------------------------------------

PROG = "s0ma-launch"

#: The version of s0ma this copy of the launcher was released with. With no
#: license key on the machine, this is the version ``install`` puts in place and
#: the one ``update`` moves to, so a newer s0ma arrives when the plugin (or the
#: Desktop extension) that carries this file is updated. One literal, kept
#: equal to the lockstep version by ``scripts/sync_integrations.py``, which
#: rewrites this line at a release cut.
LAUNCHER_VERSION = "0.26.0"

#: The distribution the keyless route asks uv for: the umbrella, which requires
#: each of the four parts of s0ma at exactly its own version.
INDEX_DISTRIBUTION = "s0ma-lang"

#: Installed beside s0ma on both routes, in the same uv call: `s0ma test` runs
#: a project's tests with pytest from s0ma's own environment. The umbrella
#: brings pytest through the `test` extra of s0ma-lang-dsl, but the keyed route
#: installs the four parts by file without the umbrella, so the launcher asks
#: for it too. The floor is the one that extra states, and a test holds them equal.
PYTEST_REQUIREMENT = "pytest>=7.0"

#: The Pythons s0ma runs on, as a request uv understands. It is the range the
#: test matrix runs, so a newer Python that uv happens to offer is never used
#: until s0ma is tested on it.
SUPPORTED_PYTHON = ">=3.11,<3.14"

#: Exit codes, frozen by the plan (section 4.3).
EXIT_OK = 0
EXIT_USAGE = 2
EXIT_NOT_INSTALLED = 3
EXIT_NO_KEY = 4
EXIT_NETWORK = 5
EXIT_VERIFY_FAILED = 6
EXIT_NO_UV = 7

#: What the hidden ``finish-removal`` answers the plugin's two Windows
#: commands. Only :data:`EXIT_OK` lets them delete the Python ``uninstall`` left
#: behind; any of these, or any other code, and they delete nothing.
EXIT_NO_REMOVAL_TO_FINISH = 8  # no launcher/remove-python file
EXIT_REMOVAL_REFUSED = 9  # s0ma's folder fails a check uninstall makes, or a link is in the way
EXIT_REMOVAL_BUSY = 10  # another run holds the update lock, or a pending removal is not done
EXIT_REMOVAL_FAILED = 11  # anything unexpected

#: Environment variables this launcher reads. Nothing else is consulted.
ENV_HOME = "S0MA_HOME"
ENV_LICENSE_KEY = "S0MA_LICENSE_KEY"
ENV_UPDATE = "S0MA_UPDATE"
ENV_TOOLCHAIN = "S0MA_TOOLCHAIN"
ENV_CP_HOST = "S0MA_CP_HOST"
ENV_PROJECT_DIR = "CLAUDE_PROJECT_DIR"
ENV_PLUGIN_DATA = "CLAUDE_PLUGIN_DATA"
#: Set by the plugin for the server it starts, in its ``.mcp.json``, and only
#: this value counts: it is how the launcher knows the plugin started it.
#: ``s0ma_dsl.cli.where`` reads the same name and value for the ``s0ma``
#: command, and a test holds the two to one pair.
PLUGIN_VARIABLE = "S0MA_PLUGIN"
PLUGIN_VALUE = "claude"
#: Set only by the plugin's two Windows commands, for ``finish-removal``: the
#: folder they take as s0ma's. It must name the folder the launcher takes as
#: s0ma's, or ``finish-removal`` says no.
ENV_FINISH_FOLDER = "S0MA_FINISH_FOLDER"
#: uv's own setting for where the Pythons it downloads are kept. The launcher
#: and every script the plugin runs point it at ``PYTHON_DIRNAME`` under s0ma's
#: home, unless the person has set it themselves.
ENV_UV_PYTHON_INSTALL_DIR = "UV_PYTHON_INSTALL_DIR"
#: Set by uv itself, to its own executable, for every program it runs. The
#: launcher is always started by ``uv run``, so this names a uv that certainly
#: works even when it is on no ``PATH`` and in none of the usual places.
ENV_UV = "UV"

#: Default state directory, relative to the user's home.
DEFAULT_HOME_DIRNAME = ".s0ma"

#: Files and directories under the state directory (plan section 4.2).
LICENSE_FILENAME = "license"
LAUNCHER_DIRNAME = "launcher"
CONFIG_FILENAME = "config.json"
STATE_FILENAME = "state.json"
TOOLCHAINS_DIRNAME = "toolchains"
DOWNLOADS_DIRNAME = "downloads"
UPDATE_LOCK_FILENAME = "update.lock"
UPDATE_LOG_FILENAME = "update.log"
PYTHON_DIRNAME = "python"
#: Written by ``uninstall`` when something could not be deleted yet, and read by
#: ``serve`` and ``install`` to finish the job.
REMOVE_PENDING_FILENAME = "remove-pending"
#: Written by ``uninstall`` on Windows when it leaves the Python it runs on in
#: s0ma's ``python`` folder. The plugin's Windows commands delete that Python
#: once nothing runs on it. A test holds the name equal to the one they use.
REMOVE_PYTHON_FILENAME = "remove-python"
#: Written by ``finish-removal`` just before it lets the plugin's Windows
#: commands delete that Python: the exact names, one a line, of the entries in
#: s0ma's ``python`` folder they may delete. They read no other names.
REMOVE_PYTHON_NAMES_FILENAME = "remove-python-names"
#: The suffix :func:`_quarantine` gives a file it could not understand.
CORRUPT_SUFFIX = ".corrupt"

#: Written last inside a toolchain directory. A directory without it is
#: half-built: it is never used, and a later run sweeps it away.
COMPLETE_MARKER = ".complete"

#: The file a project uses to pin itself to one version of s0ma.
PIN_FILENAME = ".s0ma-version"

#: A person's own preferences for one project: ``<project>/.s0ma/preferences.json``.
#: ``.s0ma/`` is s0ma's folder for a person's own working state in a project,
#: and it is not committed. The launcher only ever reads this file; Claude
#: writes it, with its own file tool, when a skill says to.
PROJECT_STATE_DIRNAME = ".s0ma"
PREFERENCES_FILENAME = "preferences.json"

#: The one value of the ``"s0ma"`` key that means anything: off here.
PROJECT_OFF = "off"

#: The shape ``prefs --json`` prints.
PREFS_SCHEMA = "s0ma-launch-prefs@1"

#: The programs a toolchain is expected to provide.
MCP_PROGRAM = "s0ma-mcp"
CLI_PROGRAM = "s0ma"

#: The distribution whose version is the toolchain's version. The s0ma
#: distributions version in lockstep, so any one of them would answer; this is
#: the one that provides the MCP server.
VERSION_DISTRIBUTION = "s0ma_lang_mcp"

#: The name that distribution carried up to and including 0.21.1. A toolchain
#: installed from one of those versions is still on disk under it, so it is
#: read as well.
FORMER_VERSION_DISTRIBUTION = "s0ma_mcp"

#: Owner-only permissions, applied on POSIX and a documented no-op elsewhere
#: (Windows ACLs are not expressible as a POSIX mode).
DIR_MODE = 0o700
FILE_MODE = 0o600

#: How the update setting may be spelled.
UPDATE_MODES = ("auto", "notify", "off")
DEFAULT_UPDATE_MODE = "auto"

#: How a person wants s0ma used, set for the machine with ``set use``:
#: ``always`` builds new work with s0ma without being asked, ``asked`` uses it
#: only when the person asks or the folder is already a s0ma project.
USE_MODES = ("always", "asked")
DEFAULT_USE_MODE = "asked"

#: When studi0 is shown, set for the machine with ``set studi0``: ``always``
#: at the first build of each session, ``offer`` once in each project,
#: ``asked`` only when the person asks. A project's own file takes only the
#: two settled answers, because "offer" is the question it records.
STUDI0_MODES = ("always", "offer", "asked")
DEFAULT_STUDI0_MODE = "offer"
PROJECT_STUDI0_MODES = ("always", "asked")

#: The control plane: the one host this launcher ever talks to, and only for
#: the manifest, the wheels it names, and a key check - and only when there is
#: a license key. With no key the launcher talks to nobody: uv fetches s0ma
#: from whichever package index the machine is set up to use.
DEFAULT_CP_HOST = "account.kn0wthyself.ai"

#: The four distributions a copy of s0ma is made of, in the order they are
#: fetched. The same four the keyed installer downloads
#: (``scripts/install.sh``); the manifest may carry more, and anything else in
#: it is left alone.
WHEEL_STEMS = ("s0ma_lang_core", "s0ma_lang_dsl", "s0ma_lang_mcp", "s0ma_lang_studi0")

#: The stems the same four wheels carried up to and including 0.21.1. The
#: manifest for one of those versions lists them this way, and a project may
#: be pinned to one, so a manifest written in either set is understood.
FORMER_WHEEL_STEMS = ("s0ma_core", "s0ma_dsl", "s0ma_mcp", "s0ma_studi0")

#: How long one request may take before the launcher gives up and says so.
#: Read through :func:`_timeout` so a test can shorten them.
CP_TIMEOUT_SECONDS = 20.0
DOWNLOAD_TIMEOUT_SECONDS = 120.0

#: How much of an answer is read before it is treated as nonsense (a JSON body)
#: or as something that cannot be a wheel.
MAX_JSON_BYTES = 1024 * 1024
MAX_WHEEL_BYTES = 256 * 1024 * 1024
DOWNLOAD_CHUNK_BYTES = 64 * 1024

#: How long an automatic check waits before asking the control plane again.
UPDATE_CHECK_INTERVAL_SECONDS = 24 * 60 * 60

#: The background update's log is rotated at this size, and one older file is
#: kept beside it.
UPDATE_LOG_LIMIT_BYTES = 256 * 1024
UPDATE_LOG_OLD_SUFFIX = ".1"

#: Test-only seam. When ``S0MA_LAUNCH_OFFLINE_INSTALL=1`` is set, ``uv`` is told
#: to resolve nothing from the network, so the launcher's own tests can perform
#: a real install of stand-in wheels without ever leaving the machine. A real
#: install leaves the package index on, because the real s0ma wheels depend on
#: packages from PyPI (lark, the MCP SDK and friends) and those have to resolve.
ENV_OFFLINE_INSTALL = "S0MA_LAUNCH_OFFLINE_INSTALL"

#: How an entitlement answer is worded for a person.
ENTITLEMENT_WORDS = {
    "ok": "active when it was last checked",
    "not_entitled": "this account's access to new versions has ended",
    "invalid_key": "the key was not accepted the last time it was used",
    "unknown": "not checked yet",
}

#: Kinds of answer :func:`resolve_toolchain` can give.
KIND_OVERRIDE = "override"
KIND_PROJECT = "project"
KIND_PINNED = "pinned"
KIND_MANAGED = "managed"
KIND_NONE = "none"

#: The schema tag on ``status --json`` output, so a later reader can tell
#: which shape it is looking at.
STATUS_SCHEMA = "s0ma-launch-status@1"

#: Where an install on this machine would come from, as ``status --json``
#: reports it: the control plane with a license key, the package index without.
INSTALL_ROUTE_CONTROL_PLANE = "control_plane"
INSTALL_ROUTE_INDEX = "package_index"

UV_MISSING_MESSAGE = (
    "s0ma needs the `uv` tool to look after its own Python environments, and "
    "there is no copy of it on this machine.\n"
    "Install uv (see https://docs.astral.sh/uv/getting-started/installation/) "
    "and run this again."
)

#: Where a key goes. Said the same way everywhere, because a person who has
#: just been told their key is missing should not have to guess which of the two
#: places the other message meant. The Claude Code plugin has no key setting, so
#: there a key is saved with ``activate``; the Claude Desktop extension still has
#: one in its own settings.
KEY_HOMES_SENTENCE = (
    "Run `s0ma-launch activate` in a terminal to save it on this machine, or in "
    "Claude Desktop put it in the s0ma extension's settings. Never type a "
    "license key into a chat."
)

KEY_MISSING_MESSAGE = (
    "s0ma needs your license key to fetch anything from its control plane, and "
    "there is no key on this machine.\n" + KEY_HOMES_SENTENCE
)

KEY_REFUSED_MESSAGE = (
    "The s0ma control plane did not accept this license key, so nothing was "
    "fetched. Anything already installed keeps working.\n"
    "Check that the whole key was pasted, then try again. " + KEY_HOMES_SENTENCE
)

_VERSION_RE = re.compile(r"\A[0-9]+(?:\.[0-9]+)*[A-Za-z0-9.+_-]*\Z")
_PROGRAM_NAME_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]*\Z")
_MAX_VERSION_LENGTH = 64


class LauncherError(Exception):
    """A failure with a plain sentence for the user and an exit code.

    Raised from anywhere below; :func:`main` prints *message* on stderr and
    returns *code*. Nothing else in this file calls :func:`sys.exit`.
    """

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class ControlPlaneError(LauncherError):
    """What the control plane said, turned into a sentence and an exit code.

    *entitlement* is what the answer means for the record in ``state.json`` -
    ``invalid_key`` or ``not_entitled`` - or ``None`` when the answer says
    nothing about the subscription at all (a busy server, a network that is
    down). *notice* is the control plane's own wording, shown once after ours
    and never instead of it; it is already part of :attr:`message`.
    """

    def __init__(
        self,
        code: int,
        message: str,
        *,
        entitlement: str | None = None,
        notice: str | None = None,
    ) -> None:
        super().__init__(code, message if notice is None else message + "\n" + notice)
        self.entitlement = entitlement
        self.notice = notice


# ---------------------------------------------------------------------------
# Small helpers: environment, printing, paths.
# ---------------------------------------------------------------------------


def environ(env: Mapping[str, str] | None = None) -> Mapping[str, str]:
    """Return *env*, defaulting to the real process environment."""
    return os.environ if env is None else env


def started_by_plugin(env: Mapping[str, str] | None = None) -> bool:
    """Whether the s0ma plugin started this process.

    True only when :data:`PLUGIN_VARIABLE` is exactly :data:`PLUGIN_VALUE`.
    The Claude Desktop extension sets nothing, and neither does anyone who
    runs the launcher another way.
    """
    return environ(env).get(PLUGIN_VARIABLE) == PLUGIN_VALUE


def is_windows() -> bool:
    """True when this interpreter is running on Windows."""
    return os.name == "nt"


def fwd(path: Path | str) -> str:
    """Render *path* for a human, always with forward slashes (NFR-7).

    ``C:\\Users\\x`` prints as ``C:/Users/x``. Every path that reaches a
    message, a log line or a JSON field goes through this function.
    """
    return Path(path).as_posix()


def say(message: str, *, stream: Any = None) -> None:
    """Write one message for the user on stderr.

    Never stdout: ``serve`` hands stdout to the MCP protocol, and a stray line
    there breaks the session. Everything the launcher says about itself is
    stderr, except the deliberate report ``status`` prints. *stream* is the seam
    a background run uses to send the same lines to its log file instead.
    """
    handle = sys.stderr if stream is None else stream
    print(message, file=handle)


def _chmod_best_effort(path: Path, mode: int) -> bool:
    """Apply *mode* to *path*; a no-op off POSIX and never an exception."""
    if os.name != "posix":
        return False
    try:
        os.chmod(path, mode)
    except OSError:
        return False
    return True


# ---------------------------------------------------------------------------
# The state directory (plan section 4.2).
# ---------------------------------------------------------------------------


def s0ma_home(env: Mapping[str, str] | None = None) -> Path:
    """Return the state directory: ``S0MA_HOME`` when set, else ``~/.s0ma``.

    Nothing is created. The directory is shared with the feedback function,
    which owns ``feedback-token`` and ``feedback-receipts.jsonl`` there; the
    launcher never reads or writes either. ``uninstall --all`` is the one command
    that deletes them, by name, when the person asks for everything to go.
    """
    values = environ(env)
    override = values.get(ENV_HOME, "").strip()
    if override:
        return Path(override).expanduser()
    return user_home(values) / DEFAULT_HOME_DIRNAME


def user_home(env: Mapping[str, str] | None = None) -> Path:
    """The person's own home folder: ``HOME``, or ``USERPROFILE`` on Windows."""
    values = environ(env)
    home = values.get("USERPROFILE") if is_windows() else values.get("HOME")
    return Path(home).expanduser() if home else Path.home()


def launcher_dir(home: Path) -> Path:
    """The launcher's own corner of the state directory."""
    return home / LAUNCHER_DIRNAME


def python_install_dir(home: Path) -> Path:
    """Where uv keeps the Pythons it downloads for s0ma: under s0ma's own home."""
    return home / PYTHON_DIRNAME


def config_path(home: Path) -> Path:
    """Where the launcher's settings live."""
    return launcher_dir(home) / CONFIG_FILENAME


def state_path(home: Path) -> Path:
    """Where the launcher's runtime record lives."""
    return launcher_dir(home) / STATE_FILENAME


def license_path(home: Path) -> Path:
    """Where ``activate`` stores a key, owner-readable only."""
    return home / LICENSE_FILENAME


def toolchains_dir(home: Path) -> Path:
    """The parent of every version the launcher has installed."""
    return home / TOOLCHAINS_DIRNAME


def downloads_dir(home: Path) -> Path:
    """Where verified downloads are kept for re-use."""
    return home / DOWNLOADS_DIRNAME


def update_lock_path(home: Path) -> Path:
    """The advisory lock that stops two sessions installing at once."""
    return launcher_dir(home) / UPDATE_LOCK_FILENAME


def update_log_path(home: Path) -> Path:
    """Where a background update writes what it did."""
    return launcher_dir(home) / UPDATE_LOG_FILENAME


def remove_pending_path(home: Path) -> Path:
    """Where ``uninstall`` lists what it could not delete yet."""
    return launcher_dir(home) / REMOVE_PENDING_FILENAME


def remove_python_path(home: Path) -> Path:
    """The file that asks the plugin's Windows commands to delete the Python left."""
    return launcher_dir(home) / REMOVE_PYTHON_FILENAME


def remove_python_names_path(home: Path) -> Path:
    """The list of names the plugin's Windows commands may delete in s0ma's ``python`` folder."""
    return launcher_dir(home) / REMOVE_PYTHON_NAMES_FILENAME


def managed_toolchain_dir(home: Path, version: str) -> Path:
    """The directory one installed version lives in."""
    return toolchains_dir(home) / version


# ---------------------------------------------------------------------------
# Reading and writing JSON, safely.
# ---------------------------------------------------------------------------


def read_json_file(
    path: Path, *, recreate: Mapping[str, Any] | None = None
) -> dict[str, Any] | None:
    """Return the object in *path*, or ``None`` when there is nothing usable.

    A missing file is not a problem and nothing is written for it - a machine
    that has never installed anything keeps a clean state directory. A file that
    cannot be parsed, or that holds something other than an object, is moved
    aside to ``<name>.corrupt`` and reported in one line on stderr; when
    *recreate* is given, a fresh file with those contents takes its place, so
    the next run starts from something readable.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as error:
        say(f"Could not read {fwd(path)} ({error.strerror or error}); using the defaults.")
        return None
    try:
        parsed = json.loads(text)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict):
        return parsed
    _quarantine(path)
    if recreate is not None:
        try:
            write_json_file(path, recreate)
        except OSError:
            # Read-only directory, a full disk: the run carries on with the
            # defaults it already has in hand.
            pass
    return None


def _quarantine(path: Path) -> None:
    """Move an unreadable file aside and say so once."""
    spoiled = path.with_name(path.name + ".corrupt")
    try:
        os.replace(path, spoiled)
    except OSError:
        say(
            f"The file {fwd(path)} could not be understood, and it could not be "
            "moved aside either. s0ma is carrying on with its normal settings."
        )
        return
    say(
        f"The file {fwd(path)} could not be understood, so it was moved to "
        f"{fwd(spoiled)} and s0ma started a fresh one."
    )


def write_json_file(path: Path, data: Mapping[str, Any]) -> None:
    """Write *data* to *path* as one object, replacing it in one step.

    The content goes to a temporary file in the same directory and is then
    moved over the target with :func:`os.replace`, which is atomic on POSIX and
    on Windows alike. A reader never sees a half-written file.
    """
    parent = path.parent
    if parent.name == LAUNCHER_DIRNAME:
        # A file in the launcher's folder: written again, it is not one a
        # pending removal may delete any more.
        take_off_pending_removal(parent.parent, path)
    parent.mkdir(parents=True, exist_ok=True)
    _chmod_best_effort(parent, DIR_MODE)
    text = json.dumps(data, indent=2, sort_keys=True) + "\n"
    handle_fd, temporary = tempfile.mkstemp(dir=str(parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(handle_fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    _chmod_best_effort(path, FILE_MODE)


# ---------------------------------------------------------------------------
# Settings and runtime record.
# ---------------------------------------------------------------------------


def default_config() -> dict[str, Any]:
    """The settings a machine has before anyone changes anything."""
    return {"update": DEFAULT_UPDATE_MODE, "cp_host": DEFAULT_CP_HOST}


def default_state() -> dict[str, Any]:
    """The runtime record of a machine that has never installed anything."""
    return {
        "installed": [],
        "current": None,
        "latest_seen": None,
        "last_check": None,
        "entitlement": "unknown",
        "pending": None,
        "last_error": None,
    }


def _load_with_defaults(path: Path, defaults: dict[str, Any]) -> dict[str, Any]:
    stored = read_json_file(path, recreate=defaults)
    merged = dict(defaults)
    if stored:
        merged.update(stored)
    return merged


def load_config(home: Path) -> dict[str, Any]:
    """Return the launcher's settings, filling in anything not set."""
    config = _load_with_defaults(config_path(home), default_config())
    if config.get("update") not in UPDATE_MODES:
        config["update"] = DEFAULT_UPDATE_MODE
    if not isinstance(config.get("cp_host"), str) or not config["cp_host"].strip():
        config["cp_host"] = DEFAULT_CP_HOST
    return config


def save_config(home: Path, config: Mapping[str, Any]) -> None:
    """Write the launcher's settings."""
    write_json_file(config_path(home), config)


def load_state(home: Path) -> dict[str, Any]:
    """Return the launcher's runtime record, filling in anything missing."""
    state = _load_with_defaults(state_path(home), default_state())
    if not isinstance(state.get("installed"), list):
        state["installed"] = []
    if state.get("entitlement") not in ENTITLEMENT_WORDS:
        state["entitlement"] = "unknown"
    return state


def save_state(home: Path, state: Mapping[str, Any]) -> None:
    """Write the launcher's runtime record."""
    write_json_file(state_path(home), state)


def update_mode(
    env: Mapping[str, str] | None = None,
    config: Mapping[str, Any] | None = None,
) -> str:
    """Return ``auto``, ``notify`` or ``off``.

    ``S0MA_UPDATE`` wins over the stored setting; anything unrecognised in
    either place falls back to ``auto`` rather than stopping the run.
    """
    chosen = environ(env).get(ENV_UPDATE, "").strip().lower()
    if chosen in UPDATE_MODES:
        return chosen
    if config is not None:
        stored = config.get("update")
        if stored in UPDATE_MODES:
            return str(stored)
    return DEFAULT_UPDATE_MODE


def cp_host(
    env: Mapping[str, str] | None = None,
    config: Mapping[str, Any] | None = None,
) -> str:
    """Return the control-plane host a later install would ask."""
    chosen = environ(env).get(ENV_CP_HOST, "").strip()
    if chosen:
        return chosen
    if config is not None:
        stored = config.get("cp_host")
        if isinstance(stored, str) and stored.strip():
            return stored.strip()
    return DEFAULT_CP_HOST


# ---------------------------------------------------------------------------
# The license key. Read here, shown nowhere.
# ---------------------------------------------------------------------------


def license_key(
    env: Mapping[str, str] | None = None, home: Path | None = None
) -> tuple[str | None, str | None]:
    """Return ``(key, where_it_came_from)``; ``(None, None)`` when there is none.

    Order, per decision CD-2: the ``S0MA_LICENSE_KEY`` variable (the Claude
    Desktop extension sets it from its own settings screen), then the
    ``license`` file that ``s0ma-launch activate`` writes.
    """
    values = environ(env)
    from_env = values.get(ENV_LICENSE_KEY, "").strip()
    if from_env:
        return from_env, "environment"
    base = s0ma_home(values) if home is None else home
    try:
        stored = license_path(base).read_text(encoding="utf-8").strip()
    except OSError:
        return None, None
    if stored:
        return stored, "file"
    return None, None


def key_last4(key: str) -> str:
    """Return the last four characters of *key*, or fewer if it is shorter."""
    return key[-4:]


def redact_key(key: str) -> str:
    """Render *key* for a message: a fixed mask and its last four characters.

    The real prefix is masked too, so nothing about the key's shape leaks. The
    mask is plain ASCII on purpose - see the note about Windows consoles in
    this file's docstring.
    """
    return "s0ma_..." + key_last4(key)


# ---------------------------------------------------------------------------
# Finding uv.
# ---------------------------------------------------------------------------


def uv_candidates(
    env: Mapping[str, str] | None = None,
    *,
    windows: bool | None = None,
) -> list[Path]:
    """The places uv installs itself, in the order worth trying.

    A GUI-launched Claude does not read the user's shell profile, so ``uv`` may
    be perfectly present and simply not on ``PATH`` (research note 7.4). These
    are the paths worth looking at before giving up.
    """
    values = environ(env)
    on_windows = is_windows() if windows is None else windows
    if on_windows:
        profile = values.get("USERPROFILE", "")
        local_app_data = values.get("LOCALAPPDATA", "")
        program_files = values.get("ProgramFiles", "")
        roots = [
            (profile, (".local", "bin")),
            (local_app_data, ("uv", "bin")),
            (profile, (".cargo", "bin")),
            (program_files, ("uv",)),
        ]
        return [Path(root).joinpath(*parts, "uv.exe") for root, parts in roots if root]
    home = values.get("HOME", "")
    candidates: list[Path] = []
    if home:
        candidates.append(Path(home) / ".local" / "bin" / "uv")
        candidates.append(Path(home) / ".cargo" / "bin" / "uv")
    candidates.append(Path("/opt/homebrew/bin/uv"))
    candidates.append(Path("/usr/local/bin/uv"))
    return candidates


def find_uv(env: Mapping[str, str] | None = None, *, windows: bool | None = None) -> Path | None:
    """Return the path to uv, or ``None`` when this machine has none.

    ``PATH`` first, then the places uv installs itself, and last the uv that
    started this launcher, which uv names in ``UV``. That uv certainly works,
    and a host can start the launcher with a uv that is on no ``PATH`` and in
    none of the usual places; without ``UV`` an install could not find it.
    """
    values = environ(env)
    on_windows = is_windows() if windows is None else windows
    exe = "uv.exe" if on_windows else "uv"
    found = shutil.which(exe, path=values.get("PATH"))
    if found:
        return Path(found)
    for candidate in uv_candidates(values, windows=on_windows):
        if candidate.is_file():
            return candidate
    named = values.get(ENV_UV, "").strip()
    if named and Path(named).is_file():
        return Path(named)
    return None


def require_uv(env: Mapping[str, str] | None = None, *, windows: bool | None = None) -> Path:
    """Return the path to uv, or raise with the sentence that explains it."""
    found = find_uv(env, windows=windows)
    if found is None:
        raise LauncherError(EXIT_NO_UV, UV_MISSING_MESSAGE)
    return found


# ---------------------------------------------------------------------------
# Toolchain layout: where a copy of s0ma keeps its programs.
# ---------------------------------------------------------------------------


def program_names(name: str) -> tuple[str, ...]:
    """The filenames one program can have. Windows adds ``.exe``."""
    return (name, name + ".exe")


def find_program(directory: Path, name: str) -> Path | None:
    """Return ``directory/<name>`` in whichever spelling exists there."""
    for candidate in program_names(name):
        path = directory / candidate
        if path.is_file():
            return path
    return None


def bin_dir_of(root: Path) -> Path | None:
    """Return the directory of *root* that holds the s0ma programs.

    Both virtual-environment layouts are accepted, on every platform, so a
    Windows-shaped tree is understood on a POSIX machine and the other way
    round: ``bin/`` (POSIX) and ``Scripts/`` (Windows).
    """
    for name in ("bin", "Scripts"):
        candidate = root / name
        if find_program(candidate, MCP_PROGRAM) is not None:
            return candidate
    return None


def site_packages_dirs(root: Path) -> list[Path]:
    """Every site-packages directory a virtual environment at *root* may have.

    POSIX puts it at ``lib/python3.N/site-packages``; Windows at
    ``Lib/site-packages``. Both are looked at, always, for the same reason as
    :func:`bin_dir_of`.
    """
    found: list[Path] = []
    windows_style = root / "Lib" / "site-packages"
    if windows_style.is_dir():
        found.append(windows_style)
    lib = root / "lib"
    if lib.is_dir():
        try:
            children = sorted(lib.iterdir())
        except OSError:
            children = []
        for child in children:
            candidate = child / "site-packages"
            if candidate.is_dir():
                found.append(candidate)
    return found


def installed_version_of(root: Path, distribution: str | None = None) -> str | None:
    """Return the version installed in the environment at *root*, if it is cheap.

    The answer comes from the name of the ``*.dist-info`` directory that pip and
    uv both leave behind - no program is executed and nothing is imported. When
    there is no such directory the answer is ``None``, and the caller says
    something honest instead of guessing.

    With no *distribution* named, the toolchain's own is looked for under its
    current name and then under the one it carried up to 0.21.1, so an
    environment installed from either is read.
    """
    if distribution is None:
        candidates: tuple[str, ...] = (VERSION_DISTRIBUTION, FORMER_VERSION_DISTRIBUTION)
    else:
        candidates = (distribution,)
    for candidate in candidates:
        prefix = candidate.replace("-", "_") + "-"
        for site_packages in site_packages_dirs(root):
            try:
                entries = sorted(site_packages.glob(prefix + "*.dist-info"))
            except OSError:
                continue
            for entry in entries:
                if not entry.is_dir():
                    continue
                version = entry.name.removeprefix(prefix).removesuffix(".dist-info")
                if version:
                    return version
    return None


def version_sort_key(version: str) -> tuple[tuple[int, ...], str]:
    """Sort versions as numbers, so 0.10.0 comes after 0.9.0.

    Sorting version strings as text puts ``0.9.0`` after ``0.10.0``, which would
    make the launcher start the wrong copy of s0ma. Each dot-separated part
    contributes its leading digits; the original string breaks ties so the order
    is total and stable.
    """
    numbers: list[int] = []
    for chunk in version.split("."):
        digits = ""
        for character in chunk:
            if not character.isdigit():
                break
            digits += character
        numbers.append(int(digits) if digits else 0)
    return tuple(numbers), version


def installed_versions(home: Path) -> list[str]:
    """Every version the launcher has fully installed, oldest first.

    A directory without its :data:`COMPLETE_MARKER` was interrupted part-way and
    is ignored here (a later run sweeps it away). A directory that carries the
    marker but has lost its programs is ignored too, because starting it would
    fail in front of the user.
    """
    parent = toolchains_dir(home)
    try:
        entries = list(parent.iterdir())
    except OSError:
        return []
    usable: list[str] = []
    for entry in entries:
        if not entry.is_dir():
            continue
        if not (entry / COMPLETE_MARKER).exists():
            continue
        if bin_dir_of(entry) is None:
            continue
        usable.append(entry.name)
    return sorted(usable, key=version_sort_key)


# ---------------------------------------------------------------------------
# The project: which directory we are working in, and what it asks for.
# ---------------------------------------------------------------------------


def project_dir(env: Mapping[str, str] | None = None) -> Path:
    """Return the project directory.

    ``CLAUDE_PROJECT_DIR`` when Claude set it (it is exported to MCP server
    subprocesses), otherwise the working directory. No search upwards: the
    directory the launcher reads a pin from is the same one ``pin`` writes it
    to, and a rule that simple is one a person can hold in their head.
    """
    chosen = environ(env).get(ENV_PROJECT_DIR, "").strip()
    if chosen:
        return Path(chosen).expanduser()
    return Path.cwd()


def project_venv(project: Path) -> Path:
    """The virtual environment a project keeps its own s0ma in."""
    return project / ".venv"


@dataclass(frozen=True)
class Pin:
    """What a project's ``.s0ma-version`` file says.

    *present* is whether the file exists at all; *version* is what it names, and
    is ``None`` when the file exists but says nothing usable; *problem* is the
    half-sentence that explains that case.
    """

    present: bool
    version: str | None
    problem: str | None


def looks_like_version(text: str) -> bool:
    """Whether *text* could be a version number."""
    return bool(text) and len(text) <= _MAX_VERSION_LENGTH and _VERSION_RE.match(text) is not None


def read_pin(project: Path) -> Pin:
    """Read the project's ``.s0ma-version`` file."""
    path = project / PIN_FILENAME
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return Pin(present=False, version=None, problem=None)
    except OSError:
        return Pin(present=True, version=None, problem="could not be read")
    first = text.strip().splitlines()[0].strip() if text.strip() else ""
    if not first:
        return Pin(present=True, version=None, problem="is empty")
    if not looks_like_version(first):
        return Pin(present=True, version=None, problem="does not name a version")
    return Pin(present=True, version=first, problem=None)


# ---------------------------------------------------------------------------
# What a person asked for in this project, and whether it is a s0ma project.
#
# Both are read, never written. A project's preferences file is the person's
# own: Claude writes it with its own file tool when one of the plugin's skills
# says to, and the launcher only reads it. A file that is missing, unreadable
# or not a JSON object counts as no file at all - it is never repaired, never
# moved aside, and never complained about.
# ---------------------------------------------------------------------------


def project_preferences_path(project: Path) -> Path:
    """Where a project's own preferences live: ``<project>/.s0ma/preferences.json``.

    *project* is exactly what :func:`project_dir` returns. There is no search
    upwards, the same rule as the pin.
    """
    return project / PROJECT_STATE_DIRNAME / PREFERENCES_FILENAME


@dataclass(frozen=True)
class ProjectPreferences:
    """What a project's preferences file says.

    *exists* is whether there is anything at that path at all; *readable* is
    whether it held a JSON object. *off* is whether ``"s0ma"`` is ``"off"``.
    *use* and *studi0* are ``None`` when the file does not set them, or sets
    them to something that is not one of their values.
    """

    path: Path
    exists: bool
    readable: bool
    off: bool
    use: str | None
    studi0: str | None


def read_project_preferences(project: Path) -> ProjectPreferences:
    """Read a project's preferences file. Reads only; says nothing; never raises."""
    path = project_preferences_path(project)
    nothing = ProjectPreferences(
        path=path, exists=False, readable=False, off=False, use=None, studi0=None
    )
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return nothing
    except (OSError, ValueError):
        return ProjectPreferences(
            path=path, exists=True, readable=False, off=False, use=None, studi0=None
        )
    try:
        parsed = json.loads(text)
    except ValueError:
        parsed = None
    if not isinstance(parsed, dict):
        return ProjectPreferences(
            path=path, exists=True, readable=False, off=False, use=None, studi0=None
        )
    use = parsed.get("use")
    studi0 = parsed.get("studi0")
    return ProjectPreferences(
        path=path,
        exists=True,
        readable=True,
        off=parsed.get("s0ma") == PROJECT_OFF,
        use=use if isinstance(use, str) and use in USE_MODES else None,
        studi0=(
            studi0
            if isinstance(studi0, str) and studi0 in PROJECT_STUDI0_MODES
            else None
        ),
    )


def s0ma_project_root(path: Path) -> Path | None:
    """The root of the s0ma project *path* is in, or ``None`` when it is in none.

    *path* may be a folder or a file, and need not exist yet. The nearest
    ``pyproject.toml`` at or above it decides: a ``[tool.s0ma]`` table in it
    makes its folder a s0ma project. A nearest ``pyproject.toml`` without one,
    or one that cannot be read or parsed, means not a s0ma project, whatever
    is further up. Reads only, and never raises.
    """
    try:
        start = Path(os.path.abspath(path))
        if not start.is_dir():
            start = start.parent
        for folder in (start, *start.parents):
            candidate = folder / "pyproject.toml"
            if not candidate.is_file():
                continue
            try:
                data = tomllib.loads(candidate.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None
            tool = data.get("tool")
            if isinstance(tool, dict) and isinstance(tool.get("s0ma"), dict):
                return folder
            return None
    except (OSError, ValueError):
        return None
    return None


# ---------------------------------------------------------------------------
# Which s0ma runs here (decision CD-4).
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Resolution:
    """The answer to "which s0ma runs here, and why".

    * *kind* - one of :data:`KIND_OVERRIDE`, :data:`KIND_PROJECT`,
      :data:`KIND_PINNED`, :data:`KIND_MANAGED`, :data:`KIND_NONE`.
    * *path* - the directory holding the s0ma programs, or ``None``.
    * *version* - the version, or ``None`` when it cannot be read without
      running anything.
    * *reason* - one plain sentence, printed as-is by ``status``.
    """

    kind: str
    path: Path | None
    version: str | None
    reason: str

    @property
    def found(self) -> bool:
        """Whether there is something to run."""
        return self.path is not None


def override_bin_dir(root: Path) -> Path | None:
    """Find the s0ma programs inside a directory the user named.

    ``S0MA_TOOLCHAIN`` is for contributors and for anyone running s0ma from
    source, so three shapes are accepted: a virtual environment, the directory
    of programs itself, and a checkout with a ``.venv`` in it.
    """
    direct = bin_dir_of(root)
    if direct is not None:
        return direct
    if find_program(root, MCP_PROGRAM) is not None:
        return root
    return bin_dir_of(project_venv(root))


def resolve_toolchain(
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
    project: Path | None = None,
) -> Resolution:
    """Decide which copy of s0ma runs here. Reads the disk; changes nothing.

    The order is decision CD-4 and first match wins:

    1. ``S0MA_TOOLCHAIN`` - someone said explicitly which copy to use.
    2. The project's own environment, when it has s0ma installed. Every project
       installed by the old installer keeps working, pinned exactly as it is.
    3. The version named in the project's ``.s0ma-version`` file.
    4. The newest version the launcher has installed.

    Two of those are deliberately *not* fall-throughs. An explicit
    ``S0MA_TOOLCHAIN`` that holds no s0ma is an answer of "none", not a reason
    to quietly run something else; and a project pinned to a version that is not
    installed is told so, rather than being moved to a version it did not ask
    for.
    """
    values = environ(env)
    base = s0ma_home(values) if home is None else home
    where = project_dir(values) if project is None else project

    override = values.get(ENV_TOOLCHAIN, "").strip()
    if override:
        root = Path(override).expanduser()
        found = override_bin_dir(root)
        if found is None:
            return Resolution(
                kind=KIND_NONE,
                path=None,
                version=None,
                reason=(
                    f"S0MA_TOOLCHAIN points at {fwd(root)}, but there is no s0ma "
                    "program there."
                ),
            )
        return Resolution(
            kind=KIND_OVERRIDE,
            path=found,
            version=installed_version_of(found.parent),
            reason=(
                f"S0MA_TOOLCHAIN points at {fwd(root)}, so that copy of s0ma runs here."
            ),
        )

    own = bin_dir_of(project_venv(where))
    if own is not None:
        return Resolution(
            kind=KIND_PROJECT,
            path=own,
            version=installed_version_of(project_venv(where)),
            reason=(
                "This project has its own copy of s0ma installed, so that is what "
                "runs here."
            ),
        )

    pin = read_pin(where)
    if pin.present and pin.version is None:
        return Resolution(
            kind=KIND_NONE,
            path=None,
            version=None,
            reason=(
                f"This project has a {PIN_FILENAME} file, but it {pin.problem}, so "
                "s0ma cannot tell which version the project wants."
            ),
        )
    if pin.version is not None:
        root = managed_toolchain_dir(base, pin.version)
        found = bin_dir_of(root) if (root / COMPLETE_MARKER).exists() else None
        if found is None:
            return Resolution(
                kind=KIND_NONE,
                path=None,
                version=pin.version,
                reason=(
                    f"This project asks for s0ma {pin.version} in its {PIN_FILENAME} "
                    "file, and that version is not installed on this machine."
                ),
            )
        return Resolution(
            kind=KIND_PINNED,
            path=found,
            version=pin.version,
            reason=(
                f"This project is pinned to s0ma {pin.version} by its {PIN_FILENAME} "
                "file, so that is what runs here."
            ),
        )

    versions = installed_versions(base)
    if versions:
        newest = versions[-1]
        found = bin_dir_of(managed_toolchain_dir(base, newest))
        if found is not None:
            return Resolution(
                kind=KIND_MANAGED,
                path=found,
                version=newest,
                reason=(
                    f"s0ma {newest} is the newest version installed on this machine, "
                    "and nothing in this project asks for a different one."
                ),
            )

    return Resolution(
        kind=KIND_NONE,
        path=None,
        version=None,
        reason="s0ma is not installed on this machine yet.",
    )


def version_words(resolution: Resolution) -> str:
    """Name the resolved s0ma in a sentence, with or without a version number.

    A version the launcher installed always has one. A copy that belongs to a
    project, or to a contributor's own checkout, often does not - reading it
    would mean running something, and neither ``status`` nor ``serve`` will do
    that just to print a line - so those are named for what they are instead.
    """
    if resolution.version:
        return f"s0ma {resolution.version}"
    if resolution.kind == KIND_PROJECT:
        return "s0ma (the project's own copy)"
    if resolution.kind == KIND_OVERRIDE:
        return "s0ma (your own copy)"
    return "s0ma"


def next_step(
    resolution: Resolution,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
    project: Path | None = None,
    *,
    chat: bool = False,
) -> str:
    """One sentence saying what, if anything, the person should do now.

    *chat* asks for the words the setup helper gives outside the plugin, as in
    the chat of Claude Desktop: there is no plugin skill to run there and no
    ``s0ma-launch`` command, so those words name neither, and Claude is the
    one asked to install.
    """
    values = environ(env)
    base = s0ma_home(values) if home is None else home
    where = project_dir(values) if project is None else project

    if resolution.found:
        key, _ = license_key(values, base)
        if (
            not chat
            and key is None
            and resolution.kind == KIND_MANAGED
            and resolution.version is not None
            and is_newer(LAUNCHER_VERSION, resolution.version)
        ):
            return (
                f"Nothing urgent. s0ma {LAUNCHER_VERSION} came with the s0ma plugin; "
                f"run `{PROG} update` to move to it now."
            )
        return "Nothing - s0ma is ready."

    if values.get(ENV_TOOLCHAIN, "").strip():
        return (
            "Point S0MA_TOOLCHAIN at a directory that contains s0ma, or unset it to "
            "let s0ma look after its own copy."
        )
    pin = read_pin(where)
    if pin.present and pin.version is None:
        return f"Fix or delete {fwd(where / PIN_FILENAME)}, then try again."
    if pin.version is not None:
        if chat:
            return (
                f"Ask Claude to install s0ma {pin.version}, the version this "
                "project asks for."
            )
        return (
            f"Run `{PROG} install --version {pin.version}` to get the version this "
            "project asks for."
        )
    if chat:
        return "Ask Claude to install s0ma."
    return f"Run {START_SKILL} in Claude, or `{PROG} install` in a terminal."


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------


def status_report(
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
    project: Path | None = None,
    *,
    chat: bool = False,
) -> dict[str, Any]:
    """Gather everything ``status`` knows. Never touches the network.

    *chat* is :func:`next_step`'s, for the setup helper outside the plugin.
    """
    values = environ(env)
    base = s0ma_home(values) if home is None else home
    where = project_dir(values) if project is None else project

    config = load_config(base)
    state = load_state(base)
    resolution = resolve_toolchain(values, base, where)
    pin = read_pin(where)
    key, key_source = license_key(values, base)
    uv = find_uv(values)
    plugin_data = values.get(ENV_PLUGIN_DATA, "").strip()
    override = values.get(ENV_TOOLCHAIN, "").strip()

    report: dict[str, Any] = {
        "schema": STATUS_SCHEMA,
        "home": fwd(base),
        "project": fwd(where),
        "pin": {
            "present": pin.present,
            "version": pin.version,
            "problem": pin.problem,
        },
        "resolved": {
            "kind": resolution.kind,
            "path": fwd(resolution.path) if resolution.path else None,
            "version": resolution.version,
            "named": version_words(resolution),
            "reason": resolution.reason,
        },
        "installed": installed_versions(base),
        "install_route": INSTALL_ROUTE_CONTROL_PLANE if key else INSTALL_ROUTE_INDEX,
        "launcher_version": LAUNCHER_VERSION,
        "update": update_mode(values, config),
        "uv": fwd(uv) if uv else None,
        "toolchain_override": fwd(Path(override)) if override else None,
        "plugin_data": fwd(Path(plugin_data)) if plugin_data else None,
        "latest_seen": state.get("latest_seen"),
        "pending": state.get("pending"),
        "last_check": state.get("last_check"),
        "last_error": state.get("last_error"),
        "next_step": next_step(resolution, values, base, where, chat=chat),
        "removal_pending": removal_pending(base),
    }
    if key:
        # Most machines have no key, and a field about one only puzzles them,
        # so the key's three fields are there only when a key is.
        report.update(
            {
                "license_key": {
                    "present": True,
                    "last4": key_last4(key),
                    "source": key_source,
                },
                "entitlement": state.get("entitlement", "unknown"),
                "cp_host": cp_host(values, config),
            }
        )
    return report


def status_lines(report: Mapping[str, Any], *, chat: bool = False) -> list[str]:
    """Render *report* as at most twelve lines for a person to read.

    *chat* is :func:`next_step`'s: the updates line then leaves out the
    ``s0ma-launch`` command, which the setup helper outside the plugin cannot
    offer.
    """
    resolved = report["resolved"]
    if resolved["path"]:
        runs = f"{resolved['named']}, from {resolved['path']}"
    else:
        runs = "nothing yet"

    pin = report["pin"]
    if pin["version"]:
        pinned = f"pinned to {pin['version']}"
    elif pin["present"]:
        pinned = f"has a {PIN_FILENAME} file that {pin['problem']}"
    else:
        pinned = "not pinned"

    installed = ", ".join(report["installed"]) if report["installed"] else "none yet"

    # A report from a machine with no key has no `license_key` field at all.
    key = report.get("license_key") or {}
    if key.get("present"):
        shown = "s0ma_..." + (key.get("last4") or "")
        if key.get("source") == "environment":
            where_from = (
                "from S0MA_LICENSE_KEY, which the Desktop extension's settings set"
            )
        else:
            where_from = "saved on this machine"
        key_line = f"present ({shown}), {where_from}"
    else:
        # Most machines have no key, and a line about one only puzzles them.
        key_line = None

    keyless = report.get("install_route") == INSTALL_ROUTE_INDEX
    if keyless:
        # With no key nothing is fetched on its own, under any setting: the
        # person is told, and a person's `update` installs it.
        told = "you are told when the plugin brings a newer s0ma"
        if not chat:
            told += f", and `{PROG} update` installs it"
        updates = {
            "auto": "automatic notice - " + told,
            "notify": told,
            "off": (
                "off - s0ma never updates itself, and never says when the plugin "
                "brings a newer s0ma"
            ),
        }[report["update"]]
        source = (
            f"the package index (this launcher brings "
            f"{report.get('launcher_version') or LAUNCHER_VERSION})"
        )
    else:
        updates = {
            "auto": "automatic - a newer s0ma is fetched quietly and used next time",
            "notify": "you are told when a newer s0ma is available",
            "off": "off - s0ma never updates itself",
        }[report["update"]]
        source = "the s0ma control plane, with the license key"

    lines = [
        f"Runs here:    {runs}",
        f"Why:          {resolved['reason']}",
        f"Project:      {report['project']} ({pinned})",
        f"Installed:    {installed}",
    ]
    if key_line is not None:
        lines.append(f"License key:  {key_line}")
    lines.append(f"Fetched from: {source}")
    if key_line is not None:
        lines.append(
            "Subscription: "
            + ENTITLEMENT_WORDS.get(report.get("entitlement", "unknown"), "not checked yet")
        )
    lines += [
        f"Updates:      {updates}",
        f"uv:           {report['uv'] or 'not found on this machine'}",
        f"Next step:    {report['next_step']}",
    ]
    if report.get("removal_pending"):
        lines.insert(-1, f"Removal:      {REMOVAL_PENDING_WORDS}")
    return lines


def cmd_status(args: argparse.Namespace) -> int:
    """Say what is installed, what would run here, and why. No network."""
    report = status_report()
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return EXIT_OK
    for line in status_lines(report):
        print(line)
    return EXIT_OK


# ---------------------------------------------------------------------------
# Handing control to the toolchain.
# ---------------------------------------------------------------------------


def _forwarding_handlers() -> tuple[int, ...]:
    """The signals worth passing on to the child, on whichever platform."""
    names = ("SIGINT", "SIGTERM", "SIGBREAK", "SIGHUP")
    found = []
    for name in names:
        number = getattr(signal, name, None)
        if number is not None:
            found.append(int(number))
    return tuple(found)


def _spawn_and_wait(
    argv: Sequence[str],
    env: Mapping[str, str],
    *,
    spawn: Callable[..., Any],
    set_handler: Callable[[int, Any], Any],
) -> int:
    """Start *argv*, pass signals on to it, and return its exit code.

    This is the Windows path, and the path any POSIX machine falls back to when
    replacing the process is refused. Standard input, output and error are
    inherited, so the MCP conversation runs straight through this process
    without being copied.
    """
    process = spawn(list(argv), env=dict(env))

    def forward(signum: int, _frame: Any = None) -> None:
        try:
            process.send_signal(signum)
        except (ValueError, OSError, AttributeError):
            # Windows only accepts a few signals through send_signal; asking it
            # to stop is better than doing nothing.
            try:
                process.terminate()
            except (OSError, AttributeError):
                pass

    previous: list[tuple[int, Any]] = []
    for signum in _forwarding_handlers():
        try:
            previous.append((signum, set_handler(signum, forward)))
        except (ValueError, OSError, RuntimeError):
            # Not the main thread, or a signal this platform will not let us
            # take. Neither is a reason to refuse to start s0ma.
            continue
    try:
        while True:
            try:
                return int(process.wait())
            except KeyboardInterrupt:
                forward(getattr(signal, "SIGINT", 2))
    finally:
        for signum, handler in previous:
            try:
                set_handler(signum, handler)
            except (ValueError, OSError, RuntimeError):
                pass


def hand_off(
    argv: Sequence[str],
    env: Mapping[str, str] | None = None,
    *,
    replace: bool | None = None,
    execv: Callable[[str, Sequence[str], Mapping[str, str]], None] | None = None,
    spawn: Callable[..., Any] | None = None,
    set_handler: Callable[[int, Any], Any] | None = None,
) -> int:
    """Give the rest of this run to *argv* and return the exit code it ends with.

    On POSIX this process is *replaced*, so there is no extra process sitting
    between Claude and s0ma and no second set of pipes to get wrong. Windows has
    no such call that keeps the process identity, so there the child is started
    and waited on, with signals passed through to it (:func:`_spawn_and_wait`).

    Both branches are here, and both are tested on every platform: the
    behaviour the machine will not perform natively is exercised with a stand-in
    for the call it would make.
    """
    environment = dict(environ(env))
    use_exec = (not is_windows()) if replace is None else replace
    executable = str(argv[0])
    if use_exec:
        do_exec = execv if execv is not None else os.execve
        try:
            do_exec(executable, [str(part) for part in argv], environment)
        except OSError:
            # The kernel refused to replace this process. Starting a child is a
            # worse shape but a working one.
            pass
        else:
            # os.execve does not return. A stand-in used in a test might.
            return EXIT_OK
    return _spawn_and_wait(
        argv,
        environment,
        spawn=spawn if spawn is not None else subprocess.Popen,
        set_handler=set_handler if set_handler is not None else signal.signal,
    )


def toolchain_program(resolution: Resolution, name: str) -> Path | None:
    """Return the path to one program inside the resolved toolchain."""
    if resolution.path is None:
        return None
    return find_program(resolution.path, name)


# ---------------------------------------------------------------------------
# serve
# ---------------------------------------------------------------------------


def cmd_serve(args: argparse.Namespace) -> int:
    """Start the s0ma MCP server. This is what the plugin and the extension run.

    Nothing here installs anything on its own: an MCP server has thirty seconds
    to answer its first message, and a cold install of s0ma can take longer than
    that (plan section 4.4). When there is nothing to run, the built-in stub
    server answers in the session instead, so Claude can explain the situation
    to the person, and install s0ma through the stub's install tool once the
    person has said yes, rather than showing them a server that would not start.
    """
    del args
    # A removal the person asked for, left unfinished because a file was in
    # use, is finished here, before anything is started from that folder.
    finish_pending_removal()
    resolution = resolve_toolchain()
    program = toolchain_program(resolution, MCP_PROGRAM)
    if program is None:
        return _serve_without_toolchain(resolution)
    # Decision CD-3: start what is installed now, and - only for a copy the
    # launcher looks after, only when updates are on, only when there is a key,
    # and only once a day - leave a process behind to fetch a newer one for the
    # next session. It is started BEFORE the hand-off because on POSIX the
    # hand-off replaces this process and nothing after it ever runs.
    maybe_start_background_update(resolution)
    return hand_off([str(program)])


def _serve_without_toolchain(resolution: Resolution) -> int:
    """What ``serve`` does when there is no s0ma to start: speak MCP itself.

    The reason and the next step are said once on stderr, so that anyone reading
    the host's server log sees plainly what happened. Then the built-in stub
    server (:func:`serve_stub`) takes the conversation: it completes the
    handshake at once and tells Claude, in the session, that s0ma is not
    installed yet and how it gets installed.

    Nothing is installed and nothing is fetched on this path until Claude calls
    the stub's install tool - see :func:`cmd_serve` for why - and the run ends
    with :data:`EXIT_OK` when the host closes the conversation.
    """
    say(resolution.reason)
    say(next_step(resolution, chat=not started_by_plugin()))
    return serve_stub(
        sys.stdin,
        sys.stdout,
        resolution=resolution,
        forward_signals=not is_windows(),
    )


# ---------------------------------------------------------------------------
# The built-in stub server: what answers when there is no s0ma to start.
#
# This is section 4.4's second case. An MCP server has about thirty seconds to
# answer its first message and a cold install of s0ma takes longer, so `serve`
# never installs on its own. Instead the launcher becomes the server: it answers
# the handshake at once, says in its `instructions` what is missing, and offers
# two tools - a read-only one that repeats those facts, and one that installs
# s0ma once the person has said yes. Claude Desktop's chat has no skills and no
# terminal, so that second tool is the only way s0ma can arrive there.
#
# When s0ma has arrived, the stub hands the same session over to the real
# server (the hand-over part below), so nobody has to restart anything.
#
# Until the install tool is called it installs nothing, opens no socket,
# contacts nobody, and it never says more about a license key than `status`
# does: whether there is one, and its last four characters.
# ---------------------------------------------------------------------------


#: The protocol revisions this stub speaks, newest first. This is exactly the
#: set the MCP Python SDK (1.27.2) supports, which is what the real ``s0ma-lang-mcp``
#: server speaks, so a host that can talk to one can talk to the other.
STUB_PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")

#: What an `initialize` that asks for something unknown is answered with.
STUB_LATEST_PROTOCOL_VERSION = STUB_PROTOCOL_VERSIONS[0]

#: How the stub introduces itself. The name matches the real server's, because
#: to the host this *is* the s0ma server; the version says plainly that it is
#: not the real one.
STUB_SERVER_NAME = "s0ma"
STUB_SERVER_TITLE = "s0ma (setup needed)"
STUB_SERVER_VERSION = "0.0.0-setup-stub"

#: The stub's read-only tool: what is installed, what would run, and why.
STUB_TOOL_NAME = "s0ma_setup_status"
STUB_TOOL_TITLE = "s0ma setup status"
STUB_TOOL_DESCRIPTION = (
    "Report whether s0ma is installed on this machine, which copy of s0ma would "
    "run in this project and why, and the one thing to do next. Reads a few "
    "files and changes nothing."
)

#: The stub's install tool, for a host that has no other way to install s0ma:
#: Claude Desktop's chat has no skills and no terminal.
STUB_INSTALL_TOOL_NAME = "s0ma_install"
STUB_INSTALL_TOOL_TITLE = "Install s0ma"
STUB_INSTALL_TOOL_DESCRIPTION = (
    "Install s0ma on this machine, in s0ma's own folder in the home directory. "
    "Nothing in any project changes. A first install can take a minute or "
    "two. Ask the person before calling it."
)

#: How long one call to the install tool waits for the install to end before it
#: answers that it is still going. Kept under the sixty seconds a host gives one
#: request; the install carries on in the background either way. Read when a
#: call is made, so a test can shorten it.
STUB_INSTALL_WAIT_SECONDS = 45.0

#: How many of the install's progress lines are kept for the tools to quote.
STUB_PROGRESS_KEPT = 5

#: How long the real server has to answer the hand-over's ``initialize``. Read
#: when a hand-over is made, so a test can shorten it.
STUB_HANDOVER_TIMEOUT_SECONDS = 20.0

#: How long the real server has to stop once the host has closed the session,
#: and again after it has been asked to terminate.
STUB_CHILD_STOP_SECONDS = 5.0

#: The id of the one request the stub itself sends: ``initialize``, to the real
#: server, during the hand-over.
STUB_HANDOVER_REQUEST_ID = "s0ma-launch-handover"

#: The lists the real ``s0ma-lang-mcp`` server offers besides tools: it
#: registers prompts and resources (``create_server`` in ``s0ma_mcp``). A host
#: only asks for a list the server declared in its handshake, and that
#: handshake happened with the stub, so the stub declares these too - empty
#: until the hand-over, and announced as changed after it.
STUB_HANDED_OVER_LISTS = ("prompts", "resources")

#: How the stub ends what it tells Claude outside the plugin, in place of the
#: plugin's start skill, which only the plugin brings. The Desktop extension
#: and the plugin are two ways in, and the person may be in the wrong one.
STUB_PLUGIN_WORDS = (
    "In Claude Code and in the Code mode of the Claude Desktop app, s0ma works "
    "through its plugin, which brings its commands and a guided start. If the "
    "person is there, tell them to add the s0ma plugin and start a new session. "
    "Do not register the server by hand."
)

#: What the person does when s0ma's tools could not come to this session.
STUB_RESTART_WORDS = (
    "start a new session, or in Claude Desktop turn the s0ma extension off and on"
)

#: Where a session stands with the hand-over to the real server.
HANDOVER_PENDING = "pending"
HANDOVER_DONE = "done"
HANDOVER_FAILED = "failed"

#: JSON-RPC 2.0 framing and the error codes that specification reserves.
JSONRPC_VERSION = "2.0"
JSONRPC_PARSE_ERROR = -32700
JSONRPC_INVALID_REQUEST = -32600
JSONRPC_METHOD_NOT_FOUND = -32601
JSONRPC_INVALID_PARAMS = -32602

#: How much of the client's own wording is quoted back in an error message.
_QUOTE_LIMIT = 60


def say_quietly(message: str) -> None:
    """:func:`say`, for a background thread: a stderr that is gone is not a failure.

    The install thread and the pump outlive the host's interest. When the host
    has closed this process's stderr, ``print`` raises, and an install that
    stopped there would be left half done for nothing.
    """
    try:
        say(message)
    except (OSError, ValueError):
        pass


class StubInstall:
    """One attempt at installing s0ma from the stub, and what came of it.

    *done* is set when the attempt has ended, one way or another. Then one of
    *version*, *failure* and *elsewhere* says how: installed, refused, or left
    to another window that was already installing. *progress* keeps the last
    few lines the install said, for the tools to quote.
    """

    def __init__(self) -> None:
        self.done = threading.Event()
        self.version: str | None = None
        self.failure: LauncherError | None = None
        self.elsewhere = False
        self.progress: deque[str] = deque(maxlen=STUB_PROGRESS_KEPT)
        self._lock = threading.Lock()

    def note(self, message: str) -> None:
        """Say one progress line on stderr, and keep it for the tools."""
        say_quietly(message)
        lines = [line.strip() for line in message.splitlines() if line.strip()]
        if not lines:
            return
        with self._lock:
            self.progress.append(lines[-1])

    def last_step(self) -> str | None:
        """The most recent progress line, or ``None`` before the first one."""
        with self._lock:
            return self.progress[-1] if self.progress else None

    @property
    def running(self) -> bool:
        """Whether the attempt has not ended yet."""
        return not self.done.is_set()


class StubState:
    """What one stub session learns as it goes, shared between its threads.

    *lock* guards everything here except the output; *output_lock* is held for
    every write to the host, so a line the stub writes and a line the real
    server writes never interleave; *handover_lock* lets one hand-over run at a
    time. *output* is the host's stream, and is ``None`` when the stub is used
    without a session (a test calling one function), which also means there is
    nothing to hand over. *real_instructions* is what the real server said
    about itself at the hand-over, and *introduced* whether a tool result has
    passed that on yet.
    """

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.output_lock = threading.Lock()
        self.handover_lock = threading.Lock()
        self.output: Any = None
        self.initialize_params: dict[str, Any] | None = None
        self.protocol_version: str | None = None
        self.install: StubInstall | None = None
        self.handover = HANDOVER_PENDING
        self.child: Any = None
        self.pump: threading.Thread | None = None
        self.closing = False
        self.real_instructions: str | None = None
        self.introduced = False


@dataclass
class StubContext:
    """What the stub needs to answer, gathered once when the session starts.

    *resolution* is why there is nothing to run, and is what the ``instructions``
    are built from. *env*, *home* and *project* are the same three arguments
    :func:`status_report` takes, so a test can point the stub at a throwaway
    state directory without touching the machine's real one. *spawn* starts the
    real server at the hand-over (``subprocess.Popen`` unless a test stands in),
    and *exit_process* ends this process when the real server ends by itself
    (:func:`_end_process` unless a test stands in). *state* is what the session
    learns as it goes.
    """

    resolution: Resolution
    env: Mapping[str, str] | None = None
    home: Path | None = None
    project: Path | None = None
    spawn: Callable[..., Any] | None = None
    exit_process: Callable[[int], None] | None = None
    state: StubState = field(default_factory=StubState)


def stub_in_chat(context: StubContext) -> bool:
    """Whether this stub runs outside the plugin, as in Claude Desktop's chat.

    Its words then name no plugin skill and no ``s0ma-launch`` command, since
    neither is there (the *chat* of :func:`next_step`).
    """
    return not started_by_plugin(context.env)


def _quote(text: str, limit: int = _QUOTE_LIMIT) -> str:
    """Shorten something the client said before quoting it back at them."""
    if len(text) <= limit:
        return text
    return text[:limit] + "..."


def negotiate_protocol_version(requested: object) -> str:
    """Choose the protocol revision to answer an ``initialize`` with.

    The rule is the specification's: if the server supports the version the
    client asked for it must answer with that same version, and otherwise with
    another version it supports - which should be the newest one it has.
    """
    if isinstance(requested, str) and requested in STUB_PROTOCOL_VERSIONS:
        return requested
    return STUB_LATEST_PROTOCOL_VERSION


def stub_instructions(
    resolution: Resolution, env: Mapping[str, str] | None = None
) -> str:
    """What Claude reads before anything else in the session.

    Tool search is on by default in Claude Code, so the tools themselves are not
    in the model's context at the start - this field is (plan section 1.2, fact
    10). It therefore has to carry the whole situation on its own: what is
    missing, in the launcher's own words, that installing needs the person's
    yes, which tool does it, and what happens after.

    Under the plugin it ends with the plugin's start skill. Anywhere else, the
    chat of Claude Desktop above all, no skill exists, so it ends instead with
    where the plugin is needed (:data:`STUB_PLUGIN_WORDS`). *env* is read for
    which of the two this is (:func:`started_by_plugin`).
    """
    reason = resolution.reason.strip()
    if reason.endswith("."):
        reason = reason[:-1]
    situation = (
        f"{reason}, so none of s0ma's own tools are available in this session "
        "yet. When the person wants s0ma, ask them whether to install it, and on "
        f"a yes call {STUB_INSTALL_TOOL_NAME}: it goes "
        "into s0ma's own folder in their home directory, nothing in their "
        "projects changes, and it can take a minute or two. s0ma's own tools "
        "then appear in this session; if they do not, starting a new session "
        "brings them."
    )
    if started_by_plugin(env):
        return (
            f"{situation} Where skills are available, the {START_SKILL} skill does "
            "the same install and carries on to build something."
        )
    return f"{situation} {STUB_PLUGIN_WORDS}"


def stub_server_info() -> dict[str, Any]:
    """How the stub names itself in the handshake."""
    return {
        "name": STUB_SERVER_NAME,
        "title": STUB_SERVER_TITLE,
        "version": STUB_SERVER_VERSION,
    }


def stub_tool() -> dict[str, Any]:
    """The stub's read-only tool.

    The hints say what they mean: it reads and reports, it destroys nothing,
    asking twice gives the same answer, and it talks to nothing outside this
    machine. Anthropic's plugin directory requires a title and a read-only or
    destructive hint on every tool, and this is the shape that satisfies it.
    ``annotations.title`` is the older spelling of the same thing and is carried
    too, for hosts that read that one.
    """
    return {
        "name": STUB_TOOL_NAME,
        "title": STUB_TOOL_TITLE,
        "description": STUB_TOOL_DESCRIPTION,
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": {
            "title": STUB_TOOL_TITLE,
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    }


def stub_install_tool() -> dict[str, Any]:
    """The stub's install tool.

    It writes (into s0ma's own folder, never a project), it destroys nothing,
    calling it again once s0ma is there changes nothing more, and it reaches
    outside this machine: uv fetches s0ma from a package index, or the launcher
    from the control plane when there is a key.
    """
    return {
        "name": STUB_INSTALL_TOOL_NAME,
        "title": STUB_INSTALL_TOOL_TITLE,
        "description": STUB_INSTALL_TOOL_DESCRIPTION,
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": {
            "title": STUB_INSTALL_TOOL_TITLE,
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    }


def stub_tools() -> list[dict[str, Any]]:
    """Every tool the stub offers, in the order ``tools/list`` gives them."""
    return [stub_tool(), stub_install_tool()]


def stub_installed_text(named: str, handed_over: bool, *, already: bool = False) -> str:
    """Say that s0ma is here, and whether its own tools came to this session."""
    if already:
        lead = f"{named} is already installed on this machine, so there was nothing to install."
    else:
        lead = f"{named} is installed."
    if handed_over:
        # A host that does not refresh its list on the notice still shows the
        # setup helper's two tools, so the person is told what to do then.
        return (
            lead + " Its own tools are now available in this session. If they are "
            f"not listed yet, {STUB_RESTART_WORDS}."
        )
    return lead + f" Its own tools arrive when this server restarts: {STUB_RESTART_WORDS}."


def stub_not_used_here_text(version: str, resolution: Resolution, after: str) -> str:
    """Say that s0ma was installed but is not what runs here, why, and what now."""
    return (
        f"s0ma {version} is installed, but it is not what runs here. "
        f"{resolution.reason} {after}"
    )


def stub_cannot_help_text(resolution: Resolution, after: str) -> str:
    """Say why installing would not change what runs here, and what would."""
    return (
        f"{resolution.reason} Installing s0ma would not change that, so nothing "
        f"was installed. {after}"
    )


#: The line that introduces the real server's own instructions in a tool result.
STUB_INTRODUCTION_LEAD = "The s0ma server introduces itself this way:"


def stub_introduction(context: StubContext, *, always: bool) -> str | None:
    """The real server's own instructions, for a tool result to carry.

    The host read the stub's instructions at the start of the session, so the
    real server's never reached Claude. They are passed on once, with the first
    tool result after the hand-over, and *always* with the status tool's.
    """
    state = context.state
    with state.lock:
        text = state.real_instructions
        if not text or (state.introduced and not always):
            return None
        state.introduced = True
    return f"{STUB_INTRODUCTION_LEAD}\n{text}"


def _with_introduction(text: str, context: StubContext, *, always: bool = False) -> str:
    """*text*, followed by the real server's introduction when it is due."""
    introduction = stub_introduction(context, always=always)
    return text if introduction is None else f"{text}\n\n{introduction}"


def _installing_cannot_help(context: StubContext, resolution: Resolution) -> bool:
    """Whether no install could change what runs here.

    ``S0MA_TOOLCHAIN`` naming a folder with no s0ma in it, and a
    ``.s0ma-version`` file that holds no version, both decide the answer
    whatever is installed.
    """
    values = environ(context.env)
    if values.get(ENV_TOOLCHAIN, "").strip():
        return True
    where = project_dir(values) if context.project is None else context.project
    pin = read_pin(where)
    return pin.present and pin.version is None


def stub_still_installing_text(attempt: StubInstall) -> str:
    """Say that the install is still going, with the last thing it said."""
    last = attempt.last_step()
    step = f"The last step was: {last}" if last else "It has only just started."
    return "\n".join(
        [
            f"s0ma is still installing. {step}",
            "A first install can take a few minutes. Call "
            f"{STUB_TOOL_NAME} in a little while to see how it is going; when it "
            "has finished, s0ma's own tools come to this session.",
        ]
    )


def stub_elsewhere_text() -> str:
    """Say that another window was installing, so this one left it alone."""
    return (
        "Another window on this machine is installing s0ma right now, so this one "
        "left it to finish. A first install can take a few minutes. Call "
        f"{STUB_TOOL_NAME} in a little while; once s0ma is there, its own tools "
        "come to this session."
    )


def stub_failed_text(failure: LauncherError) -> str:
    """Say that the install did not work, what went wrong, and what is next."""
    return "\n".join(
        [
            failure.message,
            "",
            "Nothing that worked before has changed. Calling "
            f"{STUB_INSTALL_TOOL_NAME} again tries again.",
        ]
    )


def stub_install_lead(attempt: StubInstall | None) -> str | None:
    """What the status tool says first about an install from this session."""
    if attempt is None:
        return None
    if attempt.running:
        return stub_still_installing_text(attempt)
    if attempt.failure is not None:
        return "The last try to install s0ma did not work.\n" + stub_failed_text(
            attempt.failure
        )
    if attempt.elsewhere:
        return (
            "Another window on this machine was installing s0ma when this session "
            "asked, so this one left it to finish. What can be seen now is below."
        )
    if attempt.version is not None:
        return f"s0ma {attempt.version} was installed in this session."
    return None


def stub_status_text(
    report: Mapping[str, Any],
    *,
    install_lead: str | None = None,
    handed_over: bool = False,
    chat: bool = False,
) -> str:
    """The status tool's answer: the same facts ``status`` prints, plus what now.

    The report is taken fresh on every call, so a person who installs s0ma in
    the middle of a session and then asks again is told that s0ma has arrived.
    *install_lead* is what an install started from this session has to say,
    and goes first; *handed_over* is whether s0ma's own tools have come to this
    session; *chat* is :func:`status_lines`'s, and the report should have been
    taken with the same.
    """
    if handed_over:
        lead = stub_installed_text(str(report["resolved"]["named"]), True)
    elif report["resolved"]["path"]:
        lead = (
            "s0ma is installed on this machine now, but this session is still "
            f"running the setup helper. To get the real s0ma, {STUB_RESTART_WORDS}."
        )
    else:
        lead = (
            "s0ma is not running in this session. This is its setup helper "
            "answering in its place, and here is everything it can see. "
            f"{STUB_INSTALL_TOOL_NAME} installs s0ma here once the person says yes."
        )
    parts = [install_lead, ""] if install_lead else []
    return "\n".join([*parts, lead, "", *status_lines(report, chat=chat)])


def stub_text_result(text: str, *, is_error: bool = False) -> dict[str, Any]:
    """Wrap *text* as a tool result: one text block, and whether it went wrong."""
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def jsonrpc_result(message_id: Any, result: Mapping[str, Any]) -> dict[str, Any]:
    """A JSON-RPC answer carrying *result*."""
    return {"jsonrpc": JSONRPC_VERSION, "id": message_id, "result": dict(result)}


def jsonrpc_error(message_id: Any, code: int, message: str) -> dict[str, Any]:
    """A JSON-RPC answer carrying a failure.

    *message_id* is ``None`` when the line was too broken to find one in, which
    is what the JSON-RPC specification asks for.
    """
    return {
        "jsonrpc": JSONRPC_VERSION,
        "id": message_id,
        "error": {"code": code, "message": message},
    }


def jsonrpc_notification(method: str) -> dict[str, Any]:
    """A JSON-RPC notification with no params: nobody answers it."""
    return {"jsonrpc": JSONRPC_VERSION, "method": method}


def stub_initialize_result(
    params: Mapping[str, Any],
    resolution: Resolution,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Answer ``initialize``: the agreed version, what we offer, and who we are.

    *env* is :func:`stub_instructions`'s.
    """
    # Tools, and the lists the real server also offers, each with listChanged:
    # once s0ma is installed the stub hands this session to the real server
    # and says that every list has changed, and a host only listens for that
    # on a capability declared here. Nothing the real server lacks is declared
    # - no logging, no completions - because a capability this server does not
    # declare is one Claude will not ask for.
    capabilities: dict[str, Any] = {"tools": {"listChanged": True}}
    for name in STUB_HANDED_OVER_LISTS:
        capabilities[name] = {"listChanged": True}
    return {
        "protocolVersion": negotiate_protocol_version(params.get("protocolVersion")),
        "capabilities": capabilities,
        "serverInfo": stub_server_info(),
        "instructions": stub_instructions(resolution, env),
    }


def _stub_home(context: StubContext) -> Path:
    """The state directory the stub works in."""
    return s0ma_home(environ(context.env)) if context.home is None else context.home


def _run_stub_install(context: StubContext, attempt: StubInstall, wanted: str | None) -> None:
    """The install thread: install s0ma the way ``install`` does, then hand over.

    It takes the update lock exactly as :func:`cmd_install` does, and with no
    lock to be had - another window is installing - it leaves that one to
    finish. A failure is written down for ``status``, as ``install`` does.
    Every line of progress goes to stderr and into *attempt*, never to stdout.
    """
    home = _stub_home(context)
    values = environ(context.env)
    try:
        with UpdateLock(home) as taken:
            if not taken:
                attempt.elsewhere = True
                attempt.note(
                    "s0ma is already installing itself in another window, so this "
                    "one left it to finish."
                )
            else:
                attempt.version = install_version(
                    home, env=values, version=wanted, progress=attempt.note
                )
    except LauncherError as failure:
        record_failure(home, failure)
        attempt.failure = failure
        say_quietly(failure.message)
    except Exception as failure:  # noqa: BLE001 - a thread must always end its attempt
        attempt.failure = LauncherError(
            EXIT_NOT_INSTALLED,
            f"s0ma could not be installed ({_reason_of(failure)}). Nothing has "
            "been installed, and anything already installed keeps working.",
        )
        record_failure(home, attempt.failure)
        say_quietly(attempt.failure.message)
    finally:
        attempt.done.set()
    if attempt.version is not None:
        say_quietly(f"s0ma {attempt.version} is installed.")
        # So the real tools come even if Claude never calls again.
        stub_hand_over(context)


def stub_start_install(context: StubContext) -> StubInstall:
    """Start one install in the background, or return the one already running.

    The version asked for is the one a project's ``.s0ma-version`` names when
    that pin is why nothing runs here, and otherwise the launcher's own choice.
    The thread is not a daemon: an install that has begun is left to finish,
    and to release the lock, even if the host closes the session meanwhile.
    """
    state = context.state
    with state.lock:
        attempt = state.install
        if attempt is not None and attempt.running:
            return attempt
        attempt = StubInstall()
        state.install = attempt
    now = resolve_toolchain(context.env, context.home, context.project)
    wanted = now.version if now.kind == KIND_NONE else None
    thread = threading.Thread(
        target=_run_stub_install,
        args=(context, attempt, wanted),
        name="s0ma-launch-install",
        daemon=False,
    )
    thread.start()
    return attempt


def stub_install_result(context: StubContext) -> dict[str, Any]:
    """Answer a call to the install tool.

    s0ma that is here already is not installed again: the stub goes straight
    to the hand-over. Where no install could change what runs here, nothing is
    installed and the answer says what would help. Otherwise one install runs
    (a second call while it runs starts nothing new), and the call waits up to
    :data:`STUB_INSTALL_WAIT_SECONDS` for it before answering either way.
    """
    now = resolve_toolchain(context.env, context.home, context.project)
    if toolchain_program(now, MCP_PROGRAM) is not None:
        handed_over = stub_hand_over(context)
        text = stub_installed_text(version_words(now), handed_over, already=True)
        return stub_text_result(_with_introduction(text, context) if handed_over else text)
    if _installing_cannot_help(context, now):
        after = next_step(
            now, context.env, context.home, context.project, chat=stub_in_chat(context)
        )
        return stub_text_result(stub_cannot_help_text(now, after), is_error=True)
    attempt = stub_start_install(context)
    attempt.done.wait(STUB_INSTALL_WAIT_SECONDS)
    if attempt.running:
        return stub_text_result(stub_still_installing_text(attempt))
    if attempt.failure is not None:
        return stub_text_result(stub_failed_text(attempt.failure), is_error=True)
    if attempt.elsewhere or attempt.version is None:
        return stub_text_result(stub_elsewhere_text())
    handed_over = stub_hand_over(context)
    if handed_over:
        text = stub_installed_text(f"s0ma {attempt.version}", True)
        return stub_text_result(_with_introduction(text, context))
    after_install = resolve_toolchain(context.env, context.home, context.project)
    if toolchain_program(after_install, MCP_PROGRAM) is None:
        after = next_step(
            after_install,
            context.env,
            context.home,
            context.project,
            chat=stub_in_chat(context),
        )
        return stub_text_result(
            stub_not_used_here_text(attempt.version, after_install, after)
        )
    return stub_text_result(stub_installed_text(f"s0ma {attempt.version}", False))


def stub_status_result(context: StubContext) -> dict[str, Any]:
    """Answer a call to the status tool.

    An install from this session leads the answer. When s0ma is here now - the
    install finished, or someone installed it from a terminal - the stub tries
    the hand-over first, so the answer can say whether the tools have come.
    """
    with context.state.lock:
        attempt = context.state.install
    lead = stub_install_lead(attempt)
    chat = stub_in_chat(context)
    report = status_report(context.env, context.home, context.project, chat=chat)
    finished = attempt is not None and not attempt.running and attempt.version is not None
    handed_over = False
    if finished or report["resolved"]["path"]:
        handed_over = stub_hand_over(context)
    text = stub_status_text(
        report, install_lead=lead, handed_over=handed_over, chat=chat
    )
    if handed_over:
        text = _with_introduction(text, context, always=True)
    return stub_text_result(text)


def stub_call_tool(
    message_id: Any, params: Mapping[str, Any], context: StubContext
) -> dict[str, Any]:
    """Answer ``tools/call``.

    A call without a tool name is malformed, and gets the protocol's own answer
    for that. A call naming a tool that is not here gets a *result* that says so
    rather than a protocol error: the MCP Python SDK answers an unknown tool the
    same way, and a result reaches the model with its wording intact, which is
    the only way this server can do its job.
    """
    name = params.get("name")
    if not isinstance(name, str) or not name:
        return jsonrpc_error(
            message_id,
            JSONRPC_INVALID_PARAMS,
            "A tool call has to say which tool to call.",
        )
    if name == STUB_TOOL_NAME:
        return jsonrpc_result(message_id, stub_status_result(context))
    if name == STUB_INSTALL_TOOL_NAME:
        return jsonrpc_result(message_id, stub_install_result(context))
    missing = (
        f"There is no tool called `{_quote(name)}` in this session. s0ma is "
        "not installed yet, so the only tools here are "
        f"{STUB_INSTALL_TOOL_NAME}, which installs it once the person says "
        f"yes, and {STUB_TOOL_NAME}, which reports on it. Once s0ma is "
        "installed its own tools appear in this session, or else in a new "
        "one."
    )
    if stub_in_chat(context):
        ending = STUB_PLUGIN_WORDS
    else:
        ending = f"Where skills are available, {START_SKILL} installs it too."
    return jsonrpc_result(
        message_id, stub_text_result(f"{missing} {ending}", is_error=True)
    )


def stub_answer(message: object, context: StubContext) -> dict[str, Any] | None:
    """Work out what to send back for one parsed message, or ``None`` for silence.

    Silence is the right answer to three things: a notification (the protocol
    forbids answering one), a response to a request this server never sent, and
    a blank line. Everything else gets either a result or a JSON-RPC error, and
    nothing raises.
    """
    if isinstance(message, list):
        # Batches were part of JSON-RPC and were removed from MCP in revision
        # 2025-06-18. Nothing this stub supports sends them.
        return jsonrpc_error(
            None,
            JSONRPC_INVALID_REQUEST,
            "This server takes one message per line, not a batch.",
        )
    if not isinstance(message, dict):
        return jsonrpc_error(
            None, JSONRPC_INVALID_REQUEST, "A message has to be a JSON object."
        )
    if "result" in message or "error" in message:
        return None
    is_request = "id" in message
    method = message.get("method")
    if not isinstance(method, str) or not method:
        if not is_request:
            return None
        return jsonrpc_error(
            None, JSONRPC_INVALID_REQUEST, "A request has to name a method."
        )
    if not is_request:
        return None

    message_id = message["id"]
    # The protocol forbids a null id on a request, and a boolean is an integer
    # in Python but not a number anyone means.
    if isinstance(message_id, bool) or not isinstance(message_id, (str, int)):
        return jsonrpc_error(
            None,
            JSONRPC_INVALID_REQUEST,
            "A request needs an id that is a string or a number.",
        )

    raw_params = message.get("params")
    if raw_params is None:
        params: dict[str, Any] = {}
    elif isinstance(raw_params, dict):
        params = raw_params
    else:
        return jsonrpc_error(
            message_id, JSONRPC_INVALID_PARAMS, "The params have to be a JSON object."
        )

    if method == "initialize":
        result = stub_initialize_result(params, context.resolution, context.env)
        # Kept for the hand-over, which opens the real server's session with
        # the host's own words and must agree on the same protocol revision.
        with context.state.lock:
            context.state.initialize_params = dict(params)
            context.state.protocol_version = str(result["protocolVersion"])
        return jsonrpc_result(message_id, result)
    if method == "ping":
        return jsonrpc_result(message_id, {})
    if method == "tools/list":
        return jsonrpc_result(message_id, {"tools": stub_tools()})
    if method == "tools/call":
        return stub_call_tool(message_id, params, context)
    if method == "prompts/list" and "prompts" in STUB_HANDED_OVER_LISTS:
        return jsonrpc_result(message_id, {"prompts": []})
    if method == "resources/list" and "resources" in STUB_HANDED_OVER_LISTS:
        return jsonrpc_result(message_id, {"resources": []})
    if method == "resources/templates/list" and "resources" in STUB_HANDED_OVER_LISTS:
        return jsonrpc_result(message_id, {"resourceTemplates": []})
    return jsonrpc_error(
        message_id,
        JSONRPC_METHOD_NOT_FOUND,
        f"This server cannot do `{_quote(method)}`. s0ma is not installed yet, so "
        "the setup helper is answering, and it only knows initialize, ping, "
        "tools/list, tools/call, prompts/list, resources/list and "
        "resources/templates/list.",
    )


def stub_answer_line(line: str, context: StubContext) -> dict[str, Any] | None:
    """Turn one line of input into the object to send back, or ``None``."""
    text = line.strip()
    if not text:
        return None
    try:
        message = json.loads(text)
    except ValueError:
        return jsonrpc_error(
            None, JSONRPC_PARSE_ERROR, "That line could not be read as JSON."
        )
    return stub_answer(message, context)


def _prepare_stream(stream: Any, *, newline: str | None = None) -> None:
    """Ask a text stream to speak UTF-8, when it is the kind that can be asked.

    Protocol messages must be UTF-8. A Windows console hands Python a stream in
    the machine's code page instead, which would mangle anything outside it, and
    would turn every ``\\n`` this server writes into ``\\r\\n``. Anything that
    cannot be reconfigured - a stream a test supplies, a stream a host has
    already wrapped - is left exactly as it is.
    """
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is None:
        return
    try:
        if newline is None:
            reconfigure(encoding="utf-8", errors="replace")
        else:
            reconfigure(encoding="utf-8", errors="replace", newline=newline)
    except (OSError, ValueError, TypeError):
        # A stream that has already been read from, or one that is not a text
        # wrapper at all. Speaking to it as it is beats refusing to speak.
        pass


def write_stub_message(stream: Any, message: Mapping[str, Any]) -> bool:
    """Write one protocol message and push it out; ``False`` when the pipe is gone.

    One JSON object, one line, terminated with ``\\n`` and flushed at once - a
    message that sits in a buffer is a message the host is still waiting for.
    ``ensure_ascii`` keeps every byte on the wire inside ASCII and, with the
    compact separators, guarantees there is no newline anywhere inside the
    object: the transport forbids one.
    """
    text = json.dumps(message, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    try:
        stream.write(text + "\n")
        stream.flush()
    except (BrokenPipeError, OSError, ValueError):
        return False
    return True


def stub_send(context: StubContext, message: Mapping[str, Any]) -> bool:
    """Write one message to the host under the session's output lock."""
    state = context.state
    with state.output_lock:
        if state.output is None:
            return False
        return write_stub_message(state.output, message)


def _send_line_to_host(context: StubContext, raw: bytes) -> bool:
    """Copy one line the real server wrote to the host, under the output lock.

    The line is passed on as it came, except that a Windows line ending becomes
    the one ``\\n`` the transport uses.
    """
    text = raw.decode("utf-8", errors="replace").rstrip("\r\n") + "\n"
    state = context.state
    with state.output_lock:
        if state.output is None:
            return False
        try:
            state.output.write(text)
            state.output.flush()
        except (BrokenPipeError, OSError, ValueError):
            return False
    return True


# ---------------------------------------------------------------------------
# Handing the session over to the real server.
#
# When s0ma arrives during a stub session, the stub starts the real `s0ma-mcp`
# as a child, opens the child's session with the host's own `initialize`, and
# from then on is a pass-through: every line from the host goes to the child
# unchanged, and every line from the child goes to the host unchanged. It then
# tells the host that its tools, prompts and resources have changed, and the
# host asks the real server for them. Nobody has to restart anything.
#
# One try per session. If the real server will not take the session - it does
# not answer in time, answers with an error, stops, or agrees on a different
# protocol revision than the stub did - it is stopped, the stub stays the stub,
# and the texts say that a new session brings s0ma's tools.
# ---------------------------------------------------------------------------


def _end_process(code: int) -> None:
    """End this whole process at once with *code*, from whichever thread.

    Used when the real server ends by itself after the hand-over: the session
    is over, as it is when :func:`_spawn_and_wait`'s child ends, and the host
    is told so by this process ending with the same code. ``sys.exit`` would
    only end the thread that calls it, so this flushes and uses ``os._exit``.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (OSError, ValueError):
            pass
    os._exit(code)


def _json_object_of(raw: bytes) -> dict[str, Any] | None:
    """Parse one line from the real server, or ``None`` when it is not an object."""
    try:
        message = json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError:
        return None
    return message if isinstance(message, dict) else None


def _write_to_child(child: Any, message: Mapping[str, Any]) -> bool:
    """Send the real server one message of the stub's own; ``False`` if it is gone."""
    text = json.dumps(message, ensure_ascii=True, separators=(",", ":")) + "\n"
    try:
        child.stdin.write(text.encode("utf-8"))
        child.stdin.flush()
    except (OSError, ValueError, AttributeError):
        return False
    return True


def stub_own_tool_call(line: str, context: StubContext) -> dict[str, Any] | None:
    """After the hand-over, answer a call to one of the stub's own tools.

    A host that does not refresh its list on the notice still shows the setup
    helper's two tools, and the real server has neither: a call to one of them
    is answered here, and never reaches it. ``None`` means the line is the real
    server's, which is every other line.
    """
    text = line.strip()
    if not text or '"tools/call"' not in text:
        return None
    try:
        message = json.loads(text)
    except ValueError:
        return None
    if not isinstance(message, dict) or message.get("method") != "tools/call":
        return None
    params = message.get("params")
    if not isinstance(params, dict):
        return None
    if params.get("name") not in (STUB_TOOL_NAME, STUB_INSTALL_TOOL_NAME):
        return None
    message_id = message.get("id")
    if isinstance(message_id, bool) or not isinstance(message_id, (str, int)):
        return None
    return stub_call_tool(message_id, params, context)


def _pass_to_child(child: Any, line: str) -> None:
    """Pass one line from the host to the real server, unchanged.

    A real server that has gone is noticed by the thread reading its output,
    which ends the session; here there is nothing more to do.
    """
    text = line if line.endswith("\n") else line + "\n"
    try:
        child.stdin.write(text.encode("utf-8"))
        child.stdin.flush()
    except (OSError, ValueError, AttributeError):
        pass


def _stop_child(child: Any, *, gently: bool) -> None:
    """Stop the real server, and wait for it to be gone.

    *gently* closes its input first and gives it :data:`STUB_CHILD_STOP_SECONDS`
    to finish on its own, the way a host ends a session; otherwise, and if
    that is not enough, it is told to terminate, and then killed.
    """
    if gently:
        try:
            child.stdin.close()
        except (OSError, ValueError, AttributeError):
            pass
        try:
            child.wait(timeout=STUB_CHILD_STOP_SECONDS)
            return
        except subprocess.TimeoutExpired:
            pass
    for stop in ("terminate", "kill"):
        try:
            getattr(child, stop)()
        except (OSError, AttributeError):
            pass
        try:
            child.wait(timeout=STUB_CHILD_STOP_SECONDS)
            return
        except subprocess.TimeoutExpired:
            continue


class _ChildReader:
    """Reads the real server's output from the moment it starts.

    A blocking read on a pipe cannot be given a time limit on every platform,
    so one thread does all the reading. Until the hand-over's ``initialize``
    is answered, that answer goes to :attr:`answers` (or ``None`` if the real
    server stops first) and anything else it says is held. Then the thread
    waits to be told whether the hand-over happened: if it did, it passes on
    what it held and becomes the pump that copies every line to the host; if
    not, it stops.
    """

    def __init__(self, child: Any, context: StubContext) -> None:
        self.child = child
        self.context = context
        self.answers: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self.decided = threading.Event()
        self.forward = False
        self.held: list[bytes] = []
        self.thread = threading.Thread(
            target=self.run, name="s0ma-launch-pump", daemon=True
        )

    def decide(self, forward: bool) -> None:
        """Say whether the hand-over happened, which is what the pump waits for."""
        self.forward = forward
        self.decided.set()

    def _read(self) -> bytes:
        try:
            line = self.child.stdout.readline()
        except (OSError, ValueError, AttributeError):
            return b""
        return line if isinstance(line, bytes) else b""

    def run(self) -> None:
        """Read until the handshake is answered, then pump until the end."""
        while True:
            raw = self._read()
            if not raw:
                self.answers.put(None)
                return
            message = _json_object_of(raw)
            if (
                message is not None
                and message.get("id") == STUB_HANDOVER_REQUEST_ID
                and ("result" in message or "error" in message)
            ):
                self.answers.put(message)
                break
            self.held.append(raw)
        self.decided.wait()
        if not self.forward:
            return
        for raw in self.held:
            _send_line_to_host(self.context, raw)
        self.held = []
        while True:
            raw = self._read()
            if not raw:
                break
            _send_line_to_host(self.context, raw)
        self._ended()

    def _ended(self) -> None:
        """The real server's output has closed. Unless the host closed the
        session first, the real server ended by itself, and so does this run."""
        state = self.context.state
        with state.lock:
            closing = state.closing
        if closing:
            return
        try:
            code = int(self.child.wait())
        except (OSError, ValueError):
            code = EXIT_OK
        say_quietly("The s0ma server has stopped, so this session has ended.")
        ending = self.context.exit_process or _end_process
        ending(code)


def _instructions_of(answer: dict[str, Any] | None) -> str | None:
    """The real server's own ``instructions``, when it gave a non-empty string."""
    result = answer.get("result") if answer is not None else None
    text = result.get("instructions") if isinstance(result, dict) else None
    return text if isinstance(text, str) and text.strip() else None


def _handshake_problem(answer: dict[str, Any] | None, agreed: str) -> str | None:
    """What is wrong with the real server's answer to ``initialize``, if anything."""
    if answer is None:
        return "it stopped before it answered"
    if "error" in answer:
        return "it refused the session"
    result = answer.get("result")
    if not isinstance(result, dict):
        return "its answer could not be read"
    if result.get("protocolVersion") != agreed:
        return "it speaks a different version of the protocol than this session"
    return None


def stub_hand_over(context: StubContext) -> bool:
    """Hand this session to the real s0ma server; ``True`` once it has it.

    Safe to call from any thread and as often as anyone likes: one hand-over
    runs at a time, a session that has been handed over stays handed over, and
    a session whose hand-over failed is not tried again. A session where the
    host never sent ``initialize``, or where s0ma still does not resolve, is
    simply not handed over yet.
    """
    state = context.state
    with state.handover_lock:
        with state.lock:
            if state.handover == HANDOVER_DONE:
                return True
            if state.handover == HANDOVER_FAILED or state.closing:
                return False
            params = state.initialize_params
            agreed = state.protocol_version
        if params is None or agreed is None or state.output is None:
            return False
        resolution = resolve_toolchain(context.env, context.home, context.project)
        program = toolchain_program(resolution, MCP_PROGRAM)
        if program is None:
            return False
        problem = _start_real_server(context, program, params, agreed)
        if problem is not None:
            with state.lock:
                state.handover = HANDOVER_FAILED
            say_quietly(
                "s0ma is installed, but this session could not be handed to it "
                f"({problem}). Its tools arrive in a new session."
            )
            return False
    say_quietly("s0ma is installed, and this session now runs it.")
    for method in (
        "notifications/tools/list_changed",
        *(f"notifications/{name}/list_changed" for name in STUB_HANDED_OVER_LISTS),
    ):
        stub_send(context, jsonrpc_notification(method))
    return True


def _start_real_server(
    context: StubContext, program: Path, params: dict[str, Any], agreed: str
) -> str | None:
    """Start the real server and give it the session; ``None`` when that worked.

    Otherwise the answer is what went wrong, in words for a log, and the real
    server has been stopped. The child gets the environment :func:`hand_off`
    would give it, pipes for its input and output, and this process's stderr.
    """
    state = context.state
    spawn = context.spawn if context.spawn is not None else subprocess.Popen
    try:
        child = spawn(
            [str(program)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env=dict(environ(context.env)),
        )
    except (OSError, ValueError) as failure:
        return f"it could not be started: {_reason_of(failure)}"
    reader = _ChildReader(child, context)
    reader.thread.start()
    problem: str | None = None
    answer: dict[str, Any] | None = None
    handed_over = False
    try:
        opening = {
            "jsonrpc": JSONRPC_VERSION,
            "id": STUB_HANDOVER_REQUEST_ID,
            "method": "initialize",
            "params": params,
        }
        if not _write_to_child(child, opening):
            problem = "it stopped before it could be asked"
        else:
            try:
                answer = reader.answers.get(timeout=STUB_HANDOVER_TIMEOUT_SECONDS)
            except queue.Empty:
                problem = "it did not answer in time"
            else:
                problem = _handshake_problem(answer, agreed)
        if problem is None and not _write_to_child(
            child, jsonrpc_notification("notifications/initialized")
        ):
            problem = "it stopped straight after it answered"
        if problem is None:
            with state.lock:
                if state.closing:
                    problem = "the session ended first"
                else:
                    state.child = child
                    state.pump = reader.thread
                    state.handover = HANDOVER_DONE
                    state.real_instructions = _instructions_of(answer)
                    handed_over = True
    finally:
        reader.decide(handed_over)
        if not handed_over:
            _stop_child(child, gently=False)
    return problem


def _end_stub_session(context: StubContext) -> int:
    """The host has closed the session: stop the real server if there is one."""
    state = context.state
    with state.lock:
        state.closing = True
        child = state.child
        pump = state.pump
    if child is not None:
        _stop_child(child, gently=True)
    if pump is not None:
        pump.join(STUB_CHILD_STOP_SECONDS)
    return EXIT_OK


def _forward_signals(
    context: StubContext, set_handler: Callable[[int, Any], Any]
) -> list[tuple[int, Any]]:
    """Pass termination signals on to the real server once it has the session.

    Before the hand-over a signal does what it would have done anyway. Returns
    the handlers that were in place, for :func:`serve_stub` to put back.
    """
    originals: dict[int, Any] = {}

    def forward(signum: int, frame: Any = None) -> None:
        # No lock here: a handler runs in the main thread, which may hold it.
        child = context.state.child
        if child is not None:
            try:
                child.send_signal(signum)
            except (ValueError, OSError, AttributeError):
                try:
                    child.terminate()
                except (OSError, AttributeError):
                    pass
            return
        previous = originals.get(signum)
        if callable(previous):
            previous(signum, frame)
        elif previous != signal.SIG_IGN:
            set_handler(signum, signal.SIG_DFL)
            os.kill(os.getpid(), signum)

    installed: list[tuple[int, Any]] = []
    for signum in _forwarding_handlers():
        try:
            previous = set_handler(signum, forward)
        except (ValueError, OSError, RuntimeError):
            continue
        originals[signum] = previous
        installed.append((signum, previous))
    return installed


def serve_stub(
    input_stream: Any,
    output_stream: Any,
    *,
    resolution: Resolution | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
    project: Path | None = None,
    spawn: Callable[..., Any] | None = None,
    exit_process: Callable[[int], None] | None = None,
    forward_signals: bool = False,
    set_handler: Callable[[int, Any], Any] | None = None,
) -> int:
    """Be the s0ma MCP server for one session, and return the exit code.

    Reads newline-delimited JSON-RPC from *input_stream* and writes the same to
    *output_stream*, one object per line, flushed every time. The end of the
    input is the end of the session and is not a failure: the host closes that
    stream to ask the server to stop, so the answer is :data:`EXIT_OK`.

    **Protocol revisions.** This implements the Model Context Protocol
    initialization handshake and the tools methods as specified in revision
    ``2025-11-25`` (lifecycle, transports and server/tools pages, read at
    modelcontextprotocol.io on 2026-09-17), and negotiates down to the earlier
    revisions ``2025-06-18``, ``2025-03-26`` and ``2024-11-05`` - the same set
    the MCP Python SDK the real ``s0ma-lang-mcp`` server is built on supports, so the
    stub and the real server look the same to a host. The published
    specification has since moved on to revision ``2026-07-28``, which drops the
    handshake in favour of per-request metadata and a ``server/discover`` method;
    that revision documents how a client meets a server like this one, which
    answers ``server/discover`` with a plain method-not-found and is then spoken
    to in the older way.

    Methods answered: ``initialize``, ``ping``, ``tools/list``, ``tools/call``,
    and the empty ``prompts/list``, ``resources/list`` and
    ``resources/templates/list``. Notifications, ``notifications/initialized``
    among them, are taken and never answered. Anything else gets a
    method-not-found error that says what this server is, in words a model can
    pass on to a person.

    Once the session has been handed over to the real server
    (:func:`stub_hand_over`), every later line goes to it unchanged; when the
    input ends the real server is stopped and the answer is still
    :data:`EXIT_OK`. *spawn* and *exit_process* are the seams described on
    :class:`StubContext`; *forward_signals* passes termination signals on to
    the real server, through *set_handler* (``signal.signal`` by default).

    The stub deliberately answers whatever arrives, in any order, rather than
    insisting on ``initialize`` first: its whole job is to be useful to a host
    that is already confused about the state of this machine.
    """
    context = StubContext(
        resolution=(
            resolve_toolchain(env, home, project) if resolution is None else resolution
        ),
        env=env,
        home=home,
        project=project,
        spawn=spawn,
        exit_process=exit_process,
    )
    state = context.state
    _prepare_stream(input_stream)
    _prepare_stream(output_stream, newline="\n")
    state.output = output_stream
    handler = set_handler if set_handler is not None else signal.signal
    previous = _forward_signals(context, handler) if forward_signals else []
    try:
        while True:
            try:
                line = input_stream.readline()
            except (OSError, ValueError):
                # The input has gone away, or was never readable. There is
                # nothing left to serve, and that is not an error.
                return _end_stub_session(context)
            if not line:
                return _end_stub_session(context)
            with state.lock:
                child = state.child if state.handover == HANDOVER_DONE else None
            if child is not None:
                answer = stub_own_tool_call(line, context)
                if answer is None:
                    _pass_to_child(child, line)
                elif not stub_send(context, answer):
                    return _end_stub_session(context)
                continue
            answer = stub_answer_line(line, context)
            if answer is None:
                continue
            if not stub_send(context, answer):
                return _end_stub_session(context)
    finally:
        for signum, before in previous:
            try:
                handler(signum, before)
            except (ValueError, OSError, RuntimeError, TypeError):
                pass


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------


def cmd_run(args: argparse.Namespace) -> int:
    """Run one of the toolchain's own programs, for example ``s0ma doctor``.

    The first word after ``--`` is the program's name inside the toolchain, and
    everything after it is passed on untouched. Only a plain name is accepted:
    the launcher runs the s0ma that it resolved, and nothing else on the
    machine.
    """
    child: list[str] = list(args.child_argv or [])
    if not child:
        say(f"`{PROG} run` needs a command, for example: {PROG} run -- s0ma doctor")
        return EXIT_USAGE
    name = child[0]
    if not _PROGRAM_NAME_RE.match(name):
        say(
            f"`{name}` is not the name of a s0ma command. Give a plain name, for "
            f"example: {PROG} run -- s0ma doctor"
        )
        return EXIT_USAGE

    resolution = resolve_toolchain()
    if not resolution.found:
        say(resolution.reason)
        say(next_step(resolution))
        return EXIT_NOT_INSTALLED
    program = toolchain_program(resolution, name)
    if program is None:
        where = fwd(resolution.path) if resolution.path is not None else "its own folder"
        say(
            f"This copy of s0ma does not provide a command called `{name}`. "
            f"It lives in {where} if you want to look."
        )
        return EXIT_NOT_INSTALLED
    return hand_off([str(program), *child[1:]])


# ---------------------------------------------------------------------------
# Talking to the control plane.
#
# This is the conversation the keyed installer (`scripts/install.sh`) has today,
# moved into Python: ask for the manifest, read the wheels it names and the
# sha256 hash of each, fetch them, and check that what arrived is what was
# described. Three rules hold everywhere in this section.
#
# * The key travels in exactly one place: the `Authorization` header. Never in a
#   URL - URLs are written down by proxies, by servers and by us - never on a
#   command line, where every process on the machine can read it, never in a
#   message, and never in the update log.
# * https, or a loopback address, or nothing. The launcher's own tests run a
#   control plane on 127.0.0.1 over plain http; any other host is reached over
#   https or refused, because a key in a header on a plain connection is a key
#   given away.
# * Every answer has a sentence a person can act on and an exit code
#   (plan section 4.3), and the ones that say something about the subscription
#   also say what to record in `state.json`.
# ---------------------------------------------------------------------------


def _timeout(given: float | None, fallback: float) -> float:
    """The number of seconds one request may take."""
    return fallback if given is None else given


def is_loopback_host(hostname: str) -> bool:
    """Whether *hostname* is this machine talking to itself."""
    name = hostname.strip().strip("[]").lower()
    if not name:
        return False
    if name == "localhost" or name.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


def cp_base_url(host: str) -> str:
    """Turn the configured host into the address the launcher will call.

    A bare host name is always reached over https. A value that carries a
    scheme keeps it, with one exception that exists for the tests and for a
    local control plane: plain http is allowed only when the host is this
    machine itself. Anything else carrying http is refused, loudly, rather than
    quietly sending a license key across a network in the clear.
    """
    text = host.strip().rstrip("/")
    if not text:
        raise LauncherError(
            EXIT_USAGE,
            "There is no control-plane host to ask. Unset S0MA_CP_HOST to use "
            f"the usual one ({DEFAULT_CP_HOST}).",
        )
    if "://" not in text:
        return "https://" + text
    split = urllib.parse.urlsplit(text)
    scheme = split.scheme.lower()
    if scheme == "https":
        return text
    if scheme != "http":
        raise LauncherError(
            EXIT_USAGE,
            f"s0ma can only talk to a control plane over https, and `{text}` "
            "asks for something else.",
        )
    if is_loopback_host(split.hostname or ""):
        return text
    raise LauncherError(
        EXIT_USAGE,
        f"`{text}` asks s0ma to send your license key over a plain, unencrypted "
        "connection to another machine, which it will not do. Use https for "
        "anything that is not this machine itself.",
    )


def manifest_url(base: str, version: str | None = None) -> str:
    """The address of the manifest for *version* (the newest one by default)."""
    wanted = version.strip() if version else "latest"
    return base + "/api/dist/manifest?" + urllib.parse.urlencode({"version": wanted})


def key_check_url(base: str) -> str:
    """The address that answers "is this key any good?"."""
    return base + "/api/key/check"


def wheel_url(base: str, path: str) -> str:
    """The address of one wheel, from the path the manifest gave for it."""
    quoted = "/".join(urllib.parse.quote(part) for part in path.split("/"))
    return base + "/" + quoted


def plain_sentence(text: object, *, limit: int = 300) -> str | None:
    """Make something the control plane said safe to print, or ``None``.

    The control plane's own wording - a ``notice`` on a key check, a
    ``remediation`` on a refusal - is shown to the person as it was written, so
    it is first reduced to printable ASCII on a single line of sensible length.
    Text that arrived over a network is not allowed to move the cursor, clear
    the screen, or run on for a thousand characters.
    """
    if not isinstance(text, str):
        return None
    kept = "".join(character if 32 <= ord(character) < 127 else " " for character in text)
    kept = " ".join(kept.split())
    if not kept:
        return None
    if len(kept) > limit:
        return kept[:limit].rstrip() + "..."
    return kept


def _headers_of(response: Any) -> dict[str, str]:
    """The response's headers, lower-cased, and never an exception."""
    headers = getattr(response, "headers", None)
    if headers is None:
        return {}
    try:
        return {str(name).lower(): str(value) for name, value in headers.items()}
    except (AttributeError, TypeError):  # pragma: no cover - not a real response
        return {}


def _retry_after_words(headers: Mapping[str, str]) -> str:
    """"It suggested about a minute." - or nothing, when it suggested nothing."""
    value = headers.get("retry-after", "").strip()
    if not value.isdigit():
        return ""
    seconds = int(value)
    if seconds <= 0:
        return ""
    if seconds < 90:
        return f" It asked for about {seconds} seconds."
    return f" It asked for about {max(1, round(seconds / 60))} minutes."


def _json_object(raw: bytes) -> dict[str, Any] | None:
    """Read an answer as one JSON object, or ``None`` when it is not one."""
    try:
        parsed = json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def cp_failure(
    status: int, body: dict[str, Any] | None, headers: Mapping[str, str], base: str
) -> ControlPlaneError:
    """Turn a refusal into the sentence and the exit code it deserves.

    The control plane answers every failure the same way - a JSON object with
    ``ok: false``, a ``code`` and a ``remediation`` - so the code is what is read
    here, with the HTTP status as the fallback for a body that did not arrive.
    Its ``remediation`` is shown after our own sentence, never instead of it.
    """
    code = ""
    if body is not None and isinstance(body.get("code"), str):
        code = str(body["code"]).strip().upper()
    notice = plain_sentence(body.get("remediation")) if body is not None else None

    if code == "INVALID_KEY" or (not code and status == 401):
        return ControlPlaneError(
            EXIT_NO_KEY, KEY_REFUSED_MESSAGE, entitlement="invalid_key", notice=notice
        )
    if code == "NOT_ENTITLED" or (not code and status == 403):
        return ControlPlaneError(
            EXIT_NO_KEY,
            "This account's access to new versions of s0ma has ended, so there "
            "is nothing new to fetch. The copy of s0ma on this machine keeps "
            "working exactly as it is.\n"
            f"To see what happened, or to start again, go to {base}.",
            entitlement="not_entitled",
            notice=notice,
        )
    if code == "RATE_LIMITED" or (not code and status == 429):
        return ControlPlaneError(
            EXIT_NETWORK,
            "s0ma's control plane is busy and asked this machine to wait, so "
            "nothing was fetched this time. Try again in a little while - the "
            "copy of s0ma on this machine keeps working." + _retry_after_words(headers),
            notice=notice,
        )
    if code == "NOT_FOUND" or (not code and status == 404):
        return ControlPlaneError(
            EXIT_USAGE,
            "The s0ma control plane has no such version. Run `s0ma-launch "
            "install` with no version to get the newest one, or check the "
            "version number you asked for.",
            notice=notice,
        )
    named = code or f"HTTP {status}"
    return ControlPlaneError(
        EXIT_NETWORK,
        f"s0ma's control plane could not answer that request ({named}), so "
        "nothing was fetched. The copy of s0ma on this machine keeps working; "
        "try again in a little while.",
        notice=notice,
    )


def cp_unreachable(base: str, reason: str) -> ControlPlaneError:
    """The answer when there was no answer at all."""
    return ControlPlaneError(
        EXIT_NETWORK,
        f"s0ma could not reach its control plane at {base} ({reason}), so it "
        "could not check for new versions. The copy of s0ma on this machine "
        "keeps working; try again when the network is back.",
    )


def _reason_of(error: BaseException) -> str:
    """One short, printable phrase for why a request did not happen."""
    inner = getattr(error, "reason", None)
    text = str(inner if inner is not None else error)
    if isinstance(error, TimeoutError) or "timed out" in text.lower():
        return "it took too long to answer"
    return plain_sentence(text, limit=80) or "no answer"


def cp_open(
    url: str,
    key: str,
    base: str,
    *,
    timeout: float,
    opener: Callable[..., Any] | None = None,
) -> tuple[int, Any]:
    """Make one request with the key in its header; return the status and the body.

    The body is the live response object: JSON answers are small and are read
    whole, and a wheel is read in pieces straight to disk, so neither is ever
    held in memory in full. A refusal is a readable object too - the control
    plane's failures carry a JSON body worth reading.
    """
    request = urllib.request.Request(url, method="GET")
    request.add_header("Authorization", "Bearer " + key)
    request.add_header("Accept", "*/*")
    request.add_header("User-Agent", PROG)
    perform = _cp_opener().open if opener is None else opener
    try:
        response = perform(request, timeout=timeout)
    except urllib.error.HTTPError as refusal:
        return int(refusal.code), refusal
    except (urllib.error.URLError, TimeoutError, OSError) as failure:
        raise cp_unreachable(base, _reason_of(failure)) from failure
    status = int(getattr(response, "status", 0) or 200)
    return status, response


class _SameOriginRedirects(urllib.request.HTTPRedirectHandler):
    """Follow redirects, but never carry the key to a different host.

    ``urllib`` copies a request's headers onto the redirected request, which
    would hand the license key to whatever host a redirect names. A redirect
    that stays on the same host keeps the header; anything else loses it, so
    the worst a hijacked redirect can do is fail.
    """

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        followed = super().redirect_request(req, fp, code, msg, headers, newurl)
        if followed is None:
            return None
        if _origin_of(newurl) != _origin_of(req.full_url):
            followed.remove_header("Authorization")
        return followed


def _origin_of(url: str) -> tuple[str, str, int | None]:
    """The scheme, host and port of *url*, for comparing two of them."""
    split = urllib.parse.urlsplit(url)
    port: int | None
    try:
        port = split.port
    except ValueError:
        port = None
    return split.scheme.lower(), (split.hostname or "").lower(), port


def _cp_opener() -> urllib.request.OpenerDirector:
    """The opener every control-plane request goes through.

    Built here rather than taken from ``urllib.request.urlopen`` so that the
    redirect handler above is the one in use, and so that no proxy or
    authentication handler a host has installed globally can join in.
    """
    return urllib.request.build_opener(
        _SameOriginRedirects(), urllib.request.HTTPSHandler()
    )


def cp_get_json(
    url: str,
    key: str,
    base: str,
    *,
    timeout: float | None = None,
    opener: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Ask for one JSON answer, or raise the failure it deserves."""
    status, response = cp_open(
        url, key, base, timeout=_timeout(timeout, CP_TIMEOUT_SECONDS), opener=opener
    )
    headers = _headers_of(response)
    try:
        try:
            raw = response.read(MAX_JSON_BYTES)
        except (OSError, ValueError) as failure:
            raise cp_unreachable(base, _reason_of(failure)) from failure
    finally:
        _close_quietly(response)
    body = _json_object(raw if isinstance(raw, bytes) else bytes(raw))
    if status != 200:
        raise cp_failure(status, body, headers, base)
    if body is None:
        raise ControlPlaneError(
            EXIT_NETWORK,
            "s0ma's control plane answered with something it could not read, so "
            "nothing was fetched. Try again in a little while.",
        )
    return body


def _close_quietly(response: Any) -> None:
    """Close a response, whatever it is, without ever raising."""
    closer = getattr(response, "close", None)
    if closer is None:
        return
    try:
        closer()
    except (OSError, ValueError):  # pragma: no cover - a stand-in in a test
        pass


# ---------------------------------------------------------------------------
# The manifest: what a version of s0ma is made of.
#
# The control plane answers `/api/dist/manifest?version=latest|X.Y.Z` with the
# version that request resolved to and one entry per wheel:
#
#     {"version": "0.18.0",
#      "wheels": [{"name": "s0ma_core-0.18.0-py3-none-any.whl",
#                  "path": "dist/0.18.0/s0ma_core-0.18.0-py3-none-any.whl",
#                  "sha256": "...", "size": 12345}, ...]}
#
# Everything in it arrived over a network, so everything in it is checked: a
# name that is not a plain filename, a path that tries to climb out of the
# downloads directory, or a missing hash all stop the install rather than
# being worked around.
# ---------------------------------------------------------------------------

_WHEEL_NAME_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+-]*\.whl\Z")
_SHA256_RE = re.compile(r"\A[0-9a-f]{64}\Z")


@dataclass(frozen=True)
class Wheel:
    """One file the manifest names, and what it must hash to."""

    name: str
    path: str
    sha256: str
    size: int | None


@dataclass(frozen=True)
class Manifest:
    """What one version of s0ma is made of.

    *version* is the version this answer is about - what ``latest`` resolved to,
    when that is what was asked for. *latest* is what the control plane calls
    its newest version, when it says so at all; asking about an older version on
    purpose must not leave this machine thinking that one is the newest there
    is. *notice* is the control plane's own sentence for the person, when it
    sent one: passed on word for word, after whatever the launcher itself had to
    say, and never instead of it.
    """

    version: str
    wheels: tuple[Wheel, ...]
    latest: str | None = None
    notice: str | None = None

    def named(self, stem: str) -> Wheel | None:
        """The wheel for one distribution, or ``None`` when it is not here."""
        for wheel in self.wheels:
            if wheel.name.startswith(stem + "-"):
                return wheel
        return None


def _manifest_problem(detail: str) -> ControlPlaneError:
    return ControlPlaneError(
        EXIT_NETWORK,
        "s0ma's control plane described this version in a way the launcher "
        f"could not use ({detail}), so nothing was fetched. Try again in a "
        "little while, and tell us if it keeps happening.",
    )


def parse_manifest(body: Mapping[str, Any]) -> Manifest:
    """Read a manifest answer, or say exactly what was wrong with it."""
    raw_version = body.get("version")
    if not isinstance(raw_version, str) or not looks_like_version(raw_version.strip()):
        raw_version = body.get("latest")
    if not isinstance(raw_version, str) or not looks_like_version(raw_version.strip()):
        raise _manifest_problem("it names no version")
    version = raw_version.strip()

    entries = body.get("wheels")
    if not isinstance(entries, list) or not entries:
        raise _manifest_problem("it lists no files")

    wheels: list[Wheel] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise _manifest_problem("one of its entries is not an object")
        name = entry.get("name")
        path = entry.get("path")
        digest = entry.get("sha256")
        if not isinstance(name, str) or not _WHEEL_NAME_RE.match(name.strip()):
            raise _manifest_problem("one of its entries has no usable filename")
        if not isinstance(path, str) or not _safe_relative_path(path.strip()):
            raise _manifest_problem(f"the path it gives for {name.strip()} is not usable")
        if not isinstance(digest, str) or not _SHA256_RE.match(digest.strip().lower()):
            raise _manifest_problem(f"it carries no checksum for {name.strip()}")
        size = entry.get("size")
        wheels.append(
            Wheel(
                name=name.strip(),
                path=path.strip(),
                sha256=digest.strip().lower(),
                size=size if isinstance(size, int) and not isinstance(size, bool) else None,
            )
        )
    offered = body.get("latest")
    return Manifest(
        version=version,
        wheels=tuple(wheels),
        latest=(
            offered.strip()
            if isinstance(offered, str) and looks_like_version(offered.strip())
            else None
        ),
        notice=plain_sentence(body.get("notice")),
    )


def _safe_relative_path(path: str) -> bool:
    """Whether a path from the manifest may be joined onto the host's address."""
    if not path or path.startswith("/") or "\\" in path or "://" in path:
        return False
    parts = path.split("/")
    return all(part and part not in (".", "..") for part in parts)


def wheels_to_install(manifest: Manifest) -> list[Wheel]:
    """The four wheels a copy of s0ma is made of, in a fixed order.

    A manifest is read in the current names unless it plainly uses the former
    ones, so what a broken manifest is reported as missing is always a name
    from the set it was written in.
    """
    stems = WHEEL_STEMS
    if manifest.named(WHEEL_STEMS[0]) is None and manifest.named(FORMER_WHEEL_STEMS[0]) is not None:
        stems = FORMER_WHEEL_STEMS
    chosen: list[Wheel] = []
    for stem in stems:
        wheel = manifest.named(stem)
        if wheel is None:
            raise _manifest_problem(f"it does not include {stem}")
        chosen.append(wheel)
    return chosen


def fetch_manifest(
    base: str,
    key: str,
    *,
    version: str | None = None,
    timeout: float | None = None,
    opener: Callable[..., Any] | None = None,
) -> Manifest:
    """Ask the control plane what a version of s0ma is made of."""
    body = cp_get_json(
        manifest_url(base, version), key, base, timeout=timeout, opener=opener
    )
    return parse_manifest(body)


# ---------------------------------------------------------------------------
# Downloading and checking one file.
#
# A wheel is written to a temporary name beside its final one and hashed as it
# arrives, so a file that appears under its proper name in `downloads/` has
# already been proven to be the file the control plane described. That is also
# why a file already sitting there can be re-used without asking for it again:
# its presence under that name means it was checked.
# ---------------------------------------------------------------------------


def sha256_of_file(path: Path) -> str:
    """The sha256 of a file, read in pieces so a large one costs nothing."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(DOWNLOAD_CHUNK_BYTES)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _no_progress(message: str) -> None:
    """Where progress goes when nobody asked for any."""


def _verification_failed(name: str) -> LauncherError:
    return LauncherError(
        EXIT_VERIFY_FAILED,
        f"The file {name} that arrived is not the file s0ma's control plane "
        "described, so it was deleted and the install stopped. Nothing has been "
        "installed and nothing has changed.\n"
        "This is nearly always a download that was cut short - try again.",
    )


def download_wheel(
    base: str,
    key: str,
    wheel: Wheel,
    into: Path,
    *,
    timeout: float | None = None,
    opener: Callable[..., Any] | None = None,
    progress: Callable[[str], None] | None = None,
) -> Path:
    """Fetch one wheel into *into* and return the file, or raise.

    A file already there under the right name is checked rather than trusted,
    and re-fetched if it has been damaged since. A file that arrives wrong is
    deleted before anything else happens, so a second attempt starts clean.
    """
    into.mkdir(parents=True, exist_ok=True)
    _chmod_best_effort(into, DIR_MODE)
    target = into / wheel.name
    note = _no_progress if progress is None else progress

    if target.is_file():
        try:
            if sha256_of_file(target) == wheel.sha256:
                note(f"  already here: {wheel.name}")
                return target
        except OSError:
            pass

    digest = hashlib.sha256()
    written = 0
    status, response = cp_open(
        wheel_url(base, wheel.path),
        key,
        base,
        timeout=_timeout(timeout, DOWNLOAD_TIMEOUT_SECONDS),
        opener=opener,
    )
    try:
        if status != 200:
            headers = _headers_of(response)
            try:
                raw = response.read(MAX_JSON_BYTES)
            except (OSError, ValueError):  # pragma: no cover - a body that vanished
                raw = b""
            raise cp_failure(status, _json_object(raw), headers, base)
        # Created only once there is something to put in it, so a failed
        # request never leaves a scrap of a file behind.
        handle_fd, temporary = tempfile.mkstemp(
            dir=str(into), prefix=wheel.name + ".", suffix=".part"
        )
        temporary_path = Path(temporary)
        try:
            with os.fdopen(handle_fd, "wb") as out:
                handle_fd = -1
                while True:
                    try:
                        chunk = response.read(DOWNLOAD_CHUNK_BYTES)
                    except (OSError, ValueError) as failure:
                        raise cp_unreachable(base, _reason_of(failure)) from failure
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > MAX_WHEEL_BYTES:
                        raise _verification_failed(wheel.name)
                    digest.update(chunk)
                    out.write(chunk)
        except BaseException:
            if handle_fd != -1:  # pragma: no cover - fdopen itself failed
                os.close(handle_fd)
            temporary_path.unlink(missing_ok=True)
            raise
    finally:
        _close_quietly(response)

    if digest.hexdigest() != wheel.sha256:
        temporary_path.unlink(missing_ok=True)
        raise _verification_failed(wheel.name)
    os.replace(temporary_path, target)
    _chmod_best_effort(target, 0o644)
    note(f"  got {wheel.name} and checked it")
    return target


# ---------------------------------------------------------------------------
# Installing a version: from four checked files to a copy of s0ma that runs.
#
# Each version gets its own Python environment under `toolchains/<version>/`,
# built beside the finished name as `<version>.partial` and moved into place in
# one step. Two things make that safe:
#
# * `uv venv --relocatable` - the programs inside a virtual environment normally
#   carry the absolute path of the environment that made them, so moving the
#   directory would break every one of them. A relocatable environment finds
#   itself instead, so the move at the end costs nothing.
# * The `.complete` marker is written last, and everything that reads installed
#   versions ignores a directory without it. A build that is interrupted - the
#   machine sleeps, the session ends - leaves something that is never used and
#   is swept away by the next run.
#
# The wheels are installed by path, with the package index left ON, because the
# real s0ma wheels depend on packages that come from PyPI. The launcher's own
# tests set `S0MA_LAUNCH_OFFLINE_INSTALL=1`, which adds `--offline`, and use
# stand-in wheels with no dependencies at all, and a stand-in pytest from a
# local directory - so the tests perform a real install without ever touching
# a network.
#
# With no license key there is no manifest and nothing to download: the same
# environment is built the same way, and uv is asked for `s0ma-lang==<version>`
# - the umbrella, pinned to one exact version, which in turn pins each of its
# four parts to that version. uv fetches it from whichever package index this
# machine's uv is set up to use, exactly as it fetches the dependencies on the
# keyed route, so this route trusts that index the way any `pip install`
# does. The keyed route checks each file's sha256 against the manifest; this
# one has no manifest to check against.
#
# On both routes the same uv call also asks for `PYTEST_REQUIREMENT`, from the
# package index like any other open-source dependency, because `s0ma test`
# needs pytest in this environment. The umbrella brings it on the keyless
# route. On the keyed route nothing else does: the four parts are installed by
# file, and only the umbrella asks for the `test` extra of s0ma-lang-dsl.
# One call for both keeps the install whole: if uv refuses, nothing is in place.
# ---------------------------------------------------------------------------

PARTIAL_SUFFIX = ".partial"


def now_seconds() -> int:
    """The current time, in whole seconds. The one clock this file reads."""
    return int(time.time())


def venv_python(root: Path) -> Path | None:
    """The Python interpreter inside the environment at *root*."""
    for directory, name in (("bin", "python"), ("Scripts", "python.exe")):
        candidate = root / directory / name
        if candidate.is_file():
            return candidate
    return None


def child_environment(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment a child process gets: this one, without the key.

    ``uv`` has no use for a license key, and a value that is not passed on is a
    value that cannot be written into a log, a crash report or a lock file by
    something that is not this launcher.

    A Python that uv downloads is kept under s0ma's home, the same folder the
    plugin's scripts name before the launcher runs, unless the person has set
    ``UV_PYTHON_INSTALL_DIR`` themselves.
    """
    values = dict(environ(env))
    values.pop(ENV_LICENSE_KEY, None)
    if not values.get(ENV_UV_PYTHON_INSTALL_DIR, ""):
        values[ENV_UV_PYTHON_INSTALL_DIR] = str(python_install_dir(s0ma_home(values)))
    return values


def wants_offline_install(env: Mapping[str, str] | None = None) -> bool:
    """Whether ``uv`` should be told to resolve nothing from the network."""
    return environ(env).get(ENV_OFFLINE_INSTALL, "").strip() == "1"


def _ascii_lines(text: str, limit: int = 12) -> list[str]:
    """The last few lines of a program's output, made safe to print."""
    lines = [plain_sentence(line, limit=200) for line in text.splitlines()]
    kept = [line for line in lines if line]
    return kept[-limit:]


def run_uv(
    uv: Path,
    arguments: Sequence[str],
    *,
    env: Mapping[str, str] | None = None,
    what: str,
    runner: Callable[..., Any] | None = None,
) -> None:
    """Run one uv command, or raise with what it said when it refused."""
    command = [str(uv), *arguments]
    run = subprocess.run if runner is None else runner
    try:
        finished = run(
            command,
            env=child_environment(env),
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as failure:
        raise LauncherError(
            EXIT_NO_UV,
            f"s0ma could not run uv to {what} ({_reason_of(failure)}). "
            "Check that uv is installed and working, then try again.",
        ) from failure
    if int(getattr(finished, "returncode", 0) or 0) == 0:
        return
    detail = _ascii_lines(str(getattr(finished, "stderr", "") or "")) or _ascii_lines(
        str(getattr(finished, "stdout", "") or "")
    )
    raise LauncherError(
        EXIT_NOT_INSTALLED,
        "\n".join(
            [
                f"s0ma could not {what}. Nothing has been installed, and anything "
                "already installed keeps working.",
                "This is what uv said:",
                *(f"  {line}" for line in detail),
            ]
        ),
    )


def _remove_tree(path: Path) -> bool:
    """Delete a directory and everything in it; ``False`` when it would not go."""
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


def sweep_unusable(home: Path) -> list[str]:
    """Remove every half-built toolchain directory; return what went.

    A directory that is still being built (``<version>.partial``) or that never
    got its ``.complete`` marker is one nothing will ever run, so it is removed
    at the start of an install rather than left to puzzle someone later. The
    update lock is what makes this safe: no other run can be building one.
    """
    parent = toolchains_dir(home)
    try:
        entries = sorted(parent.iterdir())
    except OSError:
        return []
    removed: list[str] = []
    for entry in entries:
        if not entry.is_dir():
            continue
        if entry.name.endswith(PARTIAL_SUFFIX) or not (entry / COMPLETE_MARKER).exists():
            if _remove_tree(entry):
                removed.append(entry.name)
    return removed


def sweep_old_versions(home: Path, keep: Iterable[str]) -> list[str]:
    """Remove installed versions that nothing here needs any more."""
    keeping = {version for version in keep if version}
    removed: list[str] = []
    for version in installed_versions(home):
        if version in keeping:
            continue
        if _remove_tree(managed_toolchain_dir(home, version)):
            removed.append(version)
    return removed


def record_failure(home: Path, failure: LauncherError) -> None:
    """Write down what went wrong, so ``status`` can say it later.

    One sentence, never the whole message, and never anything about a key
    beyond the fact that it was refused: this file is read by the session hint
    and printed back to the person.
    """
    try:
        state = load_state(home)
        entitlement = getattr(failure, "entitlement", None)
        if isinstance(entitlement, str) and entitlement in ENTITLEMENT_WORDS:
            state["entitlement"] = entitlement
        state["last_error"] = plain_sentence(failure.message.splitlines()[0])
        save_state(home, state)
    except OSError:  # pragma: no cover - a state directory that cannot be written
        pass


def install_version(
    home: Path,
    *,
    env: Mapping[str, str] | None = None,
    version: str | None = None,
    key: str | None = None,
    manifest: Manifest | None = None,
    uv: Path | None = None,
    opener: Callable[..., Any] | None = None,
    runner: Callable[..., Any] | None = None,
    timeout: float | None = None,
    progress: Callable[[str], None] = say,
) -> str:
    """Install one version of s0ma and return the version that was installed.

    *version* is a version number, or ``None`` for whichever the control plane
    calls the newest. Everything this does is either complete or invisible: the
    new environment is built under a temporary name and moved into place at the
    end, and the record in ``state.json`` is written once, afterwards.

    With no license key on the machine (and no *manifest* handed in) the
    install takes the keyless route instead, :func:`install_from_index`, and
    ``None`` means this launcher's own version.

    Taking the update lock is the caller's job - both callers do - because an
    update takes it once for the whole check-and-install, not twice.
    """
    values = environ(env)
    if key is None:
        key, _ = license_key(values, home)
    if not key and manifest is None:
        return install_from_index(
            home, env=values, version=version, uv=uv, runner=runner, progress=progress
        )

    config = load_config(home)
    base = cp_base_url(cp_host(values, config))
    tool = require_uv(values) if uv is None else uv

    if not key:
        raise LauncherError(EXIT_NO_KEY, KEY_MISSING_MESSAGE)

    swept = sweep_unusable(home)
    if swept:
        progress(
            f"Cleared away {len(swept)} unfinished install"
            + ("s." if len(swept) != 1 else ".")
        )

    if manifest is None:
        progress(f"Asking {base} which files make up s0ma...")
        manifest = fetch_manifest(
            base, key, version=version, timeout=timeout, opener=opener
        )
        if manifest.notice:
            progress(manifest.notice)
    wheels = wheels_to_install(manifest)
    resolved = manifest.version
    progress(f"s0ma {resolved}: {len(wheels)} files to fetch and check.")

    downloads = downloads_dir(home)
    paths: list[Path] = []
    for wheel in wheels:
        paths.append(
            download_wheel(
                base,
                key,
                wheel,
                downloads,
                timeout=timeout,
                opener=opener,
                progress=progress,
            )
        )

    toolchains_dir(home).mkdir(parents=True, exist_ok=True)
    _chmod_best_effort(toolchains_dir(home), DIR_MODE)
    partial = toolchains_dir(home) / (resolved + PARTIAL_SUFFIX)
    _remove_tree(partial)

    offline = ["--offline"] if wants_offline_install(values) else []
    progress(f"Building a private Python environment for s0ma {resolved}...")
    run_uv(
        tool,
        ["venv", "--relocatable", "--python", SUPPORTED_PYTHON, *offline, str(partial)],
        env=values,
        what=f"make a Python environment for s0ma {resolved}",
        runner=runner,
    )
    interpreter = venv_python(partial)
    if interpreter is None:
        raise LauncherError(
            EXIT_NOT_INSTALLED,
            "uv did not leave a Python behind in the new environment at "
            f"{fwd(partial)}, so s0ma could not be installed into it. Nothing "
            "has changed; try again.",
        )
    progress(f"Installing the {len(paths)} s0ma packages into it...")
    run_uv(
        tool,
        [
            "pip",
            "install",
            "--python",
            str(interpreter),
            *offline,
            *[str(path) for path in paths],
            PYTEST_REQUIREMENT,
        ],
        env=values,
        what=f"install the s0ma packages for {resolved}",
        runner=runner,
    )

    # Written last, on purpose: until this exists, nothing will run what is in
    # this directory, and the next run sweeps it away.
    (partial / COMPLETE_MARKER).write_text(resolved + "\n", encoding="utf-8", newline="\n")

    final = managed_toolchain_dir(home, resolved)
    if final.exists():
        progress(f"Replacing the copy of s0ma {resolved} that was already here.")
        _remove_tree(final)
    try:
        # Atomic on both platforms - but Windows, unlike POSIX, will not let a
        # directory be replaced while anything inside it is open, and the copy
        # that was here may still be in use by a session that is running.
        os.replace(partial, final)
    except OSError as failure:
        raise LauncherError(
            EXIT_NOT_INSTALLED,
            f"s0ma {resolved} was fetched and built, but it could not be moved "
            f"into place at {fwd(final)} ({_reason_of(failure)}). This usually "
            "means a s0ma that is still running is holding it open: close the "
            "sessions that are using s0ma and try again. Nothing that works "
            "today has been changed.",
        ) from failure

    state = load_state(home)
    state["installed"] = installed_versions(home)
    newest = state["installed"][-1] if state["installed"] else resolved
    state["current"] = newest
    # `latest_seen` is the newest version the control plane has offered, so
    # installing an older one on purpose must not lower it.
    offered = manifest.latest or manifest.version
    seen = state.get("latest_seen")
    if is_newer(offered, seen if isinstance(seen, str) else None):
        state["latest_seen"] = offered
    state["last_check"] = now_seconds()
    state["entitlement"] = "ok"
    state["last_error"] = None
    save_state(home, state)
    forget_pending_removal(home)
    return resolved


def index_requirement(version: str) -> str:
    """What uv is asked for on the keyless route: the umbrella, at one version."""
    return f"{INDEX_DISTRIBUTION}=={version}"


def install_from_index(
    home: Path,
    *,
    env: Mapping[str, str] | None = None,
    version: str | None = None,
    uv: Path | None = None,
    runner: Callable[..., Any] | None = None,
    progress: Callable[[str], None] = say,
) -> str:
    """Install one version of s0ma with no license key; return that version.

    *version* defaults to :data:`LAUNCHER_VERSION`, the version this launcher
    was released with. The launcher asks nobody anything here: uv is handed
    ``s0ma-lang==<version>`` and fetches it from whichever package index the
    machine's own uv configuration names, with the same environment every
    other uv run gets (:func:`child_environment`, so never a key). Everything
    after that is the keyed install's shape - a ``.partial`` environment, the
    complete marker written last, one atomic move.

    ``state.json`` is given only what is true: what is installed, and that
    nothing went wrong. ``entitlement``, ``last_check`` and ``latest_seen``
    are what a control plane said, and none was asked, so none is touched.
    """
    values = environ(env)
    tool = require_uv(values) if uv is None else uv
    resolved = version if version else LAUNCHER_VERSION

    swept = sweep_unusable(home)
    if swept:
        progress(
            f"Cleared away {len(swept)} unfinished install"
            + ("s." if len(swept) != 1 else ".")
        )

    progress(
        f"s0ma {resolved}: uv fetches it from the package index it is set up to use."
    )
    toolchains_dir(home).mkdir(parents=True, exist_ok=True)
    _chmod_best_effort(toolchains_dir(home), DIR_MODE)
    partial = toolchains_dir(home) / (resolved + PARTIAL_SUFFIX)
    _remove_tree(partial)

    offline = ["--offline"] if wants_offline_install(values) else []
    try:
        progress(f"Building a private Python environment for s0ma {resolved}...")
        run_uv(
            tool,
            ["venv", "--relocatable", "--python", SUPPORTED_PYTHON, *offline, str(partial)],
            env=values,
            what=f"make a Python environment for s0ma {resolved}",
            runner=runner,
        )
        interpreter = venv_python(partial)
        if interpreter is None:
            raise LauncherError(
                EXIT_NOT_INSTALLED,
                "uv did not leave a Python behind in the new environment at "
                f"{fwd(partial)}, so s0ma could not be installed into it. Nothing "
                "has changed; try again.",
            )
        progress(f"Installing s0ma {resolved} into it...")
        run_uv(
            tool,
            [
                "pip",
                "install",
                "--python",
                str(interpreter),
                *offline,
                index_requirement(resolved),
                PYTEST_REQUIREMENT,
            ],
            env=values,
            what=f"install s0ma {resolved} from the package index",
            runner=runner,
        )
    except LauncherError:
        # Nothing half-built is left for a later run to puzzle over.
        _remove_tree(partial)
        raise

    # Written last, on purpose: until this exists, nothing will run what is in
    # this directory, and the next run sweeps it away.
    (partial / COMPLETE_MARKER).write_text(resolved + "\n", encoding="utf-8", newline="\n")

    final = managed_toolchain_dir(home, resolved)
    if final.exists():
        progress(f"Replacing the copy of s0ma {resolved} that was already here.")
        _remove_tree(final)
    try:
        os.replace(partial, final)
    except OSError as failure:
        raise LauncherError(
            EXIT_NOT_INSTALLED,
            f"s0ma {resolved} was fetched and built, but it could not be moved "
            f"into place at {fwd(final)} ({_reason_of(failure)}). This usually "
            "means a s0ma that is still running is holding it open: close the "
            "sessions that are using s0ma and try again. Nothing that works "
            "today has been changed.",
        ) from failure

    state = load_state(home)
    state["installed"] = installed_versions(home)
    state["current"] = state["installed"][-1] if state["installed"] else resolved
    state["last_error"] = None
    save_state(home, state)
    forget_pending_removal(home)
    return resolved


def has_license_key(env: Mapping[str, str] | None = None, home: Path | None = None) -> bool:
    """Whether this machine has a license key, and so takes the keyed route."""
    key, _ = license_key(env, home)
    return bool(key)


def cmd_install(args: argparse.Namespace) -> int:
    """Install a version of s0ma, with progress, in the foreground."""
    values = environ()
    home = s0ma_home(values)
    project = project_dir(values)
    wanted = getattr(args, "version", None)
    if wanted is not None and not looks_like_version(str(wanted).strip()):
        say(
            f"`{wanted}` does not look like a version of s0ma. A version looks "
            "like 0.18.0."
        )
        return EXIT_USAGE
    finish_pending_removal(values, home)
    try:
        with UpdateLock(home) as taken:
            if not taken:
                say(
                    "s0ma is already installing itself in another window, so this "
                    "one left it to finish."
                )
                return EXIT_OK
            _drop_python_trigger(home)
            installed = install_version(home, env=values, version=wanted)
    except LauncherError as failure:
        record_failure(home, failure)
        raise
    say(f"s0ma {installed} is installed.")
    pin = read_pin(project)
    if pin.version and pin.version != installed:
        say(
            f"This project asks for s0ma {pin.version} in its {PIN_FILENAME} file, "
            f"so it keeps using that one. Run `{PROG} unpin` to follow the newest."
        )
    else:
        say("Claude will use it the next time it starts s0ma - start a new session.")
    return EXIT_OK


# ---------------------------------------------------------------------------
# The update lock.
#
# Two Claude sessions can start at the same moment, and both can decide it is
# time to look for a newer s0ma. One lock file makes the second one quiet
# instead of destructive. The lock is advisory and non-blocking on purpose:
# nobody waits for anybody, the second run simply says so and stops.
#
# The two platforms lock differently - `fcntl.flock` on POSIX, `msvcrt.locking`
# on Windows - so both live in one function with two branches, and the module
# is imported by name rather than at the top of this file. That keeps this file
# importable on either platform, keeps it clean under a type check aimed at
# either platform, and lets a test drive the branch this machine does not have.
# ---------------------------------------------------------------------------

#: What ``msvcrt.locking`` is asked to lock. One byte is the usual recipe: the
#: region does not have to exist, and the whole file is never read anyway.
_LOCK_REGION_BYTES = 1


def _lock_module(windows: bool, import_module: Callable[[str], Any]) -> Any:
    """The standard-library module that locks files on this platform."""
    return import_module("msvcrt" if windows else "fcntl")


def take_file_lock(
    fileno: int,
    *,
    windows: bool | None = None,
    import_module: Callable[[str], Any] | None = None,
) -> bool:
    """Take an exclusive lock without waiting; ``False`` when someone has it."""
    on_windows = is_windows() if windows is None else windows
    module = _lock_module(on_windows, import_module or importlib.import_module)
    try:
        if on_windows:
            module.locking(fileno, module.LK_NBLCK, _LOCK_REGION_BYTES)
        else:
            module.flock(fileno, module.LOCK_EX | module.LOCK_NB)
    except OSError:
        return False
    return True


def release_file_lock(
    fileno: int,
    *,
    windows: bool | None = None,
    import_module: Callable[[str], Any] | None = None,
) -> None:
    """Give the lock back. Closing the file would do it too; this is explicit."""
    on_windows = is_windows() if windows is None else windows
    module = _lock_module(on_windows, import_module or importlib.import_module)
    try:
        if on_windows:
            module.locking(fileno, module.LK_UNLCK, _LOCK_REGION_BYTES)
        else:
            module.flock(fileno, module.LOCK_UN)
    except OSError:  # pragma: no cover - the file is closed straight after
        pass


class UpdateLock:
    """Hold the update lock for as long as this object is used as a context.

    ``with UpdateLock(home) as taken:`` - *taken* is ``False`` when another run
    holds it, and the body is expected to do nothing in that case. A lock that
    cannot even be created (a read-only home directory) counts as taken, so the
    work still happens on a machine where locking is not available.
    """

    def __init__(
        self,
        home: Path,
        *,
        windows: bool | None = None,
        import_module: Callable[[str], Any] | None = None,
    ) -> None:
        self.path = update_lock_path(home)
        self.windows = is_windows() if windows is None else windows
        self.import_module = import_module
        self.fileno = -1
        self.taken = False

    def __enter__(self) -> bool:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            _chmod_best_effort(self.path.parent, DIR_MODE)
            self.fileno = os.open(self.path, os.O_RDWR | os.O_CREAT, FILE_MODE)
        except (OSError, ValueError):
            self.fileno = -1
            self.taken = True
            return True
        self.taken = take_file_lock(
            self.fileno, windows=self.windows, import_module=self.import_module
        )
        if self.taken and not self.windows and not self._still_the_locked_file():
            # Someone deleted or replaced the file between our opening it and
            # locking it, so this lock guards nothing. Let it go.
            release_file_lock(
                self.fileno, windows=self.windows, import_module=self.import_module
            )
            self.taken = False
        if not self.taken:
            os.close(self.fileno)
            self.fileno = -1
        return self.taken

    def _still_the_locked_file(self) -> bool:
        """Whether the lock's path still names the file this run locked.

        No when the path is gone. Otherwise no only when the device and inode
        differ and the modification time does too: some network and FUSE file
        systems give a new inode on every look, and they must still lock.
        """
        try:
            named = os.stat(self.path)
        except FileNotFoundError:
            return False
        except OSError:
            return True
        try:
            held = os.fstat(self.fileno)
        except OSError:
            return True
        if (held.st_dev, held.st_ino) == (named.st_dev, named.st_ino):
            return True
        return held.st_mtime_ns == named.st_mtime_ns

    def __exit__(self, *_exc: Any) -> None:
        if self.fileno == -1:
            return
        release_file_lock(
            self.fileno, windows=self.windows, import_module=self.import_module
        )
        os.close(self.fileno)
        self.fileno = -1


# ---------------------------------------------------------------------------
# Updating: the promise that s0ma keeps itself current without interrupting.
#
# `serve` starts what is installed, then - quietly, in a process of its own that
# outlives the session - looks for something newer and installs it beside the
# old one. Nothing is switched mid-session; the next session starts the new one.
# The previous version is always kept, so going back is one `pin` away.
#
# All of that is for a machine with a key. On a machine with none, nobody is
# asked and nothing is fetched on its own: the newest s0ma there is to know
# about is `LAUNCHER_VERSION`, which changes when the plugin carrying this file
# is updated. The session hint says so, and a person's `update` installs it.
# ---------------------------------------------------------------------------

#: Windows creation flags. Spelled out rather than read from `subprocess`,
#: because those names exist only on Windows and this file is checked, and read,
#: on both platforms. Values from the Win32 process-creation documentation.
_WIN_DETACHED_PROCESS = 0x00000008
_WIN_CREATE_NEW_PROCESS_GROUP = 0x00000200


def detach_kwargs(*, windows: bool | None = None) -> dict[str, Any]:
    """How to start a process that outlives this one, on this platform.

    POSIX: a new session, so the child is not in the terminal's process group
    and does not die with it. Windows: detached, with a process group of its
    own, so closing the console that started it leaves it running.
    """
    if is_windows() if windows is None else windows:
        return {
            "creationflags": _WIN_DETACHED_PROCESS | _WIN_CREATE_NEW_PROCESS_GROUP
        }
    return {"start_new_session": True}


def rotate_update_log(home: Path, *, limit: int = UPDATE_LOG_LIMIT_BYTES) -> Path:
    """Keep the update log from growing forever; return where it belongs.

    One older file is kept beside it. The file is moved, not copied and
    truncated, so a reader that has it open keeps reading a whole file, and
    nothing here holds it open while it moves - Windows would refuse that. If
    another run has it open at that moment, Windows refuses anyway, and the
    answer is simply to carry on writing to the file that is there.
    """
    path = update_log_path(home)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _chmod_best_effort(path.parent, DIR_MODE)
        if path.is_file() and path.stat().st_size >= limit:
            os.replace(path, path.with_name(path.name + UPDATE_LOG_OLD_SUFFIX))
    except OSError:  # pragma: no cover - a home directory that cannot be written
        pass
    return path


def spawn_background_update(
    home: Path,
    *,
    env: Mapping[str, str] | None = None,
    spawn: Callable[..., Any] | None = None,
    windows: bool | None = None,
    python: str | None = None,
    script: Path | None = None,
) -> bool:
    """Start the quiet update in a process of its own; ``False`` if it did not.

    The child is this same file, run by this same Python, with everything it
    prints going to ``launcher/update.log``. Its environment is inherited
    unchanged - the license key included, because the child is the one that has
    to ask the control plane for anything, and an environment variable is how
    the key reached this process too. It is never a command-line argument.
    """
    log = rotate_update_log(home)
    command = [
        sys.executable if python is None else python,
        str(Path(__file__).resolve() if script is None else script),
        "update",
        "--background",
    ]
    starter = subprocess.Popen if spawn is None else spawn
    try:
        handle = open(log, "a", encoding="utf-8", newline="\n")  # noqa: SIM115
    except OSError:
        return False
    try:
        starter(
            command,
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            cwd=str(home),
            env=dict(environ(env)),
            **detach_kwargs(windows=windows),
        )
    except (OSError, ValueError):
        return False
    finally:
        handle.close()
    return True


def maybe_start_background_update(
    resolution: Resolution,
    *,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
    spawn: Callable[..., Any] | None = None,
    windows: bool | None = None,
) -> str:
    """Decide whether ``serve`` should start a quiet update, and start it.

    Returns one short word for what was decided, which is what the tests read
    and what a reader of the log can match up. Nothing in here may interrupt a
    session, so nothing in here raises: a failure means no update this time.

    All four conditions have to hold:

    * the copy being started is one the launcher looks after - never a
      contributor's own checkout, never a project's own environment, and never a
      project pinned to a version, because none of those are the launcher's to
      move;
    * updates are not switched off;
    * there is a key, so there is something to ask with;
    * the last check was more than a day ago.

    With no key nothing is fetched on its own: a newer s0ma that comes with
    the plugin is named by the session hint and installed when a person runs
    ``update``.
    """
    try:
        values = environ(env)
        base_home = s0ma_home(values) if home is None else home
        if resolution.kind != KIND_MANAGED:
            return "not-managed"
        config = load_config(base_home)
        if update_mode(values, config) == "off":
            return "updates-off"
        state = load_state(base_home)
        pending = state.get("pending")
        if pending and resolution.version and pending == resolution.version:
            # The version a quiet update fetched is the one now starting, so
            # there is nothing waiting any more.
            state["pending"] = None
            save_state(base_home, state)
        key, _ = license_key(values, base_home)
        if not key:
            return "no-key"
        last = state.get("last_check")
        if isinstance(last, (int, float)) and not isinstance(last, bool):
            if now_seconds() - int(last) < UPDATE_CHECK_INTERVAL_SECONDS:
                return "checked-recently"
        if not spawn_background_update(
            base_home, env=values, spawn=spawn, windows=windows
        ):
            return "failed"
        return "started"
    except Exception:  # noqa: BLE001 - a session is never interrupted by this
        return "failed"


def newest_installed(home: Path) -> str | None:
    """The version the launcher would start here, or ``None``."""
    versions = installed_versions(home)
    return versions[-1] if versions else None


def is_newer(candidate: str, than: str | None) -> bool:
    """Whether *candidate* is a later version than *than*."""
    if than is None:
        return True
    return version_sort_key(candidate) > version_sort_key(than)


def look_for_newer(
    home: Path,
    *,
    env: Mapping[str, str] | None = None,
    key: str | None = None,
    opener: Callable[..., Any] | None = None,
    timeout: float | None = None,
    progress: Callable[[str], None] = say,
) -> Manifest:
    """Ask what the newest s0ma is, and write down that we asked."""
    values = environ(env)
    config = load_config(home)
    base = cp_base_url(cp_host(values, config))
    if key is None:
        key, _ = license_key(values, home)
    if not key:
        raise LauncherError(EXIT_NO_KEY, KEY_MISSING_MESSAGE)
    manifest = fetch_manifest(base, key, timeout=timeout, opener=opener)
    if manifest.notice:
        progress(manifest.notice)
    state = load_state(home)
    state["latest_seen"] = manifest.version
    state["last_check"] = now_seconds()
    state["entitlement"] = "ok"
    state["last_error"] = None
    save_state(home, state)
    return manifest


def update_check_lines(
    home: Path,
    latest: str,
    *,
    env: Mapping[str, str] | None = None,
    project: Path | None = None,
) -> list[str]:
    """What ``update --check`` says, once it knows what the newest version is."""
    values = environ(env)
    where = project_dir(values) if project is None else project
    current = newest_installed(home)
    lines = [
        f"Installed here:  {current or 'nothing yet'}",
        f"Newest there is: {latest}",
    ]
    pin = read_pin(where)
    if is_newer(latest, current):
        lines.append(f"A newer s0ma is available. Run `{PROG} update` to get it.")
    else:
        lines.append("This machine already has the newest s0ma.")
    if pin.version:
        lines.append(
            f"This project asks for s0ma {pin.version} in its {PIN_FILENAME} file, "
            f"so it stays there until someone runs `{PROG} unpin`."
        )
    elif bin_dir_of(project_venv(where)) is not None:
        lines.append(
            "This project has its own copy of s0ma, so it keeps using that one "
            "whatever is installed here."
        )
    return lines


#: How a keyless machine learns about a newer s0ma: it does not ask, it is
#: brought one. Said wherever a keyless ``update`` has nothing to do.
KEYLESS_NEWER_SENTENCE = (
    "s0ma does not look for newer versions by itself. A newer s0ma arrives when "
    "the s0ma plugin (or the Claude Desktop extension) is updated."
)


def keyless_current_sentence(installed: str) -> str:
    """What a keyless ``update`` says when there is nothing to install."""
    if installed == LAUNCHER_VERSION:
        lead = f"s0ma {installed} is installed here, which is the version this plugin brings."
    else:
        lead = (
            f"s0ma {installed} is installed here, and this plugin brings "
            f"{LAUNCHER_VERSION}, so there is nothing newer to install."
        )
    return lead + " " + KEYLESS_NEWER_SENTENCE


def keyless_update_check_lines(
    home: Path,
    *,
    env: Mapping[str, str] | None = None,
    project: Path | None = None,
) -> list[str]:
    """What ``update --check`` says with no key. Asks nobody anything."""
    values = environ(env)
    where = project_dir(values) if project is None else project
    current = newest_installed(home)
    lines = [
        f"Installed here:  {current or 'nothing yet'}",
        f"Plugin brings:   {LAUNCHER_VERSION}",
    ]
    if is_newer(LAUNCHER_VERSION, current):
        lines.append(
            f"s0ma {LAUNCHER_VERSION} came with the plugin. Run `{PROG} update` to "
            "install it."
        )
    else:
        lines.append("This machine already has the s0ma this plugin brings.")
    lines.append(KEYLESS_NEWER_SENTENCE)
    pin = read_pin(where)
    if pin.version:
        lines.append(
            f"This project asks for s0ma {pin.version} in its {PIN_FILENAME} file, "
            f"so it stays there until someone runs `{PROG} unpin`."
        )
    elif bin_dir_of(project_venv(where)) is not None:
        lines.append(
            "This project has its own copy of s0ma, so it keeps using that one "
            "whatever is installed here."
        )
    return lines


def perform_update(
    home: Path,
    *,
    env: Mapping[str, str] | None = None,
    opener: Callable[..., Any] | None = None,
    timeout: float | None = None,
    progress: Callable[[str], None] = say,
    project: Path | None = None,
) -> int:
    """Move this machine to the newest s0ma, keeping the one it has.

    The new version is installed beside the old one and becomes what starts
    next; the version before it is kept, so going back is a matter of pinning.
    Anything older than that is swept away - except a version this project is
    pinned to, which is never taken out from under it.
    """
    values = environ(env)
    where = project_dir(values) if project is None else project
    with UpdateLock(home) as taken:
        if not taken:
            progress(
                "s0ma is already updating itself in another window, so this one "
                "left it to finish."
            )
            return EXIT_OK
        _drop_python_trigger(home)
        previous = newest_installed(home)
        if not has_license_key(values, home):
            # No key, so nobody to ask: the newest s0ma this machine can know
            # about is the one this launcher was released with.
            if previous is not None and not is_newer(LAUNCHER_VERSION, previous):
                progress(keyless_current_sentence(previous))
                return EXIT_OK
            installed = install_version(
                home, env=values, version=LAUNCHER_VERSION, progress=progress
            )
        else:
            manifest = look_for_newer(
                home, env=values, opener=opener, timeout=timeout, progress=progress
            )
            if not is_newer(manifest.version, previous):
                progress(f"s0ma {previous} is already the newest there is.")
                return EXIT_OK
            installed = install_version(
                home,
                env=values,
                manifest=manifest,
                opener=opener,
                timeout=timeout,
                progress=progress,
            )
        pin = read_pin(where)
        keep = {installed}
        if previous:
            keep.add(previous)
        if pin.version:
            keep.add(pin.version)
        removed = sweep_old_versions(home, keep)
        state = load_state(home)
        state["installed"] = installed_versions(home)
        save_state(home, state)

        progress(
            f"s0ma {installed} is installed and will be used from the next session."
        )
        if previous:
            progress(
                f"s0ma {previous} is still here, so `{PROG} pin {previous}` puts "
                "this project back on it at any time."
            )
        if removed:
            progress("Older versions cleared away: " + ", ".join(sorted(removed)) + ".")
        if pin.version:
            progress(
                f"This project asks for s0ma {pin.version}, so it carries on using "
                "that one."
            )
    return EXIT_OK


def run_background_update(
    home: Path,
    *,
    env: Mapping[str, str] | None = None,
    opener: Callable[..., Any] | None = None,
    timeout: float | None = None,
) -> int:
    """The quiet update `serve` starts. It never fails in front of anybody.

    Everything it prints goes to ``launcher/update.log`` - the process that
    started it pointed its output there - and anything that goes wrong is
    written into ``state.json`` as one sentence, for ``status`` and the session
    hint to pass on. It always ends with :data:`EXIT_OK`: nobody reads the exit
    code of a process nobody is waiting for.

    Under ``notify`` it only writes down what the newest version is. Under
    ``off`` it does nothing at all, which is the same answer ``serve`` already
    reached before starting it - checked twice, because this process may also
    have been started by hand.
    """
    values = environ(env)
    try:
        config = load_config(home)
        mode = update_mode(values, config)
        if mode == "off":
            say("Updates are switched off on this machine, so nothing was checked.")
            return EXIT_OK
        if not has_license_key(values, home):
            # No key: nothing is fetched unless a person asks for it.
            say(
                "Nothing is fetched on its own here. Run "
                f"`{PROG} update` to install a newer s0ma."
            )
            return EXIT_OK
        with UpdateLock(home) as taken:
            if not taken:
                say("Another run is already looking after this; nothing to do.")
                return EXIT_OK
            _drop_python_trigger(home)
            previous = newest_installed(home)
            manifest = look_for_newer(home, env=values, opener=opener, timeout=timeout)
            if not is_newer(manifest.version, previous):
                say(f"s0ma {previous} is the newest there is; nothing to do.")
                return EXIT_OK
            if mode == "notify":
                say(
                    f"s0ma {manifest.version} is available; this machine is set to "
                    "tell you rather than fetch it."
                )
                return EXIT_OK
            installed = install_version(
                home,
                env=values,
                manifest=manifest,
                opener=opener,
                timeout=timeout,
            )
            keep = {installed}
            if previous:
                keep.add(previous)
            pin = read_pin(project_dir(values))
            if pin.version:
                keep.add(pin.version)
            removed = sweep_old_versions(home, keep)
            state = load_state(home)
            state["installed"] = installed_versions(home)
            state["pending"] = installed
            save_state(home, state)
            say(f"s0ma {installed} is installed and waiting for the next session.")
            if removed:
                say("Older versions cleared away: " + ", ".join(sorted(removed)) + ".")
    except LauncherError as failure:
        record_failure(home, failure)
        say(failure.message)
    except Exception as failure:  # noqa: BLE001 - nothing here may escape
        say(f"The quiet update stopped: {plain_sentence(str(failure)) or 'unknown'}")
        record_failure(
            home,
            LauncherError(
                EXIT_NETWORK,
                "s0ma's quiet update did not finish. The copy of s0ma on this "
                "machine keeps working.",
            ),
        )
    return EXIT_OK


def cmd_update(args: argparse.Namespace) -> int:
    """Move to a newer version of s0ma, or just report whether there is one."""
    values = environ()
    home = s0ma_home(values)
    if getattr(args, "background", False):
        return run_background_update(home, env=values)
    if getattr(args, "check", False):
        if not has_license_key(values, home):
            for line in keyless_update_check_lines(home, env=values):
                print(line)
            return EXIT_OK
        try:
            manifest = look_for_newer(home, env=values)
        except LauncherError as failure:
            record_failure(home, failure)
            raise
        for line in update_check_lines(home, manifest.version, env=values):
            print(line)
        return EXIT_OK
    try:
        return perform_update(home, env=values)
    except LauncherError as failure:
        record_failure(home, failure)
        raise


# ---------------------------------------------------------------------------
# pin and unpin: holding one project on one version.
#
# The file is `.s0ma-version` in the project directory - the same directory the
# launcher reads it from, with no searching upwards (gate ruling 4), so what is
# written is what will be read. A project that carries its own copy of s0ma is
# already held on one version by its own dependencies, and is told so rather
# than given a second, quieter answer that would not be consulted.
# ---------------------------------------------------------------------------

OWN_TOOLCHAIN_MESSAGE = (
    "This project has its own copy of s0ma in its .venv, so it is already held "
    f"on one version by the project's own dependencies - a {PIN_FILENAME} file "
    "would change nothing here.\n"
    "To move this project to a different s0ma, change the s0ma packages in the "
    "project itself."
)


def write_pin(project: Path, version: str) -> Path:
    """Write the project's ``.s0ma-version`` file: one line, one newline."""
    path = project / PIN_FILENAME
    project.mkdir(parents=True, exist_ok=True)
    handle_fd, temporary = tempfile.mkstemp(dir=str(project), prefix=PIN_FILENAME + ".")
    try:
        with os.fdopen(handle_fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(version + "\n")
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    _chmod_best_effort(path, 0o644)
    return path


def version_exists(
    home: Path,
    version: str,
    *,
    env: Mapping[str, str] | None = None,
    opener: Callable[..., Any] | None = None,
    timeout: float | None = None,
) -> tuple[bool | None, str | None]:
    """Ask the control plane whether a version exists.

    Returns ``(True, None)``, ``(False, None)`` or ``(None, why_not_known)``.
    Not knowing is not a refusal: a machine with no key, or no network, can
    still pin a version it is sure about, and is told that the check did not
    happen rather than being stopped. With no key *why_not_known* is ``None``:
    most machines have no key, and a reason that names one only puzzles them.
    """
    values = environ(env)
    key, _ = license_key(values, home)
    if not key:
        return None, None
    config = load_config(home)
    try:
        base = cp_base_url(cp_host(values, config))
        fetch_manifest(base, key, version=version, timeout=timeout, opener=opener)
    except ControlPlaneError as failure:
        if failure.code == EXIT_USAGE:
            return False, None
        return None, plain_sentence(failure.message.splitlines()[0])
    except LauncherError as failure:
        return None, plain_sentence(failure.message.splitlines()[0])
    return True, None


def cmd_pin(args: argparse.Namespace) -> int:
    """Hold this project on one version of s0ma."""
    values = environ()
    home = s0ma_home(values)
    project = project_dir(values)
    version = str(getattr(args, "version", "") or "").strip()
    if not looks_like_version(version):
        say(
            f"`{version}` does not look like a version of s0ma. A version looks "
            f"like 0.18.0, so: {PROG} pin 0.18.0"
        )
        return EXIT_USAGE
    if bin_dir_of(project_venv(project)) is not None:
        say(OWN_TOOLCHAIN_MESSAGE)
        return EXIT_USAGE
    if not getattr(args, "offline", False):
        exists, unknown = version_exists(home, version, env=values)
        if exists is False:
            say(
                f"s0ma's control plane has no version {version}, so this project "
                "was left as it was. Run `" + PROG + " update --check` to see "
                "what the newest version is."
            )
            return EXIT_USAGE
        if exists is None and unknown:
            say(f"s0ma could not check whether {version} exists ({unknown}).")
        elif exists is None:
            say(f"s0ma could not check whether {version} exists.")
    path = write_pin(project, version)
    say(f"This project now stays on s0ma {version} until someone unpins it.")
    say(f"  Written to: {fwd(path)}")
    if version not in installed_versions(home):
        say(
            f"s0ma {version} is not installed on this machine yet. Run "
            f"`{PROG} install --version {version}` to get it."
        )
    say(f"Run `{PROG} unpin` here to follow the newest installed version again.")
    return EXIT_OK


def cmd_unpin(args: argparse.Namespace) -> int:
    """Let this project follow the newest installed version again."""
    del args
    values = environ()
    project = project_dir(values)
    if bin_dir_of(project_venv(project)) is not None:
        say(OWN_TOOLCHAIN_MESSAGE)
        return EXIT_USAGE
    path = project / PIN_FILENAME
    try:
        path.unlink()
    except FileNotFoundError:
        say(
            "There was nothing to remove: this project does not ask for a "
            f"particular version of s0ma ({fwd(path)} does not exist)."
        )
        return EXIT_OK
    except OSError as failure:
        raise LauncherError(
            EXIT_USAGE,
            f"s0ma could not remove {fwd(path)} ({_reason_of(failure)}). Delete "
            "the file by hand and this project will follow the newest version.",
        ) from failure
    say(
        "This project no longer asks for a particular version of s0ma, so it "
        "follows the newest one installed on this machine."
    )
    say(f"  Removed: {fwd(path)}")
    return EXIT_OK


# ---------------------------------------------------------------------------
# set: changing one of the launcher's own preferences.
#
# The Claude Code plugin asks nothing at install, so a preference lives in the
# launcher's own config file and is changed with ``set <name> <value>``. Each
# name is a row in SETTABLE with the values it takes: ``update``, and the two a
# person sets by saying so in Claude, ``use`` and ``studi0``. A later name is
# one more row. Nothing here opens a connection, and nothing here writes
# anywhere but the launcher's own config file.
# ---------------------------------------------------------------------------

#: What ``set`` may change, and the values each name takes.
SETTABLE: dict[str, tuple[str, ...]] = {
    "update": UPDATE_MODES,
    "use": USE_MODES,
    "studi0": STUDI0_MODES,
}

#: What each value of ``use`` and ``studi0`` means, in the words ``set`` and
#: ``prefs`` say it in.
PREFERENCE_WORDS: dict[str, dict[str, str]] = {
    "use": {
        "always": "s0ma on new work without being asked",
        "asked": "s0ma only when asked",
    },
    "studi0": {
        "always": "studi0 opened at the first build of each session",
        "offer": "studi0 offered once per project",
        "asked": "studi0 only when asked",
    },
}

#: Said for each name once its new value is saved.
SET_CONFIRMATIONS: dict[str, str] = {
    "update": "Saved. s0ma's update setting on this machine is now {value}.",
    "use": "Saved. s0ma's use setting on this machine is now {value}: {meaning}.",
    "studi0": "Saved. s0ma's studi0 setting on this machine is now {value}: {meaning}.",
}


def set_usage() -> str:
    """The one sentence ``set`` answers anything it cannot take with."""
    forms = " or ".join(
        f"`{PROG} set {name} <{'|'.join(values)}>`" for name, values in SETTABLE.items()
    )
    return f"Nothing was changed. Use {forms}."


def cmd_set(args: argparse.Namespace) -> int:
    """Save one preference in the launcher's config file."""
    name = str(args.name or "").strip().lower()
    value = str(args.value or "").strip().lower()
    allowed = SETTABLE.get(name)
    if allowed is None or value not in allowed:
        say(set_usage())
        return EXIT_USAGE
    values = environ()
    home = s0ma_home(values)
    config = load_config(home)
    config[name] = value
    save_config(home, config)
    meaning = PREFERENCE_WORDS.get(name, {}).get(value, "")
    say(SET_CONFIRMATIONS[name].format(value=value, meaning=meaning))
    if name == "update":
        chosen = values.get(ENV_UPDATE, "").strip().lower()
        if chosen in UPDATE_MODES and chosen != value:
            say(
                f"{ENV_UPDATE} is set to {chosen} where this ran, and while it is "
                "set it wins over this setting."
            )
    return EXIT_OK


# ---------------------------------------------------------------------------
# prefs: how this person wants s0ma used, here and on this machine.
#
# Two places hold a preference. The machine's are in the launcher's config
# file, set with ``set use`` and ``set studi0``. A project's are in its own
# ``.s0ma/preferences.json``, which Claude writes on a skill's instruction and
# this file only reads. What is in effect for a project is the project's value
# where it has one, and the machine's otherwise. ``prefs`` reads both and says
# so; it reads local files only, writes nothing, and repairs nothing.
# ---------------------------------------------------------------------------


def machine_use(config: Mapping[str, Any]) -> str:
    """The machine's ``use`` setting, or the default for anything else."""
    stored = config.get("use")
    return stored if isinstance(stored, str) and stored in USE_MODES else DEFAULT_USE_MODE


def machine_studi0(config: Mapping[str, Any]) -> str:
    """The machine's ``studi0`` setting, or the default for anything else."""
    stored = config.get("studi0")
    if isinstance(stored, str) and stored in STUDI0_MODES:
        return stored
    return DEFAULT_STUDI0_MODE


@dataclass(frozen=True)
class Preferences:
    """Everything a session needs to know about how s0ma is wanted here.

    *use_from* and *studi0_from* say where the value in effect came from:
    ``"project"`` or ``"machine"``. *s0ma_root* is the root of the s0ma
    project the project folder is in, or ``None``.
    """

    machine_use: str
    machine_studi0: str
    project: ProjectPreferences
    use: str
    use_from: str
    studi0: str
    studi0_from: str
    s0ma_root: Path | None


def read_preferences(config: Mapping[str, Any], project: Path) -> Preferences:
    """Put the machine's settings and the project's file together. Reads only."""
    own = read_project_preferences(project)
    use = machine_use(config)
    studi0 = machine_studi0(config)
    return Preferences(
        machine_use=use,
        machine_studi0=studi0,
        project=own,
        use=own.use or use,
        use_from="project" if own.use else "machine",
        studi0=own.studi0 or studi0,
        studi0_from="project" if own.studi0 else "machine",
        s0ma_root=s0ma_project_root(project),
    )


def machine_word(platform: str | None = None) -> str:
    """What a person calls this machine: a Mac, a PC, or a computer."""
    chosen = sys.platform if platform is None else platform
    if chosen.startswith("win"):
        return "PC"
    if chosen == "darwin":
        return "Mac"
    return "computer"


def prefs_report(
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
    project: Path | None = None,
) -> dict[str, Any]:
    """Gather what ``prefs`` knows. Local files only; nothing is written."""
    values = environ(env)
    base = s0ma_home(values) if home is None else home
    where = project_dir(values) if project is None else project
    prefs = read_preferences(read_json_quietly(config_path(base)), where)
    own = prefs.project
    return {
        "schema": PREFS_SCHEMA,
        "machine": {
            "config_file": fwd(config_path(base)),
            "use": prefs.machine_use,
            "studi0": prefs.machine_studi0,
        },
        "project": {
            "dir": fwd(where),
            "file": fwd(own.path),
            "file_exists": own.exists,
            "file_read": own.readable,
            "s0ma": PROJECT_OFF if own.off else "on",
            "use": own.use,
            "studi0": own.studi0,
        },
        "in_effect": {
            "use": prefs.use,
            "use_from": prefs.use_from,
            "studi0": prefs.studi0,
            "studi0_from": prefs.studi0_from,
        },
        "off_here": own.off,
        "s0ma_project": {
            "is": prefs.s0ma_root is not None,
            "root": fwd(prefs.s0ma_root) if prefs.s0ma_root is not None else None,
        },
    }


def prefs_summary(report: Mapping[str, Any], platform: str | None = None) -> str:
    """The two sentences a person is answered with when they ask for their settings."""
    machine = report["machine"]
    project = report["project"]
    head = (
        f"On this {machine_word(platform)}: {PREFERENCE_WORDS['use'][machine['use']]}, "
        f"{PREFERENCE_WORDS['studi0'][machine['studi0']]}."
    )
    if report["off_here"]:
        return f"{head} In this project: s0ma is off."
    own = [
        PREFERENCE_WORDS[name][project[name]]
        for name in ("use", "studi0")
        if project[name] is not None
    ]
    if not own:
        return f"{head} In this project: s0ma is on."
    return f"{head} In this project: s0ma is on, with {' and '.join(own)}."


def prefs_lines(report: Mapping[str, Any], platform: str | None = None) -> list[str]:
    """Render *report* for a person: the summary, then where each answer came from."""
    machine = report["machine"]
    project = report["project"]
    effect = report["in_effect"]
    if not project["file_exists"]:
        file_words = "not there, so nothing is set for this project"
    elif not project["file_read"]:
        file_words = "there, but it could not be read as settings, so it is not used"
    else:
        file_words = "read"
    own = ", ".join(
        f"{name} {project[name]}" for name in ("use", "studi0") if project[name] is not None
    )
    root = report["s0ma_project"]["root"]
    return [
        prefs_summary(report, platform),
        "",
        f"This {machine_word(platform)}:  use {machine['use']}, studi0 {machine['studi0']}"
        f" (saved in {machine['config_file']})",
        f"Project:       {project['dir']}",
        f"Its file:      {project['file']} - {file_words}",
        f"s0ma here:     {'off' if report['off_here'] else 'on'}",
        f"Set here:      {own or 'nothing'}",
        f"In effect:     use {effect['use']} (from this {effect['use_from']}), "
        f"studi0 {effect['studi0']} (from this {effect['studi0_from']})",
        f"s0ma project:  {'yes, at ' + root if root else 'no'}",
    ]


def cmd_prefs(args: argparse.Namespace) -> int:
    """Say how s0ma is wanted on this machine and in this project. Reads only."""
    report = prefs_report()
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return EXIT_OK
    for line in prefs_lines(report):
        print(line)
    return EXIT_OK


# ---------------------------------------------------------------------------
# activate: taking a license key, once, without showing it.
#
# The key is typed at a hidden prompt, checked once against the control plane,
# and written to one owner-readable file. It is never echoed, never a command-
# line argument (arguments are readable by every process on the machine), never
# written anywhere else, and never printed afterwards except as its last four
# characters.
# ---------------------------------------------------------------------------

ACTIVATE_PROMPT = "Paste your s0ma license key (it will not be shown): "

ACTIVATE_NEEDS_TERMINAL = (
    "`s0ma-launch activate` asks for your license key without showing it, which "
    "needs a real terminal, and this is not one.\n"
    "Open a terminal and run `s0ma-launch activate` there - or, in Claude "
    "Desktop, put the key in the s0ma extension's settings instead."
)


def _ask_for_key(prompt: str) -> str:
    """Read a key from a hidden prompt. The seam the tests replace."""
    return getpass.getpass(prompt)


def _stdin_is_a_terminal() -> bool:
    """Whether someone is actually sitting there to type. Never raises."""
    try:
        return bool(sys.stdin.isatty())
    except (AttributeError, ValueError, OSError):  # pragma: no cover - a closed stdin
        return False


def write_license_key(home: Path, key: str) -> Path:
    """Save the key, readable by its owner and nobody else where that is possible."""
    take_off_pending_removal(home, license_path(home))
    home.mkdir(parents=True, exist_ok=True)
    _chmod_best_effort(home, DIR_MODE)
    path = license_path(home)
    handle_fd, temporary = tempfile.mkstemp(dir=str(home), prefix=LICENSE_FILENAME + ".")
    try:
        with os.fdopen(handle_fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(key + "\n")
        _chmod_best_effort(Path(temporary), FILE_MODE)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    _chmod_best_effort(path, FILE_MODE)
    return path


def check_key(
    home: Path,
    key: str,
    *,
    env: Mapping[str, str] | None = None,
    opener: Callable[..., Any] | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Ask the control plane whether this key is any good. Once."""
    values = environ(env)
    config = load_config(home)
    base = cp_base_url(cp_host(values, config))
    answer = cp_get_json(
        key_check_url(base), key, base, timeout=timeout, opener=opener
    )
    if answer.get("ok") is not True:
        raise ControlPlaneError(
            EXIT_NO_KEY,
            KEY_REFUSED_MESSAGE,
            entitlement="invalid_key",
            notice=plain_sentence(answer.get("notice")),
        )
    return answer


def cmd_activate(args: argparse.Namespace) -> int:
    """Take a license key at a hidden prompt and save it on this machine."""
    del args
    values = environ()
    home = s0ma_home(values)
    if not _stdin_is_a_terminal():
        say(ACTIVATE_NEEDS_TERMINAL)
        return EXIT_USAGE
    try:
        typed = _ask_for_key(ACTIVATE_PROMPT)
    except (EOFError, KeyboardInterrupt):
        say("Nothing was typed, so nothing was saved.")
        return EXIT_USAGE
    key = typed.strip()
    if not key:
        say("Nothing was typed, so nothing was saved.")
        return EXIT_USAGE

    try:
        answer = check_key(home, key, env=values)
    except LauncherError as failure:
        record_failure(home, failure)
        say("Nothing was saved.")
        raise

    path = write_license_key(home, key)
    state = load_state(home)
    state["entitlement"] = "ok"
    state["last_error"] = None
    save_state(home, state)

    say("That key was accepted and is saved on this machine.")
    say(f"  Key:  {redact_key(key)}")
    say(f"  File: {fwd(path)}")
    if os.name == "posix":
        say("  Only you can read that file.")
    else:
        say(
            "  s0ma could not set the permissions on that file here, so check "
            "that the folder it is in is one only you can read."
        )
    plan = plain_sentence(answer.get("plan"), limit=40)
    if plan:
        say(f"  Plan: {plan}")
    notice = plain_sentence(answer.get("notice"))
    if notice:
        say(notice)
    say(f"Run `{PROG} install` to get s0ma, or {START_SKILL} in Claude.")
    return EXIT_OK


# ---------------------------------------------------------------------------
# uninstall: taking s0ma off this machine again, on the person's yes.
#
# The command was called ``remove`` before any release had it. The files it
# keeps in ``launcher`` (``remove-pending``, ``remove-python`` and
# ``remove-python-names``), the pending file's schema tag, and the hidden
# ``finish-removal`` keep that name on purpose: nobody sees them, and renaming
# files on disk would add risk and nothing else.
#
# Seven rules shape everything below:
#
# * **Only s0ma's own folder.** A removal refuses, and deletes nothing, when
#   s0ma's folder is the top of a disk, the person's home folder or a folder
#   above it, or a folder named with S0MA_HOME that the launcher never wrote
#   to. ``~/.s0ma`` is always s0ma's.
# * **By name, entry by entry.** Every path this command may delete is in
#   :data:`REMOVABLE`. Inside ``toolchains``, ``downloads`` and ``python`` only
#   entries whose names s0ma or uv makes there are deleted, one at a time.
#   Names are matched by listing the folder and comparing with exact case, so
#   ``downloads`` never matches ``Downloads``. Anything else is left where it
#   is and named, and its folder stays.
# * **A link is removed as a link.** On Windows a junction counts as one. No
#   walk and no delete goes through either.
# * **One run at a time.** The update lock is taken first.
# * **Nothing is half deleted.** A folder is renamed to ``<name>.removing``
#   before it is deleted. One that will not rename is in use: it stays whole,
#   and ``serve`` and ``install`` finish the job from
#   ``launcher/remove-pending``. The Python the launcher itself runs on is
#   deleted last. Windows will not delete it while it runs, so there the
#   launcher leaves it and writes ``launcher/remove-python``, and the plugin's
#   two Windows commands delete it at a moment no Python of theirs is running.
#   They ask the hidden ``finish-removal`` first, which says yes only when
#   that file is there, they and the launcher name the same folder, no
#   pending removal is left unfinished, and s0ma's folder passes every check
#   below. Just before it says yes it writes ``launcher/remove-python-names``,
#   the exact names of the entries uv made in ``python``, and the commands
#   delete nothing else.
# * **What is written again is the person's again.** A file the launcher
#   writes after a removal comes off the pending list, and a successful
#   install or update drops the list, ``launcher/remove-python`` and
#   ``launcher/remove-python-names``.
# * **Bookkeeping goes only from a real launcher folder.** The launcher's own
#   files in ``launcher`` are deleted only when that folder is a real folder,
#   never through a link or a junction in its place.
#
# ``status``, ``session-hint`` and the edit hooks never write or delete
# anything here.
# ---------------------------------------------------------------------------

#: The two things ``uninstall --yes`` can mean: the software only, or everything.
REMOVE_SOFTWARE = "software"
REMOVE_ALL = "all"

#: The schema tags on ``uninstall --check --format json`` and on the pending
#: file. The pending file's tag keeps the command's first name, as the files do.
REMOVE_CHECK_SCHEMA = "s0ma-launch-uninstall-check@1"
REMOVE_PENDING_SCHEMA = "s0ma-launch-remove-pending@1"

#: What a folder is renamed to just before it is deleted.
REMOVING_SUFFIX = ".removing"

#: The feedback function's files. It keeps them in ``~/.s0ma`` always, even
#: when ``S0MA_HOME`` moves the launcher's part elsewhere. A test holds these
#: names equal to the ones ``s0ma_dsl.feedback`` uses.
FEEDBACK_TOKEN_FILENAME = "feedback-token"
FEEDBACK_INSTALLATION_ID_FILENAME = "installation_id"
FEEDBACK_DRAFTS_DIRNAME = "feedback-drafts"
FEEDBACK_RECEIPTS_FILENAME = "feedback-receipts.jsonl"
#: One draft is one file named like this, in the drafts folder.
FEEDBACK_DRAFT_PATTERN = re.compile(r"\Afbd_[0-9a-f]{8}\.json\Z")

#: The log s0ma-mcp keeps in the person's cache folder when its telemetry is
#: switched on, relative to their home folder. This is where s0ma-mcp writes it
#: on every system when ``S0MA_MCP_TELEMETRY_SINK`` names no other place: its
#: home folder is ``HOME``, or ``USERPROFILE`` on Windows, as :func:`user_home`
#: reads them, and a test holds the two equal. ``uninstall --all --yes`` deletes
#: the log here, and only here: a log that variable moved is never looked for.
#: It is never in :data:`REMOVABLE` and never on the pending list, because
#: s0ma-mcp may write it again at any moment. :func:`telemetry_log` says
#: whether it may go.
TELEMETRY_PARTS = (".cache", "s0ma-mcp", "telemetry.jsonl")

#: The file that says a folder is s0ma's own. ``uninstall`` writes it into
#: ``launcher/`` before a software-only removal deletes ``state.json``, so a
#: later ``uninstall --all`` still knows the folder. ``--all`` deletes it.
HOME_MARKER_FILENAME = "s0ma-launch-home"
HOME_MARKER_TEXT = "This folder holds s0ma, and s0ma-launch put it here.\n"

#: What ``launcher/remove-python`` holds, always. The Windows commands only
#: ask whether the file is there. The launcher reads it for one thing: with
#: this exact text it keeps a custom folder known as s0ma's after
#: ``uninstall --all`` has deleted the files that proved it, as the home marker
#: does after ``uninstall``. Nothing reads a path or a name from it.
REMOVE_PYTHON_TEXT = (
    "s0ma-launch uninstall left the Python it runs on in this folder's python "
    "folder.\nThe s0ma plugin deletes it once nothing runs on it.\n"
)
#: The same file as the launcher wrote it while the command was called
#: ``remove``. A folder holding it with this text is still s0ma's.
REMOVE_PYTHON_OLD_TEXT = (
    "s0ma-launch remove left the Python it runs on in this folder's python "
    "folder.\nThe s0ma plugin deletes it once nothing runs on it.\n"
)

#: A wheel being downloaded: ``tempfile.mkstemp`` in :func:`download_wheel`
#: names it ``<wheel>.<random>.part``.
_DOWNLOAD_PART_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+-]*\.whl\.[A-Za-z0-9_]+\.part\Z")

#: A Python uv installed: ``<implementation>-<version>-<os>-<arch>-<libc>``,
#: for example ``cpython-3.12.12-macos-aarch64-none``. uv also makes a link
#: with the minor version only, ``cpython-3.12-macos-aarch64-none``.
_UV_PYTHON_RE = re.compile(
    r"\A(?:cpython|pypy|graalpy|pyodide)-[0-9]+\.[0-9]+[A-Za-z0-9.+]*"
    r"-[a-z0-9_]+-[a-z0-9_]+-[a-z0-9_]+\Z"
)

#: What uv keeps beside the Pythons in its install folder.
UV_PYTHON_BOOKKEEPING = (".gitignore", ".lock", ".temp")

#: Where a removable path is measured from.
PLACE_HOME = "home"  # s0ma's folder: S0MA_HOME, or ~/.s0ma
PLACE_FEEDBACK = "feedback"  # ~/.s0ma, always
PLACE_USER = "user"  # the person's own home folder, read and never written

#: How a removable path goes.
HOW_DELETE = "delete"  # a file, a folder and all it holds, or a link
HOW_EACH = "each"  # a folder whose entries go one by one, then the folder if empty
HOW_LAST = "last"  # the launcher's own bookkeeping, dealt with at the very end
HOW_IF_EMPTY = "if_empty"  # a folder, removed only when nothing is left in it

#: Windows marks a junction, and any other link, as a reparse point.
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400


def _without_removing(name: str) -> str:
    return name[: -len(REMOVING_SUFFIX)] if name.endswith(REMOVING_SUFFIX) else name


def is_toolchain_entry(name: str) -> bool:
    """A version folder, or its ``.partial`` or ``.removing`` form."""
    base = _without_removing(name)
    if base.endswith(PARTIAL_SUFFIX):
        base = base[: -len(PARTIAL_SUFFIX)]
    return looks_like_version(base)


def is_download_entry(name: str) -> bool:
    """A wheel the launcher downloaded, or one it was downloading."""
    base = _without_removing(name)
    return bool(_WHEEL_NAME_RE.match(base) or _DOWNLOAD_PART_RE.match(base))


def is_uv_python_entry(name: str) -> bool:
    """A Python uv installed for s0ma, or one of uv's own files beside them."""
    base = _without_removing(name)
    return base in UV_PYTHON_BOOKKEEPING or bool(_UV_PYTHON_RE.match(base))


@dataclass(frozen=True)
class Removable:
    """One path ``uninstall`` may delete: where it is, and when and how it goes.

    *mode* is :data:`REMOVE_SOFTWARE` for what goes on every removal and
    :data:`REMOVE_ALL` for what goes only with ``--all``. For a folder whose
    entries go one by one, *accepts* says which names are s0ma's.
    """

    place: str
    parts: tuple[str, ...]
    mode: str
    how: str = HOW_DELETE
    accepts: Callable[[str], bool] | None = None


#: Every path ``uninstall`` may delete inside s0ma's folders, in the order it
#: goes. This is the only place such a path is named. The one path outside
#: them, the tool-call log, is :data:`TELEMETRY_PARTS`, and is not on it.
REMOVABLE: tuple[Removable, ...] = (
    Removable(
        PLACE_HOME, (TOOLCHAINS_DIRNAME,), REMOVE_SOFTWARE, HOW_EACH, is_toolchain_entry
    ),
    Removable(
        PLACE_HOME, (DOWNLOADS_DIRNAME,), REMOVE_SOFTWARE, HOW_EACH, is_download_entry
    ),
    Removable(PLACE_HOME, (PYTHON_DIRNAME,), REMOVE_SOFTWARE, HOW_EACH, is_uv_python_entry),
    Removable(PLACE_HOME, (LAUNCHER_DIRNAME, STATE_FILENAME), REMOVE_SOFTWARE),
    Removable(
        PLACE_HOME, (LAUNCHER_DIRNAME, STATE_FILENAME + CORRUPT_SUFFIX), REMOVE_SOFTWARE
    ),
    Removable(
        PLACE_HOME, (LAUNCHER_DIRNAME, CONFIG_FILENAME + CORRUPT_SUFFIX), REMOVE_SOFTWARE
    ),
    Removable(PLACE_HOME, (LAUNCHER_DIRNAME, UPDATE_LOG_FILENAME), REMOVE_SOFTWARE),
    Removable(
        PLACE_HOME,
        (LAUNCHER_DIRNAME, UPDATE_LOG_FILENAME + UPDATE_LOG_OLD_SUFFIX),
        REMOVE_SOFTWARE,
    ),
    Removable(PLACE_HOME, (LICENSE_FILENAME,), REMOVE_ALL),
    Removable(PLACE_HOME, (LAUNCHER_DIRNAME, CONFIG_FILENAME), REMOVE_ALL),
    Removable(PLACE_HOME, (LAUNCHER_DIRNAME, HOME_MARKER_FILENAME), REMOVE_ALL),
    Removable(PLACE_FEEDBACK, (FEEDBACK_TOKEN_FILENAME,), REMOVE_ALL),
    Removable(PLACE_FEEDBACK, (FEEDBACK_INSTALLATION_ID_FILENAME,), REMOVE_ALL),
    Removable(PLACE_FEEDBACK, (FEEDBACK_DRAFTS_DIRNAME,), REMOVE_ALL),
    Removable(PLACE_FEEDBACK, (FEEDBACK_RECEIPTS_FILENAME,), REMOVE_ALL),
    Removable(PLACE_HOME, (LAUNCHER_DIRNAME, REMOVE_PENDING_FILENAME), REMOVE_SOFTWARE, HOW_LAST),
    Removable(PLACE_HOME, (LAUNCHER_DIRNAME, REMOVE_PYTHON_FILENAME), REMOVE_SOFTWARE, HOW_LAST),
    Removable(
        PLACE_HOME, (LAUNCHER_DIRNAME, REMOVE_PYTHON_NAMES_FILENAME), REMOVE_SOFTWARE, HOW_LAST
    ),
    Removable(PLACE_HOME, (LAUNCHER_DIRNAME, UPDATE_LOCK_FILENAME), REMOVE_SOFTWARE, HOW_LAST),
    Removable(PLACE_HOME, (LAUNCHER_DIRNAME,), REMOVE_SOFTWARE, HOW_IF_EMPTY),
    Removable(PLACE_HOME, (), REMOVE_ALL, HOW_IF_EMPTY),
    Removable(PLACE_FEEDBACK, (), REMOVE_ALL, HOW_IF_EMPTY),
)

REMOVE_NO_YES_MESSAGE = (
    f"Nothing was deleted. Run `{PROG} uninstall --check` to see what would go, "
    "then add --yes."
)
REMOVE_BUSY_MESSAGE = "s0ma is updating itself right now. Try again in a minute."
REMOVE_NOT_INSTALLED_LINE = "s0ma is not installed on this machine."
REMOVE_NOTHING_MESSAGE = f"{REMOVE_NOT_INSTALLED_LINE} There is nothing to remove."
REMOVAL_PENDING_WORDS = "not finished. What is left goes the next time s0ma starts."
#: What ``uninstall`` says about the tool-call log, by what it found there.
TELEMETRY_GOES_CHECK_LINE = "Tool-call log:  {path} (removed only with --all)"
TELEMETRY_REMOVED_LINE = "Removed the tool-call log: {path}"
#: A folder on the way to the log is a link, or the log itself is one.
TELEMETRY_LINK_LINE = "The tool-call log was left alone, because {link} is a link: {log}"
TELEMETRY_FILE_LINK_LINE = "The tool-call log was left alone, because it is a link: {log}"
TELEMETRY_LINK_CHECK_LINE = "Tool-call log:  left alone, because {link} is a link: {log}"
TELEMETRY_FILE_LINK_CHECK_LINE = "Tool-call log:  left alone, because it is a link: {log}"
TELEMETRY_NOT_A_FILE_LINE = "Left alone, because it is not a plain file: {path}"
REMOVE_FAILED_LINE = "Still there, because it could not be removed: {path}"
REMOVE_TOO_WIDE_LINE = (
    "Nothing was deleted, because s0ma's folder is set to {path}, and that is "
    "your home folder, a folder above it, or the top of a disk."
)
REMOVE_NOT_OURS_LINE = (
    f"Nothing was deleted, because nothing in {{path}} was put there by {PROG}."
)
REMOVE_UNREADABLE_LINE = "Left alone, because it could not be read: {path}"
REMOVE_OWN_PYTHON_LINE = (
    f"Still there, because {PROG} itself runs on it: {{path}}. Close Claude, then "
    "delete that folder."
)
REMOVE_OWN_PYTHON_CHECK_LINE = (
    f"Will stay, because {PROG} itself runs on it: {{path}}. Close Claude, then "
    "delete that folder."
)
#: The two lines above, for the Python the plugin's Windows commands delete.
REMOVE_OWN_PYTHON_LATER_LINE = (
    f"Not removed yet, because {PROG} itself runs on it: {{path}}. It goes once "
    "nothing runs on it, at the latest the next time Claude starts s0ma."
)
REMOVE_OWN_PYTHON_LATER_CHECK_LINE = (
    f"Removed after the rest, because {PROG} itself runs on it: {{path}}. It goes "
    "once nothing runs on it, at the latest the next time Claude starts s0ma."
)


@dataclass(frozen=True)
class RemovePlaces:
    """The folders a removal measures its paths from."""

    home: Path
    feedback: Path
    user: Path
    #: s0ma's folder must prove it is s0ma's: it was named with S0MA_HOME, or
    #: it is ``~/.s0ma`` but that is a link to somewhere else.
    custom: bool = False
    #: ``HOME``, or ``USERPROFILE`` on Windows, is set to a full path. When it
    #: is not, the tool-call log is not looked for at all.
    user_is_full_path: bool = True

    @property
    def separate(self) -> bool:
        """Whether the feedback files live somewhere other than s0ma's folder."""
        return not _same_path(self.home, self.feedback)

    def base(self, place: str) -> Path:
        return {PLACE_HOME: self.home, PLACE_FEEDBACK: self.feedback}.get(place, self.user)

    def path(self, item: Removable) -> Path:
        return self.base(item.place).joinpath(*item.parts)


def remove_places(env: Mapping[str, str] | None = None, home: Path | None = None) -> RemovePlaces:
    """Where this machine's s0ma lives. Reads the environment and touches nothing."""
    values = environ(env)
    person = user_home(values)
    named = values.get("USERPROFILE") if is_windows() else values.get("HOME")
    default = person / DEFAULT_HOME_DIRNAME
    chosen = s0ma_home(values) if home is None else home
    return RemovePlaces(
        home=chosen,
        feedback=default,
        user=person,
        custom=not _same_path(chosen, default) or _is_link(chosen),
        user_is_full_path=bool(named and os.path.isabs(named)),
    )


def _norm(path: Path | str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _same_path(first: Path, second: Path) -> bool:
    """Whether two paths name the same place, without following any link."""
    return _norm(first) == _norm(second)


def _shown(path: Path | str) -> str:
    """A path for a person to read, with forward slashes, as ``status`` prints one."""
    return fwd(path)


def _write_line(line: str, stream: Any) -> None:
    """Write one line, escaping only what *stream* cannot encode. Never raises for that.

    A name with bytes that are not text, or a console that is not UTF-8, gets
    a backslash escape for the characters it cannot show, and the rest of the
    line as it is.
    """
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        safe = line.encode(encoding, "backslashreplace").decode(encoding)
    except LookupError:
        safe = line.encode("ascii", "backslashreplace").decode("ascii")
    print(safe, file=stream)


def _is_link(path: Path) -> bool:
    """A symbolic link, or on Windows a junction or other reparse point.

    The reparse point is read from the file's attributes, so this holds on
    Python 3.11 too, where ``os.path.isjunction`` does not exist. Never raises.
    """
    try:
        info = os.lstat(path)
    except (OSError, ValueError):
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    if is_windows():
        attributes = getattr(info, "st_file_attributes", 0)
        return bool(attributes & _FILE_ATTRIBUTE_REPARSE_POINT)
    return False


def _lstat_mode(path: Path) -> int | None:
    try:
        return os.lstat(path).st_mode
    except (OSError, ValueError):
        return None


def _is_real_dir(path: Path) -> bool:
    """A folder that is not a link to one. Never raises."""
    mode = _lstat_mode(path)
    return mode is not None and stat.S_ISDIR(mode) and not _is_link(path)


def _is_plain_file(path: Path) -> bool:
    mode = _lstat_mode(path)
    return mode is not None and stat.S_ISREG(mode)


def _names(folder: Path, unreadable: list[Path] | None = None) -> set[str] | None:
    """The exact names in *folder*, or ``None`` when it cannot be listed."""
    try:
        with os.scandir(folder) as entries:
            return {entry.name for entry in entries}
    except (OSError, ValueError):
        if unreadable is not None and os.path.lexists(folder):
            unreadable.append(folder)
        return None


def _find(base: Path, parts: Sequence[str]) -> Path | None:
    """The path *parts* names under *base*, matched by listing, with exact case.

    ``None`` when a part is not there, when a folder on the way is a link, or
    when a folder cannot be read. *base* itself may be a link: it is the folder
    the person named.
    """
    current = base
    for index, part in enumerate(parts):
        if index > 0 and _is_link(current):
            return None
        names = _names(current)
        if names is None or part not in names:
            return None
        current = current / part
    return current


def _inside_or_same(inner: str, outer: str) -> bool:
    if inner == outer:
        return True
    prefix = outer if outer.endswith(os.sep) else outer + os.sep
    return inner.startswith(prefix)


def _too_wide(places: RemovePlaces) -> bool:
    """Whether s0ma's folder is a disk's top, the home folder, or above it."""
    homes = {_norm(places.home), os.path.normcase(os.path.realpath(places.home))}
    users = {_norm(places.user), os.path.normcase(os.path.realpath(places.user))}
    for home in homes:
        if os.path.dirname(home) == home:
            return True
        if any(_inside_or_same(user, home) for user in users):
            return True
    return False


def _read_small(path: Path) -> str | None:
    """The text of a small plain file, or ``None``. Never raises."""
    if not _is_plain_file(path):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read(MAX_JSON_BYTES)
    except (OSError, ValueError):
        return None


def _recognized(places: RemovePlaces) -> bool:
    """Whether s0ma's folder is one the launcher wrote to, judged by content.

    ``~/.s0ma`` is, unless it is a link. Any other folder is when its
    ``launcher`` folder holds one of these, as the launcher writes them:
    ``state.json`` with every key :func:`default_state` has, a
    ``remove-pending`` file with the launcher's schema, or the
    :data:`HOME_MARKER_FILENAME` or :data:`REMOVE_PYTHON_FILENAME` file with
    its exact text, or for the second its text from before the command was
    renamed. A file's name alone proves nothing: other programs use the same
    names.
    """
    if not places.custom:
        return True
    launcher = _find(places.home, (LAUNCHER_DIRNAME,))
    if launcher is None or not _is_real_dir(launcher):
        return False
    names = _names(launcher) or set()
    for name, texts in (
        (HOME_MARKER_FILENAME, (HOME_MARKER_TEXT,)),
        (REMOVE_PYTHON_FILENAME, (REMOVE_PYTHON_TEXT, REMOVE_PYTHON_OLD_TEXT)),
    ):
        if name in names and _read_small(launcher / name) in texts:
            return True
    for name in (STATE_FILENAME, REMOVE_PENDING_FILENAME):
        if name not in names:
            continue
        text = _read_small(launcher / name)
        try:
            parsed = json.loads(text) if text is not None else None
        except ValueError:
            parsed = None
        if not isinstance(parsed, dict):
            continue
        if name == STATE_FILENAME and set(default_state()) <= set(parsed):
            return True
        if name == REMOVE_PENDING_FILENAME and parsed.get("schema") == REMOVE_PENDING_SCHEMA:
            return True
    return False


def _write_home_marker(places: RemovePlaces) -> None:
    """Leave the file that keeps a custom folder known as s0ma's. Never raises."""
    if not places.custom:
        return
    launcher = _find(places.home, (LAUNCHER_DIRNAME,))
    if launcher is None or not _is_real_dir(launcher):
        return
    try:
        with open(launcher / HOME_MARKER_FILENAME, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(HOME_MARKER_TEXT)
    except OSError:
        pass


def remove_refusal(places: RemovePlaces) -> str | None:
    """The sentence that refuses a removal, or ``None`` when it may go ahead."""
    if _too_wide(places):
        return REMOVE_TOO_WIDE_LINE.format(path=_shown(places.home))
    if os.path.lexists(places.home) and _names(places.home) != set() and not _recognized(places):
        # An empty folder holds nothing to delete, so it needs no refusal.
        return REMOVE_NOT_OURS_LINE.format(path=_shown(places.home))
    return None


def tree_bytes(path: Path) -> int:
    """The size of *path* and everything under it.

    Walks with a list, not by recursion, and never through a link. Anything
    that cannot be read counts as nothing.
    """
    total = 0
    waiting = [path]
    while waiting:
        current = waiting.pop()
        mode = _lstat_mode(current)
        if mode is None or _is_link(current):
            continue
        if stat.S_ISDIR(mode):
            try:
                with os.scandir(current) as entries:
                    waiting.extend(Path(entry.path) for entry in entries)
            except (OSError, ValueError):
                continue
        elif stat.S_ISREG(mode):
            try:
                total += os.lstat(current).st_size
            except (OSError, ValueError):
                continue
    return total


def size_words(count: int) -> str:
    """A size for a person to read: 412 MB, 1.2 GB, 830 bytes."""
    if count < 1024:
        return "1 byte" if count == 1 else f"{count} bytes"
    value = float(count)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024
        if value < 1024 or unit == "TB":
            break
    if value < 10:
        return f"{value:.1f} {unit}"
    return f"{value:.0f} {unit}"


def _size_or_none(count: int) -> str:
    return size_words(count) if count else "none"


def _and_list(words: Sequence[str]) -> str:
    """``a``, ``a and b``, ``a, b and c``."""
    if len(words) <= 1:
        return "".join(words)
    return ", ".join(words[:-1]) + " and " + words[-1]


def _selected(item: Removable, mode: str) -> bool:
    """Whether *item* goes in a removal of this *mode*."""
    return item.mode == REMOVE_SOFTWARE or mode == REMOVE_ALL


def _own_interpreter_paths() -> list[str]:
    """Where the Python running this launcher lives, links resolved."""
    found: list[str] = []
    for text in (sys.base_prefix, sys.executable):
        if text:
            found.append(os.path.normcase(os.path.realpath(text)))
    return found


def _keeps_own_python() -> bool:
    """Whether the Python the launcher runs on must stay: on Windows it is in use."""
    return is_windows()


def _runs_launcher(entry: Path) -> bool:
    """Whether the launcher itself is running on the Python in *entry*."""
    real = os.path.normcase(os.path.realpath(entry))
    return any(_inside_or_same(own, real) for own in _own_interpreter_paths())


def _link_in_the_way(places: RemovePlaces) -> bool:
    """Whether s0ma's folder, or its ``launcher`` or ``python`` folder, is a link.

    The plugin's Windows commands delete nothing through any of the three, so
    nothing here asks them to.
    """
    return any(
        _is_link(path)
        for path in (
            places.home,
            places.home / LAUNCHER_DIRNAME,
            places.home / PYTHON_DIRNAME,
        )
    )


def _python_goes_later(places: RemovePlaces, own: Path | None) -> bool:
    """Whether the plugin's Windows commands are to delete *own* once nothing runs on it.

    *own* is the Python the launcher runs on, as :func:`plan_removal` found it.
    Only on Windows, only for an entry uv made directly inside s0ma's own
    ``python`` folder, only when no link is in the way, and only when s0ma's
    folder has no ``%`` in it, since :func:`finish_removal_answer` says no to
    such a folder.
    """
    if own is None or not _keeps_own_python() or _link_in_the_way(places):
        return False
    if "%" in str(places.home):
        return False
    python = places.home / PYTHON_DIRNAME
    return (
        _is_real_dir(python)
        and _same_path(own.parent, python)
        and is_uv_python_entry(own.name)
    )


def _real_launcher_dir(home: Path) -> Path | None:
    """s0ma's ``launcher`` folder, found by listing, or ``None`` when it is missing or a link."""
    launcher = _find(home, (LAUNCHER_DIRNAME,))
    if launcher is None or not _is_real_dir(launcher):
        return None
    return launcher


def _drop_launcher_file(home: Path, name: str) -> None:
    """Delete ``launcher/<name>``, a file or a link, as itself. Never raises.

    Nothing is deleted when the ``launcher`` folder is a link or a junction,
    so a file of that name in the folder it points to is never touched.
    """
    launcher = _real_launcher_dir(home)
    if launcher is None:
        return
    path = launcher / name
    if _is_link(path) or _is_plain_file(path):
        try:
            os.unlink(path)
        except OSError:
            pass


def _write_launcher_file_new(home: Path, name: str, data: bytes) -> bool:
    """Write ``launcher/<name>`` as a new file holding *data*. Never raises.

    Only in a real ``launcher`` folder. A file or a link already at that name
    is removed as itself first, and the file is created with ``O_EXCL``, so
    nothing is written through a link. A file left half written is removed.
    """
    launcher = _real_launcher_dir(home)
    if launcher is None:
        return False
    path = launcher / name
    try:
        if _is_link(path) or _is_plain_file(path):
            os.unlink(path)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        descriptor = os.open(path, flags, FILE_MODE)
    except (OSError, ValueError):
        return False
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
    except (OSError, ValueError):
        _drop_launcher_file(home, name)
        return False
    return True


def _write_python_trigger(places: RemovePlaces) -> bool:
    """Leave ``launcher/remove-python`` with its fixed text. Never raises.

    A link already at that name is removed as a link first, and the file is
    made new, so nothing is written through a link.
    """
    launcher = _real_launcher_dir(places.home)
    if launcher is None:
        return False
    if _read_small(launcher / REMOVE_PYTHON_FILENAME) == REMOVE_PYTHON_TEXT:
        return True
    return _write_launcher_file_new(
        places.home, REMOVE_PYTHON_FILENAME, REMOVE_PYTHON_TEXT.encode("utf-8")
    )


def _drop_python_trigger(home: Path) -> None:
    """Take ``launcher/remove-python`` and its list of names away. Never raises.

    Each goes as a file or a link, and only from a real ``launcher`` folder.
    ``install`` and ``update`` call this as soon as they hold the update lock,
    whether or not they then succeed: the plugin's Windows commands look for
    the file again before each folder they rename, so they stop before uv
    starts on a Python they would delete.
    """
    _drop_launcher_file(home, REMOVE_PYTHON_FILENAME)
    _drop_launcher_file(home, REMOVE_PYTHON_NAMES_FILENAME)


def python_names_to_finish(places: RemovePlaces) -> list[str] | None:
    """The entries the plugin's Windows commands may delete in s0ma's ``python`` folder.

    Exactly the names directly inside that folder which
    :func:`is_uv_python_entry` accepts, ``.removing`` ones included, spelled
    as the folder lists them, sorted. An empty list when there is no
    ``python`` folder, or it is not a folder. ``None`` when it is a link,
    cannot be listed, or is there only under another case, since then the
    commands and the launcher could be looking at different things.
    """
    python = _find(places.home, (PYTHON_DIRNAME,))
    if python is None:
        there = os.path.lexists(places.home / PYTHON_DIRNAME)
        return None if there else []
    if _is_link(python):
        return None
    if not _is_real_dir(python):
        return []
    names = _names(python)
    if names is None:
        return None
    return sorted(name for name in names if name.isascii() and is_uv_python_entry(name))


def _write_python_names(places: RemovePlaces) -> bool:
    """Write ``launcher/remove-python-names`` afresh, one name a line. Never raises.

    The lines end in ``\\r\\n``, for the Windows commands that read them.
    """
    names = python_names_to_finish(places)
    if names is None:
        return False
    data = "".join(name + "\r\n" for name in names).encode("ascii")
    return _write_launcher_file_new(places.home, REMOVE_PYTHON_NAMES_FILENAME, data)


def _settle_python_trigger(places: RemovePlaces, own: Path | None, *, allowed: bool) -> bool:
    """Leave the file that asks for *own* to go, or take a stale one away.

    *allowed* is whether the removal passed every refusal before it deleted
    anything. Returns whether the file is there afterwards. Never raises.
    """
    if allowed and _python_goes_later(places, own):
        return _write_python_trigger(places)
    if own is None:
        _drop_python_trigger(places.home)
    return False


@dataclass
class RemovePlan:
    """What a removal of one mode would do, worked out by listing, deleting nothing."""

    targets: list[tuple[Removable, Path]]
    unknown: list[Path]
    unreadable: list[Path]
    own_python: Path | None = None


def plan_removal(places: RemovePlaces, mode: str) -> RemovePlan:
    """Every path a removal of *mode* would delete, and what it would leave."""
    plan = RemovePlan(targets=[], unknown=[], unreadable=[])
    for item in REMOVABLE:
        if not _selected(item, mode) or item.how not in (HOW_DELETE, HOW_EACH):
            continue
        base = places.base(item.place)
        if not os.path.isdir(base):
            continue
        path = _find(base, item.parts)
        if item.how == HOW_DELETE:
            if path is not None:
                plan.targets.append((item, path))
            parent = _find(base, item.parts[:-1])
            renamed = item.parts[-1] + REMOVING_SUFFIX
            if parent is not None and renamed in (_names(parent) or set()):
                plan.targets.append((item, parent / renamed))
            continue
        if path is None:
            continue
        if _is_link(path):
            plan.targets.append((item, path))
            continue
        if not _is_real_dir(path):
            plan.unknown.append(path)
            continue
        names = _names(path, plan.unreadable)
        if names is None:
            continue
        accepts = item.accepts or (lambda _name: False)
        for name in sorted(names):
            entry = path / name
            if not accepts(name):
                plan.unknown.append(entry)
            elif item.parts == (PYTHON_DIRNAME,) and _runs_launcher(entry):
                plan.own_python = entry
                if not _keeps_own_python():
                    plan.targets.append((item, entry))
            else:
                plan.targets.append((item, entry))
    return plan


def _known_names(places: RemovePlaces, folder: Path) -> set[str]:
    """The names directly inside *folder* that :data:`REMOVABLE` accounts for."""
    names: set[str] = set()
    for item in REMOVABLE:
        for depth in range(len(item.parts)):
            inside = places.base(item.place).joinpath(*item.parts[:depth])
            if _same_path(inside, folder):
                names.add(item.parts[depth])
                if item.how == HOW_DELETE and depth == len(item.parts) - 1:
                    names.add(item.parts[depth] + REMOVING_SUFFIX)
                break
    return names


def unknown_paths(places: RemovePlaces, unreadable: list[Path] | None = None) -> list[Path]:
    """What s0ma did not put in its own folder, its launcher folder, or ``~/.s0ma``.

    A ``launcher`` folder that is a link counts too: what is behind it is not
    s0ma's to touch.
    """
    found: list[Path] = []
    folders = [places.home]
    launcher = _find(places.home, (LAUNCHER_DIRNAME,))
    if launcher is not None:
        if _is_link(launcher):
            found.append(launcher)
        elif _is_real_dir(launcher):
            folders.append(launcher)
    if places.separate:
        folders.append(places.feedback)
    for folder in folders:
        if not os.path.isdir(folder):
            continue
        names = _names(folder, unreadable)
        if names is None:
            continue
        known = _known_names(places, folder)
        found.extend(folder / name for name in sorted(names) if name not in known)
    return found


def _installed_with_sizes(plan: RemovePlan) -> list[dict[str, Any]]:
    """Each whole version the plan would delete, oldest first, with its size."""
    versions = []
    for item, path in plan.targets:
        if item.parts != (TOOLCHAINS_DIRNAME,) or not _is_real_dir(path):
            continue
        name = path.name
        if name.endswith((PARTIAL_SUFFIX, REMOVING_SUFFIX)):
            continue
        if COMPLETE_MARKER in (_names(path) or set()):
            versions.append(name)
    by_name = {
        path.name: path for item, path in plan.targets if item.parts == (TOOLCHAINS_DIRNAME,)
    }
    return [
        {"version": version, "bytes": tree_bytes(by_name[version])}
        for version in sorted(versions, key=version_sort_key)
    ]


def _bytes_of(plan: RemovePlan, parts: tuple[str, ...] | None = None) -> int:
    return sum(
        tree_bytes(path) for item, path in plan.targets if parts is None or item.parts == parts
    )


def _unsent_drafts(feedback: Path) -> int:
    """How many feedback reports were written here and never sent."""
    folder = _find(feedback, (FEEDBACK_DRAFTS_DIRNAME,))
    if folder is None or not _is_real_dir(folder):
        return 0
    return sum(1 for name in (_names(folder) or set()) if FEEDBACK_DRAFT_PATTERN.match(name))


def _pending_record(home: Path) -> dict[str, Any] | None:
    """The pending file's contents when they have the right shape, else ``None``."""
    record = read_json_quietly(remove_pending_path(home))
    if record.get("schema") != REMOVE_PENDING_SCHEMA:
        return None
    if record.get("mode") not in (REMOVE_SOFTWARE, REMOVE_ALL):
        return None
    if not isinstance(record.get("paths"), list):
        return None
    return record


def removal_pending(home: Path) -> bool:
    """Whether a removal is waiting to finish. A spoiled pending file is none."""
    return _pending_record(home) is not None


@dataclass(frozen=True)
class TelemetryLog:
    """The tool-call log at :data:`TELEMETRY_PARTS`, as ``uninstall`` finds it."""

    path: Path
    #: Something is at that path, seen through a linked folder on the way too.
    there: bool = False
    #: A plain file, reached through real folders, every name matched with
    #: exact case: ``uninstall --all --yes`` may delete it.
    goes: bool = False
    #: The first of ``.cache``, ``.cache/s0ma-mcp`` and the log itself that is
    #: a link or a junction. Nothing there is deleted.
    link: Path | None = None


def telemetry_log(places: RemovePlaces) -> TelemetryLog:
    """Where the tool-call log is, and whether ``--all --yes`` may delete it. Reads only.

    Each name is matched by listing its folder, with exact case, as every
    other path ``uninstall`` deletes is. A folder that cannot be listed, or a
    name that is there only under another case, means the log is not looked
    at any further. When ``HOME``, or ``USERPROFILE`` on Windows, is empty or
    not a full path, the log is not looked for at all, and nothing says
    anything about it. Never raises.
    """
    path = places.user.joinpath(*TELEMETRY_PARTS)
    if not places.user_is_full_path:
        return TelemetryLog(path=path)
    current = places.user
    for part in TELEMETRY_PARTS:
        names = _names(current)
        if names is None or part not in names:
            return TelemetryLog(path=path)
        current = current / part
        if _is_link(current):
            return TelemetryLog(path=path, there=os.path.lexists(path), link=current)
    return TelemetryLog(path=path, there=True, goes=_is_plain_file(current))


def _telemetry_bytes(log: TelemetryLog) -> int:
    """The log's size when it may go, else nothing. Never raises."""
    if not log.goes:
        return 0
    try:
        return os.lstat(log.path).st_size
    except (OSError, ValueError):
        return 0


def _telemetry_left_lines(log: TelemetryLog) -> list[str]:
    """Name a log that is there and that ``--all --yes`` leaves where it is."""
    if not log.there or log.goes:
        return []
    if log.link is not None:
        return [_telemetry_link_line(log, TELEMETRY_LINK_LINE, TELEMETRY_FILE_LINK_LINE)]
    return [TELEMETRY_NOT_A_FILE_LINE.format(path=_shown(log.path))]


def _telemetry_link_line(log: TelemetryLog, folder: str, itself: str) -> str:
    """Name the link that keeps the log where it is, and the log, as they are named."""
    if log.link is None or log.link == log.path:
        return itself.format(log=_shown(log.path))
    return folder.format(link=_shown(log.link), log=_shown(log.path))


def remove_report(places: RemovePlaces) -> dict[str, Any]:
    """Everything ``uninstall --check`` knows. Reads only, and never the network.

    The JSON shape is stable, because a skill reads it: the keys below keep
    their names and meanings, and a new fact gets a new key. Whether a key is
    saved is not one of them: a saved key counts as a setting.
    """
    log = telemetry_log(places)
    report: dict[str, Any] = {
        "schema": REMOVE_CHECK_SCHEMA,
        "home": fwd(places.home),
        "home_exists": os.path.lexists(places.home),
        "feedback_home": fwd(places.feedback),
        "refused": remove_refusal(places),
        "installed": [],
        "downloads_bytes": 0,
        "python_bytes": 0,
        "software_bytes": 0,
        "total_bytes": 0,
        "settings_saved": False,
        "unsent_feedback_drafts": 0,
        "telemetry_file": fwd(log.path) if log.there else None,
        "telemetry_file_goes_with_all": False,
        "unknown": [],
        "unreadable": [],
        "launcher_python": None,
        "launcher_python_removed_later": False,
        "removal_pending": False,
        "software_present": False,
        "nothing_to_remove": True,
    }
    if report["refused"] is not None:
        return report
    software = plan_removal(places, REMOVE_SOFTWARE)
    everything = plan_removal(places, REMOVE_ALL)
    unreadable = list(everything.unreadable)
    unknown = unknown_paths(places, unreadable) + everything.unknown
    pending = removal_pending(places.home)
    own = everything.own_python
    report.update(
        {
            "installed": _installed_with_sizes(software),
            "downloads_bytes": _bytes_of(software, (DOWNLOADS_DIRNAME,)),
            "python_bytes": _bytes_of(software, (PYTHON_DIRNAME,)),
            "software_bytes": _bytes_of(software),
            "total_bytes": _bytes_of(everything) + _telemetry_bytes(log),
            "settings_saved": _settings_saved(places),
            "unsent_feedback_drafts": _unsent_drafts(places.feedback),
            "telemetry_file_goes_with_all": log.goes,
            "unknown": [fwd(path) for path in unknown],
            "unreadable": [fwd(path) for path in unreadable],
            "launcher_python": fwd(own) if own is not None and _keeps_own_python() else None,
            "launcher_python_removed_later": _python_goes_later(places, own),
            "removal_pending": pending,
            "software_present": bool(software.targets) or pending,
            "nothing_to_remove": not everything.targets and not pending and not log.goes,
        }
    )
    return report


def _settings_saved(places: RemovePlaces) -> bool:
    """Whether ``uninstall --yes`` keeps anything of the person's in s0ma's folder.

    Both files it keeps there count: the launcher's settings, and a saved key.
    Nothing ``uninstall`` prints or reports names a key.
    """
    return any(
        _find(places.home, parts) is not None
        for parts in ((LAUNCHER_DIRNAME, CONFIG_FILENAME), (LICENSE_FILENAME,))
    )


def _telemetry_check_lines(log: TelemetryLog) -> list[str]:
    """What ``uninstall --check`` says about the tool-call log."""
    if log.goes:
        return [TELEMETRY_GOES_CHECK_LINE.format(path=_shown(log.path))]
    if log.there and log.link is not None:
        return [
            _telemetry_link_line(log, TELEMETRY_LINK_CHECK_LINE, TELEMETRY_FILE_LINK_CHECK_LINE)
        ]
    return [f"Tool-call log:  {line[0].lower()}{line[1:]}" for line in _telemetry_left_lines(log)]


def _own_python_line(path: Path | str, *, later: bool, check: bool) -> str:
    """The line about the Python the launcher runs on, which it does not delete itself."""
    if later:
        template = REMOVE_OWN_PYTHON_LATER_CHECK_LINE if check else REMOVE_OWN_PYTHON_LATER_LINE
    else:
        template = REMOVE_OWN_PYTHON_CHECK_LINE if check else REMOVE_OWN_PYTHON_LINE
    return template.format(path=_shown(path))


def _own_python_lines(report: Mapping[str, Any], *, check: bool) -> list[str]:
    if not report["launcher_python"]:
        return []
    return [
        _own_python_line(
            report["launcher_python"],
            later=bool(report["launcher_python_removed_later"]),
            check=check,
        )
    ]


def _feedback_files_saved(places: RemovePlaces) -> bool:
    """Whether any of the feedback function's files is on this machine."""
    return any(
        _find(places.feedback, item.parts) is not None
        for item in REMOVABLE
        if item.place == PLACE_FEEDBACK and item.parts
    )


def remove_check_lines(report: Mapping[str, Any], places: RemovePlaces) -> list[str]:
    """Render *report* for a person to read."""
    if report["refused"] is not None:
        return [report["refused"]]
    log = telemetry_log(places)
    if report["nothing_to_remove"] and not report["unknown"] and not report["unreadable"]:
        return [
            REMOVE_NOTHING_MESSAGE,
            *_telemetry_check_lines(log),
            *_own_python_lines(report, check=True),
        ]
    installed = report["installed"]
    if installed:
        versions = ", ".join(
            f"{entry['version']} ({size_words(entry['bytes'])})" for entry in installed
        )
    else:
        versions = "none"
    drafts = report["unsent_feedback_drafts"]
    lines = [f"s0ma's folder:  {_shown(report['home'])}"]
    if places.separate:
        lines.append(f"Feedback files: {_shown(report['feedback_home'])}")
    lines += [
        f"Installed:      {_shown(versions)}",
        f"Downloads:      {_size_or_none(report['downloads_bytes'])}",
        f"Python:         {_size_or_none(report['python_bytes'])} (the Python fetched for s0ma)",
    ]
    lines += [
        f"Settings:       {'saved' if report['settings_saved'] else 'not saved'}",
        f"Reports:        {drafts} written and not sent",
    ]
    lines += _telemetry_check_lines(log)
    if report["removal_pending"]:
        lines.append(f"Removal:        {REMOVAL_PENDING_WORDS}")
    for path in report["unknown"]:
        lines.append(f"Not s0ma's:     {_shown(path)} (left alone)")
    for path in report["unreadable"]:
        lines.append(f"Not readable:   {_shown(path)} (left alone)")
    lines += _own_python_lines(report, check=True)
    kept = []
    if report["settings_saved"]:
        kept.append("settings")
    if _feedback_files_saved(places):
        kept.append("feedback files")
    keeping = f" and keep your {_and_list(kept)}" if kept else ""
    lines += [
        "Nothing was deleted.",
        f"To remove the software{keeping} "
        f"({size_words(report['software_bytes'])}): {PROG} uninstall --yes",
        f"To remove everything ({size_words(report['total_bytes'])}): "
        f"{PROG} uninstall --all --yes",
    ]
    return lines


def _retry_writable(function: Callable[[str], Any], path: str, error: BaseException) -> None:
    """Make one read-only file writable and try the failed step once more.

    Windows refuses to delete a file marked read-only. Clearing that mark is
    all it takes. Only a delete step is tried again. A link is never touched:
    changing a link's mode changes what it points to, which may be outside
    s0ma's folder. Anything else that failed fails again, with the error it
    first gave.
    """
    if function not in (os.unlink, os.remove, os.rmdir):
        raise error  # only a delete is tried again, never a read of a folder
    if not isinstance(error, PermissionError) or _is_link(Path(path)):
        raise error
    try:
        mode = os.lstat(path).st_mode
        os.chmod(path, stat.S_IMODE(mode) | stat.S_IWRITE)
    except OSError:
        raise error from None
    function(path)


def _remove_tree_writable(path: Path) -> None:
    """:func:`shutil.rmtree`, with a read-only file made writable and retried."""
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_retry_writable)
    else:

        def on_error(function: Callable[[str], Any], name: str, info: Any) -> None:
            _retry_writable(function, name, info[1])

        shutil.rmtree(path, onerror=on_error)


def _unlink_writable(path: Path) -> None:
    """Delete one file, making it writable once if it is read-only."""
    try:
        os.unlink(path)
    except PermissionError as error:
        _retry_writable(os.unlink, str(path), error)


def _delete_target(path: Path, *, version: bool = False) -> Path | None:
    """Delete one path by name. ``None`` when it is gone, else what is left.

    A link goes as a link. A folder is renamed to ``<name>.removing`` first
    and then deleted: if it will not rename it is in use and stays whole, and
    if it will not delete all the way the renamed folder is what is left. For
    a version, its ``.complete`` marker goes before anything else, so what is
    left can never be started. A read-only file is made writable and tried
    once more.
    """
    try:
        if _is_link(path):
            try:
                os.unlink(path)
            except OSError:
                os.rmdir(path)  # a junction, or a link to a folder, on Windows
            return None if not os.path.lexists(path) else path
        mode = _lstat_mode(path)
        if mode is None:
            return None
        if not stat.S_ISDIR(mode):
            _unlink_writable(path)
            return None if not os.path.lexists(path) else path
    except FileNotFoundError:
        return None
    except OSError:
        return path
    if version:
        try:
            os.unlink(path / COMPLETE_MARKER)
        except OSError:
            pass
    moving = path
    if not path.name.endswith(REMOVING_SUFFIX):
        moving = path.with_name(path.name + REMOVING_SUFFIX)
        if os.path.lexists(moving) and _delete_target(moving) is not None:
            return path
        try:
            os.rename(path, moving)
        except OSError:
            return path
    try:
        _remove_tree_writable(moving)
    except FileNotFoundError:
        return None
    except OSError:
        return moving if os.path.lexists(moving) else None
    return None if not os.path.lexists(moving) else moving


def _remove_if_empty(path: Path) -> None:
    """Remove a folder only when nothing is left in it. Never raises."""
    if _is_link(path):
        return
    try:
        os.rmdir(path)
    except OSError:
        pass


#: Whether this system can open a folder and look up, check and delete names
#: inside the folder it opened. Read once, when the launcher starts, so it
#: says what the system offers and nothing a test stands in for.
_DELETES_BY_FOLDER_HANDLE = (
    os.open in os.supports_dir_fd
    and os.stat in os.supports_dir_fd
    and os.unlink in os.supports_dir_fd
    and os.rmdir in os.supports_dir_fd
    and os.stat in os.supports_follow_symlinks
    and hasattr(os, "O_DIRECTORY")
    and hasattr(os, "O_NOFOLLOW")
)


def _deletes_by_folder_handle() -> bool:
    """Whether the tool-call log is deleted through handles on its folders.

    Every system but Windows can. Windows compares its folders instead, in
    :func:`_delete_log_by_identity`.
    """
    return _DELETES_BY_FOLDER_HANDLE


def _close_handles(handles: list[int]) -> None:
    """Close every handle, the last opened first, without ever raising."""
    for handle in reversed(handles):
        try:
            os.close(handle)
        except OSError:
            pass


def _delete_log_by_handle(user: Path) -> bool:
    """Delete the tool-call log inside folders opened one by one. Never raises.

    The home folder is opened as it is named, since the person may have made
    it a link. ``.cache`` is opened inside it, and ``s0ma-mcp`` inside that,
    and each open refuses a link and anything that is not a folder. The log
    is checked to be a plain file, and deleted, inside the folder opened
    last, so a folder swapped for a link after :func:`telemetry_log` looked
    cannot send the delete anywhere else. Its mode is never changed: on
    these systems a read-only file does not block a delete. Then
    ``s0ma-mcp`` is removed from inside ``.cache`` when it is still the
    folder opened and nothing is left in it. Every handle is closed.

    Returns whether the log is gone: deleted here, or already gone when it
    was looked for, because another run took it.
    """
    cache_name, folder_name, file_name = TELEMETRY_PARTS
    as_folder = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0)
    no_link = as_folder | getattr(os, "O_NOFOLLOW", 0)
    handles: list[int] = []
    try:
        try:
            handles.append(os.open(user, as_folder))
            handles.append(os.open(cache_name, no_link, dir_fd=handles[-1]))
            handles.append(os.open(folder_name, no_link, dir_fd=handles[-1]))
            cache, folder = handles[1], handles[2]
            found = os.stat(file_name, dir_fd=folder, follow_symlinks=False)
            if not stat.S_ISREG(found.st_mode):
                return False
            os.unlink(file_name, dir_fd=folder)
        except FileNotFoundError:
            return True
        except (OSError, ValueError):
            return False
        try:
            here = os.stat(folder_name, dir_fd=cache, follow_symlinks=False)
            opened = os.fstat(folder)
            if stat.S_ISDIR(here.st_mode) and (here.st_dev, here.st_ino) == (
                opened.st_dev,
                opened.st_ino,
            ):
                os.rmdir(folder_name, dir_fd=cache)
        except (OSError, ValueError):
            pass
        return True
    finally:
        _close_handles(handles)


def _is_reparse(info: os.stat_result) -> bool:
    """Whether Windows marks what *info* describes as a link or a junction."""
    attributes = getattr(info, "st_file_attributes", 0)
    return is_windows() and bool(attributes & _FILE_ATTRIBUTE_REPARSE_POINT)


def _folder_identity(path: Path) -> tuple[int, int] | None:
    """A real folder's device and inode number, read without following a link.

    ``None`` when *path* is a link, a junction, or not a folder. Raises
    :class:`OSError` when it cannot be read.
    """
    info = os.stat(path, follow_symlinks=False)
    if not stat.S_ISDIR(info.st_mode) or _is_reparse(info):
        return None
    return info.st_dev, info.st_ino


def _unlink_log(path: Path) -> None:
    """Delete the log file by name.

    Only on Windows, where a read-only file cannot be deleted, is it made
    writable and tried once more. Anywhere else its mode is never changed.
    """
    if is_windows():
        _unlink_writable(path)
    else:
        os.unlink(path)


def _delete_log_by_identity(user: Path) -> bool:
    """Delete the tool-call log where folders cannot be opened as handles. Never raises.

    That is Windows. ``.cache`` and ``.cache/s0ma-mcp`` are read without
    following a link, before the log is checked to be a plain file and again
    after. When either is not a real folder, or is not the same folder the
    second time, nothing is deleted. Then ``s0ma-mcp`` is removed when both
    are still the same folders and nothing is left in it. Returns whether the
    log is gone, as :func:`_delete_log_by_handle` does.
    """
    folders = (user / TELEMETRY_PARTS[0], user.joinpath(*TELEMETRY_PARTS[:2]))
    path = user.joinpath(*TELEMETRY_PARTS)
    try:
        before = [_folder_identity(folder) for folder in folders]
        if None in before:
            return False
        found = os.stat(path, follow_symlinks=False)
        if not stat.S_ISREG(found.st_mode) or _is_reparse(found):
            return False
        if [_folder_identity(folder) for folder in folders] != before:
            return False
        _unlink_log(path)
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return False
    if os.path.lexists(path):
        return False
    try:
        if [_folder_identity(folder) for folder in folders] == before:
            os.rmdir(folders[1])
    except (OSError, ValueError):
        pass
    return True


def _delete_telemetry_log(places: RemovePlaces) -> tuple[TelemetryLog, bool]:
    """Delete the tool-call log, then its folder when that is left empty. Never raises.

    Only for ``uninstall --all --yes``, once every refusal has passed. The log
    is looked at again here, just before it goes, and goes only when
    :func:`telemetry_log` says it may: one plain file, reached through real
    folders. Where the system can, it is deleted through handles on those
    folders, in :func:`_delete_log_by_handle`. On Windows the folders are
    compared before and after the log is checked, in
    :func:`_delete_log_by_identity`. Either way a folder swapped for a link in
    the meantime leaves what is behind the link alone. Then
    ``.cache/s0ma-mcp`` goes when nothing is left in it. ``.cache`` itself,
    and everything else in it, is never touched.

    Returns what was found and whether the log is gone. A log that was
    already gone counts as removed: another run took it. A log that stays is
    looked at once more, so what is said about it is what is there now. It is
    never put on the pending list: s0ma-mcp may write it again.
    """
    log = telemetry_log(places)
    if not log.goes:
        return log, False
    if _deletes_by_folder_handle():
        gone = _delete_log_by_handle(places.user)
    else:
        gone = _delete_log_by_identity(places.user)
    if gone:
        return log, True
    return telemetry_log(places), False


@dataclass
class RemoveOutcome:
    """What one removal did, for the lines that report it."""

    mode: str
    busy: bool = False
    removed_bytes: int = 0
    versions: tuple[str, ...] = ()
    left: tuple[Path, ...] = ()
    failed: tuple[Path, ...] = ()
    pending_written: bool = True
    left_alone: tuple[Path, ...] = ()
    unreadable: tuple[Path, ...] = ()
    own_python: Path | None = None
    #: Whether ``launcher/remove-python`` was left for the Windows commands.
    own_python_later: bool = False
    #: The tool-call log as a removal of everything found it, and whether it went.
    telemetry: TelemetryLog | None = None
    telemetry_removed: bool = False


def _read_pending(places: RemovePlaces) -> tuple[str, list[tuple[Removable, Path]]] | None:
    """The pending file's mode and the paths it may still delete.

    The file cannot widen what a removal deletes. An entry is taken only when
    it is absolute, has no ``.`` or ``..`` part, and names either a path
    :data:`REMOVABLE` lists or an entry, with a name s0ma makes, in one of the
    folders whose entries go one by one. The path deleted is rebuilt from the
    list and that name, never taken from the file. Feedback files are never
    taken: they are not the launcher's to finish. Entries that are gone are
    dropped.
    """
    record = _pending_record(places.home)
    if record is None:
        return None
    taken: list[tuple[Removable, Path]] = []
    for text in record["paths"]:
        if not isinstance(text, str) or not text or not os.path.isabs(text):
            continue
        parts = [part for part in re.split(r"[\\/]+", text) if part]
        if not parts or any(part in (".", "..") for part in parts):
            continue
        name = parts[-1]
        key = _norm(text)
        for item in REMOVABLE:
            if item.place == PLACE_FEEDBACK or item.how not in (HOW_DELETE, HOW_EACH):
                continue
            base = places.base(item.place)
            whole = places.path(item)
            if item.how == HOW_DELETE:
                own = item.parts[-1]
                if name not in (own, own + REMOVING_SUFFIX):
                    continue
                if key != _norm(whole.with_name(name)):
                    continue
                parent = _find(base, item.parts[:-1])
            else:
                if key != _norm(whole / name) or item.accepts is None or not item.accepts(name):
                    continue
                parent = _find(base, item.parts)
                if parent is not None and not _is_real_dir(parent):
                    parent = None
            if parent is not None and name in (_names(parent) or set()):
                taken.append((item, parent / name))
            break
    return str(record["mode"]), taken


def _write_pending(places: RemovePlaces, mode: str, paths: Sequence[Path]) -> bool:
    """Write what is left, for ``serve`` and ``install`` to finish. Never raises.

    Only in a real ``launcher`` folder, as a new file, so nothing is written
    through a link.
    """
    record = {
        "schema": REMOVE_PENDING_SCHEMA,
        "mode": mode,
        "paths": [fwd(path) for path in paths],
    }
    text = json.dumps(record, indent=2, sort_keys=True) + "\n"
    return _write_launcher_file_new(places.home, REMOVE_PENDING_FILENAME, text.encode("utf-8"))


def _drop_pending(places: RemovePlaces) -> None:
    """Delete ``launcher/remove-pending``, never through a linked launcher folder."""
    _drop_launcher_file(places.home, REMOVE_PENDING_FILENAME)


def _lock_file_goes(lock: UpdateLock, places: RemovePlaces, *, held: bool) -> None:
    """Delete the update lock's file at the end of a removal.

    On POSIX it goes while the lock is still held, and every other run checks
    that the file it locked is still the one at that path. Windows will not
    delete a file that is open, so there it goes after the lock is given back,
    and stays if something else has it open.
    """
    if held != (not lock.windows):
        return
    path = _find(places.home, (LAUNCHER_DIRNAME, UPDATE_LOCK_FILENAME))
    if path is None:
        return
    try:
        os.unlink(path)
    except OSError:
        pass


def _empty_folders_go(places: RemovePlaces, mode: str, *, ours: bool) -> None:
    """Remove s0ma's folders that are left empty, never a folder it cannot vouch for.

    *ours* is :func:`_recognized`, worked out before anything was deleted,
    since a removal deletes the very files that prove it.
    """
    for item in REMOVABLE:
        if item.how != HOW_IF_EMPTY or not _selected(item, mode):
            continue
        if item.place == PLACE_HOME and not ours:
            continue
        _remove_if_empty(places.path(item))


class _NoLock:
    """Stands in for the update lock when s0ma's folder does not exist."""

    windows = False

    def __enter__(self) -> bool:
        return True

    def __exit__(self, *_exc: Any) -> None:
        return None


def remove_now(places: RemovePlaces, mode: str) -> RemoveOutcome:
    """Delete what a removal of *mode* takes, by name. The caller has the yes."""
    outcome = RemoveOutcome(mode=mode)
    # Worked out before the lock is taken, since taking it may write the lock's
    # own file into a folder that was empty, and an empty folder is never one
    # to refuse.
    log_may_go = mode == REMOVE_ALL and remove_refusal(places) is None
    home_exists = os.path.isdir(places.home)
    lock: UpdateLock | _NoLock = UpdateLock(places.home) if home_exists else _NoLock()
    left: list[Path] = []
    carried: list[Path] = []
    failed: list[Path] = []
    ours = False
    with lock as taken:
        if not taken:
            outcome.busy = True
            return outcome
        ours = _recognized(places)
        # Worked out before anything is deleted, since a removal deletes the
        # very files that prove the folder is s0ma's.
        allowed = remove_refusal(places) is None
        if mode == REMOVE_SOFTWARE and ours:
            _write_home_marker(places)
        plan = plan_removal(places, mode)
        unreadable = list(plan.unreadable)
        outcome.left_alone = tuple(unknown_paths(places, unreadable) + plan.unknown)
        outcome.unreadable = tuple(unreadable)
        versions = [entry["version"] for entry in _installed_with_sizes(plan)]
        pending_exists = os.path.lexists(remove_pending_path(places.home))
        previous = _read_pending(places) if pending_exists else None
        # The pending file remembers the wider of the two removals. What is
        # deleted now is only what this run was asked for: a path an earlier
        # removal of everything listed, and this one does not take, stays on
        # the list untouched.
        pending_mode = REMOVE_ALL if previous is not None and previous[0] == REMOVE_ALL else mode
        last: tuple[Removable, Path] | None = None
        for item, path in plan.targets:
            if plan.own_python is not None and path == plan.own_python:
                last = (item, path)
                continue
            size = tree_bytes(path)
            rest = _delete_target(path, version=item.parts == (TOOLCHAINS_DIRNAME,))
            if rest is None:
                outcome.removed_bytes += size
            elif item.place == PLACE_FEEDBACK:
                failed.append(rest)
            else:
                left.append(rest)
        if previous is not None:
            for item, path in previous[1]:
                if path in left or not os.path.lexists(path):
                    continue
                if not _selected(item, mode):
                    carried.append(path)
                    continue
                if item.parts == (PYTHON_DIRNAME,) and _runs_launcher(path):
                    continue  # the launcher runs on it: never deleted from under it
                rest = _delete_target(path, version=item.parts == (TOOLCHAINS_DIRNAME,))
                if rest is not None:
                    left.append(rest)
        if last is not None:
            size = tree_bytes(last[1])
            rest = _delete_target(last[1])
            if rest is None:
                outcome.removed_bytes += size
            else:
                left.append(rest)
        own = plan.own_python if _keeps_own_python() else None
        outcome.own_python = own
        outcome.own_python_later = _settle_python_trigger(places, own, allowed=allowed)
        if log_may_go:
            size = _telemetry_bytes(telemetry_log(places))
            outcome.telemetry, outcome.telemetry_removed = _delete_telemetry_log(places)
            if outcome.telemetry_removed:
                outcome.removed_bytes += size
        for folder_item in REMOVABLE:
            if folder_item.how == HOW_EACH and _selected(folder_item, mode):
                folder = _find(places.base(folder_item.place), folder_item.parts)
                if folder is not None and _is_real_dir(folder):
                    _remove_if_empty(folder)
        if left or carried:
            outcome.pending_written = _write_pending(places, pending_mode, left + carried)
        elif pending_exists:
            _drop_pending(places)
        if isinstance(lock, UpdateLock) and not left and not carried:
            _lock_file_goes(lock, places, held=True)
    if isinstance(lock, UpdateLock) and not left and not carried:
        _lock_file_goes(lock, places, held=False)
    toolchains = _find(places.home, (TOOLCHAINS_DIRNAME,))
    remaining = _names(toolchains) if toolchains is not None else None
    outcome.versions = tuple(v for v in versions if not remaining or v not in remaining)
    outcome.left = tuple(left)
    outcome.failed = tuple(failed)
    _empty_folders_go(places, mode, ours=ours)
    return outcome


def remove_outcome_lines(outcome: RemoveOutcome, places: RemovePlaces) -> list[str]:
    """Say what a removal did, in the order a person needs it."""
    if outcome.busy:
        return [REMOVE_BUSY_MESSAGE]
    size = size_words(outcome.removed_bytes)
    home = _shown(places.home)
    lines: list[str] = []
    if outcome.mode == REMOVE_ALL:
        gone = [
            _shown(folder)
            for folder in ([places.home, places.feedback] if places.separate else [places.home])
            if not os.path.lexists(folder)
        ]
        headline = f"Removed everything s0ma kept on this machine ({size})."
        if len(gone) == 1:
            headline += f" The folder {gone[0]} is gone."
        elif gone:
            headline += f" The folders {_and_list(gone)} are gone."
        lines.append(headline)
    else:
        if outcome.versions:
            lines.append(
                f"Removed s0ma {_and_list([_shown(v) for v in outcome.versions])} and what "
                f"it was installed from ({size})."
            )
        else:
            lines.append(f"Removed the files s0ma kept to install and run itself ({size}).")
        if _settings_saved(places):
            lines.append(f"Your settings are still in {home}.")
    unreadable = list(dict.fromkeys(outcome.unreadable))
    for path in outcome.left_alone:
        lines.append(f"Left alone, because s0ma did not put it there: {_shown(path)}")
    for path in unreadable:
        lines.append(REMOVE_UNREADABLE_LINE.format(path=_shown(path)))
    if outcome.telemetry is not None:
        lines += _telemetry_outcome_lines(outcome.telemetry, removed=outcome.telemetry_removed)
    if outcome.own_python is not None:
        lines.append(
            _own_python_line(outcome.own_python, later=outcome.own_python_later, check=False)
        )
    for path in outcome.left:
        if outcome.pending_written:
            lines.append(
                f"Still there because it is in use: {_shown(path)}. It is removed the "
                "next time s0ma starts."
            )
        else:
            lines.append(REMOVE_FAILED_LINE.format(path=_shown(path)))
    for path in outcome.failed:
        lines.append(REMOVE_FAILED_LINE.format(path=_shown(path)))
    return lines


def _telemetry_outcome_lines(log: TelemetryLog, *, removed: bool) -> list[str]:
    """Say what a removal of everything did with the tool-call log."""
    if removed:
        return [TELEMETRY_REMOVED_LINE.format(path=_shown(log.path))]
    if log.goes:
        return [REMOVE_FAILED_LINE.format(path=_shown(log.path))]
    return _telemetry_left_lines(log)


def take_off_pending_removal(home: Path, written: Path) -> None:
    """A launcher file is about to be written, so a pending removal lets it be.

    ``uninstall`` may have left a list of paths for ``serve`` and ``install`` to
    finish. A file the launcher writes again after that, a key saved with
    ``activate`` say, belongs to the person again, so it comes off the list
    first. When nothing is left on the list, the list goes. A list behind a
    ``launcher`` folder that is a link is not this launcher's to change, and
    is left as it is. Never raises.
    """
    pending = remove_pending_path(home)
    if written.name == REMOVE_PENDING_FILENAME or not os.path.lexists(pending):
        return
    if _real_launcher_dir(home) is None:
        return
    record = read_json_quietly(pending)
    paths = record.get("paths")
    if record.get("schema") != REMOVE_PENDING_SCHEMA or not isinstance(paths, list):
        return
    key = _norm(written)
    kept = [text for text in paths if not (isinstance(text, str) and _norm(text) == key)]
    if len(kept) == len(paths):
        return
    try:
        if kept:
            write_json_file(pending, {**record, "paths": kept})
        else:
            os.unlink(pending)
    except OSError:
        pass


def forget_pending_removal(home: Path) -> None:
    """s0ma is installed again, so what an earlier removal left is not its to delete.

    Called when ``install`` or ``update`` succeeds. The pending list goes, and
    so do ``launcher/remove-python`` and its list of names, so the Python s0ma
    now runs on is not deleted from under it. An old version folder that lost
    its ``.complete`` marker is swept by the next install, as any half-built
    one is. None of the three is deleted through a ``launcher`` folder that is
    a link. Never raises.
    """
    _drop_launcher_file(home, REMOVE_PENDING_FILENAME)
    _drop_python_trigger(home)


def finish_pending_removal(
    env: Mapping[str, str] | None = None, home: Path | None = None
) -> bool:
    """Finish a removal the person asked for that could not finish at the time.

    The list is read once the update lock is held. Only what it lists is
    deleted, and for a removal of everything the folders that are then empty.
    A listed file written after the list was is the person's again: it comes
    off the list and stays. When a path still will not go, the file is kept,
    listing what is left, and the run goes on without a word. Returns whether
    the removal is now finished. Never raises: ``serve`` calls this before it
    starts anything, and nothing here may stop it.
    """
    try:
        places = remove_places(env, home)
        pending_path = remove_pending_path(places.home)
        if _too_wide(places) or not os.path.lexists(pending_path):
            return False
        lock = UpdateLock(places.home)
        with lock as taken:
            if not taken:
                return False
            finished = _finish_pending_held(places, lock)
        if finished is not None and finished.done:
            _lock_file_goes(lock, places, held=False)
            _empty_folders_go(places, finished.mode, ours=finished.ours)
        return finished is not None and finished.done
    except Exception:  # noqa: BLE001  (finishing up must never stop a start)
        return False


@dataclass(frozen=True)
class _Finished:
    """What finishing the pending list did, for the steps after the lock is given back."""

    done: bool
    mode: str
    ours: bool


def _finish_pending_held(places: RemovePlaces, lock: UpdateLock) -> _Finished | None:
    """Delete what the pending list names, with the update lock already held.

    ``None`` when there is no list to finish. Otherwise whether it finished,
    the list's mode, and whether s0ma's folder was known as its own before
    anything was deleted.
    """
    pending_path = remove_pending_path(places.home)
    ours = _recognized(places)
    pending = _read_pending(places)
    if pending is None:
        return None
    mode, listed = pending
    try:
        listed_at = os.lstat(pending_path).st_mtime_ns
    except OSError:
        return _Finished(done=False, mode=mode, ours=ours)
    left: list[Path] = []
    for item, path in listed:
        if _is_plain_file(path) and os.lstat(path).st_mtime_ns >= listed_at:
            continue  # written since, or at the same moment: the person's again
        if item.parts == (PYTHON_DIRNAME,) and _runs_launcher(path):
            continue  # the launcher runs on it: never deleted from under it
        rest = _delete_target(path, version=item.parts == (TOOLCHAINS_DIRNAME,))
        if rest is not None:
            left.append(rest)
        if item.how == HOW_EACH:
            _remove_if_empty(path.parent)
    if left:
        _write_pending(places, mode, left)
        return _Finished(done=False, mode=mode, ours=ours)
    _drop_pending(places)
    _lock_file_goes(lock, places, held=True)
    return _Finished(done=True, mode=mode, ours=ours)


def _names_the_same_folder(named: str, places: RemovePlaces) -> bool:
    """Whether *named*, the folder the Windows commands worked out, is s0ma's folder.

    They build each path by writing a backslash and a name after the folder,
    so ``launcher`` and ``python`` are compared that way too. On Windows a
    bare drive such as ``C:`` names one folder alone and another once
    ``\\launcher`` is written after it, and this tells the two apart. Never
    raises.
    """
    if not named:
        return False
    pairs = [(Path(named), places.home)] + [
        (Path(named + os.sep + part), places.home / part)
        for part in (LAUNCHER_DIRNAME, PYTHON_DIRNAME)
    ]
    try:
        return all(_same_path(theirs, ours) for theirs, ours in pairs)
    except (OSError, ValueError):
        return False


def _read_alike_by_the_commands(named: str, places: RemovePlaces) -> bool:
    """Whether cmd.exe reads *named* and s0ma's folder just as the launcher does.

    *named* is the folder the Windows commands worked out, after they took
    one trailing backslash off it and every ``"`` out of it. No when either
    it or s0ma's folder holds a ``%``, since cmd.exe expands one inside the
    commands' loops and they would then delete in another folder. No when
    *named* holds a ``"``, when its last part ends in ``.`` or a space, which
    Windows drops, or when it still ends in a separator. Never raises.
    """
    if not named or "%" in named or "%" in str(places.home) or '"' in named:
        return False
    if named.endswith(("\\", "/")):
        return False
    last = re.split(r"[\\/]", named)[-1]
    return not last.endswith((".", " "))


def finish_removal_answer(
    env: Mapping[str, str] | None = None, home: Path | None = None
) -> int:
    """Whether the plugin's Windows commands may now delete the Python ``uninstall`` left.

    They run ``finish-removal`` first and delete only on :data:`EXIT_OK`. That
    answer comes only when ``launcher/remove-python`` is a plain file, the
    folder they name in :data:`ENV_FINISH_FOLDER` is s0ma's folder here,
    spelled so cmd.exe reads it as the launcher does
    (:func:`_read_alike_by_the_commands`), s0ma's folder passes every check
    ``uninstall`` makes before it deletes anything, neither it nor its
    ``launcher`` or ``python`` folder is a link, and no version of s0ma is
    installed there again. Before answering it takes
    the update lock and finishes a pending removal, as ``serve`` does when it
    starts; when something on that list is still in use, the answer is
    :data:`EXIT_REMOVAL_BUSY`, so the Python stays for a run that can finish
    the list too. Its last step before :data:`EXIT_OK` is to write
    ``launcher/remove-python-names``, the only names they delete; when that
    cannot be written, the answer is no. It never prints, and never uses the
    network.
    """
    values = environ(env)
    places = remove_places(values, home)
    trigger = remove_python_path(places.home)
    if not os.path.lexists(trigger):
        return EXIT_NO_REMOVAL_TO_FINISH  # the everyday case: nothing is created
    named = values.get(ENV_FINISH_FOLDER, "")
    if not _read_alike_by_the_commands(named, places):
        return EXIT_REMOVAL_REFUSED
    if not _names_the_same_folder(named, places):
        return EXIT_REMOVAL_REFUSED

    def refused() -> int | None:
        if _link_in_the_way(places):
            return EXIT_REMOVAL_REFUSED
        if not _is_plain_file(trigger):
            return EXIT_NO_REMOVAL_TO_FINISH
        if remove_refusal(places) is not None or installed_versions(places.home):
            return EXIT_REMOVAL_REFUSED
        return None

    before = refused()
    if before is not None:
        return before
    lock = UpdateLock(places.home)
    finished: _Finished | None = None
    with lock as taken:
        if not taken:
            return EXIT_REMOVAL_BUSY
        finished = _finish_pending_held(places, lock)
        if finished is not None and not finished.done:
            return EXIT_REMOVAL_BUSY  # the list is written again, and the Python waits with it
        answer = refused()
        if answer is not None:
            return answer
        if not _write_python_names(places):
            return EXIT_REMOVAL_FAILED
        _lock_file_goes(lock, places, held=True)
    _lock_file_goes(lock, places, held=False)
    if finished is not None:
        _empty_folders_go(places, finished.mode, ours=finished.ours)
    return EXIT_OK


def cmd_finish_removal(args: argparse.Namespace) -> int:
    """Answer the plugin's Windows commands: 0 lets them delete the Python left."""
    del args
    try:
        return finish_removal_answer()
    except Exception:  # noqa: BLE001  (anything unexpected is a no)
        return EXIT_REMOVAL_FAILED


def _say(line: str) -> None:
    """:func:`say` for ``uninstall``: stderr, escaping only what it cannot encode."""
    _write_line(line, sys.stderr)


def _what_all_would_take(places: RemovePlaces, log: TelemetryLog) -> str:
    """What a removal of everything would still take, by folder, or ``""`` for nothing.

    The folders are named rather than each file in them, so no file's own
    name is read out.
    """
    folders: list[Path] = []
    for item, _path in plan_removal(places, REMOVE_ALL).targets:
        base = places.base(item.place)
        if not any(_same_path(base, seen) for seen in folders):
            folders.append(base)
    parts = []
    if folders:
        parts.append("what is left in " + _and_list([_shown(folder) for folder in folders]))
    if log.goes:
        parts.append("the tool-call log " + _shown(log.path))
    return ", and ".join(parts)


def cmd_remove(args: argparse.Namespace) -> int:
    """Remove s0ma from this machine, by name, on the person's yes."""
    places = remove_places()
    json_out = getattr(args, "format", "text") == "json"
    if args.check:
        report = remove_report(places)
        if json_out:
            print(json.dumps(report, indent=2, sort_keys=True))
            return EXIT_OK
        for line in remove_check_lines(report, places):
            _write_line(line, sys.stdout)
        return EXIT_OK
    if json_out:
        _say(f"--format json goes with --check. Run `{PROG} uninstall --check --format json`.")
        return EXIT_USAGE
    if not args.yes:
        _say(REMOVE_NO_YES_MESSAGE)
        return EXIT_USAGE
    refusal = remove_refusal(places)
    if refusal is not None:
        _say(refusal)
        return EXIT_USAGE
    mode = REMOVE_ALL if args.all else REMOVE_SOFTWARE
    plan = plan_removal(places, mode)
    pending = os.path.lexists(remove_pending_path(places.home))
    log = telemetry_log(places)
    if not plan.targets and not pending:
        own = plan.own_python if _keeps_own_python() else None
        ours = _recognized(places)  # before the file below, which may prove it, goes
        # Nothing else is deleted here, so no lock is taken for this one small
        # file. A run that installs s0ma meanwhile is safe: finish-removal says
        # no while a version is installed.
        later = _settle_python_trigger(places, own, allowed=True)
        rest = _what_all_would_take(places, log)
        if mode == REMOVE_SOFTWARE and rest:
            _say("s0ma is not installed on this machine, so nothing was deleted.")
            _say(f"Run `{PROG} uninstall --all --yes` to remove the rest too: {rest}.")
        else:
            if mode == REMOVE_ALL and log.goes:
                # Only the tool-call log is left. It is not in s0ma's folder, so
                # no lock is taken for it: the lock keeps two runs out of that
                # folder, and taking it would write into it.
                _say(REMOVE_NOT_INSTALLED_LINE)
                log, removed = _delete_telemetry_log(places)
                telemetry_lines = _telemetry_outcome_lines(log, removed=removed)
            else:
                _say(REMOVE_NOTHING_MESSAGE)
                telemetry_lines = _telemetry_left_lines(log)
            if mode == REMOVE_ALL:
                for path in unknown_paths(places) + plan.unknown:
                    _say(f"Left alone, because s0ma did not put it there: {_shown(path)}")
                for line in telemetry_lines:
                    _say(line)
                _empty_folders_go(places, mode, ours=ours)
        if own is not None:
            _say(_own_python_line(own, later=later, check=False))
        return EXIT_OK
    outcome = remove_now(places, mode)
    for line in remove_outcome_lines(outcome, places):
        _say(line)
    return EXIT_OK


# ---------------------------------------------------------------------------
# session-hint: the one line a new Claude session may begin with.
#
# The plugin runs this from a SessionStart hook
# (integrations/claude/plugin/hooks/hooks.json), through the small shell script
# beside it (hooks/session-start.sh), which finds uv and speaks for itself when
# uv cannot run this file. Three rules shape everything below, and none of them
# is negotiable:
#
# * **It never stops a session.** Claude's first answer waits for its
#   SessionStart hooks, so this has to be quick, and anything at all that goes
#   wrong here has to end as silence and exit 0.
# * **It reads local files and does nothing else.** No socket, no subprocess, no
#   write - not even the tidying-up the everyday reader does when it meets a
#   spoiled file. A glance that repaired the state directory behind the user's
#   back would be doing real work in a place meant for a glance.
# * **The person hears nothing when there is nothing to say.** One line for
#   them, or none. A line that appears every session is a line nobody reads.
#
# What is printed is one line of JSON, in the shape Claude Code documents for a
# SessionStart hook (https://code.claude.com/docs/en/hooks): plain stdout from a
# SessionStart hook is added as context the model reads, while `systemMessage`
# in a JSON object is the notification shown to the person. Almost everything
# this command has to say to the person is for the person alone, so it goes in
# `systemMessage` and nowhere else. The two cases where s0ma's tools are simply
# not there are the exception - the model has to know that too, or it will offer
# to use tools that cannot answer - so those also fill in
# `hookSpecificOutput.additionalContext`, which is the same page's field for
# what the model should be told.
#
# The model is also given a standing note, in `additionalContext` only and never
# in `systemMessage`: whenever s0ma can be used in this session and is not off
# in this project, the note says what s0ma is for, whether this folder is a s0ma
# project, and how this person wants s0ma and studi0 used. It is read from the
# launcher's config file and the project's own `.s0ma/preferences.json`, and the
# person does not see it. When that file says s0ma is off in this project, one
# line telling the model so is the whole of what is printed.
# ---------------------------------------------------------------------------

#: The event this line is written for. It goes in the JSON so Claude Code can
#: check the hint against the event it fired.
HINT_EVENT_NAME = "SessionStart"

#: The whole printed line stays under this many characters. Claude Code's own
#: ceiling is far higher (10,000); this one is about a person's patience, and
#: about never letting one long path turn a glance into a paragraph.
HINT_MAX_CHARS = 600

#: The front door: the skill that sets s0ma up and goes on to build something.
#: Everything that says s0ma is not set up names it, and only from here: the
#: "tools missing" lines below, the stub server's instructions and status text
#: when the plugin started it, and ``status``'s next step. Outside the plugin
#: the stub names no skill, since none is there. The plugin's one message for
#: when uv cannot run this file at all, ``scripts/not-set-up.txt``, names it
#: too, and a test holds the two to the same name. ``/s0ma:setup`` stays the
#: skill for repairing an install, and the texts that say so name it
#: themselves.
START_SKILL = "/s0ma:start"

#: Cases 1 and 2 - there is nothing here to run, so the tools are not there.
HINT_TOOLS_MISSING = "s0ma's tools are not available in this session."
HINT_START_ACTION = f"Run {START_SKILL} in Claude to fix that."
HINT_START_SKILL = f"The {START_SKILL} skill fixes that."

#: Case 3 - the key was refused the last time s0ma used it. Where a key goes is
#: said in exactly the same words as everywhere else in this file, and the chat
#: is never one of the places.
HINT_KEY_REFUSED = (
    "The last time s0ma used your license key, it was refused. " + KEY_HOMES_SENTENCE
)

#: Case 4 - the subscription's access to new versions has ended. Nothing breaks;
#: this is news, not an error.
HINT_ACCESS_ENDED = (
    "This account's access to new versions of s0ma has ended. The copy you have "
    "installed keeps working. Your subscription is at {host}."
)

#: Case 5 - a newer version exists and this machine asked to be told rather than
#: to be kept current quietly.
HINT_NEWER_AVAILABLE = (
    "s0ma {latest} is available; s0ma {running} is what runs here. "
    "Run /s0ma:update in Claude when you want it."
)

#: Case 5 with no license key - the plugin brought a newer s0ma than the one
#: installed. Nothing fetches it on its own, so this is said under ``auto`` as
#: well as ``notify``, and the update skill is what installs it.
HINT_PLUGIN_BRINGS = (
    "s0ma {latest} came with the s0ma plugin; s0ma {running} is what runs here. "
    "Run /s0ma:update in Claude to install it."
)

#: Case 6 - a newer version is already on this machine, waiting to be started.
HINT_UPDATE_WAITING = (
    "s0ma {pending} was fetched quietly in the background, and it is what Claude "
    "will use from your next session."
)

#: Said instead of any of the above when the real sentence would not fit in one
#: glance - a very long path or a very long version string is the way that
#: happens. The doctor skill prints the whole story.
HINT_TOO_LONG_MESSAGE = (
    "s0ma has something to say about this machine, and it did not fit in one "
    "line. Run /s0ma:doctor in Claude to see it."
)
HINT_TOO_LONG_CONTEXT = HINT_TOOLS_MISSING + " " + HINT_START_SKILL

#: The standing note stays within this many characters. It is its own limit,
#: separate from :data:`HINT_MAX_CHARS`, because the note is for the model, not
#: for a person's patience: it is added to every session where s0ma can be
#: used, so it is kept to a short paragraph.
NOTE_MAX_CHARS = 1200

#: The skills a person changes any of this through.
OFF_SKILL = "/s0ma:off"
BUILD_SKILL = "/s0ma:build"
ON_SKILL = "/s0ma:on"
PREFERENCES_SKILL = "/s0ma:preferences"

#: The whole of what a session is told when s0ma is off in this project.
HINT_OFF_HERE = (
    "s0ma is turned off for this project. Do not use s0ma or its tools here, "
    "do not offer studi0, and do not bring s0ma up unless the person does; "
    f"{ON_SKILL} turns it back on."
)

#: The standing note, sentence by sentence. The first takes its voice from the
#: plugin's own description.
NOTE_PURPOSE = (
    "s0ma is available in this session: it gives a project a living model of "
    "what it is made of - what each part is for, what it depends on, and why - "
    "so answers about the software come from the software itself."
)
NOTE_IS_PROJECT = "This folder is a s0ma project."
NOTE_NOT_PROJECT = "This folder is not a s0ma project."
NOTE_USE_ASKED = (
    "s0ma is wanted only when asked: use it when the person asks for it, or "
    "when the folder is already a s0ma project; do not bring it into other work "
    "unasked."
)
NOTE_USE_ALWAYS = (
    "The person asked for s0ma on new work {where}, so build new work as a s0ma "
    "project without asking first; code that already exists is moved to s0ma "
    "only when they ask."
)
NOTE_STUDI0 = "studi0, s0ma's local visual environment, "
NOTE_STUDI0_ALWAYS = (
    NOTE_STUDI0 + "is wanted in every session: start it at the first build of "
    "each session, and say so."
)
NOTE_STUDI0_OFFER = (
    NOTE_STUDI0 + "is offered once per project: after a build, if studi0 is not "
    "showing, offer it once in this project and remember the answer as the "
    f"{PREFERENCES_SKILL} skill says."
)
NOTE_STUDI0_ASKED = NOTE_STUDI0 + "is started only when the person asks."
NOTE_IN_PROJECT = (
    "Edit the .s0ma sources and never the files in the build folder, and run "
    "`s0ma check` after an edit."
)
NOTE_DOORS = (
    f"{START_SKILL} begins something new, and {BUILD_SKILL} is how to work in a "
    "s0ma project."
)
#: Said beside the front door: the plugin brings everything s0ma needs to run,
#: so a session never sends the person off to set it up by hand.
NOTE_NOTHING_TO_SET_UP = (
    "Never tell the person to register a server, activate an environment, or "
    "change their PATH."
)
NOTE_TEACH = f"If they ask what s0ma is or how to use it, use {START_SKILL}."
NOTE_COMES_WITH = (
    "The `s0ma` command and the s0ma server already come with this plugin. "
    + NOTE_NOTHING_TO_SET_UP
    + " "
    + NOTE_TEACH
)
NOTE_CHANGES = (
    "Any of this changes when the person says so: the "
    f"{PREFERENCES_SKILL} skill sets these preferences, {OFF_SKILL} turns s0ma "
    f"off in this project, and {ON_SKILL} turns it back on."
)

#: Cases 1 and 2 add the same two sentences for the model alone; the person's
#: line does not carry them. They go in the hint's note, so they never push the
#: person's line past :data:`HINT_MAX_CHARS`, and they stay when that line is
#: too long to print.
NOTE_TOOLS_MISSING = NOTE_NOTHING_TO_SET_UP + " " + NOTE_TEACH


@dataclass(frozen=True)
class Hint:
    """The one thing a new session is told, and who it is for.

    *message* is for the person: Claude Code shows it as a system notification,
    and it is ``None`` when the person has nothing to hear. *context* is for the
    model, and is filled in when s0ma's tools are missing - knowing that saves
    the model from offering work it cannot do - or when s0ma is off here.
    *note* is for the model too, added beside the rest: the standing note, or,
    when s0ma's tools are missing, :data:`NOTE_TOOLS_MISSING`.
    """

    message: str | None
    context: str | None = None
    note: str | None = None


def read_json_quietly(path: Path) -> dict[str, Any]:
    """Return the object in *path*, or an empty one. Reads only; says nothing.

    :func:`read_json_file` is the everyday reader and it tidies up as it goes: a
    spoiled file is moved aside, a fresh one is written in its place, and a line
    goes to stderr. None of that belongs in a session hook, so this is its
    read-only twin. A file that is missing, unreadable or nonsense all answer
    the same way here, because the hint has the same nothing to say about each.
    """
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if isinstance(parsed, dict):
        return parsed
    return {}


def hint_version(value: Any) -> str | None:
    """*value* when it could be a version number, and ``None`` otherwise."""
    if not isinstance(value, str):
        return None
    trimmed = value.strip()
    return trimmed if looks_like_version(trimmed) else None


def hint_output(hint: Hint) -> dict[str, Any]:
    """*hint* in the shape a SessionStart hook's JSON output takes."""
    output: dict[str, Any] = {}
    if hint.message is not None:
        output["systemMessage"] = hint.message
    context = "\n\n".join(part for part in (hint.context, hint.note) if part)
    if context:
        output["hookSpecificOutput"] = {
            "additionalContext": context,
            "hookEventName": HINT_EVENT_NAME,
        }
    return output


def hint_fits(hint: Hint) -> bool:
    """Whether *hint*, less its standing note, prints inside :data:`HINT_MAX_CHARS`."""
    visible = Hint(message=hint.message, context=hint.context)
    return len(json.dumps(hint_output(visible), sort_keys=True)) < HINT_MAX_CHARS


def standing_note(prefs: Preferences) -> str:
    """The paragraph the model is given in every session where s0ma can be used.

    Plain ASCII sentences, within :data:`NOTE_MAX_CHARS`: what s0ma is for,
    whether this folder is a s0ma project, how the person wants s0ma and studi0
    used, how to work in a s0ma project, which skill begins something new and
    which one works in a project, that the plugin brings everything s0ma needs
    and which skill answers what s0ma is, and how any of it changes.
    """
    in_project = prefs.s0ma_root is not None
    if prefs.use == "always":
        where = "in this project" if prefs.use_from == "project" else "on this machine"
        use = NOTE_USE_ALWAYS.format(where=where)
    else:
        use = NOTE_USE_ASKED
    studi0 = {
        "always": NOTE_STUDI0_ALWAYS,
        "offer": NOTE_STUDI0_OFFER,
        "asked": NOTE_STUDI0_ASKED,
    }[prefs.studi0]
    parts = [
        NOTE_PURPOSE,
        NOTE_IS_PROJECT if in_project else NOTE_NOT_PROJECT,
        use,
        studi0,
    ]
    if in_project:
        parts.append(NOTE_IN_PROJECT)
    parts.append(NOTE_DOORS)
    parts.append(NOTE_COMES_WITH)
    parts.append(NOTE_CHANGES)
    return " ".join(parts)


def tools_missing_hint(reason: str) -> Hint:
    """Cases 1 and 2: symptom, then cause, then the one thing to do.

    *reason* is :attr:`Resolution.reason`, and it is the only part of anything
    this command says whose length nobody controls - it can carry a directory
    somebody named in ``S0MA_TOOLCHAIN``. When saying why would push the line
    past what a person will read, the why is what goes: the symptom and the fix
    are what matter, and ``s0ma-launch status`` prints the whole story anyway.

    The model is also given :data:`NOTE_TOOLS_MISSING` as the hint's note,
    which the length guard does not count.
    """
    full = Hint(
        message=f"{HINT_TOOLS_MISSING} {reason} {HINT_START_ACTION}",
        context=f"{HINT_TOOLS_MISSING} {reason} {HINT_START_SKILL}",
        note=NOTE_TOOLS_MISSING,
    )
    if hint_fits(full):
        return full
    return Hint(
        message=f"{HINT_TOOLS_MISSING} {HINT_START_ACTION}",
        context=f"{HINT_TOOLS_MISSING} {HINT_START_SKILL}",
        note=NOTE_TOOLS_MISSING,
    )


def session_hint(
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
    project: Path | None = None,
) -> Hint | None:
    """What this session is told: one thing for the person, and a note for the model.

    When the project's preferences file says s0ma is off here, the one off line
    for the model is all there is. Otherwise, whenever a copy of s0ma is found,
    the model is given the standing note, and the person hears nothing unless
    one of the things below is true.

    The six things worth saying are in priority order, and the first one that is
    true is the only one said:

    1. There is nothing to run here at all.
    2. The project asks for a version that is not installed.
    3. The key was refused the last time s0ma used it.
    4. This account's access to new versions has ended.
    5. A newer version exists and this machine asked to be told about it -
       or, with no license key, the plugin brings a newer version than the one
       that runs, which is said under ``auto`` too, because nothing is fetched
       on its own without a key.
    6. A newer version has already been fetched and is waiting to be used.

    The last two are about updates, so ``S0MA_UPDATE=off`` silences both by the
    ordinary reading of the setting - ``off`` is neither ``notify`` nor ``auto``.

    Both also ask that the copy running here be one the launcher looks after. A
    project with its own copy of s0ma, a project pinned to a version, and a
    contributor's own checkout are none of the launcher's to move, so a line
    promising them a newer s0ma would simply not be true.
    """
    values = environ(env)
    base = s0ma_home(values) if home is None else home
    where = project_dir(values) if project is None else project

    config = read_json_quietly(config_path(base))
    prefs = read_preferences(config, where)

    # Off here outranks everything: one line for the model, and nothing for
    # the person, whatever else would have been said.
    if prefs.project.off:
        return Hint(message=None, context=HINT_OFF_HERE)

    state = read_json_quietly(state_path(base))
    resolution = resolve_toolchain(values, base, where)
    said = situation_hint(values, base, config, state, resolution)
    if not resolution.found:
        return said
    note = standing_note(prefs)
    if said is None:
        return Hint(message=None, note=note)
    return Hint(message=said.message, context=said.context, note=note)


def situation_hint(
    values: Mapping[str, str],
    base: Path,
    config: Mapping[str, Any],
    state: Mapping[str, Any],
    resolution: Resolution,
) -> Hint | None:
    """The one thing about this machine the person should hear, or ``None``.

    The six cases :func:`session_hint` lists, in that order.
    """
    # 1 and 2. Nothing runs here. The resolution's own sentence is the cause,
    # and it names the version when the project asked for one.
    if not resolution.found:
        return tools_missing_hint(resolution.reason)

    # 3 and 4. What the control plane last said about this key. Both are for the
    # person only: neither changes what the model can do in this session.
    entitlement = state.get("entitlement")
    if entitlement == "invalid_key":
        return Hint(message=HINT_KEY_REFUSED)
    if entitlement == "not_entitled":
        return Hint(message=HINT_ACCESS_ENDED.format(host=cp_host(values, config)))

    running = resolution.version
    if resolution.kind != KIND_MANAGED or running is None:
        return None
    mode = update_mode(values, config)

    # 5, with no key. Nothing is fetched on its own, so under ``auto`` and
    # ``notify`` alike the person is told when the plugin brings a newer s0ma,
    # and ``/s0ma:update`` installs it. ``latest_seen`` is not read: it is a
    # control plane's offer, which cannot be fetched without a key. Reading the
    # key is a file read, so nothing here reaches out.
    key, _ = license_key(values, base)
    if not key:
        if mode in ("auto", "notify") and is_newer(LAUNCHER_VERSION, running):
            return Hint(
                message=HINT_PLUGIN_BRINGS.format(
                    latest=LAUNCHER_VERSION, running=running
                )
            )
    else:
        # 5. Told, not fetched.
        latest = hint_version(state.get("latest_seen"))
        if mode == "notify" and latest is not None and is_newer(latest, running):
            return Hint(
                message=HINT_NEWER_AVAILABLE.format(latest=latest, running=running)
            )

    # 6. Fetched, not yet started. ``serve`` clears ``pending`` the moment it
    # starts that version, so a ``pending`` still on disk is the launcher's own
    # record that no session has run it yet. A record left behind by an older
    # version than the one that would start here is stale, and stale news is no
    # news.
    pending = hint_version(state.get("pending"))
    if (
        mode in ("auto", "notify")
        and pending is not None
        and not is_newer(running, pending)
    ):
        return Hint(message=HINT_UPDATE_WAITING.format(pending=pending))

    return None


def hint_line(hint: Hint) -> str:
    """*hint* as the one line of JSON the hook prints.

    ``ensure_ascii`` is left at its default, so a path holding a character a
    Windows console cannot show arrives as an escape rather than as broken
    bytes, and the line stays plain ASCII whatever is in it. The length guard is
    the last word: rather than truncate a sentence in the middle, an oversized
    hint is replaced by a short one that points at the skill which can print the
    whole thing.

    The guard measures the hint without its standing note, which has a limit
    of its own, :data:`NOTE_MAX_CHARS`; a note past that limit is left out
    rather than cut.
    """
    note = hint.note if hint.note and len(hint.note) <= NOTE_MAX_CHARS else None
    if hint_fits(hint):
        return json.dumps(
            hint_output(Hint(message=hint.message, context=hint.context, note=note)),
            sort_keys=True,
        )
    short = Hint(
        message=HINT_TOO_LONG_MESSAGE,
        context=None if hint.context is None else HINT_TOO_LONG_CONTEXT,
        note=note,
    )
    return json.dumps(hint_output(short), sort_keys=True)


def cmd_session_hint(args: argparse.Namespace) -> int:
    """Say the one thing a new Claude session needs to hear, or nothing at all.

    This always returns 0 and never raises. A hook that failed would put a hook
    error in front of somebody who has just opened Claude to do something else,
    and nothing this command has to say is worth that.
    """
    del args
    try:
        hint = session_hint()
        if hint is None:
            return EXIT_OK
        line = hint_line(hint)
    except Exception:  # noqa: BLE001 - a session is never interrupted by this
        return EXIT_OK
    try:
        # Stdout, not stderr: stdout is what Claude Code reads a hook's answer
        # from, and stderr on a hook is an error notice.
        print(line)
    except Exception:  # noqa: BLE001 - a closed pipe is not worth a hook error
        pass
    return EXIT_OK


# ---------------------------------------------------------------------------
# before-edit and after-edit: what the plugin's two edit hooks are told.
#
# The plugin's ``hooks/edit-guard.sh`` runs around Claude's Write and Edit
# tools, does the cheap part itself, and hands the rest to one of these two
# commands with the hook's own JSON on stdin:
#
# * ``before-edit``, from PreToolUse: an edit to a file under a s0ma project's
#   build folder is refused, with a reason that sends Claude to the ``.s0ma``
#   source instead.
# * ``after-edit``, from PostToolUse on a ``.s0ma`` file: the project's own s0ma
#   checks that file, and Claude is handed what the check reports.
#
# Both say nothing outside a s0ma project and nothing where the project's
# preferences say s0ma is off. Both fail open: a parse problem, an exception, a
# check that does not finish, anything unexpected, and the answer is nothing at
# all, so the edit goes through and the session is not interrupted. Neither
# writes anything, installs anything or opens a connection; ``after-edit``
# starts one process, the s0ma that is already installed for the project.
# ---------------------------------------------------------------------------

#: The events the two answers are written for, named in the JSON as Claude
#: Code asks.
BEFORE_EDIT_EVENT = "PreToolUse"
AFTER_EDIT_EVENT = "PostToolUse"

#: A hook's input is read up to this many bytes. A Write carries the whole new
#: file, so the ceiling is generous; past it the input is not read at all, and
#: the answer is nothing.
HOOK_INPUT_MAX_BYTES = 8 * 1024 * 1024

#: What ``s0ma check`` may take after an edit before it is given up on. The
#: hook itself is allowed a little more, in ``hooks/hooks.json``.
EDIT_CHECK_TIMEOUT_SECONDS = 20.0

#: Everything handed to Claude after an edit stays under this many characters.
EDIT_CHECK_MAX_CHARS = 3000

#: The suffix of the files ``after-edit`` checks.
S0MA_SOURCE_SUFFIX = ".s0ma"

#: The suffix s0ma-lang-dsl puts on a project's name for its default build
#: folder, when ``[tool.s0ma].build_dir`` names none. A test in
#: ``packages/s0ma-dsl/tests`` holds :func:`default_build_dir` to the
#: compiler's own rule.
DEFAULT_BUILD_DIR_SUFFIX = "_build"

#: Why an edit under the build folder is refused. ``{build_dir}`` is the
#: project's build folder, relative to the project.
BUILD_DIR_REFUSAL = (
    "s0ma generates every file under {build_dir}/ in this project from its "
    ".s0ma sources, and a build stops at any of them that was edited by hand "
    "until that edit is thrown away, so an edit here would not last. Make the "
    "change in the .s0ma source instead, then run `s0ma build`. Tell the "
    "person in one sentence that you are doing that."
)

#: The first and last lines Claude is handed after an edit with findings.
EDIT_CHECK_LEAD = "s0ma check ran on {path} after this edit and reports:"
EDIT_CHECK_CLOSE = "Fix these in the .s0ma file before you go on."
#: Said in place of what was cut when the findings did not fit.
EDIT_CHECK_MORE = "There is more than this. Run `s0ma check {path}` to see all of it."

#: The summary line ``s0ma check`` ends its text report with.
_CHECK_RESULTS_RE = re.compile(r"^Results: (\d+) error\(s\), (\d+) warning\(s\)")


def read_hook_input(stream: Any = None) -> dict[str, Any] | None:
    """The hook's JSON object from *stream* (stdin), or ``None``. Never raises."""
    try:
        source = sys.stdin if stream is None else stream
        raw = source.buffer.read(HOOK_INPUT_MAX_BYTES + 1)
        if not isinstance(raw, bytes) or len(raw) > HOOK_INPUT_MAX_BYTES:
            return None
        parsed = json.loads(raw.decode("utf-8"))
    except Exception:  # noqa: BLE001 - nothing here is worth a hook error
        return None
    return parsed if isinstance(parsed, dict) else None


def edit_target(
    given: Mapping[str, Any],
    fallback: Path | None = None,
    *,
    windows: bool | None = None,
) -> PurePath | None:
    """The file an edit is for, as an absolute path, or ``None``.

    The path is ``tool_input.file_path``. A relative one is read against the
    hook's ``cwd``, or *fallback* (the project folder) when that is missing
    too. *windows* picks the path rules, so a Windows-form path is understood
    the way Windows reads it whatever machine reads it here.
    """
    on_windows = is_windows() if windows is None else windows
    flavour: type[PurePath] = PureWindowsPath if on_windows else PurePosixPath
    tool_input = given.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    raw = tool_input.get("file_path")
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
        return None
    target = flavour(raw)
    if target.is_absolute():
        return target
    cwd = given.get("cwd")
    if isinstance(cwd, str) and cwd and "\x00" not in cwd and flavour(cwd).is_absolute():
        return flavour(cwd) / target
    if fallback is not None and flavour(str(fallback)).is_absolute():
        return flavour(str(fallback)) / target
    return None


def folds_case(platform: str | None = None) -> bool:
    """Whether this platform's file names ignore case: Windows and macOS do."""
    name = sys.platform if platform is None else platform
    return name.startswith(("win", "cygwin", "darwin"))


def is_inside(child: PurePath, parent: PurePath, *, fold: bool) -> bool:
    """Whether *child* lies somewhere under *parent*, the folder itself excluded.

    Both are taken as already absolute and resolved. With *fold*, names that
    differ only in case are the same name.
    """
    def key(part: str) -> str:
        return part.casefold() if fold else part

    inner = [key(part) for part in child.parts]
    outer = [key(part) for part in parent.parts]
    return len(inner) > len(outer) and inner[: len(outer)] == outer


def default_build_dir(project_name: str) -> str | None:
    """s0ma's own build folder name for a project named *project_name*.

    Every character that is not a word character becomes ``_``, and
    :data:`DEFAULT_BUILD_DIR_SUFFIX` goes on the end. A name that cannot be
    made into a Python identifier that way has no default, and the answer is
    ``None``. This is s0ma-lang-dsl's rule, copied so the launcher imports
    nothing from s0ma.
    """
    sanitized = re.sub(r"\W", "_", project_name)
    if not sanitized.isidentifier():
        return None
    return sanitized + DEFAULT_BUILD_DIR_SUFFIX


def build_dir_of(root: Path) -> Path | None:
    """The resolved build folder of the s0ma project at *root*, or ``None``.

    Read from ``[tool.s0ma].build_dir`` in the project's ``pyproject.toml``,
    or s0ma's default for the project's name. A build folder that resolves to
    the project folder itself, or outside it, is no answer: refusing edits
    there would refuse edits to the project. Reads only, and never raises.
    """
    try:
        data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        tool = data.get("tool")
        table = tool.get("s0ma") if isinstance(tool, dict) else None
        if not isinstance(table, dict):
            return None
        if "build_dir" in table:
            value = table["build_dir"]
            if not isinstance(value, str) or not value.strip():
                return None
        else:
            project = data.get("project")
            name = project.get("name") if isinstance(project, dict) else None
            if not isinstance(name, str) or not name:
                name = root.name
            default = default_build_dir(name)
            if default is None:
                return None
            value = default
        top = root.resolve()
        build = (top / value).resolve()
    except (OSError, ValueError, RuntimeError):
        return None
    if not is_inside(build, top, fold=folds_case()):
        return None
    return build


def s0ma_off_for(root: Path, env: Mapping[str, str] | None = None) -> bool:
    """Whether s0ma is off for the project at *root*.

    Its own ``.s0ma/preferences.json`` is read, and so is the one in the folder
    the session was started in, which is where ``/s0ma:off`` writes; either
    one saying off is enough.
    """
    if read_project_preferences(root).off:
        return True
    return read_project_preferences(project_dir(env)).off


def before_edit_answer(
    given: Mapping[str, Any], env: Mapping[str, str] | None = None
) -> dict[str, Any] | None:
    """The PreToolUse answer for one edit: a refusal, or ``None`` for nothing."""
    target = edit_target(given, project_dir(env))
    if target is None:
        return None
    path = Path(str(target))
    root = s0ma_project_root(path)
    if root is None or s0ma_off_for(root, env):
        return None
    build = build_dir_of(root)
    if build is None:
        return None
    try:
        absolute = Path(os.path.abspath(path))
        resolved = absolute.parent.resolve() / absolute.name
    except (OSError, ValueError, RuntimeError):
        return None
    if not is_inside(resolved, build, fold=folds_case()):
        return None
    try:
        shown = build.relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):
        shown = build.name
    return {
        "hookSpecificOutput": {
            "hookEventName": BEFORE_EDIT_EVENT,
            "permissionDecision": "deny",
            "permissionDecisionReason": BUILD_DIR_REFUSAL.format(build_dir=shown),
        }
    }


def check_findings(code: int, output: str) -> str | None:
    """What ``s0ma check`` found, from its exit code and its text, or ``None``.

    Exit 1 means errors. Exit 0 means none, and warnings are read from the
    summary line the report ends with. Any other exit is not a check that
    finished, and says nothing.
    """
    if code not in (0, 1):
        return None
    findings = code == 1
    for line in output.splitlines():
        match = _CHECK_RESULTS_RE.match(line.strip())
        if match and (int(match.group(1)) or int(match.group(2))):
            findings = True
    if not findings:
        return None
    text = output.strip("\n")
    return text if text.strip() else None


def edit_check_context(shown: str, findings: str) -> str:
    """The lines Claude is handed, inside :data:`EDIT_CHECK_MAX_CHARS`.

    The findings are cut at a line boundary when they do not fit, and a line
    saying there is more takes the place of what was cut.
    """
    lead = EDIT_CHECK_LEAD.format(path=shown)
    whole = "\n".join([lead, findings, EDIT_CHECK_CLOSE])
    if len(whole) <= EDIT_CHECK_MAX_CHARS:
        return whole
    more = EDIT_CHECK_MORE.format(path=shown)
    budget = EDIT_CHECK_MAX_CHARS - len(lead) - len(more) - len(EDIT_CHECK_CLOSE) - 3
    kept: list[str] = []
    used = 0
    for line in findings.splitlines():
        if used + len(line) + 1 > budget:
            break
        kept.append(line)
        used += len(line) + 1
    return "\n".join([lead, *kept, more, EDIT_CHECK_CLOSE])


def after_edit_answer(
    given: Mapping[str, Any],
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
    *,
    runner: Callable[..., Any] | None = None,
) -> dict[str, Any] | None:
    """The PostToolUse answer for one edit: what the check found, or ``None``.

    The project's own s0ma is found the way ``run`` finds it - the project's
    copy, a pin honored, the newest the launcher installed - and nothing is
    installed, updated or fetched when there is none: the answer is nothing.
    """
    values = environ(env)
    target = edit_target(given, project_dir(values))
    if target is None or not target.name.endswith(S0MA_SOURCE_SUFFIX):
        return None
    if target.name == S0MA_SOURCE_SUFFIX:
        return None
    path = Path(str(target))
    root = s0ma_project_root(path)
    if root is None or s0ma_off_for(root, values):
        return None
    base = s0ma_home(values) if home is None else home
    resolution = resolve_toolchain(values, base, root)
    program = toolchain_program(resolution, CLI_PROGRAM)
    if program is None:
        return None
    try:
        relative = os.path.relpath(os.path.abspath(path), os.path.abspath(root))
    except ValueError:
        return None
    shown = relative.replace("\\", "/")
    child = child_environment(values)
    # The check's report holds characters a Windows console code page has no
    # room for; it is read here as UTF-8 whatever the console would have been.
    child["PYTHONIOENCODING"] = "utf-8"
    child["PYTHONUTF8"] = "1"
    run = subprocess.run if runner is None else runner
    try:
        finished = run(
            [str(program), "check", relative],
            cwd=str(root),
            env=child,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=EDIT_CHECK_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    raw = getattr(finished, "stdout", b"") or b""
    output = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
    findings = check_findings(int(getattr(finished, "returncode", -1)), output)
    if findings is None:
        return None
    return {
        "hookSpecificOutput": {
            "hookEventName": AFTER_EDIT_EVENT,
            "additionalContext": edit_check_context(shown, findings),
        }
    }


def _answer_hook(answer: Callable[[dict[str, Any]], dict[str, Any] | None]) -> int:
    """Read the hook's input, print *answer*'s JSON if there is one, return 0."""
    try:
        given = read_hook_input()
        if given is None:
            return EXIT_OK
        said = answer(given)
        if said is None:
            return EXIT_OK
        line = json.dumps(said, sort_keys=True)
    except Exception:  # noqa: BLE001 - an edit is never interrupted by this
        return EXIT_OK
    try:
        print(line)
    except Exception:  # noqa: BLE001 - a closed pipe is not worth a hook error
        pass
    return EXIT_OK


def cmd_before_edit(args: argparse.Namespace) -> int:
    """Refuse an edit under a s0ma project's build folder, or say nothing.

    This always returns 0 and never raises, for the reason ``session-hint``
    gives.
    """
    del args
    return _answer_hook(before_edit_answer)


def cmd_after_edit(args: argparse.Namespace) -> int:
    """Check a ``.s0ma`` file after an edit and hand Claude any finding.

    This always returns 0 and never raises, for the reason ``session-hint``
    gives.
    """
    del args
    return _answer_hook(after_edit_answer)


# ---------------------------------------------------------------------------
# The command line.
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    """Build the whole command line, every sub-command included."""
    parser = argparse.ArgumentParser(
        prog=PROG,
        description=(
            "Find, start and look after the copy of s0ma that belongs to this project."
        ),
    )
    subcommands = parser.add_subparsers(dest="command", metavar="<command>")

    serve = subcommands.add_parser(
        "serve", help="start the s0ma MCP server (what Claude runs)"
    )
    serve.set_defaults(handler=cmd_serve)

    status = subcommands.add_parser(
        "status", help="what is installed, what runs here, and why"
    )
    status.add_argument(
        "--json", action="store_true", help="print the same facts as JSON"
    )
    status.set_defaults(handler=cmd_status)

    install = subcommands.add_parser("install", help="install s0ma on this machine")
    install.add_argument(
        "--version",
        metavar="V",
        default=None,
        help=(
            "a version to install (default: the version this plugin brings)"
        ),
    )
    install.set_defaults(handler=cmd_install)

    update = subcommands.add_parser("update", help="move to a newer s0ma")
    update.add_argument(
        "--check", action="store_true", help="only say whether a newer s0ma exists"
    )
    # Not in the help on purpose: this is the form `serve` starts in a process
    # of its own, and it is not something anyone needs to type.
    update.add_argument("--background", action="store_true", help=argparse.SUPPRESS)
    update.set_defaults(handler=cmd_update)

    pin = subcommands.add_parser("pin", help="hold this project on one version")
    pin.add_argument("version", metavar="V", help="the version this project should use")
    pin.add_argument(
        "--offline",
        action="store_true",
        help="do not ask whether that version exists; just write the file",
    )
    pin.set_defaults(handler=cmd_pin)

    unpin = subcommands.add_parser("unpin", help="stop holding this project on one version")
    unpin.set_defaults(handler=cmd_unpin)

    preference = subcommands.add_parser(
        "set",
        help="change one of s0ma's own preferences, for example: set update notify",
        epilog=f"example: {PROG} set update notify",
    )
    preference.add_argument(
        "name", nargs="?", default=None, help="the preference: " + ", ".join(SETTABLE)
    )
    preference.add_argument("value", nargs="?", default=None, help="its new value")
    preference.set_defaults(handler=cmd_set)

    prefs = subcommands.add_parser(
        "prefs", help="how s0ma is wanted on this machine and in this project"
    )
    prefs.add_argument(
        "--json", action="store_true", help="print the same facts as JSON"
    )
    prefs.set_defaults(handler=cmd_prefs)

    # Not in the command list on purpose: most machines have no key, and a
    # command about one only puzzles them. It works exactly the same, and
    # `activate --help` still answers. With no `help` argparse lists nothing.
    activate = subcommands.add_parser("activate")
    activate.set_defaults(handler=cmd_activate)

    hint = subcommands.add_parser(
        "session-hint", help="the one line a new Claude session may start with"
    )
    hint.set_defaults(handler=cmd_session_hint)

    before_edit = subcommands.add_parser(
        "before-edit",
        help="what Claude is told before an edit: no edits under a build folder",
    )
    before_edit.set_defaults(handler=cmd_before_edit)

    after_edit = subcommands.add_parser(
        "after-edit",
        help="what Claude is told after an edit to a .s0ma file: what s0ma check found",
    )
    after_edit.set_defaults(handler=cmd_after_edit)

    run = subcommands.add_parser(
        "run",
        help="run one of s0ma's own commands, for example: run -- s0ma doctor",
        description=(
            "Run one of the commands that belong to the copy of s0ma this project "
            "uses. Put the command after `--`, so its own options reach it "
            "untouched."
        ),
        epilog=f"example: {PROG} run -- s0ma doctor",
    )
    run.set_defaults(handler=cmd_run, child_argv=[])

    # The command was called `remove` before any release had it. Its files in
    # s0ma's `launcher` folder, remove-pending, remove-python and
    # remove-python-names, and the hidden `finish-removal` below keep that name
    # on purpose: nobody sees them, and renaming files on disk adds risk and
    # nothing else.
    remove = subcommands.add_parser(
        "uninstall",
        help="take s0ma off this machine, by name, when you say yes",
        description=(
            "Remove what s0ma keeps on this machine. Without --yes nothing is "
            "deleted. --yes removes the installed versions, what they were "
            "installed from, the Python fetched for s0ma and the launcher's "
            "state, and keeps your settings and feedback files. "
            "--all --yes removes those too, and the folder itself when nothing "
            "else is in it. Only files s0ma or uv put there are deleted, one by "
            "one, even inside s0ma's own folders. Anything else is left alone "
            "and named. A folder set with S0MA_HOME that s0ma-launch never "
            "wrote to is refused, and so is your home folder or anything above "
            "it. A file in use is removed the next time s0ma starts. On Windows "
            "the Python s0ma-launch runs on goes once nothing runs on it, at the "
            "latest the next time Claude starts s0ma. Outside s0ma's folders, "
            "--all --yes deletes one file: the tool-call log s0ma-mcp writes to "
            ".cache/s0ma-mcp/telemetry.jsonl in your home folder when its "
            "telemetry is on, and that folder when it is then empty. It goes "
            "only when it is a plain file, and nothing there is deleted when "
            "the file or a folder on the way is a link. Nothing else outside "
            "s0ma's folders is deleted. Nothing here uses the network."
        ),
        epilog=(
            f"--check --format json prints one object (schema {REMOVE_CHECK_SCHEMA}) "
            "with these fields: home, home_exists, feedback_home, installed (a list "
            "of version and bytes), downloads_bytes, python_bytes, software_bytes, "
            "total_bytes, settings_saved, unsent_feedback_drafts, telemetry_file, "
            "telemetry_file_goes_with_all, unknown (a list of paths), unreadable "
            "(a list of paths), launcher_python, launcher_python_removed_later, "
            "refused, removal_pending, software_present, nothing_to_remove."
        ),
    )
    remove.add_argument(
        "--check", action="store_true", help="say what is there and delete nothing"
    )
    remove.add_argument(
        "--all",
        action="store_true",
        help=(
            "also remove what you saved: settings, feedback files, and anything "
            "else s0ma keeps for you"
        ),
    )
    remove.add_argument(
        "--yes",
        action="store_true",
        help="delete what is named. Without it nothing is deleted.",
    )
    remove.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="with --check, json prints the same facts as data",
    )
    remove.set_defaults(handler=cmd_remove)

    # Not in the command list on purpose: only the plugin's two Windows
    # commands run it, to ask whether they may delete the Python `uninstall`
    # left. It prints nothing, and its exit code is the whole answer.
    finish = subcommands.add_parser("finish-removal")
    finish.set_defaults(handler=cmd_finish_removal)

    return parser


def split_run_argv(argv: Sequence[str]) -> tuple[list[str], list[str] | None]:
    """Separate ``run``'s own arguments from the command it should run.

    ``run -- s0ma doctor --verbose`` has to reach s0ma with ``--verbose``
    intact, so everything after the first ``--`` is taken out before the command
    line is parsed. ``run s0ma doctor`` works too; ``run --help`` still prints
    the help.
    """
    parts = list(argv)
    if not parts or parts[0] != "run":
        return parts, None
    rest = parts[1:]
    if "--" in rest:
        cut = rest.index("--")
        return ["run", *rest[:cut]], rest[cut + 1 :]
    if rest and rest[0] in ("-h", "--help"):
        return parts, None
    return ["run"], rest


def main(argv: Sequence[str] | None = None) -> int:
    """Run one command and return its exit code. Never raises to the caller."""
    raw = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    head, child = split_run_argv(raw)
    try:
        args = parser.parse_args(head)
    except SystemExit as stop:
        return int(stop.code or EXIT_OK)
    if getattr(args, "command", None) is None:
        parser.print_help(sys.stderr)
        return EXIT_USAGE
    if child is not None:
        args.child_argv = child
    try:
        return int(args.handler(args))
    except LauncherError as failure:
        say(failure.message)
        return failure.code
    except KeyboardInterrupt:
        say("Stopped.")
        return EXIT_USAGE
    except BrokenPipeError:
        return EXIT_OK


if __name__ == "__main__":  # pragma: no cover - exercised as a whole program
    sys.exit(main())
