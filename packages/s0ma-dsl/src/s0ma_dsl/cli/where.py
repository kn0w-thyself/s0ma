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

In a terminal, ``s0ma doctor`` and ``s0ma new project`` also ask whether
the server's command is on ``PATH``. Both ask :func:`server_on_path`, so
the two always agree.
"""

from __future__ import annotations

import os
import shutil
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

#: The command the ``s0ma-lang-mcp`` package installs to start the server.
SERVER_COMMAND: Final = "s0ma-mcp"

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
    """Where the ``s0ma-mcp`` command is on ``PATH``, or ``None``.

    The one lookup ``s0ma doctor`` and ``s0ma new project`` share.
    """
    return shutil.which(SERVER_COMMAND)
