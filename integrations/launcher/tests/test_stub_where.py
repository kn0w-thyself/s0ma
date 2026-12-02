"""What the stub says under the plugin, and what it says anywhere else.

s0ma has two ways into Claude. The plugin serves Claude Code and the Code mode
of the Claude Desktop app, and brings skills such as ``/s0ma:start`` and the
``s0ma-launch`` command. The Desktop extension serves Desktop's chat and brings
only the server. Both run this launcher, and the plugin's ``.mcp.json`` sets
``S0MA_PLUGIN=claude`` for it while the extension sets nothing.

So the stub keeps its words when the plugin started it, and anywhere else it
names no skill and no command, since neither is there, and ends by saying that
Claude Code and Code mode take the plugin. These tests hold both halves.
:func:`isolated_home` clears the variable, so a test here runs as the
extension unless it asks for :func:`under_plugin`.
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

#: What the instructions said before the stub knew where it ran, for a machine
#: with nothing installed. Under the plugin they still say exactly this.
PLUGIN_INSTRUCTIONS = (
    "s0ma is not installed on this machine yet, so none of s0ma's own tools are "
    "available in this session yet. When the person wants s0ma, ask them whether "
    "to install it, and on a yes call s0ma_install: it goes into s0ma's own "
    "folder in their home directory, nothing in their projects changes, and it "
    "can take a minute or two. s0ma's own tools then appear in this session; if "
    "they do not, starting a new session brings them. Where skills are "
    "available, the /s0ma:start skill does the same install and carries on to "
    "build something."
)

#: The sentence only the plugin may end with.
START_SENTENCE = (
    "Where skills are available, the /s0ma:start skill does the same install and "
    "carries on to build something."
)

#: How the stub ends outside the plugin, word for word.
PLUGIN_WORDS = (
    "In Claude Code and in the Code mode of the Claude Desktop app, s0ma works "
    "through its plugin, which brings its commands and a guided start. If the "
    "person is there, tell them to add the s0ma plugin and start a new session. "
    "Do not register the server by hand."
)

#: What no text from the stub outside the plugin may hold: a plugin skill, the
#: launcher's command, registering a server by hand, the PATH, or activating an
#: environment. None of them is there in the chat of Claude Desktop.
NOT_IN_CHAT = re.compile(r"/s0ma:|s0ma-launch|(?i:claude mcp add)|\bPATH\b|\b[Aa]ctivat")


def drive(
    launcher: ModuleType, messages: list[dict[str, Any]], **kwargs: Any
) -> dict[Any, Any]:
    """Feed *messages* to the stub in process; return each answer by its id."""
    source = io.StringIO("".join(json.dumps(one) + "\n" for one in messages))
    sink = io.StringIO()
    assert launcher.serve_stub(source, sink, **kwargs) == 0
    answers = [json.loads(line) for line in sink.getvalue().splitlines() if line.strip()]
    return {answer.get("id"): answer for answer in answers}


def initialize(message_id: Any = 1) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": message_id,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "the test client", "version": "1.0.0"},
        },
    }


def call(tool: str, message_id: Any) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": message_id,
        "method": "tools/call",
        "params": {"name": tool, "arguments": {}},
    }


def text_of(answer: dict[str, Any]) -> str:
    return str(answer["result"]["content"][0]["text"])


def nothing_installed(launcher: ModuleType) -> Any:
    return launcher.Resolution(
        kind=launcher.KIND_NONE,
        path=None,
        version=None,
        reason="s0ma is not installed on this machine yet.",
    )


def session_texts(
    launcher: ModuleType, home: Path, project: Path, run_cli: Any
) -> dict[str, str]:
    """What a session with nothing to run hears, and what ``serve`` logs.

    The status tool is called before ``initialize``, so the stub has no
    session to hand over and starts nothing.
    """
    answers = drive(
        launcher,
        [
            call("s0ma_setup_status", 2),
            call("s0ma_build_everything", 3),
            {"jsonrpc": "2.0", "id": 4, "method": "sampling/createMessage"},
            initialize(1),
        ],
        home=home,
        project=project,
    )
    code, out, err = run_cli("serve")
    assert code == 0 and out == ""
    return {
        "instructions": str(answers[1]["result"]["instructions"]),
        "status tool": text_of(answers[2]),
        "unknown tool": text_of(answers[3]),
        "unknown method": str(answers[4]["error"]["message"]),
        "serve on stderr": err,
    }


# ---------------------------------------------------------------------------
# The two halves of the instructions.
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("under_plugin")
def test_under_the_plugin_the_instructions_are_what_they_were(
    launcher: ModuleType, isolated_home: Path, project: Path
) -> None:
    resolution = nothing_installed(launcher)
    assert launcher.stub_instructions(resolution) == PLUGIN_INSTRUCTIONS

    answers = drive(launcher, [initialize()], home=isolated_home, project=project)
    instructions = answers[1]["result"]["instructions"]
    assert instructions == PLUGIN_INSTRUCTIONS
    assert "/s0ma:start" in instructions


def test_anywhere_else_the_instructions_end_with_the_plugin_words(
    launcher: ModuleType, isolated_home: Path, project: Path
) -> None:
    assert launcher.STUB_PLUGIN_WORDS == PLUGIN_WORDS
    expected = PLUGIN_INSTRUCTIONS.replace(START_SENTENCE, PLUGIN_WORDS)
    assert expected.endswith(PLUGIN_WORDS)

    assert launcher.stub_instructions(nothing_installed(launcher)) == expected
    answers = drive(launcher, [initialize()], home=isolated_home, project=project)
    instructions = answers[1]["result"]["instructions"]
    assert instructions == expected
    assert NOT_IN_CHAT.search(instructions) is None, instructions


@pytest.mark.parametrize("value", ["", "Claude", "claude ", " claude", "1", "plugin"])
def test_only_the_plugins_exact_value_counts(launcher: ModuleType, value: str) -> None:
    resolution = nothing_installed(launcher)
    text = launcher.stub_instructions(resolution, {launcher.PLUGIN_VARIABLE: value})
    assert text.endswith(PLUGIN_WORDS)
    assert launcher.started_by_plugin({launcher.PLUGIN_VARIABLE: value}) is False


def test_the_plugins_value_is_read_from_the_environment_it_is_given(
    launcher: ModuleType,
) -> None:
    """An explicit *env* wins over this process's own, either way round."""
    resolution = nothing_installed(launcher)
    plugin = {launcher.PLUGIN_VARIABLE: launcher.PLUGIN_VALUE}
    assert launcher.stub_instructions(resolution, plugin) == PLUGIN_INSTRUCTIONS
    assert launcher.stub_instructions(resolution, {}).endswith(PLUGIN_WORDS)
    assert launcher.started_by_plugin(plugin) is True
    assert launcher.started_by_plugin({}) is False


