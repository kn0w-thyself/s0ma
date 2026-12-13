"""Installed views: discovery, the three routes, and their refusals.

Another installed package may add a view of its own to studi0
(FR-STUDI0-11). Everything here is held as tightly as the graph routes
are, against a real studi0 on a real socket where a route is involved:

* **Discovery reads metadata and data, and runs nothing.** The fixture
  view's package raises if it is ever imported, and its entry point
  fails the test if it is ever loaded. The entry-point lookup is
  answered from the test, and nothing is installed.
* **A view.json is accepted whole or refused with one sentence**, case
  by case, under either schema, and an entry point that cannot be
  resolved is refused the same way. Under ``s0ma-studi0-view@2`` it may
  name a worker, one loopback address and port and nothing else.
* **The routes serve only what the view declared**: a listed asset with
  the type its extension names, and a document under the view's own
  folder, byte for byte, within its limits; every other request is a
  structured refusal, decided before anything off the path is read.
* **Every answer carries the Content-Security-Policy**, refusals
  included, and the foreign-Host refusal still comes first. Only a view's
  own served files, for a view that names a worker, carry it with that
  worker added to ``connect-src``.
* **With nothing installed, nothing changes**: ``/api/views`` answers
  two empty lists and launch prints what it always printed. With no view,
  or only views that name no worker, every route answers with the status,
  headers and body it answered with before workers existed.
"""

from __future__ import annotations

import http.client
import json
import os
import sys
from typing import TYPE_CHECKING, Any

import pytest
from conftest import (
    DISCOVER,
    FIXTURE_VIEW_DOCUMENTS,
    FIXTURE_VIEW_FILES,
    FIXTURE_VIEW_NAME,
    FIXTURE_VIEW_PACKAGE,
    fixture_manifest,
    install_views,
    write_fixture_view,
)

from s0ma_studi0 import studi0_server, studi0_state, studi0_views

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from conftest import ServedStudi0

POLICY = (
    "default-src 'self'; img-src 'self' data:; frame-ancestors 'self'; "
    "base-uri 'none'; form-action 'none'"
)
WORKER = "http://127.0.0.1:5712"
WIDENED = (
    "default-src 'self'; img-src 'self' data:; frame-ancestors 'self'; "
    "base-uri 'none'; form-action 'none'; connect-src 'self' http://127.0.0.1:5712"
)
SECOND_SCHEMA = "s0ma-studi0-view@2"
DOOR = "door"
DOOR_ASSETS = f"/views/{DOOR}/assets"
VALUE = f"{FIXTURE_VIEW_PACKAGE}.{FIXTURE_VIEW_NAME}"
ASSETS = f"/views/{FIXTURE_VIEW_NAME}/assets"
DOCS = f"/views/{FIXTURE_VIEW_NAME}/docs"


def _code(body: bytes) -> str:
    return str(json.loads(body.decode("utf-8"))["error"]["code"])


def _can_link(tmp_path: Path) -> bool:
    probe = tmp_path / "link-probe"
    try:
        probe.symlink_to(tmp_path)
    except (OSError, NotImplementedError):
        return False
    probe.unlink()
    return True


@pytest.fixture()
def documents(mutable_project: Path) -> Path:
    """The fixture view's folder of documents, inside a built project."""
    folder = mutable_project / ".s0ma" / FIXTURE_VIEW_DOCUMENTS
    folder.mkdir(parents=True)
    (folder / "summary.json").write_bytes(b'{"answer": 42, "note": "kept as written"}\n')
    return folder


@pytest.fixture()
def served(
    launch_studi0: Callable[..., ServedStudi0],
    mutable_project: Path,
    documents: Path,
    fixture_view: Any,
) -> ServedStudi0:
    """A studi0 showing the fixture view on a built project."""
    return launch_studi0(mutable_project, views=fixture_view)


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


def test_discovery_reads_the_entry_point_group_and_never_loads_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    site = tmp_path / "site"
    directory = write_fixture_view(site)
    install_views(monkeypatch, site, {FIXTURE_VIEW_NAME: VALUE})

    registry = studi0_views.discover_views()

    assert registry.refused == ()
    (view,) = registry.views
    assert view.name == FIXTURE_VIEW_NAME
    assert view.title == "Panel"
    assert view.entry == "index.html"
    assert view.assets == tuple(sorted(FIXTURE_VIEW_FILES))
    assert view.documents == FIXTURE_VIEW_DOCUMENTS
    assert view.directory == directory.resolve()
    # The package's __init__ raises; had it run, discovery would have
    # failed. It is not even half-imported.
    assert FIXTURE_VIEW_PACKAGE not in sys.modules


def test_a_valid_view_json_is_accepted(tmp_path: Path) -> None:
    directory = write_fixture_view(tmp_path)
    view = studi0_views.read_view_manifest(FIXTURE_VIEW_NAME, directory)
    assert isinstance(view, studi0_views.InstalledView)


