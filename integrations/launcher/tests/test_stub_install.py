"""The stub's install tool, and handing the session over to the real server.

Claude Desktop's chat has no skills and no terminal, so when s0ma is not on the
machine the stub server itself has to install it - but only when Claude calls
``s0ma_install``, which it does after asking the person. Once s0ma is there the
stub hands the same session over to the real ``s0ma-mcp`` server, so nobody has
to restart anything.

Nothing here touches a network or runs the real uv. uv is stood in through the
launcher's own call to ``subprocess.run`` (:class:`FakeUv`), and the real
server is stood in by a tiny script run with this interpreter
(:data:`STAND_IN_SERVER`), started through the stub's ``spawn`` seam. The tests
that need a session to stay open while something happens drive the stub on a
thread through :class:`LiveHost`; the rest hand it every line at once.
"""

from __future__ import annotations

import io
import json
import queue
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import fake_control_plane
from fake_control_plane import FakeControlPlane

control_plane = fake_control_plane.control_plane
keyed = fake_control_plane.keyed

#: Anything that could be a real key, in any output. Nothing may match.
KEY_SHAPED = re.compile(r"s0ma_(?:live|test)_[A-Za-z0-9_-]{4,}")

#: How long a test waits for something that should happen in well under a
#: second. Generous, because a busy CI machine is slow, not wrong.
PATIENCE_SECONDS = 30.0

#: What the stand-in says about itself at ``initialize``, as the real server does.
REAL_INSTRUCTIONS = "This server exposes the s0ma authoring toolchain."

#: The stub's sentence for a host that did not refresh its list.
NOT_LISTED = (
    "If they are not listed yet, start a new session, or in Claude Desktop turn "
    "the s0ma extension off and on."
)

#: The real server's introduction, as a tool result carries it.
INTRODUCTION = "The s0ma server introduces itself this way:\n" + REAL_INSTRUCTIONS

#: The stand-in for the real server. It answers ``initialize`` in one of a few
#: ways (argv[1]; ``quiet`` gives no instructions), says something on its own once it is initialized, answers
#: ``tools/list`` and ``tools/call`` as the real server would, and records every
#: line it was sent (argv[2]). ``test/quit`` makes it answer and stop with 7.
STAND_IN_SERVER = r'''
import json
import sys

mode = sys.argv[1]
log = open(sys.argv[2], "a", encoding="utf-8")
REAL_INSTRUCTIONS = "This server exposes the s0ma authoring toolchain."


def send(message):
    sys.stdout.buffer.write((json.dumps(message) + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()


while True:
    raw = sys.stdin.buffer.readline()
    if not raw:
        break
    log.write(raw.decode("utf-8"))
    log.flush()
    message = json.loads(raw)
    method = message.get("method")
    ident = message.get("id")
    if method == "initialize":
        if mode == "silent":
            continue
        if mode == "exit":
            sys.exit(0)
        if mode == "error":
            send({"jsonrpc": "2.0", "id": ident, "error": {"code": -32603, "message": "no"}})
            continue
        version = message["params"].get("protocolVersion")
        if mode == "other-version":
            version = "1999-01-01"
        result = {
            "protocolVersion": version,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "s0ma", "version": "real"},
        }
        if mode != "quiet":
            result["instructions"] = REAL_INSTRUCTIONS
        send({"jsonrpc": "2.0", "id": ident, "result": result})
    elif method == "notifications/initialized":
        send(
            {
                "jsonrpc": "2.0",
                "method": "notifications/message",
                "params": {"level": "info", "data": "the real server is here"},
            }
        )
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": ident, "result": {"tools": [{"name": "real_tool"}]}})
    elif method == "tools/call":
        name = message["params"]["name"]
        text = "the real server ran " + name
        send(
            {
                "jsonrpc": "2.0",
                "id": ident,
                "result": {"content": [{"type": "text", "text": text}], "isError": False},
            }
        )
    elif method == "test/quit":
        send({"jsonrpc": "2.0", "id": ident, "result": {}})
        sys.exit(7)
    elif ident is not None:
        send({"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": "?"}})
'''


# ---------------------------------------------------------------------------
# Stand-ins.
# ---------------------------------------------------------------------------


