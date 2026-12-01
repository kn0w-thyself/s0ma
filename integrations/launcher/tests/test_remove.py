"""``s0ma-launch uninstall``: taking s0ma off a machine, by name, on a yes.

This command deletes files, so every test here runs with the person's home
folder moved as well as ``S0MA_HOME``. The feedback files live in the home
folder's ``.s0ma`` whatever ``S0MA_HOME`` says, and ``uninstall --all``
deletes them there, and the tool-call log in the home folder's ``.cache``. The
guard below checks the move before anything else happens, so a mistake fails
the test and deletes nothing real.

The command was called ``remove`` before any release had it, and this file
keeps that name, as the launcher's own files on disk do.
"""

from __future__ import annotations

import importlib
import json
import os
import shutil
import io
import socket
import stat
import sys
import types
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

import fake_control_plane
from conftest import FAKE_LICENSE_KEY
from fake_control_plane import FakeControlPlane

control_plane = fake_control_plane.control_plane
keyed = fake_control_plane.keyed


def _inside(child: Path, parent: Path) -> bool:
    try:
        Path(os.path.realpath(child)).relative_to(os.path.realpath(parent))
    except ValueError:
        return False
    return True


@pytest.fixture(autouse=True)
def person(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolated_home: Path) -> Path:
    """Move the person's home folder into the test's own folder, then check it.

    ``HOME`` and ``USERPROFILE`` both point inside ``tmp_path``, and so does
    ``S0MA_HOME`` (set by the shared fixture). If ``Path.home()`` is anywhere
    else, the test fails here, before any removal can run.
    """
    folder = tmp_path / "person"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setenv("USERPROFILE", str(folder))
    if not _inside(Path.home(), tmp_path):
        pytest.fail(f"Path.home() is {Path.home()}, outside the test folder")
    if not _inside(Path(os.environ["S0MA_HOME"]), tmp_path):
        pytest.fail("S0MA_HOME is outside the test folder")
    return folder


@pytest.fixture
def feedback_home(person: Path) -> Path:
    """Where the feedback files live: the home folder's ``.s0ma``."""
    return person / ".s0ma"


@pytest.fixture
def one_folder(monkeypatch: pytest.MonkeyPatch, feedback_home: Path) -> Path:
    """No ``S0MA_HOME``: s0ma's folder and the feedback files are one place."""
    monkeypatch.delenv("S0MA_HOME", raising=False)
    return feedback_home


