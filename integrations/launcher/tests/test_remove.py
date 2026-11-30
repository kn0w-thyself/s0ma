"""``s0ma-launch remove``: taking s0ma off a machine, by name, on a yes.

This command deletes files, so every test here runs with the person's home
folder moved as well as ``S0MA_HOME``. The feedback files live in the home
folder's ``.s0ma`` whatever ``S0MA_HOME`` says, and ``remove --all`` deletes
them there. The guard below checks the move before anything else happens, so a
mistake fails the test and deletes nothing real.
"""

from __future__ import annotations

import importlib
import json
import os
import shutil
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


def populate(launcher: ModuleType, home: Path, feedback: Path, person: Path) -> None:
    """Everything s0ma can leave on a machine, in both folders."""
    for version in ("0.23.0", "0.23.1"):
        root = home / "toolchains" / version
        _write(root / "bin" / "s0ma-mcp", "program " * 100)
        _write(root / launcher.COMPLETE_MARKER, version)
    _write(home / "toolchains" / "0.24.0.partial" / "bin" / "s0ma-mcp")
    _write(home / "downloads" / "s0ma_lang_core-0.23.1-py3-none-any.whl", "w" * 2000)
    _write(home / "python" / "cpython-3.12" / "bin" / "python3", "p" * 3000)
    _write(home / "launcher" / "state.json", "{}")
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
    "launcher/update.lock",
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
    code, out, _ = run_cli("remove", "--check", "--format", "json")
    assert code == 0
    assert tree(tmp_path) == before
    report = json.loads(out)
    assert report["schema"] == "s0ma-launch-remove-check@1"
    assert report["home"] == isolated_home.as_posix()
    assert report["feedback_home"] == feedback_home.as_posix()
    assert [entry["version"] for entry in report["installed"]] == ["0.23.0", "0.23.1"]
    assert all(entry["bytes"] > 0 for entry in report["installed"])
    assert report["downloads_bytes"] == 2000
    assert report["python_bytes"] == 3000
    assert report["key_saved"] is True
    assert report["settings_saved"] is True
    assert report["unsent_feedback_drafts"] == 2
    assert report["removal_pending"] is False
    assert report["unknown"] == [(isolated_home / "notes.txt").as_posix()]
    assert report["telemetry_file"] == (person / ".cache/s0ma-mcp/telemetry.jsonl").as_posix()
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
    code, out, _ = run_cli("remove", "--check")
    assert code == 0
    assert tree(tmp_path) == before
    assert "0.23.0 (" in out and "0.23.1 (" in out
    assert "License key:    saved" in out
    assert "2 written and not sent" in out
    assert "Nothing was deleted." in out
    assert "s0ma-launch remove --yes" in out
    assert "s0ma-launch remove --all --yes" in out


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
    code, _, err = run_cli("remove", *extra)
    assert code == launcher.EXIT_USAGE
    assert tree(tmp_path) == before
    assert err.strip() == (
        "Nothing was deleted. Run `s0ma-launch remove --check` to see what "
        "would go, then add --yes."
    )


def test_json_goes_only_with_check(run_cli: Any, launcher: ModuleType) -> None:
    code, out, _ = run_cli("remove", "--yes", "--format", "json")
    assert code == launcher.EXIT_USAGE
    assert out == ""


def test_nothing_there_says_so(run_cli: Any, isolated_home: Path) -> None:
    for args in (["--yes"], ["--all", "--yes"]):
        code, _, err = run_cli("remove", *args)
        assert code == 0
        assert err.strip() == (
            "s0ma is not installed on this machine. There is nothing to remove."
        )
        # Nothing was created; with --all the empty folder itself went too.
        assert not isolated_home.exists() or list(isolated_home.iterdir()) == []
    assert not isolated_home.exists()


# ---------------------------------------------------------------------------
# Removing
# ---------------------------------------------------------------------------