def test_with_nothing_installed_both_lists_are_empty(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    install_views(monkeypatch, tmp_path, {})
    registry = studi0_views.discover_views()
    assert registry == studi0_views.NO_VIEWS
    assert studi0_views.views_document(registry) == {
        "schema": "s0ma-studi0-views@1",
        "views": [],
        "refused": [],
    }
    assert studi0_views.view_lines(registry) == []


@pytest.mark.parametrize(
    ("name", "value", "reason"),
    [
        ("panel", "studi0_fixture_views:panel", "does not name a package directory"),
        ("panel", "studi0_fixture_views.panel [extra]", "does not name a package directory"),
        ("panel", "no_such_package_anywhere.panel", "no installed package called"),
        ("panel", "studi0_fixture_views.elsewhere", "has no directory elsewhere"),
        ("Panel", VALUE, "1 to 32 lowercase letters"),
        ("a" * 33, VALUE, "1 to 32 lowercase letters"),
        ("my-view", VALUE, "1 to 32 lowercase letters"),
    ],
)
def test_an_entry_point_that_cannot_be_resolved_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str, value: str, reason: str
) -> None:
    write_fixture_view(tmp_path)
    install_views(monkeypatch, tmp_path, {name: value})
    registry = studi0_views.discover_views()
    assert registry.views == ()
    (refused,) = registry.refused
    assert refused["name"] == name
    assert reason in refused["reason"]
    assert refused["reason"].endswith(".")
    assert FIXTURE_VIEW_PACKAGE not in sys.modules


def test_a_name_two_packages_claim_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    write_fixture_view(tmp_path)
    install_views(monkeypatch, tmp_path, [(FIXTURE_VIEW_NAME, VALUE), (FIXTURE_VIEW_NAME, VALUE)])
    registry = studi0_views.discover_views()
    assert registry.views == ()
    assert registry.refused == (
        {
            "name": FIXTURE_VIEW_NAME,
            "reason": "more than one installed package contributes a view by this name.",
        },
    )