def _write(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


#: ``state.json`` as the launcher writes it: every key its default state has.
LAUNCHER_STATE = json.dumps(
    {
        "installed": [],
        "current": None,
        "latest_seen": None,
        "last_check": None,
        "entitlement": "unknown",
        "pending": None,
        "last_error": None,
    }
)

#: A Python folder named the way uv names one.
PY = "cpython-3.12.12-macos-aarch64-none"


def populate(launcher: ModuleType, home: Path, feedback: Path, person: Path) -> None:
    """Everything s0ma can leave on a machine, in both folders."""
    for version in ("0.23.0", "0.23.1"):
        root = home / "toolchains" / version
        _write(root / "bin" / "s0ma-mcp", "program " * 100)
        _write(root / launcher.COMPLETE_MARKER, version)
    _write(home / "toolchains" / "0.24.0.partial" / "bin" / "s0ma-mcp")
    _write(home / "downloads" / "s0ma_lang_core-0.23.1-py3-none-any.whl", "w" * 2000)
    _write(home / "python" / PY / "bin" / "python3", "p" * 3000)
    _write(home / "launcher" / "state.json", LAUNCHER_STATE)
    _write(home / "launcher" / "state.json.corrupt", "nonsense")
    _write(home / "launcher" / "config.json", '{"update": "notify"}')
    _write(home / "launcher" / "update.log", "log")
    _write(home / "launcher" / "update.log.1", "old log")
    _write(home / "license", FAKE_LICENSE_KEY + "\n")
    _write(feedback / "feedback-token", "{}")
    _write(feedback / "installation_id", "0" * 32)
    _write(feedback / "feedback-drafts" / "fbd_0123abcd.json", "{}")
    _write(feedback / "feedback-drafts" / "fbd_89abcdef.json", "{}")
    _write(feedback / "feedback-receipts.jsonl", "{}\n")
    _write(person / ".cache" / "s0ma-mcp" / "telemetry.jsonl", "{}\n")


def tree(root: Path) -> dict[str, str]:
    """Every file and link under *root*, with what it holds."""
    found: dict[str, str] = {}
    for folder, dirs, files in os.walk(root):
        for name in sorted(dirs + files):
            path = Path(folder) / name
            relative = path.relative_to(root).as_posix()
            if path.is_symlink():
                found[relative] = "link -> " + os.readlink(path)
            elif path.is_file():
                found[relative] = path.read_text(encoding="utf-8", errors="replace")
            else:
                found[relative] = "folder"
    return found


SOFTWARE_GONE = (
    "toolchains",
    "downloads",
    "python",
    "launcher/state.json",
    "launcher/state.json.corrupt",
    "launcher/update.log",
    "launcher/update.log.1",
)
FEEDBACK_FILES = (
    "feedback-token",
    "installation_id",
    "feedback-drafts",
    "feedback-receipts.jsonl",
)


# ---------------------------------------------------------------------------
# --check, and the refusal without --yes
# ---------------------------------------------------------------------------


def test_check_changes_nothing_and_its_json_holds_the_facts(
    launcher: ModuleType,
    run_cli: Any,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    _write(isolated_home / "notes.txt")
    before = tree(tmp_path)
    code, out, _ = run_cli("uninstall", "--check", "--format", "json")
    assert code == 0
    assert tree(tmp_path) == before
    report = json.loads(out)
    assert report["schema"] == "s0ma-launch-uninstall-check@1"
    assert report["home"] == isolated_home.as_posix()
    assert report["feedback_home"] == feedback_home.as_posix()
    assert [entry["version"] for entry in report["installed"]] == ["0.23.0", "0.23.1"]
    assert all(entry["bytes"] > 0 for entry in report["installed"])
    assert report["downloads_bytes"] == 2000
    assert report["python_bytes"] == 3000
    assert "key_saved" not in report
    assert report["settings_saved"] is True
    assert report["unsent_feedback_drafts"] == 2
    assert report["removal_pending"] is False
    assert report["unknown"] == [(isolated_home / "notes.txt").as_posix()]
    assert report["telemetry_file"] == (person / ".cache/s0ma-mcp/telemetry.jsonl").as_posix()
    assert report["telemetry_file_goes_with_all"] is True
    assert report["total_bytes"] > report["software_bytes"] > 5000
    assert report["nothing_to_remove"] is False
    assert report["software_present"] is True
    assert "\\" not in out


def test_check_in_words_names_everything_and_deletes_nothing(
    launcher: ModuleType,
    run_cli: Any,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    before = tree(tmp_path)
    code, out, _ = run_cli("uninstall", "--check")
    assert code == 0
    assert tree(tmp_path) == before
    assert "0.23.0 (" in out and "0.23.1 (" in out
    assert "Settings:       saved" in out
    assert "2 written and not sent" in out
    telemetry = (person / ".cache/s0ma-mcp/telemetry.jsonl").as_posix()
    assert f"Tool-call log:  {telemetry} (removed only with --all)" in out
    assert "key" not in out.replace(tmp_path.as_posix(), "<tmp>").lower()
    assert "Nothing was deleted." in out
    assert "s0ma-launch uninstall --yes" in out
    assert "s0ma-launch uninstall --all --yes" in out


@pytest.mark.parametrize("extra", ([], ["--all"]))
def test_without_yes_nothing_is_deleted(
    launcher: ModuleType,
    run_cli: Any,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
    extra: list[str],
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    before = tree(tmp_path)
    code, _, err = run_cli("uninstall", *extra)
    assert code == launcher.EXIT_USAGE
    assert tree(tmp_path) == before
    assert err.strip() == (
        "Nothing was deleted. Run `s0ma-launch uninstall --check` to see what "
        "would go, then add --yes."
    )


def test_json_goes_only_with_check(run_cli: Any, launcher: ModuleType) -> None:
    code, out, _ = run_cli("uninstall", "--yes", "--format", "json")
    assert code == launcher.EXIT_USAGE
    assert out == ""


def test_nothing_there_says_so(run_cli: Any, isolated_home: Path) -> None:
    for args in (["--yes"], ["--all", "--yes"]):
        code, _, err = run_cli("uninstall", *args)
        assert code == 0
        assert err.strip() == (
            "s0ma is not installed on this machine. There is nothing to remove."
        )
        # Nothing was created, and an empty S0MA_HOME folder that s0ma never
        # wrote to is not s0ma's to remove.
        assert list(isolated_home.iterdir()) == []


def test_an_empty_default_folder_goes_with_all(run_cli: Any, one_folder: Path) -> None:
    one_folder.mkdir()
    code, _, _ = run_cli("uninstall", "--all", "--yes")
    assert code == 0
    assert not one_folder.exists()


# ---------------------------------------------------------------------------
# Removing
# ---------------------------------------------------------------------------


def test_software_goes_and_settings_and_feedback_stay(
    launcher: ModuleType,
    run_cli: Any,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    code, _, err = run_cli("uninstall", "--yes")
    assert code == 0, err
    for name in SOFTWARE_GONE:
        assert not os.path.lexists(isolated_home / name), name
    assert (isolated_home / "license").read_text(encoding="utf-8").strip() == FAKE_LICENSE_KEY
    assert (isolated_home / "launcher" / "config.json").exists()
    assert not (isolated_home / "launcher" / "update.lock").exists()
    # The folder still says it is s0ma's, for a later --all.
    assert (isolated_home / "launcher" / "s0ma-launch-home").read_text(
        encoding="utf-8"
    ) == launcher.HOME_MARKER_TEXT
    for name in FEEDBACK_FILES:
        assert (feedback_home / name).exists(), name
    assert (person / ".cache/s0ma-mcp/telemetry.jsonl").exists()
    lines = err.strip().splitlines()
    assert lines[0].startswith(
        "Removed s0ma 0.23.0 and 0.23.1 and what it was installed from ("
    )
    assert lines[1] == f"Your settings are still in {isolated_home.as_posix()}."
    assert "key" not in err.replace(isolated_home.parent.as_posix(), "<tmp>").lower()


def test_everything_goes_from_both_folders(
    launcher: ModuleType,
    run_cli: Any,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert not isolated_home.exists()
    assert not feedback_home.exists()
    telemetry = person / ".cache/s0ma-mcp/telemetry.jsonl"
    assert not os.path.lexists(telemetry)
    assert not os.path.lexists(telemetry.parent)
    assert (person / ".cache").is_dir(), "the cache folder itself is never touched"
    assert f"Removed the tool-call log: {telemetry.as_posix()}" in err
    assert err.strip().startswith("Removed everything s0ma kept on this machine (")
    assert (
        f"The folders {isolated_home.as_posix()} and {feedback_home.as_posix()} are gone."
        in err
    )


def test_everything_goes_from_one_folder(
    launcher: ModuleType, run_cli: Any, one_folder: Path, person: Path
) -> None:
    populate(launcher, one_folder, one_folder, person)
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert not one_folder.exists()
    assert f"The folder {one_folder.as_posix()} is gone." in err


def test_software_from_one_folder_keeps_the_feedback_files(
    launcher: ModuleType, run_cli: Any, one_folder: Path, person: Path
) -> None:
    populate(launcher, one_folder, one_folder, person)
    code, _, err = run_cli("uninstall", "--yes")
    assert code == 0, err
    for name in SOFTWARE_GONE:
        assert not os.path.lexists(one_folder / name), name
    for name in (*FEEDBACK_FILES, "license", "launcher/config.json"):
        assert (one_folder / name).exists(), name


def test_an_unknown_file_is_left_and_named(
    launcher: ModuleType,
    run_cli: Any,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    mine = _write(isolated_home / "my-notes.txt", "keep me")
    also = _write(isolated_home / "launcher" / "something-else", "keep me too")
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert mine.read_text(encoding="utf-8") == "keep me"
    assert also.read_text(encoding="utf-8") == "keep me too"
    assert isolated_home.exists()
    assert sorted(path.name for path in isolated_home.iterdir()) == ["launcher", "my-notes.txt"]
    assert sorted(path.name for path in (isolated_home / "launcher").iterdir()) == [
        "something-else"
    ]
    assert not feedback_home.exists()
    assert (
        f"Left alone, because s0ma did not put it there: {mine.as_posix()}" in err
    )
    assert f"Left alone, because s0ma did not put it there: {also.as_posix()}" in err
    assert f"The folder {feedback_home.as_posix()} is gone." in err


def test_the_folder_itself_is_never_deleted_whole(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    real = launcher.shutil.rmtree
    asked: list[Path] = []

    def recording(path: Any, *args: Any, **kwargs: Any) -> None:
        asked.append(Path(path))
        real(path, *args, **kwargs)

    monkeypatch.setattr(launcher.shutil, "rmtree", recording)
    run_cli("uninstall", "--all", "--yes")
    assert asked
    never = {
        os.path.realpath(folder)
        for folder in (isolated_home, feedback_home, isolated_home / "launcher", person)
    }
    for path in asked:
        real = os.path.realpath(path)
        assert real not in never
        assert _inside(Path(real), isolated_home) or _inside(Path(real), feedback_home)


def test_the_lock_is_taken_and_nothing_goes(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    before = tree(tmp_path)
    monkeypatch.setattr(launcher, "take_file_lock", lambda *_a, **_k: False)
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0
    assert err.strip() == "s0ma is updating itself right now. Try again in a minute."
    after = tree(tmp_path)
    after.pop("s0ma-home/launcher/update.lock", None)
    assert after == before


def test_a_link_goes_as_a_link_and_its_target_stays(
    launcher: ModuleType,
    run_cli: Any,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    outside = tmp_path / "outside"
    target_file = _write(outside / "precious.whl", "precious")
    target_dir = outside / "folder"
    _write(target_dir / "inside.txt", "also precious")
    launcher_target = _write(outside / "launcher-elsewhere" / "state.json", LAUNCHER_STATE)
    shutil.rmtree(isolated_home / "python")
    try:
        os.symlink(target_file, isolated_home / "python")
        os.symlink(target_dir, isolated_home / "toolchains" / "9.9.9", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this machine cannot make symbolic links")
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert not os.path.lexists(isolated_home / "python")
    assert not os.path.lexists(isolated_home / "toolchains")
    assert target_file.read_text(encoding="utf-8") == "precious"
    assert (target_dir / "inside.txt").read_text(encoding="utf-8") == "also precious"
    assert launcher_target.exists()


def test_a_linked_launcher_folder_is_left_alone(
    launcher: ModuleType,
    run_cli: Any,
    tmp_path: Path,
    one_folder: Path,
) -> None:
    isolated_home = one_folder
    elsewhere = tmp_path / "elsewhere"
    state = _write(elsewhere / "state.json", LAUNCHER_STATE)
    _write(isolated_home / "downloads" / "a.whl")
    try:
        os.symlink(elsewhere, isolated_home / "launcher", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this machine cannot make symbolic links")
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert state.exists()
    assert os.path.lexists(isolated_home / "launcher")
    assert (
        "Left alone, because s0ma did not put it there: "
        f"{(isolated_home / 'launcher').as_posix()}" in err
    )


# ---------------------------------------------------------------------------
# A path in use, and finishing later
# ---------------------------------------------------------------------------


def _refuse(launcher: ModuleType, monkeypatch: pytest.MonkeyPatch, refused: Path) -> None:
    """Make renaming one folder fail, as Windows does for a folder in use."""
    real = os.rename

    def refusing(source: Any, target: Any, *args: Any, **kwargs: Any) -> None:
        if Path(source) == refused:
            raise PermissionError(13, "in use", str(source))
        real(source, target, *args, **kwargs)

    monkeypatch.setattr(os, "rename", refusing)


def _pending(home: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(
        (home / "launcher" / "remove-pending").read_text(encoding="utf-8")
    )
    return data


def test_a_path_in_use_does_not_stop_the_rest(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    held = isolated_home / "toolchains" / "0.23.1"
    _refuse(launcher, monkeypatch, held)
    code, _, err = run_cli("uninstall", "--yes")
    assert code == 0, err
    assert held.exists()
    assert not (held / launcher.COMPLETE_MARKER).exists()
    assert not (isolated_home / "toolchains" / "0.23.0").exists()
    assert not (isolated_home / "downloads").exists()
    assert not (isolated_home / "python").exists()
    assert not (isolated_home / "launcher" / "state.json").exists()
    pending = _pending(isolated_home)
    assert pending["mode"] == "software"
    assert pending["paths"] == [held.as_posix()]
    assert (
        f"Still there because it is in use: {held.as_posix()}. It is removed the "
        "next time s0ma starts." in err
    )
    assert "0.23.1" not in launcher.installed_versions(isolated_home)
    _, out, _ = run_cli("status")
    assert "Removal:      not finished" in out


def test_serve_finishes_the_removal_first(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    held = isolated_home / "toolchains" / "0.23.1"
    with monkeypatch.context() as patch:
        _refuse(launcher, patch, held)
        run_cli("uninstall", "--yes")
    assert _pending(isolated_home)["paths"] == [held.as_posix()]
    newer = _write(isolated_home / "toolchains" / "0.30.0" / "bin" / "s0ma-mcp")
    monkeypatch.setattr(launcher, "_serve_without_toolchain", lambda _r: 0)
    monkeypatch.setattr(launcher, "maybe_start_background_update", lambda _r: None)
    monkeypatch.setattr(launcher, "hand_off", lambda *_a, **_k: 0)
    code, _, _ = run_cli("serve")
    assert code == 0
    assert not held.exists()
    assert newer.exists()
    assert not (isolated_home / "launcher" / "remove-pending").exists()
    assert (isolated_home / "license").exists()


def test_install_finishes_the_removal_first_and_a_new_key_survives(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    held = isolated_home / "python" / PY
    with monkeypatch.context() as patch:
        _refuse(launcher, patch, held)
        code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert _pending(isolated_home) == {
        "schema": "s0ma-launch-remove-pending@1",
        "mode": "all",
        "paths": [held.as_posix()],
    }
    assert not (isolated_home / "license").exists()
    assert not feedback_home.exists()
    # A key saved after the removal is not on its list, so it stays.
    _write(isolated_home / "license", FAKE_LICENSE_KEY)
    seen: list[bool] = []

    def fake_install(home: Path, **_kwargs: Any) -> str:
        seen.append((home / "launcher" / "remove-pending").exists())
        return "0.23.1"

    monkeypatch.setattr(launcher, "install_version", fake_install)
    code, _, err = run_cli("install")
    assert code == 0, err
    assert seen == [False]
    assert not held.exists()
    assert (isolated_home / "license").read_text(encoding="utf-8") == FAKE_LICENSE_KEY


def test_finishing_keeps_the_file_while_a_path_still_refuses(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    held = isolated_home / "python" / PY
    _refuse(launcher, monkeypatch, held)
    run_cli("uninstall", "--yes")
    assert launcher.finish_pending_removal() is False
    assert held.exists()
    assert _pending(isolated_home)["paths"] == [held.as_posix()]


def test_finishing_never_deletes_a_path_s0ma_does_not_name(
    launcher: ModuleType,
    tmp_path: Path,
    isolated_home: Path,
) -> None:
    precious = _write(tmp_path / "precious" / "file.txt", "mine")
    mine = _write(isolated_home / "my-notes.txt", "mine")
    _write(
        isolated_home / "launcher" / "remove-pending",
        json.dumps(
            {
                "schema": "s0ma-launch-remove-pending@1",
                "mode": "all",
                "paths": [
                    precious.as_posix(),
                    precious.parent.as_posix(),
                    mine.as_posix(),
                    isolated_home.as_posix(),
                ],
            }
        ),
    )
    launcher.finish_pending_removal()
    assert precious.exists()
    assert mine.exists()
    assert isolated_home.exists()


def test_session_hint_and_status_leave_a_pending_removal_alone(
    launcher: ModuleType, run_cli: Any, isolated_home: Path
) -> None:
    held = _write(isolated_home / "downloads" / "a.whl")
    pending = _write(
        isolated_home / "launcher" / "remove-pending",
        json.dumps(
            {
                "schema": "s0ma-launch-remove-pending@1",
                "mode": "software",
                "paths": [held.parent.as_posix()],
            }
        ),
    )
    run_cli("session-hint")
    _, out, _ = run_cli("status", "--json")
    assert json.loads(out)["removal_pending"] is True
    assert held.exists()
    assert pending.exists()


# ---------------------------------------------------------------------------
# One list, and the feedback names held to s0ma's own
# ---------------------------------------------------------------------------


def test_the_feedback_names_are_the_ones_s0ma_uses(launcher: ModuleType) -> None:
    state = importlib.import_module("s0ma_dsl.feedback.state")
    tokens = importlib.import_module("s0ma_dsl.feedback.tokens")
    drafts = importlib.import_module("s0ma_dsl.feedback.drafts")
    assert state.STATE_DIR_NAME == launcher.DEFAULT_HOME_DIRNAME
    assert tokens.TOKEN_FILENAME == launcher.FEEDBACK_TOKEN_FILENAME
    assert state.INSTALLATION_ID_FILENAME == launcher.FEEDBACK_INSTALLATION_ID_FILENAME
    assert drafts.DRAFTS_DIRNAME == launcher.FEEDBACK_DRAFTS_DIRNAME
    assert drafts.RECEIPTS_FILENAME == launcher.FEEDBACK_RECEIPTS_FILENAME
    assert launcher.FEEDBACK_DRAFT_PATTERN.match(drafts.new_draft_id() + ".json")
    named = {
        item.parts
        for item in launcher.REMOVABLE
        if item.place == launcher.PLACE_FEEDBACK and item.parts
    }
    assert named == {
        (tokens.TOKEN_FILENAME,),
        (state.INSTALLATION_ID_FILENAME,),
        (drafts.DRAFTS_DIRNAME,),
        (drafts.RECEIPTS_FILENAME,),
    }


def test_every_removable_path_is_named_once(launcher: ModuleType) -> None:
    keys = [(item.place, item.parts) for item in launcher.REMOVABLE]
    assert len(keys) == len(set(keys))


def test_the_telemetry_log_is_never_in_the_list(launcher: ModuleType) -> None:
    """The tool-call log is outside s0ma's folders, and has its own rules below."""
    assert all(item.place != launcher.PLACE_USER for item in launcher.REMOVABLE)
    assert all(item.parts != launcher.TELEMETRY_PARTS for item in launcher.REMOVABLE)


# ---------------------------------------------------------------------------
# The tool-call log: only with --all --yes, and only the one plain file
# ---------------------------------------------------------------------------
#
# Every test here deletes, or tries to delete, in the person's home folder, so
# each one checks first, again, that every home the launcher reads is inside
# its own folder.


def _homes_are_scratch(tmp_path: Path) -> None:
    """Fail, before anything is removed, unless every home the launcher reads is in *tmp_path*."""
    for name in ("HOME", "USERPROFILE", "S0MA_HOME"):
        value = os.environ.get(name, "")
        if not value or not _inside(Path(value), tmp_path):
            pytest.fail(f"{name} is {value or 'not set'}, outside the test folder")
    if not _inside(Path.home(), tmp_path):
        pytest.fail(f"Path.home() is {Path.home()}, outside the test folder")


def _log(person: Path) -> Path:
    return person / ".cache" / "s0ma-mcp" / "telemetry.jsonl"


def _link_or_skip(link: Path, target: Path) -> None:
    try:
        os.symlink(target, link, target_is_directory=target.is_dir())
    except (OSError, NotImplementedError):
        pytest.skip("this machine cannot make symbolic links")


def test_the_log_is_where_s0ma_mcp_writes_it(
    launcher: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    person: Path,
) -> None:
    _homes_are_scratch(tmp_path)
    monkeypatch.delenv("S0MA_MCP_TELEMETRY_SINK", raising=False)
    mcp = importlib.import_module("s0ma_mcp")
    assert mcp._telemetry_sink_path() == _log(person)
    assert person.joinpath(*launcher.TELEMETRY_PARTS) == _log(person)
    assert launcher.telemetry_log(launcher.remove_places()).path == _log(person)


def test_on_windows_the_log_is_looked_for_under_userprofile(
    launcher: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    person: Path,
) -> None:
    _homes_are_scratch(tmp_path)
    elsewhere = tmp_path / "not-the-profile"
    monkeypatch.setenv("HOME", str(elsewhere))
    monkeypatch.setattr(launcher, "is_windows", lambda: True)
    assert launcher.telemetry_log(launcher.remove_places()).path == _log(person)


def test_check_says_the_log_goes_with_all_and_deletes_nothing(
    launcher: ModuleType,
    run_cli: Any,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    _homes_are_scratch(tmp_path)
    populate(launcher, isolated_home, feedback_home, person)
    before = tree(tmp_path)
    code, out, _ = run_cli("uninstall", "--check", "--format", "json")
    assert code == 0
    report = json.loads(out)
    assert report["telemetry_file"] == _log(person).as_posix()
    assert report["telemetry_file_goes_with_all"] is True
    software = report["software_bytes"]
    code, out, _ = run_cli("uninstall", "--check")
    assert code == 0
    assert f"Tool-call log:  {_log(person).as_posix()} (removed only with --all)" in out
    assert tree(tmp_path) == before
    # The log's size on disk, since text mode writes "\n" as "\r\n" on Windows.
    log_bytes = _log(person).stat().st_size
    _log(person).unlink()
    _, out, _ = run_cli("uninstall", "--check", "--format", "json")
    after = json.loads(out)
    assert after["telemetry_file"] is None
    assert after["telemetry_file_goes_with_all"] is False
    assert after["software_bytes"] == software
    assert after["total_bytes"] == report["total_bytes"] - log_bytes


def test_yes_without_all_leaves_the_log(
    launcher: ModuleType,
    run_cli: Any,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    _homes_are_scratch(tmp_path)
    populate(launcher, isolated_home, feedback_home, person)
    for _ in range(2):  # the second run finds nothing installed
        code, _, err = run_cli("uninstall", "--yes")
        assert code == 0, err
        assert _log(person).read_text(encoding="utf-8") == "{}\n"
    assert f"the tool-call log {_log(person).as_posix()}" in err
    assert "uninstall --all --yes" in err


def test_all_deletes_the_log_and_its_empty_folder_and_nothing_else_in_the_cache(
    launcher: ModuleType,
    run_cli: Any,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    _homes_are_scratch(tmp_path)
    populate(launcher, isolated_home, feedback_home, person)
    theirs = _write(person / ".cache" / "another-tool" / "cache.bin", "theirs")
    beside = _write(person / ".cache" / "a-file", "theirs too")
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert not os.path.lexists(_log(person))
    assert not os.path.lexists(_log(person).parent)
    assert (person / ".cache").is_dir()
    assert theirs.read_text(encoding="utf-8") == "theirs"
    assert beside.read_text(encoding="utf-8") == "theirs too"
    assert f"Removed the tool-call log: {_log(person).as_posix()}" in err


def test_the_log_folder_stays_when_anything_else_is_in_it(
    launcher: ModuleType,
    run_cli: Any,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    _homes_are_scratch(tmp_path)
    populate(launcher, isolated_home, feedback_home, person)
    mine = _write(_log(person).parent / "notes.txt", "mine")
    old = _write(_log(person).parent / "telemetry.jsonl.1", "an older log")
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert not os.path.lexists(_log(person))
    assert mine.read_text(encoding="utf-8") == "mine"
    assert old.read_text(encoding="utf-8") == "an older log"


def test_the_log_alone_goes_with_all_when_nothing_else_is_installed(
    launcher: ModuleType,
    run_cli: Any,
    tmp_path: Path,
    isolated_home: Path,
    person: Path,
) -> None:
    _homes_are_scratch(tmp_path)
    _write(_log(person), "{}\n")
    _, out, _ = run_cli("uninstall", "--check", "--format", "json")
    assert json.loads(out)["nothing_to_remove"] is False
    code, _, err = run_cli("uninstall", "--yes")
    assert code == 0, err
    assert _log(person).exists()
    assert err.splitlines() == [
        "s0ma is not installed on this machine, so nothing was deleted.",
        "Run `s0ma-launch uninstall --all --yes` to remove the rest too: the tool-call "
        f"log {_log(person).as_posix()}.",
    ]
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert not os.path.lexists(_log(person).parent)
    assert (person / ".cache").is_dir()
    assert err.splitlines() == [
        "s0ma is not installed on this machine.",
        f"Removed the tool-call log: {_log(person).as_posix()}",
    ]
    assert list(isolated_home.iterdir()) == [], "nothing was written into s0ma's folder"


@pytest.mark.parametrize("refusal", ["not-ours", "too-wide", "busy"])
def test_a_refused_removal_leaves_the_log(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
    refusal: str,
) -> None:
    _homes_are_scratch(tmp_path)
    populate(launcher, isolated_home, feedback_home, person)
    if refusal == "not-ours":
        project = tmp_path / "project-z"
        _write(project / "launcher" / "state.json", "{}")
        monkeypatch.setenv("S0MA_HOME", str(project))
    elif refusal == "too-wide":
        monkeypatch.setenv("S0MA_HOME", str(person))
    else:
        monkeypatch.setattr(launcher, "take_file_lock", lambda *_a, **_k: False)
    _homes_are_scratch(tmp_path)
    _, out, _ = run_cli("uninstall", "--check", "--format", "json")
    assert json.loads(out)["telemetry_file_goes_with_all"] is (refusal == "busy")
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == (0 if refusal == "busy" else launcher.EXIT_USAGE), err
    assert _log(person).read_text(encoding="utf-8") == "{}\n"
    assert "tool-call log" not in err


@pytest.mark.parametrize("where", ["cache", "folder", "file"])
def test_a_link_on_the_way_to_the_log_is_named_and_nothing_there_is_deleted(
    launcher: ModuleType,
    run_cli: Any,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
    where: str,
) -> None:
    _homes_are_scratch(tmp_path)
    populate(launcher, isolated_home, feedback_home, person)
    cache = person / ".cache"
    shutil.rmtree(cache)
    victim = tmp_path / "victim"
    if where == "cache":
        _write(victim / "s0ma-mcp" / "telemetry.jsonl", "not s0ma's to delete")
        link = cache
        _link_or_skip(link, victim)
    elif where == "folder":
        _write(victim / "telemetry.jsonl", "not s0ma's to delete")
        cache.mkdir()
        link = cache / "s0ma-mcp"
        _link_or_skip(link, victim)
    else:
        target = _write(victim / "precious.txt", "not s0ma's to delete")
        (cache / "s0ma-mcp").mkdir(parents=True)
        link = _log(person)
        _link_or_skip(link, target)
    before = tree(victim)
    _, out, _ = run_cli("uninstall", "--check", "--format", "json")
    report = json.loads(out)
    assert report["telemetry_file"] == _log(person).as_posix()
    assert report["telemetry_file_goes_with_all"] is False
    log = _log(person).as_posix()
    named = "it" if where == "file" else link.as_posix()
    _, out, _ = run_cli("uninstall", "--check")
    assert f"Tool-call log:  left alone, because {named} is a link: {log}" in out
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert tree(victim) == before
    assert os.path.islink(link)
    assert os.path.lexists(_log(person))
    assert f"The tool-call log was left alone, because {named} is a link: {log}" in err
    assert "Removed the tool-call log" not in err


def test_a_linked_cache_folder_with_no_log_behind_it_is_not_named(
    launcher: ModuleType,
    run_cli: Any,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    _homes_are_scratch(tmp_path)
    populate(launcher, isolated_home, feedback_home, person)
    shutil.rmtree(person / ".cache")
    victim = tmp_path / "victim"
    _write(victim / "another-tool" / "cache.bin", "theirs")
    _link_or_skip(person / ".cache", victim)
    before = tree(victim)
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert tree(victim) == before
    assert os.path.islink(person / ".cache")
    assert ".cache" not in err


def test_a_log_that_is_not_a_plain_file_is_named_and_left(
    launcher: ModuleType,
    run_cli: Any,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    _homes_are_scratch(tmp_path)
    populate(launcher, isolated_home, feedback_home, person)
    _log(person).unlink()
    inside = _write(_log(person) / "something.txt", "not a log")
    _, out, _ = run_cli("uninstall", "--check", "--format", "json")
    assert json.loads(out)["telemetry_file_goes_with_all"] is False
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert inside.read_text(encoding="utf-8") == "not a log"
    assert f"Left alone, because it is not a plain file: {_log(person).as_posix()}" in err


def test_a_log_that_will_not_go_is_named_and_never_put_on_the_pending_list(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    _homes_are_scratch(tmp_path)
    populate(launcher, isolated_home, feedback_home, person)
    held = isolated_home / "toolchains" / "0.23.1"
    log = _log(person)
    real_unlink = os.unlink

    def refusing(path: Any, *args: Any, **kwargs: Any) -> None:
        # By its name alone: inside a folder opened as a handle, that is all
        # the launcher passes.
        if Path(path).name == log.name:
            raise PermissionError(13, "in use", str(path))
        real_unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        _refuse(launcher, patch, held)
        patch.setattr(os, "unlink", refusing)
        code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert log.read_text(encoding="utf-8") == "{}\n"
    assert f"Still there, because it could not be removed: {log.as_posix()}" in err
    pending = _pending(isolated_home)
    assert pending["paths"] == [held.as_posix()]
    assert launcher.finish_pending_removal() is True
    assert log.read_text(encoding="utf-8") == "{}\n"


#: The two ways the log is deleted: through handles on its folders, as every
#: system but Windows does, and by comparing its folders before and after the
#: check, as Windows does. Both run on any machine that can open a folder as a
#: handle; a machine that cannot runs the second only.
LOG_WAYS = ("handle", "identity")


def _log_way(launcher: ModuleType, monkeypatch: pytest.MonkeyPatch, way: str) -> None:
    if way == "handle":
        if not launcher._DELETES_BY_FOLDER_HANDLE:
            pytest.skip("this system cannot delete inside a folder opened as a handle")
    else:
        monkeypatch.setattr(launcher, "_deletes_by_folder_handle", lambda: False)


def _named(path: Any, name: str) -> bool:
    """Whether *path*, as a launcher call passes it, ends in *name*."""
    return isinstance(path, (str, os.PathLike)) and Path(path).name == name


@pytest.mark.parametrize("way", LOG_WAYS)
def test_each_way_deletes_the_log_and_its_empty_folder_and_nothing_else(
    launcher: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    person: Path,
    way: str,
) -> None:
    _homes_are_scratch(tmp_path)
    _log_way(launcher, monkeypatch, way)
    log = _write(_log(person), "{}\n")
    theirs = _write(person / ".cache" / "another-tool" / "cache.bin", "theirs")
    found, removed = launcher._delete_telemetry_log(launcher.remove_places())
    assert removed is True
    assert found.path == log
    assert not os.path.lexists(log)
    assert not os.path.lexists(log.parent)
    assert theirs.read_text(encoding="utf-8") == "theirs"


@pytest.mark.parametrize("moment", ["after the check", "while the file is checked"])
@pytest.mark.parametrize("swapped", [".cache", "s0ma-mcp"])
@pytest.mark.parametrize("way", LOG_WAYS)
def test_a_folder_swapped_for_a_link_leaves_what_is_behind_the_link_alone(
    launcher: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    person: Path,
    way: str,
    swapped: str,
    moment: str,
) -> None:
    """A folder on the way to the log becomes a link once the log was checked.

    Through handles, a swap after the folders were opened changes nothing:
    the log in the folder that was opened goes, and the file behind the link
    stays. A swap before that, and any swap on Windows, deletes nothing.
    """
    _homes_are_scratch(tmp_path)
    _log_way(launcher, monkeypatch, way)
    _link_or_skip(tmp_path / "link-probe", _write(tmp_path / "link-probe-target"))
    log = _write(_log(person), "s0ma's log\n")
    folder = person / ".cache" if swapped == ".cache" else log.parent
    inside = log.relative_to(folder)
    victim = tmp_path / "victim"
    _write(victim / inside, "not s0ma's to delete")
    _write(victim / "keep.txt", "theirs")
    before = tree(victim)
    moved = folder.with_name(folder.name + ".moved")
    swaps: list[Path] = []

    def swap() -> None:
        if not swaps:
            swaps.append(folder)
            os.rename(folder, moved)
            os.symlink(victim, folder, target_is_directory=True)

    places = launcher.remove_places()
    with monkeypatch.context() as patch:
        if moment == "after the check":
            real_look = launcher.telemetry_log

            def look_then_swap(where: Any) -> Any:
                found = real_look(where)
                swap()
                return found

            patch.setattr(launcher, "telemetry_log", look_then_swap)
        else:
            real_stat = os.stat

            def swap_then_stat(path: Any, *args: Any, **kwargs: Any) -> Any:
                if _named(path, log.name):
                    swap()
                return real_stat(path, *args, **kwargs)

            patch.setattr(os, "stat", swap_then_stat)
        found, removed = launcher._delete_telemetry_log(places)
    assert swaps, "the folder was never swapped"
    assert tree(victim) == before
    assert os.path.islink(folder)
    through_handles = way == "handle" and moment == "while the file is checked"
    assert removed is through_handles
    assert (moved / inside).exists() is not through_handles
    lines = launcher._telemetry_outcome_lines(found, removed=removed)
    if through_handles:
        assert lines == [f"Removed the tool-call log: {log.as_posix()}"]
    else:
        assert lines == [
            f"The tool-call log was left alone, because {folder.as_posix()} is a link: "
            f"{log.as_posix()}"
        ]


@pytest.mark.parametrize("way", LOG_WAYS)
def test_off_windows_a_log_that_will_not_go_keeps_its_mode(
    launcher: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    person: Path,
    way: str,
) -> None:
    _homes_are_scratch(tmp_path)
    _log_way(launcher, monkeypatch, way)
    monkeypatch.setattr(launcher, "is_windows", lambda: False)
    log = _write(_log(person), "{}\n")
    os.chmod(log, 0o444)
    mode = stat.S_IMODE(os.lstat(log).st_mode)
    real_unlink = os.unlink
    changed: list[str] = []

    def refusing(path: Any, *args: Any, **kwargs: Any) -> None:
        if _named(path, log.name):
            raise PermissionError(13, "refused", str(path))
        real_unlink(path, *args, **kwargs)

    def recording_chmod(path: Any, *args: Any, **kwargs: Any) -> None:
        changed.append(str(path))

    with monkeypatch.context() as patch:
        patch.setattr(os, "unlink", refusing)
        patch.setattr(os, "chmod", recording_chmod)
        found, removed = launcher._delete_telemetry_log(launcher.remove_places())
    assert removed is False
    assert changed == []
    assert stat.S_IMODE(os.lstat(log).st_mode) == mode
    assert launcher._telemetry_outcome_lines(found, removed=removed) == [
        f"Still there, because it could not be removed: {log.as_posix()}"
    ]
    os.chmod(log, 0o644)


def test_on_windows_a_read_only_log_is_made_writable_and_goes(
    launcher: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    person: Path,
) -> None:
    _homes_are_scratch(tmp_path)
    monkeypatch.setattr(launcher, "_deletes_by_folder_handle", lambda: False)
    monkeypatch.setattr(launcher, "is_windows", lambda: True)
    log = _write(_log(person), "{}\n")
    os.chmod(log, 0o444)
    real_unlink = os.unlink
    modes: list[int] = []

    def read_only_once(path: Any, *args: Any, **kwargs: Any) -> None:
        if _named(path, log.name):
            modes.append(stat.S_IMODE(os.lstat(path).st_mode))
            if len(modes) == 1:
                raise PermissionError(13, "read-only", str(path))
        real_unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "unlink", read_only_once)
        _, removed = launcher._delete_telemetry_log(launcher.remove_places())
    assert removed is True
    assert not os.path.lexists(log)
    assert len(modes) == 2
    assert modes[1] & stat.S_IWRITE


@pytest.mark.parametrize("moment", ["while it is checked", "while it is deleted"])
@pytest.mark.parametrize("way", LOG_WAYS)
def test_a_log_another_run_took_counts_as_removed(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
    way: str,
    moment: str,
) -> None:
    _homes_are_scratch(tmp_path)
    _log_way(launcher, monkeypatch, way)
    populate(launcher, isolated_home, feedback_home, person)
    log = _log(person)
    real_unlink = os.unlink
    real_stat = os.stat

    def taken_while_checked(path: Any, *args: Any, **kwargs: Any) -> Any:
        if _named(path, log.name) and os.path.lexists(log):
            real_unlink(log)  # the other run
        return real_stat(path, *args, **kwargs)

    def taken_while_deleted(path: Any, *args: Any, **kwargs: Any) -> None:
        if _named(path, log.name):
            real_unlink(log)  # the other run
            raise FileNotFoundError(2, "No such file or directory", str(path))
        real_unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        if moment == "while it is checked":
            patch.setattr(os, "stat", taken_while_checked)
        else:
            patch.setattr(os, "unlink", taken_while_deleted)
        code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert not os.path.lexists(log)
    assert f"Removed the tool-call log: {log.as_posix()}" in err
    assert "Still there" not in err


@pytest.mark.parametrize("value", ["", "relative/home"])
@pytest.mark.parametrize("variable", ["HOME", "USERPROFILE"])
def test_a_home_folder_that_is_not_a_full_path_is_never_searched_for_the_log(
    launcher: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
    person: Path,
    variable: str,
    value: str,
) -> None:
    """Only the launcher's reading of the variable is empty or relative.

    The process keeps its home folder inside the test's folder, and a
    relative one is read from the test's working folder, so every path here
    stays inside the test's folder.
    """
    _homes_are_scratch(tmp_path)
    monkeypatch.setattr(launcher, "is_windows", lambda: variable == "USERPROFILE")
    env = {
        "HOME": str(person),
        "USERPROFILE": str(person),
        "S0MA_HOME": str(isolated_home),
        variable: value,
    }
    places = launcher.remove_places(env)
    assert places.user_is_full_path is False
    assert _inside(places.user, tmp_path)
    log = _write(places.user.joinpath(*launcher.TELEMETRY_PARTS), "{}\n")
    found = launcher.telemetry_log(places)
    assert (found.there, found.goes, found.link) == (False, False, None)
    report = launcher.remove_report(places)
    assert report["telemetry_file"] is None
    assert report["telemetry_file_goes_with_all"] is False
    lines = launcher.remove_check_lines(report, places)
    assert not any("tool-call log" in line.lower() for line in lines)
    found, removed = launcher._delete_telemetry_log(places)
    assert removed is False
    assert launcher._telemetry_outcome_lines(found, removed=removed) == []
    assert log.read_text(encoding="utf-8") == "{}\n"


def test_a_full_home_path_is_searched_for_the_log(
    launcher: ModuleType, tmp_path: Path, isolated_home: Path, person: Path
) -> None:
    _homes_are_scratch(tmp_path)
    _write(_log(person), "{}\n")
    places = launcher.remove_places(
        {"HOME": str(person), "USERPROFILE": str(person), "S0MA_HOME": str(isolated_home)}
    )
    assert places.user_is_full_path is True
    assert launcher.telemetry_log(places).goes is True


# ---------------------------------------------------------------------------
# A pending removal never deletes what s0ma has written since
# ---------------------------------------------------------------------------


def _write_pending_list(home: Path, mode: str, *paths: Path) -> Path:
    return _write(
        home / "launcher" / "remove-pending",
        json.dumps(
            {
                "schema": "s0ma-launch-remove-pending@1",
                "mode": mode,
                "paths": [path.as_posix() for path in paths],
            }
        ),
    )


def _serve_quietly(launcher: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(launcher, "_serve_without_toolchain", lambda _r: 0)
    monkeypatch.setattr(launcher, "maybe_start_background_update", lambda _r: None)
    monkeypatch.setattr(launcher, "hand_off", lambda *_a, **_k: 0)


def test_a_successful_install_drops_the_pending_list(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    keyed: FakeControlPlane,
    isolated_home: Path,
) -> None:
    monkeypatch.delenv("S0MA_LAUNCH_OFFLINE_INSTALL", raising=False)
    python = _write(isolated_home / "python" / PY / "bin" / "python3", "p")
    version = isolated_home / "toolchains" / "0.23.1"
    _write(version / "bin" / "s0ma-mcp")
    # Kept whole here, so the install's own sweep of half-built folders leaves
    # it, and only the pending list could reach it.
    _write(version / launcher.COMPLETE_MARKER, "0.23.1")
    _write_pending_list(isolated_home, "software", python.parents[1], version)
    with monkeypatch.context() as patch:
        # The finish at the start of install cannot delete anything.
        patch.setattr(launcher, "_delete_target", lambda path, **_kwargs: path)
        code, _, err = run_cli("install")
    assert code == 0, err
    assert "s0ma 0.18.0 is installed." in err
    assert not (isolated_home / "launcher" / "remove-pending").exists()
    _serve_quietly(launcher, monkeypatch)
    run_cli("serve")
    assert python.exists()
    assert version.exists()
    assert (isolated_home / "toolchains" / "0.18.0" / ".complete").exists()


def test_a_key_saved_after_a_pending_removal_stays(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    held = isolated_home / "python" / PY
    key = isolated_home / "license"
    real = launcher._delete_target

    def refusing(path: Path, **kwargs: Any) -> Path | None:
        return path if path in (held, key) else real(path, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(launcher, "_delete_target", refusing)
        code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert _pending(isolated_home)["paths"] == [held.as_posix(), key.as_posix()]

    monkeypatch.setattr(launcher, "_stdin_is_a_terminal", lambda: True)
    monkeypatch.setattr(launcher, "_ask_for_key", lambda _prompt: "s0ma_test_new_key_abcd")
    monkeypatch.setattr(launcher, "check_key", lambda *_a, **_k: {"ok": True})
    code, _, err = run_cli("activate")
    assert code == 0, err
    assert _pending(isolated_home)["paths"] == [held.as_posix()]

    _serve_quietly(launcher, monkeypatch)
    run_cli("serve")
    assert not held.exists()
    assert not (isolated_home / "launcher" / "remove-pending").exists()
    run_cli("uninstall", "--yes")
    assert key.read_text(encoding="utf-8").strip() == "s0ma_test_new_key_abcd"


def test_settings_saved_after_a_pending_removal_stay(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
) -> None:
    config = isolated_home / "launcher" / "config.json"
    _write(config, "{}")
    _write_pending_list(isolated_home, "all", config)
    code, _, err = run_cli("set", "update", "notify")
    assert code == 0, err
    assert not (isolated_home / "launcher" / "remove-pending").exists()
    _serve_quietly(launcher, monkeypatch)
    run_cli("serve")
    run_cli("uninstall", "--yes")
    assert json.loads(config.read_text(encoding="utf-8"))["update"] == "notify"


def test_a_software_removal_never_deletes_what_an_earlier_all_listed(
    launcher: ModuleType,
    run_cli: Any,
    isolated_home: Path,
) -> None:
    key = _write(isolated_home / "license", FAKE_LICENSE_KEY)
    downloads = _write(isolated_home / "downloads" / "a.whl")
    _write_pending_list(isolated_home, "all", key, downloads)
    code, _, err = run_cli("uninstall", "--yes")
    assert code == 0, err
    assert key.exists()
    assert not downloads.exists()
    assert "Still there" not in err
    assert _pending(isolated_home) == {
        "schema": "s0ma-launch-remove-pending@1",
        "mode": "all",
        "paths": [key.as_posix()],
    }


def test_a_state_write_takes_its_path_off_the_list(
    launcher: ModuleType, isolated_home: Path
) -> None:
    state = isolated_home / "launcher" / "state.json"
    downloads = isolated_home / "downloads"
    _write_pending_list(isolated_home, "software", state, downloads)
    launcher.save_state(isolated_home, launcher.default_state())
    assert _pending(isolated_home)["paths"] == [downloads.as_posix()]


# ---------------------------------------------------------------------------
# Read-only files, and links that are never changed
# ---------------------------------------------------------------------------


def test_a_read_only_file_goes_on_the_retry(
    launcher: ModuleType, monkeypatch: pytest.MonkeyPatch, isolated_home: Path
) -> None:
    folder = isolated_home / "downloads"
    stubborn = _write(folder / "read-only.whl")
    os.chmod(stubborn, 0o444)
    real_unlink = os.unlink
    refused: list[str] = []

    def unlink_once(path: Any, *args: Any, **kwargs: Any) -> None:
        if Path(path).name == "read-only.whl" and not refused:
            refused.append(str(path))
            raise PermissionError(13, "read-only", str(path))
        real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink_once)
    assert launcher._delete_target(folder) is None
    assert refused
    assert not folder.exists()
    assert not (isolated_home / "downloads.removing").exists()


def test_a_single_read_only_file_goes_on_the_retry(
    launcher: ModuleType, monkeypatch: pytest.MonkeyPatch, isolated_home: Path
) -> None:
    key = _write(isolated_home / "license", FAKE_LICENSE_KEY)
    os.chmod(key, 0o444)
    real_unlink = os.unlink
    calls: list[str] = []

    def unlink_once(path: Any, *args: Any, **kwargs: Any) -> None:
        calls.append(str(path))
        if len(calls) == 1:
            raise PermissionError(13, "read-only", str(path))
        real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink_once)
    assert launcher._delete_target(key) is None
    assert len(calls) == 2


def test_a_link_is_never_chmodded(
    launcher: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
) -> None:
    target = _write(tmp_path / "outside" / "target.txt", "theirs")
    os.chmod(target, 0o444)
    before = os.stat(target).st_mode
    link = isolated_home / "downloads" / "link.whl"
    link.parent.mkdir(parents=True)
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        pytest.skip("this machine cannot make symbolic links")
    real_unlink = os.unlink
    changed: list[str] = []

    def refuse_the_link(path: Any, *args: Any, **kwargs: Any) -> None:
        if Path(path).name == "link.whl":
            raise PermissionError(13, "refused", str(path))
        real_unlink(path, *args, **kwargs)

    def recording_chmod(path: Any, *args: Any, **kwargs: Any) -> None:
        changed.append(str(path))

    monkeypatch.setattr(os, "unlink", refuse_the_link)
    monkeypatch.setattr(os, "chmod", recording_chmod)
    assert launcher._delete_target(link.parent) is not None
    with pytest.raises(PermissionError):
        launcher._retry_writable(real_unlink, str(link), PermissionError(13, "refused"))
    assert changed == []
    monkeypatch.undo()
    assert os.stat(target).st_mode == before
    assert target.read_text(encoding="utf-8") == "theirs"
    os.chmod(target, 0o644)


# ---------------------------------------------------------------------------
# A folder that is not s0ma's is refused
# ---------------------------------------------------------------------------


def _persons_own(folder: Path) -> None:
    """Files a person keeps, in folders whose names s0ma also uses."""
    _write(folder / "downloads" / "holiday.jpg", "photo")
    _write(folder / "downloads" / "s0ma_lang_core-0.1.0-py3-none-any.whl", "theirs")
    _write(folder / "python" / "my-script.py", "print('hi')")
    _write(folder / "toolchains" / "1.0.0" / "notes.txt", "mine")


@pytest.mark.parametrize("where", ("home", "above", "unknown"))
def test_a_folder_that_is_not_s0mas_is_refused(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    person: Path,
    where: str,
) -> None:
    chosen = {"home": person, "above": tmp_path, "unknown": tmp_path / "somewhere"}[where]
    _persons_own(chosen)
    monkeypatch.setenv("S0MA_HOME", str(chosen))
    before = tree(tmp_path)
    for args in (["--yes"], ["--all", "--yes"]):
        code, _, err = run_cli("uninstall", *args)
        assert code == launcher.EXIT_USAGE
        assert err.strip().startswith("Nothing was deleted, because ")
        assert tree(tmp_path) == before
    code, out, _ = run_cli("uninstall", "--check", "--format", "json")
    assert code == 0
    assert json.loads(out)["refused"].startswith("Nothing was deleted, because ")
    if where == "unknown":
        assert err.strip() == (
            f"Nothing was deleted, because nothing in {chosen.as_posix()} was put "
            "there by s0ma-launch."
        )
    else:
        assert err.strip() == (
            f"Nothing was deleted, because s0ma's folder is set to {chosen.as_posix()}, "
            "and that is your home folder, a folder above it, or the top of a disk."
        )
    assert tree(tmp_path) == before


def test_the_top_of_a_disk_is_refused(launcher: ModuleType, person: Path) -> None:
    top = Path(os.path.abspath(os.sep))
    places = launcher.RemovePlaces(home=top, feedback=person / ".s0ma", user=person, custom=True)
    assert launcher.remove_refusal(places) is not None


def test_only_names_s0ma_or_uv_make_go_from_its_three_folders(
    launcher: ModuleType,
    run_cli: Any,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    extras = [
        _write(isolated_home / "toolchains" / "my-env" / "x.txt"),
        _write(isolated_home / "downloads" / "holiday.jpg"),
        _write(isolated_home / "python" / "my-script.py"),
        _write(isolated_home / "python" / ".cache" / "archive.tar"),
    ]
    _write(isolated_home / "python" / ".lock", "")
    _write(isolated_home / "python" / ".gitignore", "*")
    _write(isolated_home / "python" / ".temp" / "t", "")
    _write(isolated_home / "downloads" / "s0ma_lang_dsl-0.23.1-py3-none-any.whl.k2j_x9.part")
    code, out, _ = run_cli("uninstall", "--check", "--format", "json")
    report = json.loads(out)
    for path in extras:
        top = path if path.parent.name in ("downloads", "python") else path.parent
        assert top.as_posix() in report["unknown"]
    code, _, err = run_cli("uninstall", "--yes")
    assert code == 0, err
    for path in extras:
        assert path.exists(), path
    assert sorted(p.name for p in (isolated_home / "python").iterdir()) == [
        ".cache",
        "my-script.py",
    ]
    assert [p.name for p in (isolated_home / "downloads").iterdir()] == ["holiday.jpg"]
    assert [p.name for p in (isolated_home / "toolchains").iterdir()] == ["my-env"]
    assert (
        "Left alone, because s0ma did not put it there: "
        f"{(isolated_home / 'downloads' / 'holiday.jpg').as_posix()}" in err
    )


def test_names_match_with_exact_case(
    launcher: ModuleType, run_cli: Any, one_folder: Path
) -> None:
    _write(one_folder / "launcher" / "state.json", LAUNCHER_STATE)
    theirs = _write(one_folder / "Downloads" / "s0ma_lang_core-0.23.1-py3-none-any.whl")
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert theirs.exists()
    assert [p.name for p in one_folder.iterdir()] == ["Downloads"]


# ---------------------------------------------------------------------------
# A hand-edited pending file cannot widen a removal
# ---------------------------------------------------------------------------


def test_pending_entries_that_climb_or_wander_are_ignored(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
) -> None:
    populate_marker = _write(isolated_home / "launcher" / "state.json", LAUNCHER_STATE)
    version = _write(isolated_home / "toolchains" / "0.23.1" / "bin" / "s0ma-mcp")
    outside = _write(tmp_path / "outside" / "0.23.1" / "keep.txt")
    home = isolated_home.as_posix()
    _write(
        isolated_home / "launcher" / "remove-pending",
        json.dumps(
            {
                "schema": "s0ma-launch-remove-pending@1",
                "mode": "all",
                "paths": [
                    home + "/toolchains/..",
                    home + "/toolchains/.",
                    home + "/toolchains/../toolchains",
                    home + "/toolchains/./0.23.1",
                    "toolchains/0.23.1",
                    outside.parent.as_posix(),
                    home + "/toolchains/0.23.1/..",
                ],
            }
        ),
    )
    asked: list[str] = []
    real = launcher._delete_target

    def recording(path: Path, **kwargs: Any) -> Path | None:
        asked.append(os.path.realpath(path))
        return real(path, **kwargs)

    monkeypatch.setattr(launcher, "_delete_target", recording)
    launcher.finish_pending_removal()
    assert asked == []
    assert version.exists()
    assert outside.exists()
    assert populate_marker.exists()


# ---------------------------------------------------------------------------
# Junctions, folders in use, and the launcher's own Python
# ---------------------------------------------------------------------------


def test_a_reparse_point_is_a_link_without_isjunction(
    launcher: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The Python 3.11 view of a Windows junction: no ``isjunction``, only attributes."""
    folder = tmp_path / "junction"
    folder.mkdir()
    real_lstat = os.lstat

    def junction_lstat(path: Any, *args: Any, **kwargs: Any) -> Any:
        if Path(path) == folder:
            return types.SimpleNamespace(
                st_mode=stat.S_IFDIR | 0o755, st_file_attributes=0x400, st_size=0
            )
        return real_lstat(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.delattr(os.path, "isjunction", raising=False)
        patch.setattr(launcher, "is_windows", lambda: True)
        patch.setattr(os, "lstat", junction_lstat)
        assert launcher._is_link(folder) is True
        assert launcher.tree_bytes(folder) == 0
        assert launcher._is_real_dir(folder) is False


def test_a_folder_that_will_not_rename_stays_whole(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    held = isolated_home / "python" / PY
    before = tree(held)
    _refuse(launcher, monkeypatch, held)
    code, _, err = run_cli("uninstall", "--yes")
    assert code == 0, err
    assert tree(held) == before
    assert _pending(isolated_home)["paths"] == [held.as_posix()]


def test_the_launchers_own_python_stays_on_windows(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    own = isolated_home / "python" / PY
    before = tree(own)
    monkeypatch.setattr(
        launcher, "_own_interpreter_paths", lambda: [os.path.normcase(os.path.realpath(own / "bin" / "python3"))]
    )
    monkeypatch.setattr(launcher, "_keeps_own_python", lambda: True)
    code, out, _ = run_cli("uninstall", "--check", "--format", "json")
    assert json.loads(out)["launcher_python"] == own.as_posix()
    assert json.loads(out)["launcher_python_removed_later"] is True
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert tree(own) == before
    assert not (isolated_home / "launcher" / "remove-pending").exists()
    assert (
        f"Not removed yet, because s0ma-launch itself runs on it: {own.as_posix()}. "
        "It goes once nothing runs on it, at the latest the next time Claude starts "
        "s0ma." in err
    )
    assert "Close Claude" not in err


def test_the_launchers_own_python_goes_last_elsewhere(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    own = isolated_home / "python" / PY
    monkeypatch.setattr(
        launcher, "_own_interpreter_paths", lambda: [os.path.normcase(os.path.realpath(own))]
    )
    monkeypatch.setattr(launcher, "_keeps_own_python", lambda: False)
    order: list[Path] = []
    real = launcher._delete_target

    def recording(path: Path, **kwargs: Any) -> Path | None:
        order.append(path)
        return real(path, **kwargs)

    monkeypatch.setattr(launcher, "_delete_target", recording)
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert order[-1] == own
    assert not own.exists()


# ---------------------------------------------------------------------------
# Feedback files, files written since, and the lock
# ---------------------------------------------------------------------------


def test_a_stuck_feedback_file_is_never_listed(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    stuck = feedback_home / "feedback-token"
    real = launcher._delete_target
    monkeypatch.setattr(
        launcher,
        "_delete_target",
        lambda path, **kwargs: path if path == stuck else real(path, **kwargs),
    )
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert stuck.exists()
    assert not (isolated_home / "launcher" / "remove-pending").exists()
    assert f"Still there, because it could not be removed: {stuck.as_posix()}" in err


@pytest.mark.parametrize("seconds_later", (60, 0))
def test_finishing_keeps_a_listed_file_written_since(
    launcher: ModuleType, isolated_home: Path, seconds_later: int
) -> None:
    key = _write(isolated_home / "license", FAKE_LICENSE_KEY)
    pending = _write_pending_list(isolated_home, "all", key)
    # Later, or the very same moment: either way the file stays.
    when = os.lstat(pending).st_mtime_ns + seconds_later * 1_000_000_000
    os.utime(key, ns=(when, when))
    assert launcher.finish_pending_removal() is True
    assert key.read_text(encoding="utf-8") == FAKE_LICENSE_KEY
    assert not pending.exists()


@pytest.mark.skipif(os.name == "nt", reason="an open file cannot be replaced on Windows")
def test_a_lock_whose_file_was_replaced_is_not_taken(
    launcher: ModuleType, monkeypatch: pytest.MonkeyPatch, isolated_home: Path
) -> None:
    path = isolated_home / "launcher" / "update.lock"
    real = launcher.take_file_lock

    def replacing(fileno: int, **kwargs: Any) -> bool:
        taken = bool(real(fileno, **kwargs))
        was = os.fstat(fileno).st_mtime_ns
        os.unlink(path)
        path.write_text("", encoding="utf-8")
        os.utime(path, ns=(was + 5_000_000_000, was + 5_000_000_000))
        return taken

    monkeypatch.setattr(launcher, "take_file_lock", replacing)
    with launcher.UpdateLock(isolated_home) as taken:
        assert taken is False


def test_a_lock_on_a_disk_that_reports_new_inodes_is_still_taken(
    launcher: ModuleType, monkeypatch: pytest.MonkeyPatch, isolated_home: Path
) -> None:
    """Some network and FUSE disks give a new inode on each look. Same time: taken."""
    path = isolated_home / "launcher" / "update.lock"
    real_stat = os.stat

    def other_inode(target: Any, *args: Any, **kwargs: Any) -> Any:
        found = real_stat(target, *args, **kwargs)
        if Path(target) != path:
            return found
        return types.SimpleNamespace(
            st_dev=found.st_dev, st_ino=found.st_ino + 1, st_mtime_ns=found.st_mtime_ns
        )

    monkeypatch.setattr(os, "stat", other_inode)
    with launcher.UpdateLock(isolated_home) as taken:
        assert taken is True


# ---------------------------------------------------------------------------
# Nothing crashes, and nothing else is touched
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="needs POSIX permissions that bind",
)
def test_check_on_a_folder_it_cannot_read_does_not_fail(
    launcher: ModuleType,
    run_cli: Any,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    _write(isolated_home / "toolchains" / "0.9.0" / "x")
    locked = isolated_home / "toolchains" / "0.9.0"
    folder = isolated_home / "python"
    os.chmod(locked, 0)
    os.chmod(folder, 0)
    try:
        code, out, _ = run_cli("uninstall", "--check", "--format", "json")
        assert code == 0
        assert folder.as_posix() in json.loads(out)["unreadable"]
        code, out, _ = run_cli("uninstall", "--check")
        assert code == 0
        assert f"Not readable:   {folder.as_posix()} (left alone)" in out
        code, _, err = run_cli("uninstall", "--yes")
        assert code == 0
        assert f"Left alone, because it could not be read: {folder.as_posix()}" in err
    finally:
        os.chmod(folder, 0o755)
        for candidate in (locked, locked.with_name("0.9.0.removing")):
            if candidate.exists():
                os.chmod(candidate, 0o755)


def test_a_name_that_cannot_be_printed_does_not_fail(
    launcher: ModuleType, run_cli: Any, isolated_home: Path, feedback_home: Path, person: Path
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    name = _write(isolated_home / "café-日本.txt")
    code, out, _ = run_cli("uninstall", "--check")
    assert code == 0
    assert f"Not s0ma's:     {name.as_posix()} (left alone)" in out


def test_a_name_prints_as_itself_and_never_fails_on_an_ascii_console(
    launcher: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    person: Path,
) -> None:
    home = person / "José" / ".s0ma"
    monkeypatch.setenv("S0MA_HOME", str(home))
    _write(home / "launcher" / "state.json", LAUNCHER_STATE)
    _write(home / "downloads" / "s0ma_lang_core-0.23.1-py3-none-any.whl")
    _write(home / "license", FAKE_LICENSE_KEY)
    for encoding, shown in (("utf-8", "José"), ("ascii", "Jos\\xe9")):
        out = io.TextIOWrapper(io.BytesIO(), encoding=encoding)
        monkeypatch.setattr(sys, "stdout", out)
        assert launcher.main(["uninstall", "--check"]) == 0
        out.flush()
        text = out.buffer.getvalue().decode(encoding)  # type: ignore[attr-defined]
        assert f"s0ma's folder:  {person.as_posix()}/{shown}/.s0ma" in text
    err = io.TextIOWrapper(io.BytesIO(), encoding="ascii")
    monkeypatch.setattr(sys, "stderr", err)
    assert launcher.main(["uninstall", "--yes"]) == 0
    err.flush()
    assert f"Your settings are still in {person.as_posix()}/Jos\\xe9/.s0ma." in err.buffer.getvalue().decode(  # type: ignore[attr-defined]
        "ascii"
    )


def test_a_spoiled_pending_file_is_no_pending_removal(
    launcher: ModuleType, run_cli: Any, isolated_home: Path
) -> None:
    _write(isolated_home / "launcher" / "state.json", LAUNCHER_STATE)
    spoiled = _write(isolated_home / "launcher" / "remove-pending", "not json")
    _, out, _ = run_cli("status", "--json")
    assert json.loads(out)["removal_pending"] is False
    _, out, _ = run_cli("uninstall", "--check", "--format", "json")
    assert json.loads(out)["removal_pending"] is False
    assert launcher.finish_pending_removal() is False
    assert spoiled.exists()
    code, _, err = run_cli("uninstall", "--yes")
    assert code == 0, err
    assert not spoiled.exists()


def test_everything_leaves_a_neighbouring_project_alone_and_opens_no_socket(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    neighbour = tmp_path / "neighbour"
    _write(neighbour / ".s0ma" / "preferences.json", "{}")
    _write(neighbour / "downloads" / "a.whl")
    _write(neighbour / "python" / PY / "x")
    _write(neighbour / "toolchains" / "0.23.1" / "y")
    before = tree(neighbour)

    def no_socket(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("remove opened a socket")

    monkeypatch.setattr(socket, "socket", no_socket)
    monkeypatch.setattr(socket, "create_connection", no_socket)
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert tree(neighbour) == before


# ---------------------------------------------------------------------------
# A folder is s0ma's by what its files hold, not by their names
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "state", ('{"theme": "dark", "installed": []}', "not json at all", "[]")
)
def test_another_programs_launcher_files_do_not_make_a_folder_s0mas(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    state: str,
) -> None:
    project = tmp_path / "project-x"
    _write(project / "launcher" / "config.json", '{"update": "auto"}')
    _write(project / "launcher" / "state.json", state)
    _write(project / "launcher" / "update.lock", "")
    _write(project / "launcher" / "update.log", "log")
    _write(project / "downloads" / "s0ma_lang_core-0.23.1-py3-none-any.whl")
    _write(project / "toolchains" / "1.0.0" / ".complete")
    monkeypatch.setenv("S0MA_HOME", str(project))
    before = tree(project)
    for args in (["--yes"], ["--all", "--yes"]):
        code, _, err = run_cli("uninstall", *args)
        assert code == launcher.EXIT_USAGE
        assert err.strip() == (
            f"Nothing was deleted, because nothing in {project.as_posix()} was put "
            "there by s0ma-launch."
        )
    assert tree(project) == before


def test_software_then_all_in_a_custom_folder(
    launcher: ModuleType,
    run_cli: Any,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    code, _, err = run_cli("uninstall", "--yes")
    assert code == 0, err
    assert not (isolated_home / "launcher" / "state.json").exists()
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert not isolated_home.exists()
    assert not feedback_home.exists()


def test_a_default_folder_that_links_to_a_project_is_refused(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    one_folder: Path,
) -> None:
    project = tmp_path / "project-y"
    _write(project / "launcher" / "config.json", "{}")
    _write(project / "python" / PY / "bin" / "python3")
    try:
        os.symlink(project, one_folder, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this machine cannot make symbolic links")
    before = tree(project)
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == launcher.EXIT_USAGE
    assert "was put there by s0ma-launch" in err
    assert tree(project) == before
    assert one_folder.is_symlink()


def test_finishing_never_deletes_the_python_the_launcher_runs_on(
    launcher: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
) -> None:
    own = isolated_home / "python" / PY
    _write(own / "bin" / "python3")
    pending = _write_pending_list(isolated_home, "software", own)
    monkeypatch.setattr(
        launcher,
        "_own_interpreter_paths",
        lambda: [os.path.normcase(os.path.realpath(own / "bin" / "python3"))],
    )
    assert launcher.finish_pending_removal() is True
    assert (own / "bin" / "python3").exists()
    assert not pending.exists()


# ---------------------------------------------------------------------------
# No line names a key: a saved key is one of "your settings"
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "settings", "feedback", "closing"),
    (
        (True, True, False, "To remove the software and keep your settings"),
        (False, True, False, "To remove the software and keep your settings"),
        (True, False, False, "To remove the software and keep your settings"),
        (False, False, False, "To remove the software"),
        (False, True, True, "To remove the software and keep your settings and feedback files"),
        (True, True, True, "To remove the software and keep your settings and feedback files"),
        (False, False, True, "To remove the software and keep your feedback files"),
    ),
)
def test_the_closing_line_names_only_what_is_kept(
    launcher: ModuleType,
    run_cli: Any,
    isolated_home: Path,
    feedback_home: Path,
    key: bool,
    settings: bool,
    feedback: bool,
    closing: str,
) -> None:
    _write(isolated_home / "launcher" / "state.json", LAUNCHER_STATE)
    _write(isolated_home / "downloads" / "s0ma_lang_core-0.23.1-py3-none-any.whl", "w" * 2000)
    if key:
        _write(isolated_home / "license", FAKE_LICENSE_KEY)
    if settings:
        _write(isolated_home / "launcher" / "config.json", "{}")
    if feedback:
        _write(feedback_home / "installation_id", "0" * 32)
    code, out, _ = run_cli("uninstall", "--check")
    assert code == 0
    lines = out.splitlines()
    software = [line for line in lines if line.startswith("To remove the software")]
    assert len(software) == 1
    assert software[0].startswith(closing + " (")
    assert software[0].endswith("): s0ma-launch uninstall --yes")
    assert ("Settings:       saved" in lines) is (key or settings)
    assert "key" not in out.replace(isolated_home.parent.as_posix(), "<tmp>").lower()
    _, out, _ = run_cli("uninstall", "--check", "--format", "json")
    report = json.loads(out)
    assert report["settings_saved"] is (key or settings)
    assert not [name for name in report if "key" in name]


@pytest.mark.parametrize("saved", [True, False])
def test_no_line_names_a_key_whether_or_not_one_is_saved(
    launcher: ModuleType,
    run_cli: Any,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
    saved: bool,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    if not saved:
        (isolated_home / "license").unlink()
    said: list[str] = []
    for args in (
        ["--check"],
        ["--check", "--format", "json"],
        [],
        ["--yes"],
        ["--yes"],
        ["--all", "--yes"],
        ["--all", "--yes"],
        ["--help"],
    ):
        _, out, err = run_cli("uninstall", *args)
        said += [out, err]
    # The test's own folder name is not something uninstall said.
    joined = "\n".join(said).replace(tmp_path.as_posix(), "<tmp>")
    assert "Nothing was deleted." in joined
    assert "Your settings are still in" in joined
    assert "s0ma is not installed on this machine" in joined
    assert "key" not in joined.lower()
    assert "licen" not in joined.lower(), [line for line in joined.splitlines() if "licen" in line.lower()]


# ---------------------------------------------------------------------------
# Windows: the Python the launcher runs on is left for the plugin's commands
# ---------------------------------------------------------------------------
#
# Windows itself cannot run here, so these tests say "on Windows" the way the
# tests above do: ``_keeps_own_python`` is what the launcher asks.

LATER_LINE = (
    "Not removed yet, because s0ma-launch itself runs on it: {path}. It goes once "
    "nothing runs on it, at the latest the next time Claude starts s0ma."
)
LATER_CHECK_LINE = (
    "Removed after the rest, because s0ma-launch itself runs on it: {path}. It goes "
    "once nothing runs on it, at the latest the next time Claude starts s0ma."
)
STAYS_LINE = (
    "Still there, because s0ma-launch itself runs on it: {path}. Close Claude, then "
    "delete that folder."
)


def _runs_on(
    launcher: ModuleType, monkeypatch: pytest.MonkeyPatch, own: Path, *, windows: bool = True
) -> None:
    """The launcher runs on the Python in *own*, on Windows or elsewhere."""
    program = os.path.normcase(os.path.realpath(own / "bin" / "python3"))
    monkeypatch.setattr(launcher, "_own_interpreter_paths", lambda: [program])
    monkeypatch.setattr(launcher, "_keeps_own_python", lambda: windows)


def _trigger(home: Path) -> Path:
    return home / "launcher" / "remove-python"


def _symlink_or_skip(link: Path, target: Path) -> None:
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this machine cannot make symbolic links")


def test_the_trigger_names_the_file_the_windows_commands_look_for(
    launcher: ModuleType,
) -> None:
    assert launcher.REMOVE_PYTHON_FILENAME == "remove-python"
    assert launcher.remove_python_path(Path("h")) == Path("h") / "launcher" / "remove-python"
    entry = next(
        item for item in launcher.REMOVABLE if item.parts == ("launcher", "remove-python")
    )
    assert entry.mode == launcher.REMOVE_SOFTWARE
    assert entry.how == launcher.HOW_LAST
    assert launcher.REMOVE_PYTHON_TEXT.isascii()


@pytest.mark.parametrize("args", (["--yes"], ["--all", "--yes"]), ids=("software", "all"))
def test_on_windows_the_python_it_runs_on_is_left_with_the_file_that_asks_for_it(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
    args: list[str],
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    own = isolated_home / "python" / PY
    _runs_on(launcher, monkeypatch, own)
    code, out, _ = run_cli("uninstall", "--check")
    assert code == 0
    assert LATER_CHECK_LINE.format(path=own.as_posix()) in out.splitlines()
    assert not _trigger(isolated_home).exists(), "--check writes nothing"
    code, _, err = run_cli("uninstall", *args)
    assert code == 0, err
    trigger = _trigger(isolated_home)
    assert trigger.is_file() and not trigger.is_symlink()
    assert trigger.read_text(encoding="utf-8") == launcher.REMOVE_PYTHON_TEXT
    assert (own / "bin" / "python3").exists()
    assert LATER_LINE.format(path=own.as_posix()) in err.splitlines()
    assert "Close Claude" not in err
    if args == ["--all", "--yes"]:
        assert sorted(tree(isolated_home)) == [
            "launcher",
            "launcher/remove-python",
            "python",
            f"python/{PY}",
            f"python/{PY}/bin",
            f"python/{PY}/bin/python3",
        ]


def test_elsewhere_the_python_it_runs_on_goes_and_no_file_is_written(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    own = isolated_home / "python" / PY
    _runs_on(launcher, monkeypatch, own, windows=False)
    code, out, _ = run_cli("uninstall", "--check", "--format", "json")
    report = json.loads(out)
    assert report["launcher_python"] is None
    assert report["launcher_python_removed_later"] is False
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert not own.exists()
    assert not isolated_home.exists()
    assert "itself runs on it" not in err


def test_a_python_outside_s0mas_folder_gets_no_file(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    elsewhere = _write(tmp_path / "elsewhere" / PY / "bin" / "python3").parents[1]
    _runs_on(launcher, monkeypatch, elsewhere)
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert not isolated_home.exists(), "nothing of s0ma's is left, the Python included"
    assert (elsewhere / "bin" / "python3").exists()
    assert "itself runs on it" not in err


@pytest.mark.parametrize("where", ("home", "above", "unknown"))
def test_no_file_is_written_after_a_refusal(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    person: Path,
    where: str,
) -> None:
    chosen = {"home": person, "above": tmp_path, "unknown": tmp_path / "somewhere"}[where]
    _persons_own(chosen)
    own = _write(chosen / "python" / PY / "bin" / "python3").parents[1]
    _runs_on(launcher, monkeypatch, own)
    monkeypatch.setenv("S0MA_HOME", str(chosen))
    for args in (["--yes"], ["--all", "--yes"]):
        code, _, err = run_cli("uninstall", *args)
        assert code == launcher.EXIT_USAGE
        assert err.strip().startswith("Nothing was deleted, because ")
        assert not _trigger(chosen).exists()
    code, out, _ = run_cli("uninstall", "--check", "--format", "json")
    assert json.loads(out)["launcher_python_removed_later"] is False


def test_a_linked_folder_keeps_the_old_line_and_gets_no_file(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    """The Windows commands delete nothing through a link, so none is asked of them."""
    real = tmp_path / "real-home"
    populate(launcher, real, feedback_home, person)
    linked = tmp_path / "linked-home"
    _symlink_or_skip(linked, real)
    monkeypatch.setenv("S0MA_HOME", str(linked))
    own = linked / "python" / PY
    _runs_on(launcher, monkeypatch, real / "python" / PY)
    code, out, _ = run_cli("uninstall", "--check", "--format", "json")
    assert json.loads(out)["launcher_python_removed_later"] is False
    code, _, err = run_cli("uninstall", "--yes")
    assert code == 0, err
    assert STAYS_LINE.format(path=own.as_posix()) in err.splitlines()
    assert not _trigger(real).exists()
    assert (real / "python" / PY / "bin" / "python3").exists()


def test_a_second_removal_keeps_the_file_and_says_so(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    own = isolated_home / "python" / PY
    _runs_on(launcher, monkeypatch, own)
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    code, out, _ = run_cli("uninstall", "--check")
    assert out.splitlines() == [
        "s0ma is not installed on this machine. There is nothing to remove.",
        LATER_CHECK_LINE.format(path=own.as_posix()),
    ]
    code, out, _ = run_cli("uninstall", "--check", "--format", "json")
    report = json.loads(out)
    assert report["nothing_to_remove"] is True
    assert report["launcher_python"] == own.as_posix()
    assert report["launcher_python_removed_later"] is True
    assert report["unknown"] == []
    for args in (["--yes"], ["--all", "--yes"]):
        code, _, err = run_cli("uninstall", *args)
        assert code == 0, err
        assert err.splitlines()[-1] == LATER_LINE.format(path=own.as_posix())
        assert _trigger(isolated_home).read_text(encoding="utf-8") == launcher.REMOVE_PYTHON_TEXT


def test_the_file_is_made_again_when_an_earlier_one_is_missing_or_a_link(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
) -> None:
    own = _write(isolated_home / "python" / PY / "bin" / "python3").parents[1]
    _write(isolated_home / "launcher" / "state.json", LAUNCHER_STATE)
    victim = _write(tmp_path / "victim.txt", "theirs")
    try:
        os.symlink(victim, _trigger(isolated_home))
    except (OSError, NotImplementedError):
        pytest.skip("this machine cannot make symbolic links")
    _runs_on(launcher, monkeypatch, own)
    code, _, err = run_cli("uninstall", "--yes")
    assert code == 0, err
    assert victim.read_text(encoding="utf-8") == "theirs", "nothing is written through a link"
    assert not _trigger(isolated_home).is_symlink()
    assert _trigger(isolated_home).read_text(encoding="utf-8") == launcher.REMOVE_PYTHON_TEXT


def test_a_stale_file_goes_when_the_launcher_runs_elsewhere(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
) -> None:
    _write(_trigger(isolated_home), launcher.REMOVE_PYTHON_TEXT)
    elsewhere = _write(tmp_path / "elsewhere" / PY / "bin" / "python3").parents[1]
    _runs_on(launcher, monkeypatch, elsewhere)
    code, out, _ = run_cli("uninstall", "--check", "--format", "json")
    assert json.loads(out)["unknown"] == [], "the file is s0ma's own"
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert not isolated_home.exists()


def test_the_file_keeps_a_custom_folder_known_as_s0mas(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    """After ``uninstall --all`` only the Python and the file are left to prove it."""
    populate(launcher, isolated_home, feedback_home, person)
    _runs_on(launcher, monkeypatch, isolated_home / "python" / PY)
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    places = launcher.remove_places()
    assert places.custom is True
    assert launcher.remove_refusal(places) is None
    _trigger(isolated_home).write_text("written by something else\n", encoding="utf-8")
    assert launcher.remove_refusal(places) is not None


#: ``launcher/remove-python`` as the launcher wrote it while the command was
#: called ``remove``, byte for byte.
OLD_TRIGGER_TEXT = (
    "s0ma-launch remove left the Python it runs on in this folder's python folder.\n"
    "The s0ma plugin deletes it once nothing runs on it.\n"
)


def test_the_file_with_its_old_text_still_keeps_a_custom_folder_known_as_s0mas(
    launcher: ModuleType,
    run_cli: Any,
    tmp_path: Path,
    isolated_home: Path,
) -> None:
    """A folder an earlier launcher left with only its Python and the old file."""
    _homes_are_scratch(tmp_path)
    _write(isolated_home / "python" / PY / "bin" / "python3", "p")
    trigger = _write(_trigger(isolated_home), OLD_TRIGGER_TEXT)
    places = launcher.remove_places()
    assert places.custom is True
    assert launcher.remove_refusal(places) is None
    _, out, _ = run_cli("uninstall", "--check", "--format", "json")
    assert json.loads(out)["refused"] is None
    trigger.write_text(OLD_TRIGGER_TEXT.replace("remove", "delete"), encoding="utf-8")
    assert launcher.remove_refusal(places) is not None


def test_an_install_deletes_the_file(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    keyed: FakeControlPlane,
    isolated_home: Path,
) -> None:
    monkeypatch.delenv("S0MA_LAUNCH_OFFLINE_INSTALL", raising=False)
    trigger = _write(_trigger(isolated_home), launcher.REMOVE_PYTHON_TEXT)
    python = _write(isolated_home / "python" / PY / "bin" / "python3", "p")
    code, _, err = run_cli("install")
    assert code == 0, err
    assert "s0ma 0.18.0 is installed." in err
    assert not trigger.exists()
    assert python.exists()
    assert launcher.finish_removal_answer() == launcher.EXIT_NO_REMOVAL_TO_FINISH


def test_forgetting_a_removal_takes_the_file_and_never_follows_a_link(
    launcher: ModuleType, tmp_path: Path, isolated_home: Path
) -> None:
    trigger = _write(_trigger(isolated_home), launcher.REMOVE_PYTHON_TEXT)
    launcher.forget_pending_removal(isolated_home)
    assert not trigger.exists()
    victim = _write(tmp_path / "victim.txt", "theirs")
    try:
        os.symlink(victim, trigger)
    except (OSError, NotImplementedError):
        pytest.skip("this machine cannot make symbolic links")
    launcher.forget_pending_removal(isolated_home)
    assert not trigger.is_symlink() and not trigger.exists()
    assert victim.read_text(encoding="utf-8") == "theirs"


@pytest.mark.parametrize("how", ("install", "update", "background update"))
def test_install_and_update_drop_the_file_and_its_names_once_they_hold_the_lock(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
    how: str,
) -> None:
    """Both go before anything is installed, and stay gone when the install fails.

    The Windows commands look for the file again before each folder they
    rename, so they stop before uv starts on a Python they would delete.
    """
    trigger = _write(_trigger(isolated_home), launcher.REMOVE_PYTHON_TEXT)
    names = _write(isolated_home / "launcher" / "remove-python-names", f"{PY}\r\n")
    seen: list[bool] = []

    def fails(*_args: Any, **_kwargs: Any) -> Any:
        seen.append(os.path.lexists(trigger) or os.path.lexists(names))
        raise launcher.LauncherError(launcher.EXIT_NOT_INSTALLED, "It stopped part way.")

    monkeypatch.setattr(launcher, "install_version", fails)
    monkeypatch.setattr(launcher, "look_for_newer", fails)
    keyed = how == "background update"
    monkeypatch.setattr(launcher, "has_license_key", lambda *_a, **_k: keyed)
    if how == "background update":
        assert launcher.run_background_update(isolated_home) == launcher.EXIT_OK
    else:
        code, _, _ = run_cli(how)
        assert code == launcher.EXIT_NOT_INSTALLED
    assert seen == [False], "gone before the install started"
    assert not os.path.lexists(trigger) and not os.path.lexists(names)


@pytest.mark.parametrize("how", ("install", "update"))
def test_install_and_update_leave_the_file_while_another_run_holds_the_lock(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
    how: str,
) -> None:
    """The control for the test above: nothing goes before the lock is theirs."""
    trigger = _write(_trigger(isolated_home), launcher.REMOVE_PYTHON_TEXT)
    names = _write(isolated_home / "launcher" / "remove-python-names", f"{PY}\r\n")
    monkeypatch.setattr(launcher, "take_file_lock", lambda *_a, **_k: False)
    code, _, _ = run_cli(how)
    assert code == launcher.EXIT_OK
    assert trigger.exists() and names.exists()


# ---------------------------------------------------------------------------
# finish-removal: the one question the Windows commands ask
# ---------------------------------------------------------------------------


def _left_for_the_commands(launcher: ModuleType, home: Path) -> Path:
    """What ``uninstall --all`` leaves on Windows: the Python, and the file asking for it."""
    _write(home / "python" / PY / "bin" / "python3", "p")
    _write(home / "python" / ".lock", "")
    return _write(_trigger(home), launcher.REMOVE_PYTHON_TEXT)


def _asked_for(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    """What the Windows commands set before they ask: the folder they take as s0ma's."""
    monkeypatch.setenv("S0MA_FINISH_FOLDER", str(home))


def _names_file(home: Path) -> Path:
    return home / "launcher" / "remove-python-names"


def _no_socket(monkeypatch: pytest.MonkeyPatch) -> None:
    def refused(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("finish-removal opened a socket")

    monkeypatch.setattr(socket, "socket", refused)
    monkeypatch.setattr(socket, "create_connection", refused)


def test_finish_removal_says_yes_when_the_file_is_there_and_the_folder_is_s0mas(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
) -> None:
    _left_for_the_commands(launcher, isolated_home)
    before = tree(isolated_home)
    _no_socket(monkeypatch)
    _asked_for(monkeypatch, isolated_home)
    code, out, err = run_cli("finish-removal")
    assert code == launcher.EXIT_OK == 0
    assert out == "" and err == ""
    after = tree(isolated_home)
    assert after.pop("launcher/remove-python-names") is not None
    assert after == before, "it deletes no Python itself, and leaves no lock file"
    assert _names_file(isolated_home).read_bytes() == f".lock\r\n{PY}\r\n".encode("ascii")


def test_finish_removal_with_no_file_says_no_and_makes_nothing(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
) -> None:
    _no_socket(monkeypatch)
    never = tmp_path / "never-made"
    monkeypatch.setenv("S0MA_HOME", str(never))
    code, out, err = run_cli("finish-removal")
    assert code == launcher.EXIT_NO_REMOVAL_TO_FINISH
    assert out == "" and err == ""
    assert not never.exists()
    monkeypatch.setenv("S0MA_HOME", str(isolated_home))
    _write(isolated_home / "python" / PY / "bin" / "python3")
    before = tree(isolated_home)
    code, out, _ = run_cli("finish-removal")
    assert code == launcher.EXIT_NO_REMOVAL_TO_FINISH
    assert out == ""
    assert tree(isolated_home) == before


@pytest.mark.parametrize(
    ("case", "answer"),
    (
        ("home folder", "EXIT_REMOVAL_REFUSED"),
        ("above the home folder", "EXIT_REMOVAL_REFUSED"),
        ("not s0ma's", "EXIT_REMOVAL_REFUSED"),
        ("installed again", "EXIT_REMOVAL_REFUSED"),
        ("file is a folder", "EXIT_NO_REMOVAL_TO_FINISH"),
    ),
)
def test_finish_removal_says_no_to_a_folder_remove_would_refuse(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
    person: Path,
    case: str,
    answer: str,
) -> None:
    home = {
        "home folder": person,
        "above the home folder": tmp_path,
        "not s0ma's": tmp_path / "somewhere",
    }.get(case, isolated_home)
    monkeypatch.setenv("S0MA_HOME", str(home))
    _asked_for(monkeypatch, home)
    _left_for_the_commands(launcher, home)
    if case == "not s0ma's":
        _trigger(home).write_text("a file of the same name\n", encoding="utf-8")
    elif case == "installed again":
        version = home / "toolchains" / "0.23.1"
        _write(version / "bin" / "s0ma-mcp")
        _write(version / launcher.COMPLETE_MARKER, "0.23.1")
    elif case == "file is a folder":
        _trigger(home).unlink()
        _write(_trigger(home) / "inside", "x")
    before = tree(tmp_path)
    code, out, _ = run_cli("finish-removal")
    assert code == getattr(launcher, answer), case
    assert code != 0
    assert out == ""
    assert tree(tmp_path) == before


@pytest.mark.parametrize("which", ("home", "launcher", "python"))
def test_finish_removal_says_no_when_a_link_is_in_the_way(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
    which: str,
) -> None:
    """s0ma's folder, its launcher folder or its python folder, linked elsewhere."""
    victim = tmp_path / "victim"
    _write(victim / "keep.txt", "theirs")
    _write(victim / PY / "bin" / "python3", "theirs")
    if which == "home":
        _left_for_the_commands(launcher, victim)
        home = tmp_path / "linked-home"
        _symlink_or_skip(home, victim)
        monkeypatch.setenv("S0MA_HOME", str(home))
        _asked_for(monkeypatch, home)
    elif which == "launcher":
        _write(isolated_home / "python" / PY / "bin" / "python3", "p")
        _write(victim / "remove-python", launcher.REMOVE_PYTHON_TEXT)
        _symlink_or_skip(isolated_home / "launcher", victim)
    else:
        _write(_trigger(isolated_home), launcher.REMOVE_PYTHON_TEXT)
        _symlink_or_skip(isolated_home / "python", victim)
    if which != "home":
        _asked_for(monkeypatch, isolated_home)
    before = tree(victim)
    code, out, _ = run_cli("finish-removal")
    assert code == launcher.EXIT_REMOVAL_REFUSED
    assert out == ""
    assert tree(victim) == before


def test_finish_removal_says_no_while_another_run_holds_the_lock(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
) -> None:
    _left_for_the_commands(launcher, isolated_home)
    pending = _write_pending_list(isolated_home, "all", isolated_home / "downloads")
    before = tree(isolated_home)
    _asked_for(monkeypatch, isolated_home)
    monkeypatch.setattr(launcher, "take_file_lock", lambda *_a, **_k: False)
    code, out, _ = run_cli("finish-removal")
    assert code == launcher.EXIT_REMOVAL_BUSY
    assert out == ""
    after = tree(isolated_home)
    after.pop("launcher/update.lock", None)
    assert after == before
    assert pending.exists()


def test_finish_removal_says_no_on_anything_unexpected(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
) -> None:
    _left_for_the_commands(launcher, isolated_home)
    _asked_for(monkeypatch, isolated_home)

    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("something nobody planned for")

    monkeypatch.setattr(launcher, "installed_versions", broken)
    code, out, err = run_cli("finish-removal")
    assert code == launcher.EXIT_REMOVAL_FAILED
    assert out == "" and err == ""


def test_finish_removal_finishes_a_pending_removal_first(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
) -> None:
    _left_for_the_commands(launcher, isolated_home)
    held = _write(isolated_home / "toolchains" / "0.23.1" / "bin" / "s0ma-mcp").parents[1]
    pending = _write_pending_list(isolated_home, "all", held)
    _asked_for(monkeypatch, isolated_home)
    code, out, _ = run_cli("finish-removal")
    assert code == 0
    assert out == ""
    assert not held.exists()
    assert not pending.exists()
    assert not (isolated_home / "toolchains").exists()
    assert _trigger(isolated_home).exists(), "the file is the commands' to delete"
    assert _names_file(isolated_home).exists()


def test_finish_removal_says_busy_while_a_pending_removal_is_left_unfinished(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
) -> None:
    """Deleting the Python now would leave the list with nothing to finish it."""
    _left_for_the_commands(launcher, isolated_home)
    held = _write(isolated_home / "toolchains" / "0.23.1" / "bin" / "s0ma-mcp").parents[1]
    pending = _write_pending_list(isolated_home, "all", held)
    _asked_for(monkeypatch, isolated_home)
    monkeypatch.setattr(launcher, "_delete_target", lambda path, **_k: path)  # still in use
    code, out, err = run_cli("finish-removal")
    assert code == launcher.EXIT_REMOVAL_BUSY
    assert out == "" and err == ""
    assert held.exists()
    assert json.loads(pending.read_text(encoding="utf-8"))["paths"] == [held.as_posix()]
    assert _trigger(isolated_home).exists()
    assert not _names_file(isolated_home).exists(), "no list of names, so the commands delete nothing"


def test_finish_removal_is_not_in_the_command_list(run_cli: Any) -> None:
    code, out, err = run_cli("--help")
    assert code == 0, err
    assert "finish-removal" not in out + err
    assert "uninstall" in out
    assert "remove" not in out


def test_remove_is_an_unknown_command_and_deletes_nothing(
    launcher: ModuleType,
    run_cli: Any,
    tmp_path: Path,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    """The command's name before any release had it is not kept as a second name."""
    _homes_are_scratch(tmp_path)
    populate(launcher, isolated_home, feedback_home, person)
    before = tree(tmp_path)
    code, out, err = run_cli("remove", "--all", "--yes")
    assert code == launcher.EXIT_USAGE
    assert out == ""
    assert "invalid choice" in err and "remove" in err
    assert tree(tmp_path) == before


def test_the_answers_have_names_and_only_one_is_yes(launcher: ModuleType) -> None:
    answers = {
        launcher.EXIT_NO_REMOVAL_TO_FINISH,
        launcher.EXIT_REMOVAL_REFUSED,
        launcher.EXIT_REMOVAL_BUSY,
        launcher.EXIT_REMOVAL_FAILED,
    }
    assert len(answers) == 4
    assert launcher.EXIT_OK not in answers
    others = {
        value
        for name, value in vars(launcher).items()
        if name.startswith("EXIT_") and name != "EXIT_OK" and isinstance(value, int)
    }
    assert answers <= others
    assert 0 not in others


@pytest.mark.parametrize(
    "named",
    ("missing", "blank", "another folder", "a folder inside", "the folder above"),
)
def test_finish_removal_says_no_unless_the_commands_name_the_same_folder(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
    named: str,
) -> None:
    """The Windows commands delete in the folder they worked out, so it must be this one."""
    _left_for_the_commands(launcher, isolated_home)
    other = _write(tmp_path / "other" / "python" / PY / "bin" / "python3").parents[3]
    _left_for_the_commands(launcher, other)
    value = {
        "missing": None,
        "blank": "",
        "another folder": str(other),
        "a folder inside": str(isolated_home / "python"),
        "the folder above": str(tmp_path),
    }[named]
    if value is None:
        monkeypatch.delenv("S0MA_FINISH_FOLDER", raising=False)
    else:
        monkeypatch.setenv("S0MA_FINISH_FOLDER", value)
    before = tree(tmp_path)
    code, out, err = run_cli("finish-removal")
    assert code == launcher.EXIT_REMOVAL_REFUSED
    assert out == "" and err == ""
    assert tree(tmp_path) == before, "no lock file and no list of names either"


@pytest.mark.parametrize("spelling", ("a doubled separator", "with a dot-dot part"))
def test_the_same_folder_written_another_way_is_the_same_folder(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
    spelling: str,
) -> None:
    _left_for_the_commands(launcher, isolated_home)
    value = {
        "a doubled separator": str(isolated_home.parent) + os.sep + os.sep + isolated_home.name,
        "with a dot-dot part": str(isolated_home / "python" / ".." / ".." / isolated_home.name),
    }[spelling]
    monkeypatch.setenv("S0MA_FINISH_FOLDER", value)
    code, _, _ = run_cli("finish-removal")
    assert code == launcher.EXIT_OK


#: Spellings of the folder the Windows commands tell the launcher that cmd.exe
#: and the launcher could read as two different places.
READ_APART = {
    "a percent sign": "50%E off",
    "a percent sign and modifiers": "s0ma%~dpE",
    "a double quote": 's0ma"x',
    "a last part ending in a dot": "s0ma.",
    "a last part ending in a space": "s0ma ",
    "a separator left at the end": "s0ma" + os.sep,
    "a backslash left at the end": "s0ma\\",
    "a slash left at the end": "s0ma/",
    "two separators left at the end": "s0ma" + os.sep + os.sep,
    "a dot-dot at the end": "s0ma" + os.sep + "..",
}


@pytest.mark.parametrize("spelling", sorted(READ_APART))
def test_finish_removal_says_no_to_a_folder_cmd_could_read_another_way(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
    spelling: str,
) -> None:
    """No, even when the folder it is told compares as s0ma's own."""
    _left_for_the_commands(launcher, isolated_home)
    monkeypatch.setattr(launcher, "_names_the_same_folder", lambda _named, _places: True)
    # Joined as text, since a path object would drop a separator at the end.
    monkeypatch.setenv("S0MA_FINISH_FOLDER", str(tmp_path) + os.sep + READ_APART[spelling])
    before = tree(tmp_path)
    code, out, err = run_cli("finish-removal")
    assert code == launcher.EXIT_REMOVAL_REFUSED
    assert out == "" and err == ""
    assert tree(tmp_path) == before, "no lock file and no list of names either"


def test_the_stand_in_for_the_same_folder_lets_a_plain_spelling_through(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
) -> None:
    """The control for the test above: its stand-in alone does not say no."""
    _left_for_the_commands(launcher, isolated_home)
    monkeypatch.setattr(launcher, "_names_the_same_folder", lambda _named, _places: True)
    monkeypatch.setenv("S0MA_FINISH_FOLDER", str(tmp_path / "s0ma.x y"))
    code, _, _ = run_cli("finish-removal")
    assert code == launcher.EXIT_OK
    assert _names_file(isolated_home).exists()


def test_what_cmd_reads_alike_is_judged_by_each_rule(launcher: ModuleType, tmp_path: Path) -> None:
    places = launcher.remove_places(home=tmp_path / "s0ma")
    alike = launcher._read_alike_by_the_commands
    assert alike(str(tmp_path / "s0ma"), places)
    assert alike("C:", places)
    assert alike(str(tmp_path / ".s0ma"), places)
    assert alike(str(tmp_path / "s0ma.d" / "x"), places)
    assert alike(str(tmp_path / "s0ma x" / "y"), places)
    assert not alike("", places)
    for spelling in READ_APART.values():
        assert not alike(str(tmp_path) + os.sep + spelling, places), spelling
    for told in ("C:\\", "/", "C:\\x\\.", "C:\\x\\..", "C:\\x\\a.", "C:/x/a ", 'C:\\x"\\a', "C:\\%x%\\a"):
        assert not alike(told, places), told
    percent = launcher.remove_places(home=tmp_path / "50%" / "s0ma")
    assert not alike(str(tmp_path / "s0ma"), percent), "a percent sign in s0ma's own folder"


def test_finish_removal_says_no_in_a_folder_with_a_percent_sign(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """cmd.exe would expand it inside the commands' loops and delete elsewhere."""
    home = tmp_path / "50%E off" / "s0ma"
    _left_for_the_commands(launcher, home)
    monkeypatch.setenv("S0MA_HOME", str(home))
    _asked_for(monkeypatch, home)
    before = tree(tmp_path)
    code, out, err = run_cli("finish-removal")
    assert code == launcher.EXIT_REMOVAL_REFUSED
    assert out == "" and err == ""
    assert tree(tmp_path) == before
    plain = tmp_path / "plain" / "s0ma"
    _left_for_the_commands(launcher, plain)
    monkeypatch.setenv("S0MA_HOME", str(plain))
    _asked_for(monkeypatch, plain)
    code, _, _ = run_cli("finish-removal")
    assert code == launcher.EXIT_OK, "the control: the same files in a plain folder"


def test_remove_promises_no_later_deletion_in_a_folder_with_a_percent_sign(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    """finish-removal would say no there, so remove says how to delete it by hand."""
    home = tmp_path / "50%E off" / "s0ma"
    populate(launcher, home, feedback_home, person)
    monkeypatch.setenv("S0MA_HOME", str(home))
    own = home / "python" / PY
    _runs_on(launcher, monkeypatch, own)
    places = launcher.remove_places()
    assert launcher._python_goes_later(places, own) is False
    code, out, _ = run_cli("uninstall", "--check", "--format", "json")
    assert json.loads(out)["launcher_python_removed_later"] is False
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert STAYS_LINE.format(path=own.as_posix()) in err.splitlines()
    assert "It goes once nothing runs on it" not in err
    assert not _trigger(home).exists()
    assert (own / "bin" / "python3").exists()
    plain = tmp_path / "plain" / "s0ma"
    _write(plain / "python" / PY / "bin" / "python3")
    assert launcher._python_goes_later(
        launcher.remove_places(home=plain), plain / "python" / PY
    ), "the control: the same Python in a plain folder"


def test_the_folder_check_compares_each_path_the_commands_build(
    launcher: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A bare drive names one folder alone and another with a name after it."""
    places = launcher.remove_places(home=tmp_path / "s0ma")
    assert launcher._names_the_same_folder(str(tmp_path / "s0ma"), places)
    assert not launcher._names_the_same_folder("", places)
    seen: list[tuple[str, str]] = []

    def differs_for_python(first: Path, second: Path) -> bool:
        seen.append((first.name, second.name))
        return first.name != "python"

    monkeypatch.setattr(launcher, "_same_path", differs_for_python)
    assert not launcher._names_the_same_folder(str(tmp_path / "s0ma"), places)
    assert ("launcher", "launcher") in seen and ("python", "python") in seen


#: Names uv gives what it keeps in its Python folder, on every system.
UV_ENTRIES = (
    "cpython-3.12.12-windows-x86_64-none",
    "cpython-3.12-windows-x86_64-none",
    "cpython-3.13.0RC1-windows-x86_64-none",
    "cpython-3.13.1+freethreaded-windows-x86_64-none",
    "cpython-3.11.9-windows-x86_64-none.removing",
    "pypy-3.10.14-windows-x86_64-none",
    "graalpy-3.11.0-windows-x86_64-none",
    PY,
    ".lock",
    ".temp",
    ".gitignore",
    ".lock.removing",
)

#: Names in the same folder that are not uv's.
NOT_UV_ENTRIES = (
    "notes",
    "cpython",
    "Downloads",
    "python.exe",
    "CPython-3.12.12-windows-x86_64-none",
    "cpython-3.12.12-Windows-x86_64-none",
    ".LOCK",
    ".lock.removing.removing",
    "cpython-3.12.12-windows-x86_64-none.bak",
    "cpython-3.12.12-windows-x86_64-none ",
    "cpython-3.12#-windows-x86_64-none",
)


def _can_be_made_here(name: str) -> bool:
    """Windows drops a trailing space or dot from a name, so no such entry can be made there."""
    return os.name != "nt" or not name.endswith((" ", "."))


def test_the_names_file_holds_exactly_what_uv_made_in_the_python_folder(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
) -> None:
    # Every name, read as a name, on every system, including the ones
    # Windows cannot make on disk.
    assert [n for n in UV_ENTRIES if not launcher.is_uv_python_entry(n)] == []
    assert [n for n in NOT_UV_ENTRIES if launcher.is_uv_python_entry(n)] == []
    python = isolated_home / "python"
    for name in filter(_can_be_made_here, UV_ENTRIES + NOT_UV_ENTRIES):
        if name.startswith("."):
            _write(python / name, "")
        else:
            _write(python / name / "bin" / "python3", "p")
    # The same names outside the python folder are never listed.
    _write(isolated_home / "cpython-3.12.12-macos-x86_64-none" / "bin" / "python3")
    _write(python / PY / "cpython-3.11.1-macos-x86_64-none" / "bin" / "python3")
    _write(tmp_path / "beside" / "cpython-3.10.1-macos-x86_64-none" / "bin" / "python3")
    _write(isolated_home / "launcher" / "cpython-3.10.2-macos-x86_64-none")
    _write(_trigger(isolated_home), launcher.REMOVE_PYTHON_TEXT)
    _asked_for(monkeypatch, isolated_home)
    on_disk = set(os.listdir(python))
    expected = sorted(n for n in on_disk if launcher.is_uv_python_entry(n))
    assert len(expected) >= len(UV_ENTRIES) - 1, "a case-blind disk may fold one pair"
    code, _, _ = run_cli("finish-removal")
    assert code == launcher.EXIT_OK
    data = _names_file(isolated_home).read_bytes()
    assert data.isascii()
    assert data.endswith(b"\r\n") and b"\n" not in data.replace(b"\r\n", b"")
    listed = data.decode("ascii").split("\r\n")[:-1]
    assert listed == expected
    for name in listed:
        assert name in on_disk, f"{name!r} is not spelled as the folder lists it"
        assert launcher.is_uv_python_entry(name)
        assert "/" not in name and "\\" not in name and ":" not in name
        assert name not in (".", "..")
    assert "cpython-3.13.0RC1-windows-x86_64-none" in listed, "spelled with its own capitals"
    assert "cpython-3.11.1-macos-x86_64-none" not in listed
    assert "cpython-3.12.12-macos-x86_64-none" not in listed
    assert launcher.python_names_to_finish(launcher.remove_places()) == listed


def test_the_names_file_is_made_new_and_never_written_through_a_link(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
) -> None:
    _left_for_the_commands(launcher, isolated_home)
    victim = _write(tmp_path / "victim.txt", "theirs")
    try:
        os.symlink(victim, _names_file(isolated_home))
    except (OSError, NotImplementedError):
        pytest.skip("this machine cannot make symbolic links")
    _asked_for(monkeypatch, isolated_home)
    code, _, _ = run_cli("finish-removal")
    assert code == launcher.EXIT_OK
    assert victim.read_text(encoding="utf-8") == "theirs"
    assert not _names_file(isolated_home).is_symlink()
    assert _names_file(isolated_home).read_bytes() == f".lock\r\n{PY}\r\n".encode("ascii")


def test_finish_removal_says_no_when_the_names_cannot_be_written(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
) -> None:
    _left_for_the_commands(launcher, isolated_home)
    _write(_names_file(isolated_home) / "inside", "a folder in the way")
    _asked_for(monkeypatch, isolated_home)
    code, out, err = run_cli("finish-removal")
    assert code == launcher.EXIT_REMOVAL_FAILED
    assert out == "" and err == ""
    assert (_names_file(isolated_home) / "inside").exists()


def test_with_no_python_folder_the_names_file_is_empty(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    isolated_home: Path,
) -> None:
    _write(_trigger(isolated_home), launcher.REMOVE_PYTHON_TEXT)
    _asked_for(monkeypatch, isolated_home)
    code, _, _ = run_cli("finish-removal")
    assert code == launcher.EXIT_OK
    assert _names_file(isolated_home).read_bytes() == b""


def test_the_names_file_is_launcher_bookkeeping(
    launcher: ModuleType, run_cli: Any, isolated_home: Path
) -> None:
    entry = next(
        item for item in launcher.REMOVABLE if item.parts == ("launcher", "remove-python-names")
    )
    assert entry.mode == launcher.REMOVE_SOFTWARE
    assert entry.how == launcher.HOW_LAST
    assert launcher.REMOVE_PYTHON_NAMES_FILENAME == "remove-python-names"
    assert launcher.remove_python_names_path(Path("h")) == Path("h") / "launcher" / "remove-python-names"
    _write(isolated_home / "launcher" / "state.json", LAUNCHER_STATE)
    _write(_names_file(isolated_home), "")
    code, out, _ = run_cli("uninstall", "--check", "--format", "json")
    assert json.loads(out)["unknown"] == []


def test_an_install_or_a_removal_elsewhere_deletes_the_names_file(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
) -> None:
    names = _write(_names_file(isolated_home), ".lock\r\n")
    trigger = _write(_trigger(isolated_home), launcher.REMOVE_PYTHON_TEXT)
    launcher.forget_pending_removal(isolated_home)
    assert not names.exists() and not trigger.exists()
    _write(_names_file(isolated_home), ".lock\r\n")
    _write(_trigger(isolated_home), launcher.REMOVE_PYTHON_TEXT)
    elsewhere = _write(tmp_path / "elsewhere" / PY / "bin" / "python3").parents[1]
    _runs_on(launcher, monkeypatch, elsewhere)
    code, _, err = run_cli("uninstall", "--all", "--yes")
    assert code == 0, err
    assert not isolated_home.exists()


# ---------------------------------------------------------------------------
# The launcher's own files never go through a linked launcher folder
# ---------------------------------------------------------------------------

LAUNCHER_FILES = ("remove-pending", "remove-python", "remove-python-names")


def _linked_launcher(launcher: ModuleType, tmp_path: Path, home: Path) -> tuple[Path, dict[str, str]]:
    """s0ma's ``launcher`` folder as a link to a scratch folder holding the three files."""
    theirs = tmp_path / "theirs"
    listed = {
        "schema": "s0ma-launch-remove-pending@1",
        "mode": "all",
        "paths": [(home / "launcher" / "state.json").as_posix()],
    }
    _write(theirs / "remove-pending", json.dumps(listed))
    _write(theirs / "remove-python", launcher.REMOVE_PYTHON_TEXT)
    _write(theirs / "remove-python-names", ".lock\r\n")
    _write(theirs / "state.json", LAUNCHER_STATE)
    (home / "launcher").parent.mkdir(parents=True, exist_ok=True)
    _symlink_or_skip(home / "launcher", theirs)
    return theirs, tree(theirs)


@pytest.mark.parametrize(
    "how",
    (
        "forget_pending_removal",
        "_drop_pending",
        "_drop_python_trigger",
        "_settle_python_trigger",
        "take_off_pending_removal",
        "_drop_launcher_file",
    ),
)
def test_no_launcher_file_is_deleted_through_a_linked_launcher_folder(
    launcher: ModuleType, tmp_path: Path, isolated_home: Path, how: str
) -> None:
    theirs, before = _linked_launcher(launcher, tmp_path, isolated_home)
    places = launcher.remove_places()
    if how == "forget_pending_removal":
        launcher.forget_pending_removal(isolated_home)
    elif how == "_drop_pending":
        launcher._drop_pending(places)
    elif how == "_drop_python_trigger":
        launcher._drop_python_trigger(isolated_home)
    elif how == "_settle_python_trigger":
        launcher._settle_python_trigger(places, None, allowed=True)
    elif how == "take_off_pending_removal":
        launcher.take_off_pending_removal(isolated_home, isolated_home / "launcher" / "state.json")
    else:
        for name in LAUNCHER_FILES:
            launcher._drop_launcher_file(isolated_home, name)
    assert tree(theirs) == before
    for name in LAUNCHER_FILES:
        assert (theirs / name).is_file(), name


def test_the_same_files_go_from_a_real_launcher_folder(
    launcher: ModuleType, isolated_home: Path
) -> None:
    """The control for the test above."""
    for name in LAUNCHER_FILES:
        _write(isolated_home / "launcher" / name, "x")
    launcher.forget_pending_removal(isolated_home)
    assert sorted(os.listdir(isolated_home / "launcher")) == []
    _write_pending_list(isolated_home, "all", isolated_home / "launcher" / "state.json")
    launcher.take_off_pending_removal(isolated_home, isolated_home / "launcher" / "state.json")
    assert not (isolated_home / "launcher" / "remove-pending").exists()


def test_finish_removal_writes_no_names_through_a_linked_launcher_folder(
    launcher: ModuleType,
    run_cli: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    isolated_home: Path,
) -> None:
    _write(isolated_home / "python" / PY / "bin" / "python3", "p")
    theirs, before = _linked_launcher(launcher, tmp_path, isolated_home)
    _asked_for(monkeypatch, isolated_home)
    code, _, _ = run_cli("finish-removal")
    assert code == launcher.EXIT_REMOVAL_REFUSED
    assert tree(theirs) == before
    assert launcher._write_python_names(launcher.remove_places()) is False
    assert tree(theirs) == before


def test_the_pending_list_is_never_written_through_a_linked_launcher_folder(
    launcher: ModuleType, tmp_path: Path, isolated_home: Path
) -> None:
    theirs, before = _linked_launcher(launcher, tmp_path, isolated_home)
    places = launcher.remove_places()
    held = _write(isolated_home / "toolchains" / "0.23.1" / "bin" / "s0ma-mcp").parents[1]
    assert launcher._write_pending(places, "all", [held]) is False
    assert tree(theirs) == before


def test_the_pending_list_is_written_new_in_a_real_launcher_folder(
    launcher: ModuleType, tmp_path: Path, isolated_home: Path
) -> None:
    """The control for the test above, and a link at the list's own name is never followed."""
    held = _write(isolated_home / "toolchains" / "0.23.1" / "bin" / "s0ma-mcp").parents[1]
    (isolated_home / "launcher").mkdir()
    places = launcher.remove_places()
    listed = {"schema": "s0ma-launch-remove-pending@1", "mode": "all", "paths": [held.as_posix()]}
    assert launcher._write_pending(places, "all", [held]) is True
    assert _pending(isolated_home) == listed
    pending = launcher._read_pending(places)
    assert pending is not None
    assert pending[0] == "all" and [path for _item, path in pending[1]] == [held]
    path = isolated_home / "launcher" / "remove-pending"
    path.unlink()
    victim = _write(tmp_path / "victim.txt", "theirs")
    try:
        os.symlink(victim, path)
    except (OSError, NotImplementedError):
        pytest.skip("this machine cannot make symbolic links")
    assert launcher._write_pending(places, "all", [held]) is True
    assert victim.read_text(encoding="utf-8") == "theirs"
    assert not path.is_symlink()
    assert _pending(isolated_home) == listed