class FakeUv:
    """Stands in for ``subprocess.run`` when the launcher runs uv.

    ``uv venv <dir>`` leaves a Python behind; ``uv pip install --python <py>``
    leaves the s0ma programs and a ``s0ma_lang_mcp`` record beside it, for the
    version the ``.partial`` directory is named after - so it serves the keyed
    route (wheel files) and the keyless one (``s0ma-lang==<v>``) alike.
    ``fail`` makes the install step refuse; ``gate``, when given, holds the
    install step until it is set, and ``reached`` says that it got there.
    """

    def __init__(self) -> None:
        self.fail = False
        self.gate: threading.Event | None = None
        self.reached = threading.Event()
        self.calls: list[tuple[list[str], dict[str, str]]] = []
        self.lock = threading.Lock()

    def __call__(self, command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        with self.lock:
            self.calls.append(([str(part) for part in command], dict(kwargs.get("env") or {})))
        arguments = [str(part) for part in command[1:]]
        if arguments[:1] == ["venv"]:
            python = Path(arguments[-1]) / "bin" / "python"
            python.parent.mkdir(parents=True, exist_ok=True)
            python.write_text("fake python\n", encoding="utf-8")
            return subprocess.CompletedProcess(command, 0, "", "")
        if arguments[:2] == ["pip", "install"]:
            self.reached.set()
            if self.gate is not None:
                assert self.gate.wait(PATIENCE_SECONDS), "the test never let the install go"
            if self.fail:
                return subprocess.CompletedProcess(
                    command, 1, "", "  x No solution found when resolving dependencies\n"
                )
            python = Path(arguments[arguments.index("--python") + 1])
            root = python.parent.parent
            version = root.name.removesuffix(".partial")
            for name in ("s0ma-mcp", "s0ma"):
                (python.parent / name).write_text("fake\n", encoding="utf-8")
            record = root / "lib" / "python3.11" / "site-packages"
            (record / f"s0ma_lang_mcp-{version}.dist-info").mkdir(parents=True, exist_ok=True)
            return subprocess.CompletedProcess(command, 0, "", "")
        raise AssertionError(f"the launcher ran something unexpected: {command}")

    def installs(self) -> list[list[str]]:
        """The ``uv pip install`` commands, in order."""
        with self.lock:
            return [command for command, _ in self.calls if command[1:3] == ["pip", "install"]]

    def environments(self) -> list[list[str]]:
        """The ``uv venv`` commands, in order: one per install that began."""
        with self.lock:
            return [command for command, _ in self.calls if command[1:2] == ["venv"]]


@pytest.fixture
def fake_uv(
    launcher: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> FakeUv:
    """uv stood in, and a ``UV`` that names a file, so uv is always found."""
    for name in ("S0MA_LAUNCH_OFFLINE_INSTALL", "UV_FIND_LINKS", "UV_NO_INDEX"):
        monkeypatch.delenv(name, raising=False)
    named = tmp_path / "uv-from-the-host"
    named.write_text("", encoding="utf-8")
    monkeypatch.setenv("UV", str(named))
    stand_in = FakeUv()
    monkeypatch.setattr(launcher.subprocess, "run", stand_in)
    return stand_in


class StandIn:
    """The ``spawn`` seam: starts :data:`STAND_IN_SERVER` instead of s0ma-mcp."""

    def __init__(self, tmp_path: Path, mode: str = "ok") -> None:
        self.mode = mode
        self.script = tmp_path / "stand_in_server.py"
        self.script.write_text(STAND_IN_SERVER, encoding="utf-8")
        self.log = tmp_path / "stand_in_server.log"
        self.started: list[tuple[list[str], dict[str, Any], Any]] = []

    def __call__(self, argv: list[str], **kwargs: Any) -> Any:
        process = subprocess.Popen(  # noqa: S603 - this interpreter, a local script
            [sys.executable, str(self.script), self.mode, str(self.log)], **kwargs
        )
        self.started.append((list(argv), dict(kwargs), process))
        return process

    def received(self) -> list[dict[str, Any]]:
        """Every message the stand-in was sent."""
        if not self.log.is_file():
            return []
        text = self.log.read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines() if line.strip()]


# ---------------------------------------------------------------------------
# Driving the stub.
# ---------------------------------------------------------------------------


def initialize(message_id: Any = 1, version: str = "2025-06-18") -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": message_id,
        "method": "initialize",
        "params": {
            "protocolVersion": version,
            "capabilities": {"roots": {}},
            "clientInfo": {"name": "the test client", "version": "1.0.0"},
        },
    }


def request(method: str, message_id: Any, **params: Any) -> dict[str, Any]:
    message: dict[str, Any] = {"jsonrpc": "2.0", "id": message_id, "method": method}
    if params:
        message["params"] = params
    return message


