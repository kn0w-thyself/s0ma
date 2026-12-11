"""Where this ``s0ma`` is running, so that what it says fits that place.

There are three places:

* **Under the plugin.** The s0ma plugin for Claude ran this command, or
  started the server. Its wrappers set ``S0MA_PLUGIN=claude`` for
  everything they run.
* **Claude with no plugin.** Claude Code ran this command, but not through
  the plugin. Claude Code sets ``CLAUDECODE=1`` for every command it runs,
  in the Code mode of the Claude Desktop app too. The ``s0ma`` command is
  all s0ma needs there; the server is optional, and comes from the plugin
  or from ``s0ma-mcp`` connected by hand, never both.
* **A terminal.** Neither of those.

The plugin wins when both are set, because the plugin's commands run
inside Claude Code. ``s0ma doctor``, ``s0ma --help`` and ``s0ma new
project`` ask :func:`where_s0ma_runs`; nothing else reads the two
variables.

``s0ma doctor`` and ``s0ma new project`` also look for the server's
command, on ``PATH`` and beside the Python running s0ma. Both ask
:func:`find_server`, so the two always agree. After ``uv tool install
s0ma-lang`` the server sits beside s0ma's Python before uv's tool folder is
on ``PATH``; found only there, it is registered by its full path.

When ``s0ma new project`` prints the command that runs a project's own
Python, it asks :func:`python_command` which Python to name, so that the
printed command works where the person is.
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

if TYPE_CHECKING:
    from collections.abc import Mapping

#: The variable the plugin's wrappers set, and the one value that counts.
PLUGIN_VARIABLE: Final = "S0MA_PLUGIN"
PLUGIN_VALUE: Final = "claude"

#: The variable Claude Code sets for the commands it runs, and its value.
CLAUDE_CODE_VARIABLE: Final = "CLAUDECODE"
CLAUDE_CODE_VALUE: Final = "1"

Place = Literal["plugin", "claude", "terminal"]

#: The plugin ran this command or started the server.
UNDER_PLUGIN: Final[Place] = "plugin"
#: Claude Code ran this command, not through the plugin.
CLAUDE_WITHOUT_PLUGIN: Final[Place] = "claude"
#: Anything else.
TERMINAL: Final[Place] = "terminal"

#: The variable uv sets for everything it starts (``uv run``, ``uvx``).
UV_VARIABLE: Final = "UV"

#: The Python a printed command names when the ``python`` on ``PATH`` is
#: s0ma's own.
PLAIN_PYTHON: Final = "python"

#: The Python a printed command names otherwise: uv finds the project's.
UV_RUN_PYTHON: Final = "uv run python"

#: The command the ``s0ma-lang-mcp`` package installs to start the server.
SERVER_COMMAND: Final = "s0ma-mcp"

#: The server program's file names, looked for beside the running Python.
SERVER_NAMES: Final = ("s0ma-mcp", "s0ma-mcp.exe")

#: The heading the passage below sits under in ``s0ma doctor``'s text.
CLAUDE_NOTE_HEADING: Final = "claude"

#: The documentation id the passage below sends a reader to.
CLAUDE_GUIDE: Final = "doc:guide/claude-integration"

#: What ``s0ma doctor`` and ``s0ma --help`` add in Claude with no plugin:
#: the ``s0ma`` command is enough there, and the server is optional. It
#: comes from the plugin or from ``s0ma-mcp`` connected by hand, never
#: both, because the plugin starts a server of its own and the two would
#: be two s0ma servers.
CLAUDE_NOTE: Final = (
    "In Claude Code and in the Code mode of the Claude Desktop app, s0ma "
    "works through the `s0ma` command, and nothing more needs setting up. "
    "The s0ma server is optional. It gives Claude s0ma's own tools, and it "
    "comes with the s0ma plugin or from `s0ma-mcp` connected by hand: one "
    "or the other, never both. The steps are in "
    f"`s0ma docs show {CLAUDE_GUIDE}`."
)


def where_s0ma_runs(env: Mapping[str, str] | None = None) -> Place:
    """Which of the three places this is, read from *env* (default: this process).

    Under the plugin when ``S0MA_PLUGIN`` is exactly ``claude``; Claude
    with no plugin when it is not and ``CLAUDECODE`` is exactly ``1``; a
    terminal otherwise.
    """
    values = os.environ if env is None else env
    if values.get(PLUGIN_VARIABLE) == PLUGIN_VALUE:
        return UNDER_PLUGIN
    if values.get(CLAUDE_CODE_VARIABLE) == CLAUDE_CODE_VALUE:
        return CLAUDE_WITHOUT_PLUGIN
    return TERMINAL


def server_on_path() -> str | None:
    """Where the ``s0ma-mcp`` command is on ``PATH``, or ``None``."""
    return shutil.which(SERVER_COMMAND)


def server_beside_python() -> str | None:
    """The server program in the folder of the Python running s0ma, or ``None``.

    The plugin's s0ma runs from a toolchain that is on no ``PATH``, and a
    ``uv tool install`` puts its commands in a folder that may not be on
    ``PATH`` yet; in both, the server's program sits beside s0ma's Python.
    """
    if not sys.executable:
        return None
    folder = Path(sys.executable).parent
    for name in SERVER_NAMES:
        candidate = folder / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


@dataclass(frozen=True)
class ServerLookup:
    """Where the server's program was found, and whether that was on ``PATH``."""

    #: The program's path, or ``None`` when it was found nowhere.
    executable: str | None
    #: Whether ``PATH`` found it, so that the bare command name reaches it.
    on_path: bool

    @property
    def found(self) -> bool:
        return self.executable is not None

    @property
    def command(self) -> str:
        """How a registration line names the server.

        The bare ``s0ma-mcp`` when ``PATH`` finds it or nothing does; its
        full path, in double quotes if it holds a space, when it was found
        only beside s0ma's Python, where the bare name would not resolve.
        """
        if self.executable is None or self.on_path:
            return SERVER_COMMAND
        if " " in self.executable:
            return f'"{self.executable}"'
        return self.executable


