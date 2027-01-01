"""Publication of fake flat TypeScript builds, without Node."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from s0ma_dsl.typescript.publish import prior_build, publish

MANIFEST = "build.s0ma.json"
LOCK = ".build.s0ma-lock"


def digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def make_build(tree: Path, text: str, **overrides: object) -> Path:
    tree.mkdir()
    files = {
        "catalog.mjs": text.encode(),
        "catalog.s0ma.json": b"{}",
        "host.mjs": b"// host",
    }
    for name, data in files.items():
        (tree / name).write_bytes(data)
    manifest = {
        "schema": "s0ma-build-manifest@2-experiment",
        "language": "typescript",
        "runtime": "node",
        "hashes": {name: digest(data) for name, data in files.items()},
        **overrides,
    }
    (tree / MANIFEST).write_bytes(json.dumps(manifest).encode())
    return tree


def snapshot(root: Path) -> dict[str, bytes | None]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes() if path.is_file() else None
        for path in root.rglob("*")
    }


def test_publish_first_and_repeated(tmp_path: Path) -> None:
    dest = tmp_path / "build"
    assert prior_build(dest) is None
    for text in ("one", "two", "two"):
        staging = make_build(tmp_path / "staging", text)
        wanted = snapshot(staging)
        publish(staging, dest, expected=prior_build(dest))
        assert snapshot(dest) == wanted
        assert [path.name for path in tmp_path.iterdir()] == ["build"]


def test_prior_build_returns_manifest_digest_without_writing(tmp_path: Path) -> None:
    dest = make_build(tmp_path / "build", "one")
    before = snapshot(tmp_path)
    assert prior_build(dest) == digest((dest / MANIFEST).read_bytes())
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize(
    "damage",
    [
        "edited",
        "extra",
        "missing",
        "directory",
        "link",
        "malformed",
        "no_manifest",
        "empty",
    ],
)
def test_unsafe_output_is_preserved(tmp_path: Path, damage: str) -> None:
    dest = make_build(tmp_path / "build", "one")
    expected = prior_build(dest)
    if damage == "edited":
        (dest / "catalog.mjs").write_text("my edit")
    elif damage == "extra":
        (dest / "notes.txt").write_text("mine")
    elif damage == "missing":
        (dest / "host.mjs").unlink()
    elif damage == "directory":
        (dest / "src").mkdir()
    elif damage == "link":
        target = tmp_path / "same.mjs"
        target.write_text("one")
        (dest / "catalog.mjs").unlink()
        (dest / "catalog.mjs").symlink_to(target)
    elif damage == "malformed":
        (dest / MANIFEST).write_text("{")
    elif damage == "no_manifest":
        (dest / MANIFEST).unlink()
    else:
        for path in dest.iterdir():
            path.unlink()
    staging = make_build(tmp_path / "staging", "two")
    before = snapshot(tmp_path)

    with pytest.raises(ValueError):
        prior_build(dest)
    with pytest.raises(ValueError):
        publish(staging, dest, expected=expected)
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize(
    "override",
    [
        {"schema": "s0ma-build-manifest@1"},
        {"language": "python"},
        {"runtime": "browser"},
        {"hashes": []},
        {"hashes": {}},
    ],
)
def test_wrong_manifest_is_rejected(tmp_path: Path, override: dict[str, object]) -> None:
    dest = make_build(tmp_path / "build", "one", **override)
    with pytest.raises(ValueError):
        prior_build(dest)


def test_linked_or_file_output_is_rejected(tmp_path: Path) -> None:
    real = make_build(tmp_path / "real", "one")
    link = tmp_path / "build"
    link.symlink_to(real, target_is_directory=True)
    dangling = tmp_path / "dangling"
    dangling.symlink_to(tmp_path / "nowhere")
    plain = tmp_path / "plain"
    plain.write_text("mine")
    for path in (link, dangling, plain):
        with pytest.raises(ValueError, match="not a file or link"):
            prior_build(path)


def test_output_changed_during_compile_is_rejected(tmp_path: Path) -> None:
    dest = tmp_path / "build"
    staging = make_build(tmp_path / "staging", "two")
    absent = prior_build(dest)
    make_build(dest, "one")
    before = snapshot(tmp_path)
    for expected in (absent, digest(b"older manifest")):
        with pytest.raises(ValueError, match="changed during compilation"):
            publish(staging, dest, expected=expected)
        assert snapshot(tmp_path) == before


def test_missing_output_does_not_match_an_expected_build(tmp_path: Path) -> None:
    staging = make_build(tmp_path / "staging", "two")
    with pytest.raises(ValueError, match="changed during compilation"):
        publish(staging, tmp_path / "build", expected=digest(b"deleted"))
    assert [path.name for path in tmp_path.iterdir()] == ["staging"]


@pytest.mark.parametrize("failure", [OSError, KeyboardInterrupt])
def test_failed_swap_restores_old_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: type[BaseException]
) -> None:
    dest = make_build(tmp_path / "build", "one")
    staging = make_build(tmp_path / "staging", "two")
    before = snapshot(tmp_path)
    rename = Path.rename

    def interrupted(self: Path, target: Path) -> Path:
        if self.name == "staging":
            assert not dest.exists()
            raise failure("interrupted")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", interrupted)
    with pytest.raises(failure, match="interrupted"):
        publish(staging, dest, expected=prior_build(dest))
    assert snapshot(tmp_path) == before


def test_file_added_just_before_swap_is_restored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dest = make_build(tmp_path / "build", "one")
    staging = make_build(tmp_path / "staging", "two")
    rename = Path.rename

    def late_edit(self: Path, target: Path) -> Path:
        if self.name == "build":
            (self / "notes.txt").write_text("mine")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", late_edit)
    with pytest.raises(ValueError, match="notes.txt"):
        publish(staging, dest, expected=prior_build(dest))
    assert (dest / "notes.txt").read_text() == "mine"
    assert (dest / "catalog.mjs").read_text() == "one"
    assert staging.is_dir()
    assert not (tmp_path / LOCK).exists()


def test_interrupted_publish_blocks_until_old_tree_is_recovered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dest = make_build(tmp_path / "build", "one")
    staging = make_build(tmp_path / "staging", "two")
    old = snapshot(dest)
    expected = prior_build(dest)
    lock = tmp_path / LOCK
    rename = Path.rename

    def only_first_move(self: Path, target: Path) -> Path:
        # Neither the swap nor its rollback can finish, as after a killed process.
        if self.name != "build":
            raise OSError("interrupted")
        return rename(self, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", only_first_move)
        with pytest.raises(ValueError, match="interrupted: if .* is missing, move"):
            publish(staging, dest, expected=expected)
    assert not dest.exists()
    assert snapshot(lock / "previous") == old

    with pytest.raises(ValueError, match="publication lock"):
        publish(staging, dest, expected=None)
    assert snapshot(lock / "previous") == old

    # Follow the diagnostic.
    (lock / "previous").rename(dest)
    lock.rmdir()
    assert snapshot(dest) == old
    assert prior_build(dest) == expected
    publish(staging, dest, expected=expected)
    assert (dest / "catalog.mjs").read_text() == "two"


def test_concurrent_publisher_fails_closed(tmp_path: Path) -> None:
    dest = make_build(tmp_path / "build", "one")
    staging = make_build(tmp_path / "staging", "two")
    (tmp_path / LOCK).mkdir()
    before = snapshot(tmp_path)
    with pytest.raises(ValueError, match="Another build may be running"):
        publish(staging, dest, expected=prior_build(dest))
    assert snapshot(tmp_path) == before


def test_cleanup_failure_keeps_new_build_and_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dest = make_build(tmp_path / "build", "one")
    staging = make_build(tmp_path / "staging", "two")
    expected = prior_build(dest)

    def refuse(self: Path, missing_ok: bool = False) -> None:
        raise PermissionError("busy")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", refuse)
        with pytest.raises(ValueError, match="new build is published"):
            publish(staging, dest, expected=expected)
    assert (dest / "catalog.mjs").read_text() == "two"
    assert prior_build(tmp_path / LOCK / "previous") == expected


def test_invalid_staging_is_rejected_before_locking(tmp_path: Path) -> None:
    dest = make_build(tmp_path / "build", "one")
    before = snapshot(tmp_path)
    with pytest.raises(ValueError, match="staging build is missing"):
        publish(tmp_path / "staging", dest, expected=prior_build(dest))
    assert snapshot(tmp_path) == before