# ---------------------------------------------------------------------------
# Everything else the stub says.
# ---------------------------------------------------------------------------


def test_anywhere_else_no_text_the_stub_gives_names_a_skill_or_a_command(
    launcher: ModuleType,
    isolated_home: Path,
    project: Path,
    tmp_path: Path,
    run_cli: Any,
    make_toolchain: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The instructions, both tools, the errors, the log, and every install answer."""
    texts = session_texts(launcher, isolated_home, project, run_cli)
    assert texts["unknown tool"].endswith(PLUGIN_WORDS)
    assert "Next step:    Ask Claude to install s0ma." in texts["status tool"]
    assert "Ask Claude to install s0ma." in texts["serve on stderr"]

    # A project that asks for a version this machine has not got.
    pinned = tmp_path / "pinned"
    pinned.mkdir()
    (pinned / launcher.PIN_FILENAME).write_text("0.19.0\n", encoding="utf-8")
    with monkeypatch.context() as there:
        there.setenv(launcher.ENV_PROJECT_DIR, str(pinned))
        for name, text in session_texts(launcher, isolated_home, pinned, run_cli).items():
            texts[f"{name}, pinned"] = text
    asked = "Ask Claude to install s0ma 0.19.0, the version this project asks for."
    assert asked in texts["status tool, pinned"]
    assert asked in texts["serve on stderr, pinned"]

    # Installs that could not help: a pin that holds no version, and a
    # toolchain folder with no s0ma in it.
    unreadable = tmp_path / "unreadable"
    unreadable.mkdir()
    (unreadable / launcher.PIN_FILENAME).write_text("not a version\n", encoding="utf-8")
    answers = drive(
        launcher, [call("s0ma_install", 1)], home=isolated_home, project=unreadable
    )
    texts["install, unreadable pin"] = text_of(answers[1])
    empty = tmp_path / "empty"
    empty.mkdir()
    with monkeypatch.context() as there:
        there.setenv(launcher.ENV_TOOLCHAIN, str(empty))
        answers = drive(
            launcher, [call("s0ma_install", 1)], home=isolated_home, project=project
        )
    texts["install, toolchain folder"] = text_of(answers[1])

    # An install that worked, but s0ma still is not what runs here.
    with monkeypatch.context() as patched:
        patched.setattr(launcher, "install_version", lambda home, **kwargs: "0.30.0")
        answers = drive(
            launcher, [call("s0ma_install", 1)], home=isolated_home, project=project
        )
    texts["install, not what runs here"] = text_of(answers[1])
    assert texts["install, not what runs here"] == (
        "s0ma 0.30.0 is installed, but it is not what runs here. s0ma is not "
        "installed on this machine yet. Ask Claude to install s0ma."
    )

    # s0ma arrives mid-session, older than this launcher's own version.
    make_toolchain("0.18.0")
    answers = drive(
        launcher, [call("s0ma_setup_status", 1)], home=isolated_home, project=project
    )
    arrived = text_of(answers[1])
    texts["status tool, s0ma arrived"] = arrived
    assert "Next step:    Nothing - s0ma is ready." in arrived
    assert (
        "Updates:      automatic notice - you are told when the plugin brings a "
        "newer s0ma\n"
    ) in arrived

    # The answers that do not depend on where the stub runs.
    attempt = launcher.StubInstall()
    attempt.note("Building a private Python environment for s0ma 0.30.0...")
    texts["still installing"] = launcher.stub_still_installing_text(attempt)
    texts["another window"] = launcher.stub_elsewhere_text()
    texts["install failed"] = launcher.stub_failed_text(
        launcher.LauncherError(launcher.EXIT_NO_UV, launcher.UV_MISSING_MESSAGE)
    )
    texts["installed, tools here"] = launcher.stub_installed_text("s0ma 0.30.0", True)
    texts["installed, tools next time"] = launcher.stub_installed_text(
        "s0ma 0.30.0", False
    )

    for where, text in texts.items():
        assert text.strip(), where
        found = NOT_IN_CHAT.findall(text)
        assert not found, f"{where} names {found}: {text!r}"


@pytest.mark.usefixtures("under_plugin")
def test_under_the_plugin_the_same_texts_name_the_start_skill(
    launcher: ModuleType, isolated_home: Path, project: Path, run_cli: Any
) -> None:
    """The plugin's words are kept, and the check above would have caught them."""
    texts = session_texts(launcher, isolated_home, project, run_cli)
    for where in ("instructions", "status tool", "unknown tool", "serve on stderr"):
        assert "/s0ma:start" in texts[where], where
        assert NOT_IN_CHAT.search(texts[where]) is not None, where
    assert "`s0ma-launch install` in a terminal" in texts["status tool"]
    assert "`s0ma-launch update` installs it" in texts["status tool"]
    assert PLUGIN_WORDS not in "\n".join(texts.values())


def test_status_in_a_terminal_keeps_its_words(run_cli: Any, make_toolchain: Any) -> None:
    """``s0ma-launch status`` is not the stub: it reads no variable and keeps
    naming the skill and the command, whoever runs it."""
    code, out, _ = run_cli("status")
    assert code == 0
    assert (
        "Next step:    Run /s0ma:start in Claude, or `s0ma-launch install` in a "
        "terminal."
    ) in out

    make_toolchain("0.18.0")
    _, out, _ = run_cli("status")
    assert "run `s0ma-launch update` to move to it now." in out
    assert "and `s0ma-launch update` installs it" in out
