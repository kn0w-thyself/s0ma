"""Publish a verified TypeScript build, replacing only an intact earlier build."""

from __future__ import annotations

import hashlib
import json
import stat
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

_MANIFEST = "build.s0ma.json"
_TARGET = {
    "schema": "s0ma-build-manifest@2-experiment",
    "language": "typescript",
    "runtime": "node",
}


def prior_build(dest: Path) -> str | None:
    """Return the manifest digest of an intact build, or None when there is no output.

    Anything else at ``dest`` raises ValueError. This never writes.
    """
    dest = _anchor(dest)
    return _inventory(dest)[0] if _present(dest) else None


def require_unlocked(dest: Path) -> None:
    """Even a read-only cache hit must not mask an interrupted publication."""
    dest = _anchor(dest)
    lock = dest.with_name(f".{dest.name}.s0ma-lock")
    if _present(lock):
        raise ValueError(_recovery(dest, lock))


def publish(staging: Path, dest: Path, *, expected: str | None) -> None:
    """Move a verified staging tree to ``dest`` if it still holds the ``expected`` build.

    ``expected`` is the result of ``prior_build`` from before compilation. Both paths
    must be on one filesystem. The earlier build waits inside the lock directory during
    the swap, so a killed process leaves it recoverable and blocks later publishers.
    """
    staging, dest = _anchor(staging), _anchor(dest)
    if prior_build(staging) is None:
        raise ValueError(f"{staging}: staging build is missing")
    lock = dest.with_name(f".{dest.name}.s0ma-lock")
    backup = lock / "previous"
    try:
        lock.mkdir()
    except FileExistsError as exc:
        raise ValueError(_recovery(dest, lock)) from exc
    names: list[str] = []
    try:
        _require_expected(dest, prior_build(dest), expected)
        if expected is not None:
            dest.rename(backup)
            # Check again where other publishers cannot reach it: an edit may have
            # landed between the first check and the move.
            digest, names = _inventory(backup)
            _require_expected(dest, digest, expected)
        staging.rename(dest)
    except BaseException:
        _roll_back(dest, lock)
        raise
    try:
        if expected is not None:
            # Remove verified names only. An unexpected file makes rmdir fail.
            for name in names:
                (backup / name).unlink()
            backup.rmdir()
        lock.rmdir()
    except OSError as exc:
        raise ValueError(
            f"{dest}: the new build is published, but cleanup failed: {exc}. "
            f"Check and remove {lock} before building again."
        ) from exc


def _anchor(path: Path) -> Path:
    """Fix the parent location without following a link at the final component."""
    if path.name in ("", ".."):
        raise ValueError(f"{path}: choose a named build directory")
    return path.parent.resolve() / path.name


def _present(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _require_expected(dest: Path, actual: str | None, expected: str | None) -> None:
    if actual != expected:
        raise ValueError(f"{dest}: output changed during compilation; build again")


def _inventory(tree: Path) -> tuple[str, list[str]]:
    """Return the manifest digest and file names of an intact, flat build."""
    info = tree.lstat()
    # Windows junctions look like directories but carry the reparse attribute.
    reparse = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    if not stat.S_ISDIR(info.st_mode) or reparse:
        raise ValueError(f"{tree}: expected a build directory, not a file or link")
    names = set()
    for entry in tree.iterdir():
        if not stat.S_ISREG(entry.lstat().st_mode):
            raise ValueError(f"{entry}: unmanaged directory, link or special file in output")
        names.add(entry.name)
    if _MANIFEST not in names:
        raise ValueError(f"{tree}: not a s0ma build, {_MANIFEST} is missing")
    raw = (tree / _MANIFEST).read_bytes()
    try:
        manifest: object = json.loads(raw)
    except ValueError as exc:
        raise ValueError(f"{tree}: malformed {_MANIFEST}: {exc}") from exc
    if not isinstance(manifest, dict) or any(
        manifest.get(key) != value for key, value in _TARGET.items()
    ):
        raise ValueError(f"{tree}: output belongs to a different target or schema")
    hashes = manifest.get("hashes")
    if not isinstance(hashes, dict) or not hashes or _MANIFEST in hashes:
        raise ValueError(f"{tree}: malformed hashes in {_MANIFEST}")
    different = names ^ {_MANIFEST, *hashes}
    if different:
        raise ValueError(f"{tree}: unmanaged or missing files: {', '.join(sorted(different))}")
    for name, digest in hashes.items():
        if _digest((tree / name).read_bytes()) != digest:
            raise ValueError(f"{tree / name}: content differs from the build manifest")
    return _digest(raw), sorted(names)


def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _roll_back(dest: Path, lock: Path) -> None:
    backup = lock / "previous"
    try:
        if _present(backup):
            if _present(dest):
                raise FileExistsError(f"{dest}: output appeared during publication")
            backup.rename(dest)
        lock.rmdir()
    except OSError as exc:
        raise ValueError(_recovery(dest, lock)) from exc


def _recovery(dest: Path, lock: Path) -> str:
    return (
        f"{dest}: publication lock {lock} exists. Another build may be running. "
        f"If none is, an earlier one was interrupted: if {dest} is missing, move "
        f"{lock / 'previous'} back to it when present. "
        f"Then check and remove {lock} and build again."
    )