def call(tool: str, message_id: Any) -> dict[str, Any]:
    return request("tools/call", message_id, name=tool, arguments={})


INITIALIZED = {"jsonrpc": "2.0", "method": "notifications/initialized"}

LIST_CHANGED = [
    "notifications/tools/list_changed",
    "notifications/prompts/list_changed",
    "notifications/resources/list_changed",
]


def drive(
    launcher: ModuleType, messages: list[dict[str, Any]], **kwargs: Any
) -> tuple[int, list[dict[str, Any]], str]:
    """Hand the stub every message at once; return the code, the replies, the text."""
    source = io.StringIO("".join(json.dumps(one) + "\n" for one in messages))
    sink = io.StringIO()
    code = int(launcher.serve_stub(source, sink, **kwargs))
    written = sink.getvalue()
    return code, [json.loads(line) for line in written.splitlines() if line.strip()], written


def reply_to(replies: list[dict[str, Any]], message_id: Any) -> dict[str, Any]:
    found = [one for one in replies if one.get("id") == message_id and "method" not in one]
    assert len(found) == 1, f"not one reply to {message_id!r} in {replies}"
    return found[0]


def text_of(reply: dict[str, Any]) -> str:
    text = reply["result"]["content"][0]["text"]
    assert isinstance(text, str)
    return text


def methods_of(replies: list[dict[str, Any]]) -> list[str]:
    return [str(one["method"]) for one in replies if "method" in one]


class QueueInput:
    """A host's side of the stub's input that stays open until it is closed."""

    def __init__(self) -> None:
        self.lines: queue.Queue[str] = queue.Queue()

    def send(self, message: dict[str, Any]) -> None:
        self.lines.put(json.dumps(message) + "\n")

    def close(self) -> None:
        self.lines.put("")

    def readline(self) -> str:
        return self.lines.get()


class Collector:
    """The host's side of the stub's output, safe to read while it is written."""

    def __init__(self) -> None:
        self.text = ""
        self.changed = threading.Condition()

    def write(self, text: str) -> int:
        with self.changed:
            self.text += text
            self.changed.notify_all()
        return len(text)

    def flush(self) -> None:
        return None

    def messages(self) -> list[dict[str, Any]]:
        with self.changed:
            text = self.text
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    def wait_for(self, found: Callable[[list[dict[str, Any]]], bool]) -> list[dict[str, Any]]:
        deadline = time.monotonic() + PATIENCE_SECONDS
        while True:
            messages = self.messages()
            if found(messages):
                return messages
            remaining = deadline - time.monotonic()
            assert remaining > 0, f"waited in vain; the host has seen {messages}"
            with self.changed:
                self.changed.wait(min(remaining, 0.5))


class LiveHost:
    """The stub serving one session on a thread, for as long as a test likes."""

    def __init__(self, launcher: ModuleType, **kwargs: Any) -> None:
        self.input = QueueInput()
        self.output = Collector()
        self.code: list[int] = []
        self.thread = threading.Thread(
            target=lambda: self.code.append(
                int(launcher.serve_stub(self.input, self.output, **kwargs))
            ),
            daemon=True,
        )
        self.thread.start()

    def ask(self, message: dict[str, Any]) -> dict[str, Any]:
        """Send one request and wait for its reply."""
        self.input.send(message)
        ident = message["id"]
        replies = self.output.wait_for(
            lambda seen: any(one.get("id") == ident and "method" not in one for one in seen)
        )
        return reply_to(replies, ident)

    def close(self) -> int:
        self.input.close()
        self.thread.join(PATIENCE_SECONDS)
        assert not self.thread.is_alive(), "the stub did not end when its input closed"
        return self.code[0]


def install_threads() -> list[threading.Thread]:
    return [one for one in threading.enumerate() if one.name == "s0ma-launch-install"]


def wait_for_install_threads() -> None:
    for thread in install_threads():
        thread.join(PATIENCE_SECONDS)


@pytest.fixture(autouse=True)
def _no_install_left_running() -> Any:
    """An install thread a test started is finished before the next test."""
    yield
    wait_for_install_threads()


# ---------------------------------------------------------------------------
# The tool itself.
# ---------------------------------------------------------------------------