def test_software_goes_and_key_settings_and_feedback_stay(
    launcher: ModuleType,
    run_cli: Any,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    code, _, err = run_cli("remove", "--yes")
    assert code == 0, err
    for name in SOFTWARE_GONE:
        assert not os.path.lexists(isolated_home / name), name
    assert (isolated_home / "license").read_text(encoding="utf-8").strip() == FAKE_LICENSE_KEY
    assert (isolated_home / "launcher" / "config.json").exists()
    for name in FEEDBACK_FILES:
        assert (feedback_home / name).exists(), name
    assert (person / ".cache/s0ma-mcp/telemetry.jsonl").exists()
    lines = err.strip().splitlines()
    assert lines[0].startswith(
        "Removed s0ma 0.23.0 and 0.23.1 and what it was installed from ("
    )
    assert lines[1] == f"Your key and settings are still in {isolated_home.as_posix()}."


def test_everything_goes_from_both_folders(
    launcher: ModuleType,
    run_cli: Any,
    isolated_home: Path,
    feedback_home: Path,
    person: Path,
) -> None:
    populate(launcher, isolated_home, feedback_home, person)
    code, _, err = run_cli("remove", "--all", "--yes")
    assert code == 0, err
    assert not isolated_home.exists()
    assert not feedback_home.exists()
    telemetry = person / ".cache/s0ma-mcp/telemetry.jsonl"
    assert telemetry.read_text(encoding="utf-8") == "{}\n"
    assert (
        f"Not removed, because it is outside s0ma's folder: {telemetry.as_posix()}" in err
    )
    assert err.strip().startswith("Removed everything s0ma kept on this machine (")
    assert (
        f"The folders {isolated_home.as_posix()} and {feedback_home.as_posix()} are gone."
        in err
    )


def test_everything_goes_from_one_folder(
    launcher: ModuleType, run_cli: Any, one_folder: Path, person: Path
) -> None:
    populate(launcher, one_folder, one_folder, person)
    code, _, err = run_cli("remove", "--all", "--yes")
    assert code == 0, err
    assert not one_folder.exists()
    assert f"The folder {one_folder.as_posix()} is gone." in err


def test_software_from_one_folder_keeps_the_feedback_files(
    launcher: ModuleType, run_cli: Any, one_folder: Path, person: Path
) -> None:
    populate(launcher, one_folder, one_folder, person)
    code, _, err = run_cli("remove", "--yes")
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
    code, _, err = run_cli("remove", "--all", "--yes")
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
    run_cli("remove", "--all", "--yes")
    for folder in (isolated_home, feedback_home, isolated_home / "launcher", person):
        assert folder not in asked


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
    code, _, err = run_cli("remove", "--all", "--yes")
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
    launcher_target = _write(outside / "launcher-elsewhere" / "state.json", "{}")
    shutil.rmtree(isolated_home / "python")
    try:
        os.symlink(target_file, isolated_home / "python")
        os.symlink(target_dir, isolated_home / "toolchains" / "9.9.9", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this machine cannot make symbolic links")
    code, _, err = run_cli("remove", "--all", "--yes")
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
    isolated_home: Path,
) -> None:
    elsewhere = tmp_path / "elsewhere"
    state = _write(elsewhere / "state.json", "{}")
    _write(isolated_home / "downloads" / "a.whl")
    try:
        os.symlink(elsewhere, isolated_home / "launcher", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this machine cannot make symbolic links")
    code, _, err = run_cli("remove", "--all", "--yes")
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
    """Make :func:`shutil.rmtree` fail for one folder, as Windows does for one in use."""
    real = launcher.shutil.rmtree

    def refusing(path: Any, *args: Any, **kwargs: Any) -> None:
        if Path(path) == refused:
            raise PermissionError(13, "in use", str(path))
        real(path, *args, **kwargs)

    monkeypatch.setattr(launcher.shutil, "rmtree", refusing)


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
    code, _, err = run_cli("remove", "--yes")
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
        run_cli("remove", "--yes")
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
    held = isolated_home / "python"
    with monkeypatch.context() as patch:
        _refuse(launcher, patch, held)
        code, _, err = run_cli("remove", "--all", "--yes")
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
    held = isolated_home / "downloads"
    _refuse(launcher, monkeypatch, held)
    run_cli("remove", "--yes")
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
    assert all(item.place != launcher.PLACE_USER for item in launcher.REMOVABLE)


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
    python = _write(isolated_home / "python" / "cpython" / "bin" / "python3", "p")
    version = isolated_home / "toolchains" / "0.23.1"
    _write(version / "bin" / "s0ma-mcp")
    # Kept whole here, so the install's own sweep of half-built folders leaves
    # it, and only the pending list could reach it.
    _write(version / launcher.COMPLETE_MARKER, "0.23.1")
    _write_pending_list(isolated_home, "software", python.parents[2], version)
    with monkeypatch.context() as patch:
        # The finish at the start of install cannot delete anything.
        patch.setattr(launcher, "_delete_path", lambda _path: False)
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
    held = isolated_home / "python"
    key = isolated_home / "license"
    real = launcher._delete_path

    def refusing(path: Path) -> bool:
        return False if path in (held, key) else bool(real(path))

    with monkeypatch.context() as patch:
        patch.setattr(launcher, "_delete_path", refusing)
        code, _, err = run_cli("remove", "--all", "--yes")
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
    run_cli("remove", "--yes")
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
    run_cli("remove", "--yes")
    assert json.loads(config.read_text(encoding="utf-8"))["update"] == "notify"


def test_a_software_removal_never_deletes_what_an_earlier_all_listed(
    launcher: ModuleType,
    run_cli: Any,
    isolated_home: Path,
) -> None:
    key = _write(isolated_home / "license", FAKE_LICENSE_KEY)
    downloads = _write(isolated_home / "downloads" / "a.whl")
    _write_pending_list(isolated_home, "all", key, downloads.parent)
    code, _, err = run_cli("remove", "--yes")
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
    assert launcher._delete_path(folder) is True
    assert refused
    assert not folder.exists()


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
    assert launcher._delete_path(key) is True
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
    assert launcher._delete_path(link.parent) is False
    with pytest.raises(PermissionError):
        launcher._retry_writable(real_unlink, str(link), PermissionError(13, "refused"))
    assert changed == []
    monkeypatch.undo()
    assert os.stat(target).st_mode == before
    assert target.read_text(encoding="utf-8") == "theirs"
    os.chmod(target, 0o644)
