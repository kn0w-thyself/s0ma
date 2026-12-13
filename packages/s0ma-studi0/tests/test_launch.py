"""Contract tests for ``s0ma_studi0.launch`` and the studi0 host.

Everything here runs against a REAL server: ``launch()`` is started on a
background thread, the tests speak HTTP to it over loopback, and the
fixture shuts it down and asserts the exit code. The properties pinned
are the ones a viewer must never get wrong:

* it binds ``127.0.0.1`` and nothing else — studi0 is never offered to
  another machine;
* with no port asked for it tries its own, 5710, and takes another when
  that one is in use; port 0 really means "ask the OS"; a named port is
  that port or an error; and the printed URLs carry the port that was
  actually bound;
* the first printed line is the frozen form the CLI asserts, under
  studi0's own name, and the lines after it are the ones declared;
* the browser opens only when the caller asked for it, at the name;
* it answers to its own names, and to no other;
* every route answers — the page at ``/``, the graph API from the
  session's current reading, a structured ``NOT_FOUND`` everywhere else
  — and no answer is ever a traceback.

What the graph API *says* is ``tests/test_api.py``'s subject; this
module only pins that the routes exist and that launching one is
honest. The shared harness lives in ``conftest.py``.
"""

from __future__ import annotations

import json
import re
import socket
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from s0ma_studi0 import launch, studi0_assets, studi0_server, studi0_state

if TYPE_CHECKING:
    from collections.abc import Callable

    from conftest import BrowserSpy, ServedStudi0

#: The frozen console contract: the first line names the project and the
#: address under studi0's own name. Callers read it to learn the port.
SERVING_LINE = re.compile(
    r"^studi0 serving (?P<project>.+) at http://studi0\.localhost:(?P<port>\d+)/$"
)

#: The names a request may address studi0 by, written out here, because
#: a set asserted against itself asserts nothing.
OWN_NAMES = ("studi0.localhost", "localhost", "127.0.0.1")

#: The API and asset paths every name rule is checked on.
EVERY_KIND_OF_PATH = (
    "/",
    "/assets/app.js",
    "/api/state",
    "/api/graph",
    "/api/views",
    "/views/panel/assets/index.html",
    "/views/panel/docs/summary.json",
)


def _free_port() -> int:
    """A port nothing was listening on a moment ago.

    Only used where a test needs studi0's default to point somewhere
    free without depending on 5710 itself being free on this machine.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _get_without_host(port: int, path: str) -> tuple[int, bytes]:
    """GET *path* over a raw socket with no Host header at all.

    ``urllib`` and ``http.client`` always add one, so the request line
    is written by hand. HTTP/1.0, so the server closes when it is done.
    """
    with socket.create_connection(("127.0.0.1", port), timeout=30) as client:
        client.sendall(f"GET {path} HTTP/1.0\r\n\r\n".encode("ascii"))
        chunks: list[bytes] = []
        while True:
            chunk = client.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
    response = b"".join(chunks)
    head, _, body = response.partition(b"\r\n\r\n")
    status = int(head.split(b" ", 2)[1])
    return status, body


def test_binds_loopback_only(launch_studi0: Callable[..., ServedStudi0]) -> None:
    """The socket's own bound address is the loopback address."""
    session = launch_studi0()
    assert session.host == "127.0.0.1"
    assert studi0_server.Studi0ServerConfig.host == "127.0.0.1"
    # And it answers there, so the binding is real rather than declared.
    status, _, _ = session.get("/")
    assert status == 200