def test_the_install_tool_is_listed_beside_the_status_tool(launcher: ModuleType) -> None:
    _, replies, _ = drive(launcher, [initialize(), request("tools/list", 2)])
    tools = reply_to(replies, 2)["result"]["tools"]

    assert [tool["name"] for tool in tools] == ["s0ma_setup_status", "s0ma_install"]
    install = tools[1]
    assert install["title"] == "Install s0ma"
    assert install["inputSchema"] == {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }
    assert install["annotations"] == {
        "title": "Install s0ma",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    }
    description = install["description"]
    assert "own folder in the home directory" in description
    assert "Nothing in any project changes" in description
    assert "license" not in description.lower()
    assert "key" not in description.lower()
    assert "Ask the person before calling it" in description
    assert description.isascii()


def test_nothing_is_installed_until_the_install_tool_is_called(
    launcher: ModuleType, fake_uv: FakeUv, isolated_home: Path, project: Path
) -> None:
    code, replies, _ = drive(
        launcher,
        [
            initialize(),
            INITIALIZED,
            request("tools/list", 2),
            call("s0ma_setup_status", 3),
            request("prompts/list", 4),
            request("resources/list", 5),
        ],
        home=isolated_home,
        project=project,
    )

    assert code == 0
    assert len(replies) == 5
    assert fake_uv.calls == []
    assert install_threads() == []
    assert list(isolated_home.iterdir()) == []
    assert "s0ma_install installs s0ma here" in text_of(reply_to(replies, 3))


# ---------------------------------------------------------------------------
# Installing.
# ---------------------------------------------------------------------------