def find_server(place: Place) -> ServerLookup:
    """The one lookup for ``s0ma-mcp`` that ``s0ma doctor`` and ``s0ma new project`` share.

    Both places are looked in everywhere. Under the plugin, beside the
    running Python comes first, because the plugin's toolchain is on no
    ``PATH``; elsewhere ``PATH`` comes first.
    """
    if place == UNDER_PLUGIN:
        beside = server_beside_python()
        if beside is not None:
            return ServerLookup(beside, on_path=False)
        on_path = server_on_path()
        return ServerLookup(on_path, on_path=on_path is not None)
    on_path = server_on_path()
    if on_path is not None:
        return ServerLookup(on_path, on_path=True)
    return ServerLookup(server_beside_python(), on_path=False)


def register_line(command: str = SERVER_COMMAND) -> str:
    """The ``claude mcp add`` line that registers the server named *command*."""
    return f"claude mcp add s0ma -- {command}"


def python_command(
    env: Mapping[str, str] | None = None,
    executable: str | None = None,
) -> str:
    """The Python to name in a printed command that runs a project's own code.

    A project's bootstrap imports s0ma, so the Python that runs it has to be
    one s0ma is installed in. After ``uv tool install s0ma-lang`` s0ma lives
    in uv's own environment for it, and the ``python`` on ``PATH``, if there
    is one, is some other Python: ``python bootstrap/main.py`` then fails
    with ``No module named 's0ma'``. ``uv run python`` from the project
    folder works there.

    * ``uv run python`` when uv started this s0ma (*env* has ``UV``, which
      ``uv run`` and ``uvx`` set): the person is working through uv.
    * ``python`` when the ``python`` found on *env*'s ``PATH`` is in the
      same folder as *executable* (default: the Python running s0ma), as in
      an activated virtual environment s0ma is installed in. The folders
      are compared, not the files: a virtual environment's ``python`` is a
      link to the base interpreter, so resolving the files would match a
      Python that does not have s0ma.
    * ``uv run python`` otherwise.

    Only what s0ma prints uses this. Nothing written into a project does,
    so a project's files never depend on the machine it was made on.
    """
    values = os.environ if env is None else env
    if values.get(UV_VARIABLE):
        return UV_RUN_PYTHON
    running = sys.executable if executable is None else executable
    found = shutil.which(PLAIN_PYTHON, path=values.get("PATH", os.defpath))
    if running and found:
        try:
            if os.path.samefile(os.path.dirname(found), os.path.dirname(running)):
                return PLAIN_PYTHON
        except OSError:
            pass
    return UV_RUN_PYTHON