def test_binding_makes_no_name_lookup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Binding never resolves the loopback literal's name.

    ``HTTPServer.server_bind`` asks ``socket.getfqdn`` for the host's name,
    a reverse-DNS lookup that can stall for tens of seconds where the
    resolver answers slowly (GitHub's hosted macOS runners do). The host
    is always the loopback literal, so studi0 binds without asking.
    """

    def _refuse(*_args: object) -> str:
        raise AssertionError("server_bind looked the host's name up")

    monkeypatch.setattr(socket, "getfqdn", _refuse)
    server = studi0_server.create_server(tmp_path)
    try:
        assert server.server_name == "127.0.0.1"
        assert server.server_port == server.socket.getsockname()[1]
    finally:
        server.server_close()


def test_ephemeral_port_is_a_real_bound_port(
    launch_studi0: Callable[..., ServedStudi0],
) -> None:
    """port=0 asks the OS for a port; the reported one is the real one."""
    session = launch_studi0(port=0)
    assert session.port > 0
    assert session.port == session.server.socket.getsockname()[1]


def test_serving_lines_name_the_address_first_then_loopback(
    launch_studi0: Callable[..., ServedStudi0],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Two lines: the project at studi0's name, then the loopback number."""
    session = launch_studi0()
    assert session.stop() == 0

    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2, f"expected two serving lines, got {lines!r}"
    match = SERVING_LINE.match(lines[0])
    assert match is not None, f"serving line off contract: {lines[0]!r}"
    assert match.group("project") == session.project_root.name
    assert int(match.group("port")) == session.port
    assert lines == [
        f"studi0 serving {session.project_root.name} "
        f"at http://studi0.localhost:{session.port}/",
        f"  also at http://127.0.0.1:{session.port}/",
    ]


def test_serving_lines_say_when_the_default_port_was_taken(tmp_path: Path) -> None:
    """The third line appears only on a fallback, and names both ports."""
    project = tmp_path / "shop"
    assert studi0_server.serving_lines(project, 61234, False) == [
        "studi0 serving shop at http://studi0.localhost:61234/",
        "  also at http://127.0.0.1:61234/",
    ]
    assert studi0_server.serving_lines(project, 61234, True) == [
        "studi0 serving shop at http://studi0.localhost:61234/",
        "  also at http://127.0.0.1:61234/",
        "  port 5710 is in use, so this one has port 61234",
    ]
    assert studi0_server.named_url(61234) == "http://studi0.localhost:61234/"


def test_the_default_address_is_declared_once() -> None:
    """The name, the port, and the names studi0 answers to, as data."""
    config = studi0_server.Studi0ServerConfig
    assert config.name == "studi0.localhost"
    assert config.default_port == 5710
    assert config.answers_to == OWN_NAMES
    assert config.host in config.answers_to
    assert config.name in config.answers_to


def test_a_new_projects_launch_entry_is_the_default_address() -> None:
    """``s0ma new project`` writes a launch entry for the Claude Desktop app
    that opens studi0 at its default address. The entry starts nothing, so
    it reaches studi0 only if it holds the address studi0 really takes when
    no port is asked for: the name and port here, and the origin of
    ``named_url`` for that port. The comparison sits on this side because
    studi0 may read the language package and the language package may not
    read studi0."""
    from s0ma_dsl.cli import new_project

    config = studi0_server.Studi0ServerConfig
    assert config.name == new_project.STUDI0_LAUNCH_HOST
    assert config.default_port == new_project.STUDI0_LAUNCH_PORT
    (entry,) = json.loads(new_project._launch_config_json())["configurations"]
    assert entry["port"] == config.default_port
    assert entry["url"] + "/" == studi0_server.named_url(config.default_port)


def test_browser_opens_at_the_served_url_when_asked(
    launch_studi0: Callable[..., ServedStudi0],
    browser: BrowserSpy,
) -> None:
    """open_browser=True opens exactly the URL printed first, at the name."""
    session = launch_studi0(open_browser=True)
    assert browser.wait(), "webbrowser.open was never called"
    assert browser.urls == [f"http://studi0.localhost:{session.port}/"]


# ---------------------------------------------------------------------------
# A fragment for the page to read on load
# ---------------------------------------------------------------------------


def test_a_fragment_follows_both_printed_addresses(
    launch_studi0: Callable[..., ServedStudi0],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Both addresses carry ``#<fragment>``; the first line keeps its shape."""
    session = launch_studi0(fragment="view=start-here&part=keep_the_rules")
    assert session.stop() == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        f"studi0 serving {session.project_root.name} "
        f"at http://studi0.localhost:{session.port}/#view=start-here&part=keep_the_rules",
        f"  also at http://127.0.0.1:{session.port}/#view=start-here&part=keep_the_rules",
    ]


def test_a_fragment_follows_the_opened_address(
    launch_studi0: Callable[..., ServedStudi0],
    browser: BrowserSpy,
) -> None:
    session = launch_studi0(open_browser=True, fragment="view=start-here")
    assert browser.wait(), "webbrowser.open was never called"
    assert browser.urls == [f"http://studi0.localhost:{session.port}/#view=start-here"]


def test_a_fragment_leaves_the_fallback_line_alone(
    launch_studi0: Callable[..., ServedStudi0],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """Only the lines that end in an address gain the fragment."""
    first = launch_studi0(tmp_path / "first", port=0)
    monkeypatch.setattr(studi0_server.Studi0ServerConfig, "default_port", first.port)
    second = launch_studi0(tmp_path / "second", port=None, fragment="part=decide")
    assert second.stop() == 0
    assert first.stop() == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[-3:] == [
        f"studi0 serving second at http://studi0.localhost:{second.port}/#part=decide",
        f"  also at http://127.0.0.1:{second.port}/#part=decide",
        f"  port {first.port} is in use, so this one has port {second.port}",
    ]


@pytest.mark.parametrize(
    "fragment",
    ["", "#view=start-here", "view=start here", "part=<script>", "a/b", "view=é"],
)
def test_a_fragment_with_other_characters_is_refused(
    fragment: str, tmp_path: Path, browser: BrowserSpy
) -> None:
    """Refused before anything is opened, bound or marked."""
    with pytest.raises(ValueError, match="fragment"):
        launch(tmp_path, port=0, open_browser=True, fragment=fragment)
    assert browser.urls == []
    assert not (tmp_path / ".s0ma").exists()


# ---------------------------------------------------------------------------
# The default address and its fallback
# ---------------------------------------------------------------------------


def test_no_port_asked_for_binds_the_default_port(
    launch_studi0: Callable[..., ServedStudi0],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """With no port given, studi0 binds its default and says nothing more.

    The default is pointed at a port that was free a moment ago, so the
    test holds whether or not 5710 is free on the machine running it.
    """
    default = _free_port()
    monkeypatch.setattr(studi0_server.Studi0ServerConfig, "default_port", default)
    session = launch_studi0(port=None)
    assert session.port == default
    assert session.stop() == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        f"studi0 serving {session.project_root.name} "
        f"at http://studi0.localhost:{default}/",
        f"  also at http://127.0.0.1:{default}/",
    ]


def test_a_taken_default_port_falls_back_and_says_so(
    launch_studi0: Callable[..., ServedStudi0],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """A second studi0 beside a first still starts, on another port.

    The first is a real running studi0, so the clash is the one two
    viewers really have, on every platform CI runs, Windows included.
    """
    first = launch_studi0(tmp_path / "first", port=0)
    monkeypatch.setattr(studi0_server.Studi0ServerConfig, "default_port", first.port)
    tried: list[int] = []
    harness_create = studi0_server.create_server

    def _recording_create(
        project_root: Path, port: int = 0, session: object = None, views: object = None
    ) -> object:
        tried.append(port)
        return harness_create(project_root, port, session, views)

    # Wraps the harness's own wrapper, so the server launch() ends up
    # with still reaches the harness and is shut down by it.
    monkeypatch.setattr(studi0_server, "create_server", _recording_create)
    second = launch_studi0(tmp_path / "second", port=None)
    assert tried == [first.port, 0], "the default port was not tried first"
    assert second.port != first.port
    assert second.port > 0
    assert second.stop() == 0
    assert first.stop() == 0

    lines = capsys.readouterr().out.splitlines()
    assert lines[-3:] == [
        f"studi0 serving second at http://studi0.localhost:{second.port}/",
        f"  also at http://127.0.0.1:{second.port}/",
        f"  port {first.port} is in use, so this one has port {second.port}",
    ]


def test_a_taken_port_that_was_asked_for_is_an_error(tmp_path: Path) -> None:
    """A named port is that port or a failure to bind, never another port.

    Binding a port a studi0 is already listening on must fail on every
    platform. On Windows that is only true because studi0 does not ask
    for address reuse there and asks for the port exclusively instead.
    """
    first = studi0_server.create_server(tmp_path / "first")
    try:
        taken = studi0_server.bound_address(first)["port"]
        with pytest.raises(OSError):
            launch(tmp_path / "second", port=taken, open_browser=False)
        # Nothing was marked, and the first server still holds its port.
        assert not (tmp_path / "second" / ".s0ma" / "studi0" / "active.json").exists()
        assert studi0_server.bound_address(first)["port"] == taken
    finally:
        first.server_close()


def test_a_port_in_use_is_not_shared(tmp_path: Path) -> None:
    """Two studi0 servers can never both bind one port.

    The clash the fallback relies on. ``http.server`` turns address
    reuse on, and on Windows that would let the second bind succeed
    and share the port silently; this is the test that sees it there.
    """
    first = studi0_server.create_server(tmp_path / "first")
    try:
        taken = studi0_server.bound_address(first)["port"]
        with pytest.raises(OSError):
            second = studi0_server.create_server(tmp_path / "second", taken)
            second.server_close()
    finally:
        first.server_close()


def test_a_bind_failure_that_is_not_a_clash_is_not_hidden(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Only a port in use moves studi0 off its default."""

    def _refuse(
        project_root: Path, port: int = 0, session: object = None, views: object = None
    ) -> object:
        raise OSError(99, "cannot assign requested address")

    monkeypatch.setattr(studi0_server, "create_server", _refuse)
    session = studi0_state.create_session(tmp_path)
    with pytest.raises(OSError, match="cannot assign"):
        studi0_server.bind_server(tmp_path, None, session)


def test_port_zero_is_still_assigned_by_the_system(
    launch_studi0: Callable[..., ServedStudi0],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """port=0 never tries the default, and never says it fell back."""
    tried: list[int] = []
    real_create = studi0_server.create_server

    def _recording_create(
        project_root: Path, port: int = 0, session: object = None, views: object = None
    ) -> object:
        tried.append(port)
        return real_create(project_root, port, session, views)

    monkeypatch.setattr(studi0_server, "create_server", _recording_create)
    session = launch_studi0(port=0)
    assert tried == [0]
    assert session.stop() == 0
    assert len(capsys.readouterr().out.splitlines()) == 2


def test_launch_makes_no_name_lookup(
    launch_studi0: Callable[..., ServedStudi0],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Launching writes studi0.localhost into its address, never resolves it.

    The default is pointed at a free port, so the launch takes the same
    path as one with no port asked for without touching 5710 itself.
    """

    def _refuse(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("launch looked a name up")

    monkeypatch.setattr(studi0_server.Studi0ServerConfig, "default_port", _free_port())
    for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "getfqdn"):
        monkeypatch.setattr(socket, name, _refuse)
    session = launch_studi0(port=None)
    assert session.host == "127.0.0.1"
    assert session.stop() == 0


# ---------------------------------------------------------------------------
# It answers to its own names, and to no other
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", [*OWN_NAMES, "STUDI0.LocalHost"])
@pytest.mark.parametrize("path", EVERY_KIND_OF_PATH)
def test_each_own_name_is_answered(
    launch_studi0: Callable[..., ServedStudi0], name: str, path: str
) -> None:
    """Under any of its names, with or without a port, studi0 answers."""
    session = launch_studi0()
    for host in (name, f"{name}:{session.port}", f"{name}:1"):
        status, _, body = session.get(path, headers={"Host": host})
        assert status != 403, (host, path)
        assert b"FOREIGN_HOST" not in body, (host, path)


@pytest.mark.parametrize(
    "host",
    ["example.test", "example.test:5710", "studi0.localhost.example.test", "10.0.0.2"],
)
@pytest.mark.parametrize("path", EVERY_KIND_OF_PATH)
def test_a_foreign_name_is_refused(
    launch_studi0: Callable[..., ServedStudi0], host: str, path: str
) -> None:
    """Any other name gets one declared refusal, on the page, an asset, and the API."""
    session = launch_studi0()
    status, content_type, body = session.get(path, headers={"Host": host})
    assert status == 403
    assert content_type == "application/json; charset=utf-8"
    document = json.loads(body.decode("utf-8"))
    assert document == studi0_server.FOREIGN_HOST_ERROR
    assert document["error"]["code"] == "FOREIGN_HOST"


def test_the_refusal_names_the_addresses_that_work() -> None:
    """A person who typed another name is told where studi0 is."""
    message = studi0_server.FOREIGN_HOST_ERROR["error"]["message"]
    for name in OWN_NAMES:
        assert name in message
    assert "http://studi0.localhost:" in message


@pytest.mark.parametrize("path", EVERY_KIND_OF_PATH)
def test_a_request_with_no_host_is_answered(
    launch_studi0: Callable[..., ServedStudi0], path: str
) -> None:
    """No Host header is answered; no browser sends such a request."""
    session = launch_studi0()
    status, body = _get_without_host(session.port, path)
    assert status != 403, path
    assert b"FOREIGN_HOST" not in body


def test_the_host_rule_reads_the_name_only() -> None:
    """The name is compared without its port and without regard to case."""
    answered = studi0_server.host_is_answered
    assert answered(None)
    assert answered("")
    assert answered("studi0.localhost")
    assert answered("Studi0.Localhost:5710")
    assert answered("localhost:61234")
    assert answered("127.0.0.1:1")
    assert not answered("example.test")
    assert not answered("example.test:5710")
    assert not answered("localhost.example.test")
    assert not answered("[::1]:5710")
    assert not answered("127.0.0.2")


def test_the_host_rule_comes_before_the_path(tmp_path: Path) -> None:
    """A foreign name is refused even on a path that would be not found."""
    session = studi0_state.create_session(tmp_path)
    refused = studi0_server.route_request("/nope", session, "example.test")
    assert refused["status"] == 403
    answered = studi0_server.route_request("/nope", session, "localhost:5710")
    assert answered["status"] == 404


def test_browser_stays_closed_when_not_asked(
    launch_studi0: Callable[..., ServedStudi0],
    browser: BrowserSpy,
) -> None:
    """open_browser=False (the --no-open behavior) opens nothing.

    Asserted after the launch thread has finished, so this is "never
    opened", not "not opened yet".
    """
    session = launch_studi0(open_browser=False)
    assert session.stop() == 0
    assert browser.urls == []


def test_root_serves_the_embedded_studi0_page(
    launch_studi0: Callable[..., ServedStudi0],
    tmp_path: Path,
) -> None:
    """GET / is the studi0 page, carried in the build and served whole."""
    session = launch_studi0(tmp_path / "billing-app")
    status, content_type, body = session.get("/")

    assert status == 200
    assert content_type == "text/html; charset=utf-8"
    assert body == studi0_assets.INDEX_HTML.encode("utf-8")
    page = body.decode("utf-8")
    assert page.startswith("<!doctype html>")
    # The page pulls the rest of itself from studi0's own routes.
    assert "/assets/app.css" in page
    assert "/assets/app.js" in page


def test_api_state_answers_for_a_project_with_nothing_built(
    launch_studi0: Callable[..., ServedStudi0],
) -> None:
    """A project with no artifacts is reported, not refused.

    ``missing`` is a real value of the frozen contract, and it is the
    true one here: there is no build to judge. Answering 200 with
    ``missing`` says that; answering an error would leave a client
    unable to tell "nothing built" from "studi0 is broken".
    """
    session = launch_studi0()
    status, content_type, body = session.get("/api/state")

    assert status == 200
    assert content_type == "application/json; charset=utf-8"
    document = json.loads(body.decode("utf-8"))
    assert document["build_status"] == "missing"
    assert document["stale_modules"] == []
    assert "Traceback" not in body.decode("utf-8")


def test_api_graph_refuses_to_imply_an_empty_project(
    launch_studi0: Callable[..., ServedStudi0],
) -> None:
    """With nothing built there is no graph, and studi0 says so.

    An empty graph and an unbuilt project render identically, so the
    one answer studi0 must not give here is ``{"nodes": []}``.
    """
    session = launch_studi0()
    status, content_type, body = session.get("/api/graph")

    assert status == 500
    assert content_type == "application/json; charset=utf-8"
    document = json.loads(body.decode("utf-8"))
    assert document == studi0_server.NOT_BUILT_ERROR
    assert document["error"]["code"] == "NOT_BUILT"
    assert document["error"]["message"]
    assert "Traceback" not in body.decode("utf-8")


@pytest.mark.parametrize(
    "path",
    ["/assets/", "/assets/app.map", "/assets/app.js/", "/nope", "/api/anything"],
)
def test_unserved_paths_answer_not_found(
    launch_studi0: Callable[..., ServedStudi0], path: str
) -> None:
    """studi0 serves the assets it carries, and says so about the rest.

    The ``/assets`` entries matter because the page's three files are
    the only ones there are: studi0 embeds them, it does not serve a
    directory, so a neighbouring path is not a file it has yet to find
    — it is a file that does not exist. ``/api/anything`` is here for
    the same reason: an unrecognised ``/api`` path is genuinely not
    found, and saying so is better than a blanket error that hides
    typos.
    """
    session = launch_studi0()
    status, content_type, body = session.get(path)

    assert status == 404
    assert content_type == "application/json; charset=utf-8"
    document = json.loads(body.decode("utf-8"))
    assert document == studi0_server.NOT_FOUND_ERROR
    assert document["error"]["code"] == "NOT_FOUND"


def test_launch_returns_zero_on_clean_shutdown(
    launch_studi0: Callable[..., ServedStudi0],
) -> None:
    """A shut-down studi0 exits 0 and leaves nothing bound."""
    session = launch_studi0()
    assert session.stop() == 0
    assert session.server.socket.fileno() == -1


def test_query_strings_do_not_change_the_route(
    launch_studi0: Callable[..., ServedStudi0],
) -> None:
    """The routing table reads the path, not the query."""
    session = launch_studi0()
    status, _, body = session.get("/?since=7")
    assert status == 200
    assert body == studi0_assets.INDEX_HTML.encode("utf-8")


def test_project_display_name_falls_back_to_the_resolved_directory() -> None:
    """A rootless path like '.' still names a project."""
    assert studi0_server.project_display_name(Path("proj")) == "proj"
    assert studi0_server.project_display_name(Path(".")) == Path.cwd().name


def test_error_bodies_are_deterministic_bytes(tmp_path: Path) -> None:
    """Identical documents encode to identical bytes (INV-5)."""
    session = studi0_state.create_session(tmp_path)
    first = studi0_server.route_request("/api/graph", session)["body"]
    second = studi0_server.route_request("/api/graph", session)["body"]
    assert first == second
    assert json.loads(first.decode("utf-8")) == studi0_server.NOT_BUILT_ERROR


def test_the_page_carries_nothing_from_the_project_tree(tmp_path: Path) -> None:
    """Nothing about the viewed project is templated into the page.

    A project directory can be named anything at all, including
    ``<script>alert(1)</script>``. studi0 never renders that name — or
    any other thing it read off the filesystem — into the document: the
    page it serves is the page the build embedded, byte for byte, and
    everything it displays it fetches from the graph API and builds as
    DOM text. There is no template step here to get wrong.
    """
    hostile = tmp_path / "<script>alert(1)</script>"
    session = studi0_state.create_session(hostile)
    body = studi0_server.route_request("/", session)["body"]

    assert body == studi0_assets.INDEX_HTML.encode("utf-8")
    assert b"<script>alert(1)</script>" not in body