def test_calling_the_tool_installs_once_and_says_which_version(
    launcher: ModuleType,
    fake_uv: FakeUv,
    isolated_home: Path,
    project: Path,
    control_plane: FakeControlPlane,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With no key, uv fetches s0ma, and the control plane hears nothing."""
    monkeypatch.setenv("S0MA_CP_HOST", control_plane.host)

    code, replies, _ = drive(
        launcher, [call("s0ma_install", 1)], home=isolated_home, project=project
    )

    assert code == 0
    result = reply_to(replies, 1)["result"]
    assert result["isError"] is False
    version = launcher.LAUNCHER_VERSION
    # No `initialize` reached this stub, so there is no session to hand over.
    assert text_of(reply_to(replies, 1)) == (
        f"s0ma {version} is installed. Its own tools arrive when this server "
        "restarts: start a new session, or in Claude Desktop turn the s0ma "
        "extension off and on."
    )
    assert len(fake_uv.installs()) == 1
    assert fake_uv.installs()[0][-2:] == [f"s0ma-lang=={version}", launcher.PYTEST_REQUIREMENT]
    assert (isolated_home / "toolchains" / version / ".complete").is_file()
    assert control_plane.requests == []


def test_a_project_pin_is_the_version_installed(
    launcher: ModuleType, fake_uv: FakeUv, isolated_home: Path, project: Path
) -> None:
    (project / launcher.PIN_FILENAME).write_text("0.19.0\n", encoding="utf-8")

    _, replies, _ = drive(launcher, [call("s0ma_install", 1)], home=isolated_home, project=project)

    assert text_of(reply_to(replies, 1)).startswith("s0ma 0.19.0 is installed.")
    assert fake_uv.installs()[0][-2:] == ["s0ma-lang==0.19.0", launcher.PYTEST_REQUIREMENT]


def test_a_slow_install_is_reported_as_still_running_and_never_started_twice(
    launcher: ModuleType,
    fake_uv: FakeUv,
    isolated_home: Path,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(launcher, "STUB_INSTALL_WAIT_SECONDS", 0.2)
    fake_uv.gate = threading.Event()
    host = LiveHost(launcher, home=isolated_home, project=project)
    try:
        first = host.ask(call("s0ma_install", 1))
        assert first["result"]["isError"] is False
        assert text_of(first).startswith("s0ma is still installing.")

        assert fake_uv.reached.wait(PATIENCE_SECONDS)
        version = launcher.LAUNCHER_VERSION
        step = f"The last step was: Installing s0ma {version} into it..."

        second = text_of(host.ask(call("s0ma_install", 2)))
        assert second.startswith("s0ma is still installing. " + step)
        assert "A first install can take a few minutes" in second
        assert "Call s0ma_setup_status in a little while" in second

        status = text_of(host.ask(call("s0ma_setup_status", 3)))
        assert status.startswith("s0ma is still installing. " + step)
        assert len(fake_uv.environments()) == 1, "a second call started a second install"
    finally:
        fake_uv.gate.set()
    wait_for_install_threads()

    after = text_of(host.ask(call("s0ma_setup_status", 4)))
    assert after.startswith(f"s0ma {launcher.LAUNCHER_VERSION} was installed in this session.")
    assert len(fake_uv.environments()) == 1
    assert host.close() == 0


def test_a_failed_install_says_why_and_the_next_call_tries_again(
    launcher: ModuleType, fake_uv: FakeUv, isolated_home: Path, project: Path
) -> None:
    fake_uv.fail = True
    host = LiveHost(launcher, home=isolated_home, project=project)

    failed = host.ask(call("s0ma_install", 1))
    assert failed["result"]["isError"] is True
    text = text_of(failed)
    assert "s0ma could not install s0ma" in text
    assert "No solution found" in text
    assert "Nothing that worked before has changed" in text
    assert "Calling s0ma_install again tries again." in text
    state = json.loads((isolated_home / "launcher" / "state.json").read_text(encoding="utf-8"))
    assert state["last_error"].startswith("s0ma could not install s0ma")

    status = text_of(host.ask(call("s0ma_setup_status", 2)))
    assert status.startswith("The last try to install s0ma did not work.")
    assert len(fake_uv.environments()) == 1, "asking for the status installed something"

    fake_uv.fail = False
    again = host.ask(call("s0ma_install", 3))
    assert again["result"]["isError"] is False
    assert text_of(again).startswith(f"s0ma {launcher.LAUNCHER_VERSION} is installed.")
    assert len(fake_uv.environments()) == 2
    assert host.close() == 0


def test_an_install_in_another_window_is_left_to_finish(
    launcher: ModuleType, fake_uv: FakeUv, isolated_home: Path, project: Path
) -> None:
    with launcher.UpdateLock(isolated_home) as taken:
        assert taken
        _, replies, _ = drive(
            launcher, [call("s0ma_install", 1)], home=isolated_home, project=project
        )

    reply = reply_to(replies, 1)
    assert reply["result"]["isError"] is False
    assert text_of(reply).startswith("Another window on this machine is installing s0ma")
    assert fake_uv.calls == []


# ---------------------------------------------------------------------------
# Handing the session over.
# ---------------------------------------------------------------------------


def test_after_the_install_the_session_is_handed_to_the_real_server(
    launcher: ModuleType, fake_uv: FakeUv, isolated_home: Path, project: Path, tmp_path: Path
) -> None:
    stand_in = StandIn(tmp_path)

    code, replies, written = drive(
        launcher,
        [
            initialize(),
            INITIALIZED,
            call("s0ma_install", 2),
            request("tools/list", 3),
            call("real_tool", 4),
        ],
        home=isolated_home,
        project=project,
        spawn=stand_in,
    )

    assert code == 0
    assert text_of(reply_to(replies, 2)) == (
        f"s0ma {launcher.LAUNCHER_VERSION} is installed. Its own tools are now "
        f"available in this session. {NOT_LISTED}\n\n{INTRODUCTION}"
    )
    # The stub's three notices, and what the real server said on its own once
    # it was initialized; the two come from different threads, in either order.
    assert sorted(methods_of(replies)) == sorted([*LIST_CHANGED, "notifications/message"])
    # Everything after the switch is the real server's.
    assert reply_to(replies, 3)["result"] == {"tools": [{"name": "real_tool"}]}
    assert text_of(reply_to(replies, 4)) == "the real server ran real_tool"
    said = [one for one in replies if one.get("method") == "notifications/message"]
    assert said[0]["params"]["data"] == "the real server is here"

    # The real server's session was opened with the host's own words.
    received = stand_in.received()
    opening = received[0]
    assert opening["id"] == "s0ma-launch-handover"
    assert opening["method"] == "initialize"
    assert opening["params"] == initialize()["params"]
    assert received[1] == INITIALIZED
    assert received[2] == request("tools/list", 3)
    assert received[3] == call("real_tool", 4)

    # Started with pipes for its input and output, and this process's stderr.
    assert len(stand_in.started) == 1
    argv, options, process = stand_in.started[0]
    assert Path(argv[0]).name in ("s0ma-mcp", "s0ma-mcp.exe")
    assert options["stdin"] == subprocess.PIPE
    assert options["stdout"] == subprocess.PIPE
    assert "stderr" not in options
    # The host closed its input, and the real server was stopped with it.
    assert process.poll() is not None
    assert written.isascii()


def test_the_install_thread_hands_over_without_another_call(
    launcher: ModuleType,
    fake_uv: FakeUv,
    isolated_home: Path,
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Claude may never call again after hearing "still installing"."""
    monkeypatch.setattr(launcher, "STUB_INSTALL_WAIT_SECONDS", 0.2)
    fake_uv.gate = threading.Event()
    stand_in = StandIn(tmp_path)
    host = LiveHost(launcher, home=isolated_home, project=project, spawn=stand_in)
    try:
        host.ask(initialize())
        host.input.send(INITIALIZED)
        assert text_of(host.ask(call("s0ma_install", 2))).startswith("s0ma is still installing.")
    finally:
        fake_uv.gate.set()

    host.output.wait_for(lambda seen: "notifications/tools/list_changed" in methods_of(seen))
    assert host.ask(request("tools/list", 3))["result"] == {
        "tools": [{"name": "real_tool"}]
    }
    assert host.close() == 0
    assert stand_in.started[0][2].poll() is not None


def test_s0ma_installed_from_elsewhere_is_handed_over_without_installing(
    launcher: ModuleType,
    fake_uv: FakeUv,
    isolated_home: Path,
    project: Path,
    tmp_path: Path,
    make_toolchain: Any,
) -> None:
    make_toolchain("0.18.0")
    stand_in = StandIn(tmp_path)

    _, replies, _ = drive(
        launcher,
        [initialize(), call("s0ma_install", 2), request("tools/list", 3)],
        home=isolated_home,
        project=project,
        spawn=stand_in,
    )

    assert text_of(reply_to(replies, 2)) == (
        "s0ma 0.18.0 is already installed on this machine, so there was nothing "
        f"to install. Its own tools are now available in this session. {NOT_LISTED}"
        f"\n\n{INTRODUCTION}"
    )
    assert reply_to(replies, 3)["result"] == {"tools": [{"name": "real_tool"}]}
    assert fake_uv.calls == []


def test_the_status_tool_hands_over_when_s0ma_has_arrived(
    launcher: ModuleType,
    isolated_home: Path,
    project: Path,
    tmp_path: Path,
    make_toolchain: Any,
) -> None:
    """Someone installed s0ma from a terminal while the session was open."""
    make_toolchain("0.18.0")
    stand_in = StandIn(tmp_path)

    _, replies, _ = drive(
        launcher,
        [initialize(), call("s0ma_setup_status", 2), request("tools/list", 3)],
        home=isolated_home,
        project=project,
        spawn=stand_in,
    )

    status = text_of(reply_to(replies, 2))
    assert status.startswith(
        "s0ma 0.18.0 is installed. Its own tools are now available in this "
        f"session. {NOT_LISTED}"
    )
    assert status.endswith("\n\n" + INTRODUCTION)
    notices = [one for one in methods_of(replies) if one.endswith("list_changed")]
    assert notices == LIST_CHANGED
    assert reply_to(replies, 3)["result"] == {"tools": [{"name": "real_tool"}]}


@pytest.mark.parametrize("mode", ["silent", "error", "other-version", "exit", "no-initialize"])
def test_a_refused_hand_over_leaves_the_stub_in_place(
    launcher: ModuleType,
    fake_uv: FakeUv,
    isolated_home: Path,
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
) -> None:
    """The real server never answers, refuses, agrees on another protocol
    revision, or stops; or the host never opened the session. Each time the
    stub stays, says a new session brings the tools, and does not try again."""
    monkeypatch.setattr(launcher, "STUB_HANDOVER_TIMEOUT_SECONDS", 1.0)
    stand_in = StandIn(tmp_path, mode)
    opening = [] if mode == "no-initialize" else [initialize(), INITIALIZED]

    _, replies, _ = drive(
        launcher,
        [
            *opening,
            call("s0ma_install", 2),
            request("tools/list", 3),
            call("s0ma_setup_status", 4),
            call("s0ma_install", 5),
        ],
        home=isolated_home,
        project=project,
        spawn=stand_in,
    )

    restart = (
        "Its own tools arrive when this server restarts: start a new session, or "
        "in Claude Desktop turn the s0ma extension off and on."
    )
    assert text_of(reply_to(replies, 2)) == (
        f"s0ma {launcher.LAUNCHER_VERSION} is installed. {restart}"
    )
    tools = reply_to(replies, 3)["result"]["tools"]
    assert [tool["name"] for tool in tools] == ["s0ma_setup_status", "s0ma_install"]
    status = text_of(reply_to(replies, 4))
    assert "To get the real s0ma, start a new session" in status
    assert restart in text_of(reply_to(replies, 5))
    assert methods_of(replies) == []
    assert len(stand_in.started) == (0 if mode == "no-initialize" else 1), "tried twice"
    for _, _, process in stand_in.started:
        assert process.poll() is not None, "a refused real server was left running"
    assert len(fake_uv.environments()) == 1


def test_the_session_ends_when_the_real_server_ends_by_itself(
    launcher: ModuleType,
    fake_uv: FakeUv,
    isolated_home: Path,
    project: Path,
    tmp_path: Path,
) -> None:
    ended: list[int] = []
    stand_in = StandIn(tmp_path)
    host = LiveHost(
        launcher,
        home=isolated_home,
        project=project,
        spawn=stand_in,
        exit_process=ended.append,
    )
    host.ask(initialize())
    assert "now available" in text_of(host.ask(call("s0ma_install", 2)))

    host.input.send(request("test/quit", 3))
    deadline = time.monotonic() + PATIENCE_SECONDS
    while not ended and time.monotonic() < deadline:
        time.sleep(0.05)

    assert ended == [7]
    assert host.close() == 0


# ---------------------------------------------------------------------------
# The key.
# ---------------------------------------------------------------------------


def test_the_key_is_never_in_a_result_or_a_progress_line(
    launcher: ModuleType,
    fake_uv: FakeUv,
    keyed: FakeControlPlane,
    isolated_home: Path,
    project: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """With a key the install asks the control plane, and says nothing of the key."""
    _, replies, written = drive(
        launcher,
        [call("s0ma_install", 1), call("s0ma_setup_status", 2)],
        home=isolated_home,
        project=project,
    )
    said = capsys.readouterr().err

    assert text_of(reply_to(replies, 1)).startswith("s0ma 0.18.0 is installed.")
    assert keyed.requests, "the keyed route did not ask the control plane"
    for where in (written, said):
        assert keyed.key not in where
        assert KEY_SHAPED.search(where) is None
    for command, env in fake_uv.calls:
        assert keyed.key not in " ".join(command)
        assert "S0MA_LICENSE_KEY" not in env


def test_a_refused_key_is_reported_without_the_key(
    launcher: ModuleType,
    fake_uv: FakeUv,
    keyed: FakeControlPlane,
    isolated_home: Path,
    project: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    keyed.invalid_key = True

    _, replies, written = drive(
        launcher, [call("s0ma_install", 1)], home=isolated_home, project=project
    )
    said = capsys.readouterr().err

    assert reply_to(replies, 1)["result"]["isError"] is True
    for where in (written, said):
        assert keyed.key not in where
        assert KEY_SHAPED.search(where) is None
    assert fake_uv.calls == []


# ---------------------------------------------------------------------------
# After the hand-over: the stub's own tools, and the real server's words.
# ---------------------------------------------------------------------------


def test_the_stubs_own_tools_are_still_answered_after_the_hand_over(
    launcher: ModuleType,
    fake_uv: FakeUv,
    isolated_home: Path,
    project: Path,
    tmp_path: Path,
    make_toolchain: Any,
) -> None:
    """A host that ignored the notice still shows the two setup tools. The real
    server has neither, so the stub answers them and the real server never
    sees them; everything else still goes through."""
    make_toolchain("0.18.0")
    stand_in = StandIn(tmp_path)

    _, replies, _ = drive(
        launcher,
        [
            initialize(),
            call("s0ma_setup_status", 2),
            call("s0ma_setup_status", 3),
            call("s0ma_install", 4),
            call("real_tool", 5),
        ],
        home=isolated_home,
        project=project,
        spawn=stand_in,
    )

    status = text_of(reply_to(replies, 3))
    assert status.startswith("s0ma 0.18.0 is installed. Its own tools are now available")
    install = text_of(reply_to(replies, 4))
    assert install.startswith("s0ma 0.18.0 is already installed on this machine")
    assert reply_to(replies, 4)["result"]["isError"] is False
    assert text_of(reply_to(replies, 5)) == "the real server ran real_tool"
    called = [
        one["params"]["name"] for one in stand_in.received() if one.get("method") == "tools/call"
    ]
    assert called == ["real_tool"]
    assert fake_uv.calls == []


def test_the_real_servers_introduction_is_passed_on(
    launcher: ModuleType,
    fake_uv: FakeUv,
    isolated_home: Path,
    project: Path,
    tmp_path: Path,
) -> None:
    """Once with the first handed-over result, and every time with the status."""
    stand_in = StandIn(tmp_path)

    _, replies, _ = drive(
        launcher,
        [
            initialize(),
            call("s0ma_install", 2),
            call("s0ma_install", 3),
            call("s0ma_setup_status", 4),
            call("s0ma_setup_status", 5),
        ],
        home=isolated_home,
        project=project,
        spawn=stand_in,
    )

    assert text_of(reply_to(replies, 2)).endswith("\n\n" + INTRODUCTION)
    assert "introduces itself" not in text_of(reply_to(replies, 3))
    assert text_of(reply_to(replies, 4)).endswith("\n\n" + INTRODUCTION)
    assert text_of(reply_to(replies, 5)).endswith("\n\n" + INTRODUCTION)


def test_a_real_server_with_nothing_to_say_is_not_introduced(
    launcher: ModuleType,
    fake_uv: FakeUv,
    isolated_home: Path,
    project: Path,
    tmp_path: Path,
) -> None:
    stand_in = StandIn(tmp_path, "quiet")

    _, replies, _ = drive(
        launcher,
        [initialize(), call("s0ma_install", 2), call("s0ma_setup_status", 3)],
        home=isolated_home,
        project=project,
        spawn=stand_in,
    )

    assert text_of(reply_to(replies, 2)).endswith(NOT_LISTED)
    assert "introduces itself" not in text_of(reply_to(replies, 3))


# ---------------------------------------------------------------------------
# Installs that cannot help, and an install that outlives its stderr.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("case", ["toolchain-override", "unreadable-pin"])
def test_an_install_that_could_not_help_is_not_made(
    launcher: ModuleType,
    fake_uv: FakeUv,
    isolated_home: Path,
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    if case == "toolchain-override":
        empty = tmp_path / "empty"
        empty.mkdir()
        monkeypatch.setenv("S0MA_TOOLCHAIN", str(empty))
        reason = "S0MA_TOOLCHAIN points at"
        after = "Point S0MA_TOOLCHAIN at a directory that contains s0ma"
    else:
        (project / launcher.PIN_FILENAME).write_text("not a version\n", encoding="utf-8")
        reason = f"This project has a {launcher.PIN_FILENAME} file, but it"
        after = "Fix or delete"

    _, replies, _ = drive(launcher, [call("s0ma_install", 1)], home=isolated_home, project=project)

    result = reply_to(replies, 1)["result"]
    assert result["isError"] is True
    text = text_of(reply_to(replies, 1))
    assert text.startswith(reason)
    assert "Installing s0ma would not change that, so nothing was installed." in text
    assert after in text
    assert fake_uv.calls == []
    assert install_threads() == []


@pytest.mark.usefixtures("under_plugin")
def test_an_install_that_is_not_what_runs_here_says_so(
    launcher: ModuleType,
    isolated_home: Path,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The install worked, but s0ma still does not resolve here: a restart
    would not help, so the answer says why and what would."""
    monkeypatch.setattr(launcher, "install_version", lambda home, **kwargs: "0.30.0")

    _, replies, _ = drive(launcher, [call("s0ma_install", 1)], home=isolated_home, project=project)

    text = text_of(reply_to(replies, 1))
    assert text == (
        "s0ma 0.30.0 is installed, but it is not what runs here. s0ma is not "
        "installed on this machine yet. Run /s0ma:start in Claude, or "
        "`s0ma-launch install` in a terminal."
    )
    assert "arrive when this server restarts" not in text


def test_an_install_finishes_when_its_stderr_is_gone(
    launcher: ModuleType,
    fake_uv: FakeUv,
    isolated_home: Path,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The host has closed stderr: every progress line fails to print, and the
    install still ends installed."""

    class Gone:
        def write(self, text: str) -> int:
            raise OSError("the host closed stderr")

        def flush(self) -> None:
            raise ValueError("I/O operation on closed file")

    kept = sys.stderr
    monkeypatch.setattr(sys, "stderr", Gone())

    _, replies, _ = drive(launcher, [call("s0ma_install", 1)], home=isolated_home, project=project)

    monkeypatch.setattr(sys, "stderr", kept)
    version = launcher.LAUNCHER_VERSION
    assert text_of(reply_to(replies, 1)).startswith(f"s0ma {version} is installed.")
    assert (isolated_home / "toolchains" / version / ".complete").is_file()