def test_one_refusal_does_not_cost_another_view(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    write_fixture_view(tmp_path)
    write_fixture_view(tmp_path, name="broken", manifest_text="{")
    install_views(
        monkeypatch,
        tmp_path,
        {FIXTURE_VIEW_NAME: VALUE, "broken": f"{FIXTURE_VIEW_PACKAGE}.broken"},
    )
    registry = studi0_views.discover_views()
    assert [view.name for view in registry.views] == [FIXTURE_VIEW_NAME]
    assert [entry["name"] for entry in registry.refused] == ["broken"]


def _with_assets(*names: str) -> dict[str, Any]:
    return fixture_manifest(assets=["index.html", *names])


_WITHOUT_TITLE = {k: v for k, v in fixture_manifest().items() if k != "title"}

_BAD_MANIFESTS: list[tuple[str, Any, str]] = [
    ("an array", [], "is not a JSON object"),
    ("a missing key", _WITHOUT_TITLE, "exactly the keys"),
    ("an extra key", fixture_manifest(script="run.js"), "exactly the keys"),
    (
        "another schema",
        fixture_manifest(schema="s0ma-studi0-view@3"),
        "does not name the schema s0ma-studi0-view@1 or s0ma-studi0-view@2.",
    ),
    (
        "a worker under the first schema",
        fixture_manifest(worker=WORKER),
        "must have exactly the keys assets, documents, entry, name, schema, title.",
    ),
    (
        "an extra key under the second schema",
        fixture_manifest(schema=SECOND_SCHEMA, worker=WORKER, script="run.js"),
        "names s0ma-studi0-view@2, so it must have exactly the keys assets, "
        "documents, entry, name, schema, title, and may add worker.",
    ),
    (
        "a missing key under the second schema",
        {**_WITHOUT_TITLE, "schema": SECOND_SCHEMA},
        "and may add worker.",
    ),
    ("another name", fixture_manifest(name="other"), "other than its entry point"),
    ("an empty title", fixture_manifest(title=""), "plain text"),
    ("a long title", fixture_manifest(title="x" * 41), "plain text"),
    ("a title with a newline", fixture_manifest(title="two\nlines"), "plain text"),
    ("a padded title", fixture_manifest(title=" Panel"), "plain text"),
    ("a title that is not text", fixture_manifest(title=7), "plain text"),
    ("no assets", fixture_manifest(assets=[]), "non-empty list"),
    ("repeated assets", _with_assets("index.html"), "distinct"),
    ("an asset in a folder", _with_assets("a/view.js"), "plain file name"),
    ("a hidden asset", _with_assets(".view.js"), "plain file name"),
    ("a parent asset", _with_assets(".."), "plain file name"),
    ("an asset of another kind", _with_assets("tool.py"), "plain file name"),
    ("an asset with no extension", _with_assets("README"), "plain file name"),
    ("an asset that is not there", _with_assets("gone.js"), "not a file"),
    ("an entry that is not an asset", fixture_manifest(entry="other.html"), "entry must be"),
    ("an entry that is not a page", fixture_manifest(entry="view.js"), "entry must be"),
    ("studi0's own folder", fixture_manifest(documents="studi0"), "not studi0's own"),
    ("a folder with a slash", fixture_manifest(documents="a/b"), "one folder"),
    ("a hidden folder", fixture_manifest(documents=".panel"), "one folder"),
    ("an upper-case folder", fixture_manifest(documents="Panel"), "one folder"),
]


@pytest.mark.parametrize(
    ("manifest", "reason"),
    [(manifest, reason) for _, manifest, reason in _BAD_MANIFESTS],
    ids=[case for case, _, _ in _BAD_MANIFESTS],
)
def test_every_way_a_view_json_can_be_wrong_is_refused_with_a_reason(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, manifest: Any, reason: str
) -> None:
    write_fixture_view(tmp_path, manifest=manifest)
    install_views(monkeypatch, tmp_path, {FIXTURE_VIEW_NAME: VALUE})
    registry = studi0_views.discover_views()
    assert registry.views == ()
    (refused,) = registry.refused
    assert reason in refused["reason"], refused["reason"]
    assert refused["reason"].count(".") >= 1 and "\n" not in refused["reason"]


@pytest.mark.parametrize(
    ("text", "reason"),
    [("{", "is not JSON"), ('{"title": NaN}', "is not JSON")],
    ids=["truncated", "NaN"],
)
def test_a_view_json_that_does_not_parse_is_refused(
    tmp_path: Path, text: str, reason: str
) -> None:
    directory = write_fixture_view(tmp_path, manifest_text=text)
    assert reason in str(studi0_views.read_view_manifest(FIXTURE_VIEW_NAME, directory))


def test_a_view_json_with_an_extra_key_is_refused_as_it_always_was(tmp_path: Path) -> None:
    """Under the first schema the sentence is the one studi0 always wrote."""
    for extra in ({"worker": WORKER}, {"script": "run.js"}):
        directory = write_fixture_view(tmp_path, manifest=fixture_manifest(**extra))
        assert studi0_views.read_view_manifest(FIXTURE_VIEW_NAME, directory) == (
            "its view.json must have exactly the keys "
            "assets, documents, entry, name, schema, title."
        )


def test_a_view_json_that_names_a_worker_is_accepted(tmp_path: Path) -> None:
    for manifest, worker in (
        (fixture_manifest(schema=SECOND_SCHEMA, worker=WORKER), WORKER),
        (fixture_manifest(schema=SECOND_SCHEMA, worker="http://127.0.0.1:1"), "http://127.0.0.1:1"),
        (
            fixture_manifest(schema=SECOND_SCHEMA, worker="http://127.0.0.1:65535"),
            "http://127.0.0.1:65535",
        ),
        (fixture_manifest(schema=SECOND_SCHEMA), None),
        (fixture_manifest(), None),
    ):
        directory = write_fixture_view(tmp_path, manifest=manifest)
        view = studi0_views.read_view_manifest(FIXTURE_VIEW_NAME, directory)
        assert isinstance(view, studi0_views.InstalledView), (manifest, view)
        assert view.worker == worker
        assert view.assets == tuple(sorted(FIXTURE_VIEW_FILES))
    assert studi0_views.VIEW_MANIFEST_SCHEMA == "s0ma-studi0-view@1"
    assert studi0_views.VIEW_MANIFEST_WORKER_SCHEMA == SECOND_SCHEMA
    assert studi0_views.VIEW_WORKER_KEY == "worker"


@pytest.mark.parametrize(
    "worker",
    [
        "https://127.0.0.1:5712",
        "http://localhost:5712",
        "http://studi0.localhost:5712",
        "http://127.0.0.2:5712",
        "http://[::1]:5712",
        "http://0.0.0.0:5712",
        "http://user@127.0.0.1:5712",
        "HTTP://127.0.0.1:5712",
        "http://127.0.0.1",
        "http://127.0.0.1:",
        "http://127.0.0.1:0",
        "http://127.0.0.1:05712",
        "http://127.0.0.1:65536",
        "http://127.0.0.1:99999",
        "http://127.0.0.1:123456",
        "http://127.0.0.1:-1",
        "http://127.0.0.1:+5712",
        "http://127.0.0.1:5712/",
        "http://127.0.0.1:5712/door",
        "http://127.0.0.1:5712?x=1",
        "http://127.0.0.1:5712#x",
        "http://127.0.0.1:5712 ",
        " http://127.0.0.1:5712",
        "http://127.0.0.1:5712\n",
        "http://127.0.0.1:5712; script-src *",
        "http://127.0.0.1:\u0665\u0667\u0661\u0662",
        "127.0.0.1:5712",
        "",
        5712,
        None,
        True,
        ["http://127.0.0.1:5712"],
        {"port": 5712},
    ],
)
def test_a_worker_that_is_not_one_loopback_address_and_port_is_refused(
    tmp_path: Path, worker: Any
) -> None:
    directory = write_fixture_view(
        tmp_path, manifest=fixture_manifest(schema=SECOND_SCHEMA, worker=worker)
    )
    assert studi0_views.read_view_manifest(FIXTURE_VIEW_NAME, directory) == (
        "its worker must be http://127.0.0.1: followed by a port from 1 to 65535 "
        "with no leading zero, and nothing else."
    )


def test_a_missing_view_json_is_refused(tmp_path: Path) -> None:
    directory = write_fixture_view(tmp_path)
    (directory / "view.json").unlink()
    assert "no readable view.json" in str(
        studi0_views.read_view_manifest(FIXTURE_VIEW_NAME, directory)
    )


def test_an_asset_that_links_out_of_the_directory_is_refused(tmp_path: Path) -> None:
    if not _can_link(tmp_path):
        pytest.skip("this machine cannot make symbolic links")
    directory = write_fixture_view(tmp_path / "site")
    outside = tmp_path / "outside.js"
    outside.write_text("// not the view's\n", encoding="utf-8")
    (directory / "view.js").unlink()
    (directory / "view.js").symlink_to(outside)
    reason = studi0_views.read_view_manifest(FIXTURE_VIEW_NAME, directory)
    assert "is not a file in its directory" in str(reason)


def test_launch_names_the_views_it_shows_and_the_ones_it_refused(
    launch_studi0: Callable[..., ServedStudi0],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The real discovery runs inside launch(); its lines follow the address."""
    site = tmp_path / "site"
    write_fixture_view(site)
    install_views(
        monkeypatch, site, {FIXTURE_VIEW_NAME: VALUE, "absent": "no_such_package_anywhere.x"}
    )
    session = launch_studi0(views=DISCOVER)
    assert json.loads(session.get("/api/views")[2])["views"][0]["name"] == FIXTURE_VIEW_NAME
    assert session.stop() == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("studi0 serving ")
    assert lines[2:] == [
        "  view panel is shown under the tab Panel",
        "  view absent is not shown: no installed package called no_such_package_anywhere "
        "could be found.",
    ]
    assert FIXTURE_VIEW_PACKAGE not in sys.modules


# ---------------------------------------------------------------------------
# Matching a route template
# ---------------------------------------------------------------------------


def test_a_template_matches_what_it_declares_and_nothing_else() -> None:
    match = studi0_server.route_parameters
    docs = "/views/{name}/docs/{document}"
    assert match("/views/panel/docs/a.json", docs) == {"name": "panel", "document": "a.json"}
    assert match("/views/panel/docs/a/b/c.json", docs) == {
        "name": "panel",
        "document": "a/b/c.json",
    }
    assert match("/views/panel/docs", docs) is None
    assert match("/views/panel/docs/", docs) is None
    assert match("/views//docs/a.json", docs) is None
    assert match("/views/panel/assets/a.json", docs) is None
    assert match("/api/views", "/api/views") == {}
    assert match("/api/views/x", "/api/views") is None


def test_with_no_registry_the_view_routes_find_nothing(tmp_path: Path) -> None:
    session = studi0_state.create_session(tmp_path)
    views = studi0_server.route_request("/api/views", session)
    assert json.loads(views["body"]) == {
        "refused": [],
        "schema": "s0ma-studi0-views@1",
        "views": [],
    }
    for path in (f"{ASSETS}/index.html", f"{DOCS}/summary.json"):
        answer = studi0_server.route_request(path, session)
        assert answer["status"] == 404
        assert _code(answer["body"]) == "VIEW_NOT_FOUND"


# ---------------------------------------------------------------------------
# The routes, on a real socket
# ---------------------------------------------------------------------------


def test_api_views_lists_what_was_shown_and_what_was_refused(
    launch_studi0: Callable[..., ServedStudi0], mutable_project: Path, fixture_view: Any
) -> None:
    registry = studi0_views.ViewRegistry(
        views=fixture_view.views,
        refused=({"name": "broken", "reason": "its view.json is not JSON."},),
    )
    session = launch_studi0(mutable_project, views=registry)
    status, content_type, body = session.get("/api/views")
    assert status == 200
    assert content_type == "application/json; charset=utf-8"
    assert json.loads(body) == {
        "schema": "s0ma-studi0-views@1",
        "views": [{"name": "panel", "title": "Panel", "entry": f"{ASSETS}/index.html"}],
        "refused": [{"name": "broken", "reason": "its view.json is not JSON."}],
    }
    # No path on this machine is in it.
    assert str(fixture_view.views[0].directory).encode("utf-8") not in body
    assert session.header("/api/views", "Cache-Control") == "no-store"


def test_a_views_assets_are_served_with_the_type_their_extension_names(
    served: ServedStudi0,
) -> None:
    expected = {
        "index.html": "text/html; charset=utf-8",
        "view.css": "text/css; charset=utf-8",
        "view.js": "text/javascript; charset=utf-8",
        "mark.svg": "image/svg+xml; charset=utf-8",
        "data.json": "application/json; charset=utf-8",
    }
    assert set(expected) == set(FIXTURE_VIEW_FILES)
    for name, content_type in expected.items():
        status, served_type, body = served.get(f"{ASSETS}/{name}")
        assert status == 200, name
        assert served_type == content_type, name
        assert body == FIXTURE_VIEW_FILES[name].encode("utf-8"), name


def test_an_unlisted_asset_and_an_unknown_view_are_not_found(
    served: ServedStudi0, fixture_view: Any
) -> None:
    directory = fixture_view.views[0].directory
    (directory / "unlisted.js").write_text("// on disk, not listed\n", encoding="utf-8")
    for path in (
        f"{ASSETS}/unlisted.js",
        f"{ASSETS}/view.json",
        f"{ASSETS}/../view.json",
        f"{ASSETS}/sub/index.html",
        f"{ASSETS}/%2e%2e",
        "/views/other/assets/index.html",
        "/views/other/docs/summary.json",
    ):
        status, _, body = served.get(path)
        assert status == 404, path
        assert _code(body) in {"VIEW_NOT_FOUND", "NOT_FOUND"}, path


def test_a_listed_asset_that_leaves_the_views_directory_is_not_served(
    served: ServedStudi0, fixture_view: Any, tmp_path: Path
) -> None:
    if not _can_link(tmp_path):
        pytest.skip("this machine cannot make symbolic links")
    directory = fixture_view.views[0].directory
    outside = tmp_path / "secret.js"
    outside.write_text("// outside the view\n", encoding="utf-8")
    (directory / "view.js").unlink()
    (directory / "view.js").symlink_to(outside)
    status, _, body = served.get(f"{ASSETS}/view.js")
    assert status == 404
    assert _code(body) == "VIEW_ASSET_UNAVAILABLE"
    assert b"outside the view" not in body
    (directory / "data.json").unlink()
    status, _, body = served.get(f"{ASSETS}/data.json")
    assert (status, _code(body)) == (404, "VIEW_ASSET_UNAVAILABLE")


def test_a_view_reads_its_documents_byte_for_byte(
    served: ServedStudi0, documents: Path
) -> None:
    nested = documents / "runs" / "latest"
    nested.mkdir(parents=True)
    (nested / "one.json").write_bytes(b'[1,2,  3]')
    for path, expected in (
        (f"{DOCS}/summary.json", (documents / "summary.json").read_bytes()),
        (f"{DOCS}/runs/latest/one.json", b"[1,2,  3]"),
    ):
        status, content_type, body = served.get(path)
        assert status == 200, path
        assert content_type == "application/json; charset=utf-8"
        assert body == expected
        assert served.header(path, "Cache-Control") == "no-store"


def test_a_document_that_is_not_there_is_not_found(served: ServedStudi0) -> None:
    for path in (f"{DOCS}/later.json", f"{DOCS}/runs/later.json"):
        status, _, body = served.get(path)
        assert (status, _code(body)) == (404, "VIEW_DOCUMENT_NOT_FOUND"), path


@pytest.mark.parametrize(
    "document",
    [
        "../summary.json",
        "..",
        "./summary.json",
        ".hidden.json",
        "a/../summary.json",
        "summary.txt",
        "summary",
        "a/b/c/d.json",
        "a//b.json",
        "%2e%2e/summary.json",
        "sum%20mary.json",
        "summary.json/",
    ],
)
def test_a_document_path_studi0_does_not_accept_is_refused(
    served: ServedStudi0, document: str
) -> None:
    status, _, body = served.get(f"{DOCS}/{document}")
    assert (status, _code(body)) == (403, "VIEW_DOCUMENT_REFUSED"), document


def test_a_path_escape_and_a_link_escape_are_refused(
    served: ServedStudi0, documents: Path, mutable_project: Path, tmp_path: Path
) -> None:
    if not _can_link(tmp_path):
        pytest.skip("this machine cannot make symbolic links")
    outside = tmp_path / "outside.json"
    outside.write_bytes(b'{"secret": true}')
    (documents / "leak.json").symlink_to(outside)
    (documents / "into").symlink_to(tmp_path)
    # A link to another file inside the folder stays inside: it is served.
    (documents / "alias.json").symlink_to(documents / "summary.json")
    for path in (f"{DOCS}/leak.json", f"{DOCS}/into/outside.json"):
        status, _, body = served.get(path)
        assert (status, _code(body)) == (403, "VIEW_DOCUMENT_REFUSED"), path
        assert b"secret" not in body
    assert served.get(f"{DOCS}/alias.json")[0] == 200


def test_a_folder_that_links_out_of_the_project_is_refused(
    launch_studi0: Callable[..., ServedStudi0],
    mutable_project: Path,
    fixture_view: Any,
    tmp_path: Path,
) -> None:
    if not _can_link(tmp_path):
        pytest.skip("this machine cannot make symbolic links")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "summary.json").write_bytes(b'{"secret": true}')
    (mutable_project / ".s0ma").mkdir(exist_ok=True)
    (mutable_project / ".s0ma" / FIXTURE_VIEW_DOCUMENTS).symlink_to(elsewhere)
    session = launch_studi0(mutable_project, views=fixture_view)
    status, _, body = session.get(f"{DOCS}/summary.json")
    assert (status, _code(body)) == (403, "VIEW_DOCUMENT_REFUSED")


def test_an_oversized_document_is_refused(served: ServedStudi0, documents: Path) -> None:
    limit = studi0_views.VIEW_FILE_MAX_BYTES
    assert limit == 8 * 1024 * 1024
    (documents / "edge.json").write_bytes(b"[" + b" " * (limit - 2) + b"]")
    (documents / "over.json").write_bytes(b"[" + b" " * (limit - 1) + b"]")
    status, _, body = served.get(f"{DOCS}/edge.json")
    assert status == 200 and len(body) == limit
    status, _, body = served.get(f"{DOCS}/over.json")
    assert (status, _code(body)) == (413, "VIEW_DOCUMENT_TOO_LARGE")


@pytest.mark.parametrize(
    "content",
    [b"{", b"", b'{"a": NaN}', b"\xff\xfe{}", b"not json"],
    ids=["truncated", "empty", "NaN", "not-utf8", "text"],
)
def test_a_document_that_is_not_json_is_refused(
    served: ServedStudi0, documents: Path, content: bytes
) -> None:
    (documents / "bad.json").write_bytes(content)
    status, _, body = served.get(f"{DOCS}/bad.json")
    assert (status, _code(body)) == (422, "VIEW_DOCUMENT_INVALID")


@pytest.mark.parametrize("host", ["example.test", "studi0.example.test:5710"])
@pytest.mark.parametrize(
    "path",
    ["/api/views", f"{ASSETS}/index.html", f"{DOCS}/summary.json", f"{DOCS}/../x.json"],
)
def test_a_foreign_name_is_refused_on_every_view_route(
    served: ServedStudi0, host: str, path: str
) -> None:
    status, _, body = served.get(path, headers={"Host": host})
    assert (status, _code(body)) == (403, "FOREIGN_HOST")


def test_every_answer_carries_the_content_security_policy(
    served: ServedStudi0,
) -> None:
    """Every route, every refusal, and the path off the table."""
    assert studi0_server.CONTENT_SECURITY_POLICY == POLICY
    paths = [
        "/",
        "/assets/app.css",
        "/assets/app.js",
        "/api/state",
        "/api/graph",
        "/api/views",
        f"{ASSETS}/index.html",
        f"{ASSETS}/view.js",
        f"{ASSETS}/unlisted.js",
        f"{DOCS}/summary.json",
        f"{DOCS}/../x.json",
        f"{DOCS}/missing.json",
        "/nope",
    ]
    for path in paths:
        assert served.header(path, "Content-Security-Policy") == POLICY, path


def test_a_foreign_refusal_carries_the_policy_too(served: ServedStudi0) -> None:
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen

    request = Request(f"{served.url}api/views", headers={"Host": "example.test"})
    with pytest.raises(HTTPError) as caught:
        urlopen(request, timeout=30)
    assert caught.value.headers.get("Content-Security-Policy") == POLICY
    caught.value.close()


def test_no_answer_on_a_view_route_is_a_traceback(served: ServedStudi0) -> None:
    for path in (f"{DOCS}/{'x' * 300}.json", f"{ASSETS}/%00", f"{DOCS}/%C3%A9.json"):
        _, _, body = served.get(path)
        assert b"Traceback" not in body


def test_the_studi0_folder_is_never_a_views_documents(tmp_path: Path) -> None:
    """studi0's own .s0ma/studi0/ is refused by name, whatever a view says."""
    directory = write_fixture_view(tmp_path, manifest=fixture_manifest(documents="studi0"))
    assert isinstance(studi0_views.read_view_manifest(FIXTURE_VIEW_NAME, directory), str)
    assert not os.path.exists(tmp_path / ".s0ma")


# ---------------------------------------------------------------------------
# A view that names a worker
# ---------------------------------------------------------------------------


@pytest.fixture()
def two_views(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    """The fixture view under the first schema, and ``door`` naming a worker."""
    site = tmp_path / "site"
    write_fixture_view(site)
    write_fixture_view(
        site,
        name=DOOR,
        manifest=fixture_manifest(
            name=DOOR, title="Door", schema=SECOND_SCHEMA, worker=WORKER
        ),
    )
    install_views(
        monkeypatch,
        site,
        {FIXTURE_VIEW_NAME: VALUE, DOOR: f"{FIXTURE_VIEW_PACKAGE}.{DOOR}"},
    )
    registry = studi0_views.discover_views()
    assert [view.name for view in registry.views] == [DOOR, FIXTURE_VIEW_NAME], registry.refused
    return registry


@pytest.fixture()
def served_two(
    launch_studi0: Callable[..., ServedStudi0],
    mutable_project: Path,
    documents: Path,
    two_views: Any,
) -> ServedStudi0:
    """A studi0 showing both views on a built project."""
    return launch_studi0(mutable_project, views=two_views)


def _raw(
    served: ServedStudi0, path: str, host: str | None = None, method: str = "GET"
) -> tuple[int, list[tuple[str, str]], bytes]:
    """One answer as it came off the socket: status, headers in order, body."""
    connection = http.client.HTTPConnection(served.host, served.port, timeout=30)
    try:
        connection.request(method, path, headers={} if host is None else {"Host": host})
        response = connection.getresponse()
        body = response.read()
        return response.status, list(response.getheaders()), body
    finally:
        connection.close()


def test_api_views_names_a_worker_only_for_a_view_that_sets_one(
    served_two: ServedStudi0,
) -> None:
    status, _, body = served_two.get("/api/views")
    assert status == 200
    assert json.loads(body) == {
        "schema": "s0ma-studi0-views@1",
        "views": [
            {
                "name": DOOR,
                "title": "Door",
                "entry": f"{DOOR_ASSETS}/index.html",
                "worker": WORKER,
            },
            {"name": "panel", "title": "Panel", "entry": f"{ASSETS}/index.html"},
        ],
        "refused": [],
    }


def test_a_view_that_names_a_worker_may_reach_it_from_its_own_files_and_nowhere_else(
    served_two: ServedStudi0, two_views: Any
) -> None:
    """The widened policy is on the view's served files and on nothing else."""
    for name in FIXTURE_VIEW_FILES:
        status, headers, body = _raw(served_two, f"{DOOR_ASSETS}/{name}")
        assert status == 200, name
        assert dict(headers)["Content-Security-Policy"] == WIDENED, name
        assert body == FIXTURE_VIEW_FILES[name].encode("utf-8"), name
    # The same file under a name studi0 answers to is widened too.
    _, headers, _ = _raw(served_two, f"{DOOR_ASSETS}/index.html", "studi0.localhost:5710")
    assert dict(headers)["Content-Security-Policy"] == WIDENED

    door = two_views.view(DOOR)
    (door.directory / "unlisted.js").write_text("// not listed\n", encoding="utf-8")
    (door.directory / "data.json").unlink()
    narrow = {
        "/": 200,
        "/assets/app.css": 200,
        "/assets/app.js": 200,
        "/api/state": 200,
        "/api/graph": 200,
        "/api/views": 200,
        f"{ASSETS}/index.html": 200,
        f"{ASSETS}/view.js": 200,
        f"{DOOR_ASSETS}/unlisted.js": 404,
        f"{DOOR_ASSETS}/view.json": 404,
        f"{DOOR_ASSETS}/data.json": 404,
        f"{DOOR_ASSETS}/sub/index.html": 404,
        f"/views/{DOOR}/docs/summary.json": 200,
        f"/views/{DOOR}/docs/../x.json": 403,
        f"{DOCS}/summary.json": 200,
        "/views/other/assets/index.html": 404,
        "/nope": 404,
    }
    for path, expected in narrow.items():
        status, headers, _ = _raw(served_two, path)
        assert status == expected, path
        assert dict(headers)["Content-Security-Policy"] == POLICY, path
    # A request under a foreign name is refused, and its policy is not widened.
    status, headers, _ = _raw(served_two, f"{DOOR_ASSETS}/index.html", "example.test")
    assert status == 403
    assert dict(headers)["Content-Security-Policy"] == POLICY
    # studi0 still answers GET only: no method but GET reaches the routes.
    for method in ("POST", "PUT", "OPTIONS"):
        status, headers, _ = _raw(served_two, f"{DOOR_ASSETS}/index.html", method=method)
        assert status == 501, method
        assert "Content-Security-Policy" not in dict(headers), method


def test_the_policy_is_chosen_by_view_policy_alone(tmp_path: Path) -> None:
    """The decision, without a socket: only a served file of a view with a worker."""
    view = studi0_views.InstalledView(
        name=DOOR,
        title="Door",
        entry="index.html",
        assets=("index.html", "view.js"),
        documents="door_docs",
        directory=tmp_path,
        worker=WORKER,
    )
    plain = studi0_views.InstalledView(
        name="panel",
        title="Panel",
        entry="index.html",
        assets=("index.html",),
        documents="panel_docs",
        directory=tmp_path,
    )
    registry = studi0_views.ViewRegistry(views=(view, plain))
    policy = studi0_server.view_policy
    assert policy(f"{DOOR_ASSETS}/index.html", None, registry, 200) == WIDENED
    assert policy(f"{DOOR_ASSETS}/view.js", "127.0.0.1:5710", registry, 200) == WIDENED
    for args in (
        (f"{DOOR_ASSETS}/index.html", None, registry, 404),
        (f"{DOOR_ASSETS}/index.html", None, registry, 403),
        (f"{DOOR_ASSETS}/index.html", "example.test", registry, 200),
        (f"{DOOR_ASSETS}/index.html", None, None, 200),
        (f"{DOOR_ASSETS}/index.html", None, studi0_views.NO_VIEWS, 200),
        (f"{DOOR_ASSETS}/other.js", None, registry, 200),
        (f"{DOOR_ASSETS}/a/index.html", None, registry, 200),
        (f"/views/{DOOR}/docs/index.html", None, registry, 200),
        ("/views/panel/assets/index.html", None, registry, 200),
        ("/", None, registry, 200),
        ("/api/views", None, registry, 200),
    ):
        assert policy(*args) == POLICY, args
    assert f"{studi0_server.CONTENT_SECURITY_POLICY}; connect-src 'self' {WORKER}" == WIDENED


# ---------------------------------------------------------------------------
# Stability: with no view, or only views that name no worker, nothing moved
# ---------------------------------------------------------------------------

#: Every route, a refusal of each kind, and paths off the table.
STABLE_PATHS: dict[str, int] = {
    "/": 200,
    "/assets/app.css": 200,
    "/assets/app.js": 200,
    "/api/state": 200,
    "/api/graph": 200,
    "/api/views": 200,
    f"{ASSETS}/index.html": 200,
    f"{ASSETS}/view.css": 200,
    f"{ASSETS}/view.js": 200,
    f"{ASSETS}/mark.svg": 200,
    f"{ASSETS}/data.json": 200,
    f"{ASSETS}/unlisted.js": 404,
    "/views/other/assets/index.html": 404,
    f"{DOCS}/summary.json": 200,
    f"{DOCS}/missing.json": 404,
    f"{DOCS}/../x.json": 403,
    "/nope": 404,
    "/api/nope": 404,
    "/assets/nope.js": 404,
}

#: The headers every answer carries, in the order studi0 sends them.
STABLE_HEADERS = [
    "Server",
    "Date",
    "Content-Type",
    "Content-Length",
    "Cache-Control",
    "Content-Security-Policy",
]


@pytest.mark.parametrize("installed", ["no view", "a view that names no worker"])
def test_with_no_view_or_a_view_that_names_no_worker_every_answer_is_what_it_was(
    launch_studi0: Callable[..., ServedStudi0],
    mutable_project: Path,
    documents: Path,
    fixture_view: Any,
    installed: str,
) -> None:
    """Status, headers and body of every route, against the pinned policy.

    The policy is compared with the literal POLICY, not with the constant
    alone, so a change that widened CONTENT_SECURITY_POLICY would fail
    here as well as in the constant's own test.
    """
    registry = studi0_views.NO_VIEWS if installed == "no view" else fixture_view
    assert all(view.worker is None for view in registry.views)
    assert studi0_server.CONTENT_SECURITY_POLICY == POLICY
    served = launch_studi0(mutable_project, views=registry)
    session = studi0_state.create_session(mutable_project)
    for host in (None, "studi0.localhost:5710", "localhost", "example.test"):
        for path, expected in STABLE_PATHS.items():
            status, headers, body = _raw(served, path, host)
            if host == "example.test":
                expected = 403
            elif not registry.views and path.startswith("/views/"):
                expected = 404
            assert status == expected, (host, path)
            assert [name for name, _ in headers] == STABLE_HEADERS, (host, path)
            found = dict(headers)
            assert found["Server"] == "s0ma-studi0 ", (host, path)
            assert found["Content-Security-Policy"] == POLICY, (host, path)
            assert found["Cache-Control"] == "no-store", (host, path)
            assert found["Content-Length"] == str(len(body)), (host, path)
            if path in ("/api/state", "/api/graph"):
                continue  # read from the watched session, compared below
            answer = studi0_server.route_request(path, session, host, registry)
            assert (status, found["Content-Type"], body) == (
                answer["status"],
                answer["content_type"],
                answer["body"],
            ), (host, path)
    # /api/views is the same document, byte for byte, as before workers.
    views_body = _raw(served, "/api/views")[2]
    expected_views: dict[str, Any] = {"schema": "s0ma-studi0-views@1", "views": [], "refused": []}
    if registry.views:
        expected_views["views"] = [
            {"name": "panel", "title": "Panel", "entry": f"{ASSETS}/index.html"}
        ]
    assert views_body == json.dumps(expected_views, sort_keys=True).encode("utf-8")
    assert b"worker" not in views_body
    state = json.loads(_raw(served, "/api/state")[2])
    assert set(state) == set(studi0_state.STATE_DOCUMENT_KEYS)
