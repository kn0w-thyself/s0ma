"""Record every code file of a TypeScript project before any of it is migrated."""

from __future__ import annotations

import hashlib
import os
import re
import stat
import tempfile
from contextlib import suppress
from pathlib import Path, PurePosixPath
from typing import Any

from s0ma_dsl.typescript.compiler import encoded

_SCHEMA = "s0ma-typescript-roster@1-experiment"
_SKIPPED = frozenset({".git", ".s0ma", "node_modules"})
_CODE = frozenset({
    ".ts", ".mts", ".cts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".s0ma",
})
_TEST = re.compile(r".*\.(test|spec)(\.d)?\.[^.]+", re.IGNORECASE | re.DOTALL)
_CONFIG = re.compile(
    r".+\.(json|jsonc|json5|ya?ml|toml|lock|lockb)"
    r"|.+\.config\.[cm]?[jt]s|\.[\w-]+rc(\.[cm]?js)?|\.node-version",
    re.IGNORECASE,
)
_MAX_ENTRIES = 20_000
_MAX_BYTES = 64 * 1024 * 1024


def inventory(
    root: Path, source_root: str = "src", test_root: str = "tests"
) -> tuple[dict[str, Any], dict[str, bytes], dict[str, bytes]]:
    """Return the roster, then source and test bytes by project path. Never writes."""
    base = _project(root)
    source, test = _subdirectory(source_root), _subdirectory(test_root)
    _require_disjoint(source, test)
    paths, directories = _scan(base)
    if "package.json" not in paths:
        raise ValueError(f"{base}: expected a regular package.json")
    if source.as_posix() not in directories:
        raise ValueError(f"{base / source}: source root is not a scanned directory")
    # Tests may all be colocated, but an existing root must not be silently ignored.
    if test.as_posix() not in directories and os.path.lexists(base / test):
        raise ValueError(f"{base / test}: test root is not a scanned directory")

    files: list[dict[str, str]] = []
    contents: dict[str, dict[str, bytes]] = {"source": {}, "test": {}}
    remaining = _MAX_BYTES
    for path in sorted(paths):
        role = _role(PurePosixPath(path), source, test)
        if role is None:
            continue
        data = _read(base / path, paths[path], remaining)
        remaining -= len(data)
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
        files.append({"path": path, "role": role, "sha256": digest})
        if role in contents:
            contents[role][path] = data
    roster: dict[str, Any] = {
        "schema": _SCHEMA,
        "source_root": source.as_posix(),
        "test_root": test.as_posix(),
        "files": files,
        # The rule, not the matches: registering must not change the next roster.
        "excluded": sorted(_SKIPPED),
    }
    return roster, contents["source"], contents["test"]


def register(root: Path, roster: dict[str, Any]) -> None:
    """Create the roster file if the project still matches. Never replace another one."""
    base = _project(root)
    source_root, test_root = roster.get("source_root"), roster.get("test_root")
    if not isinstance(source_root, str) or not isinstance(test_root, str):
        raise ValueError("Malformed roster: expected source_root and test_root")
    current = inventory(base, source_root, test_root)[0]
    if current != roster:
        raise ValueError(f"{base}: project changed since the inventory; run it again")
    payload = encoded(current).encode()
    directory = base / ".s0ma"
    with suppress(FileExistsError):
        directory.mkdir()
    _require_directory(directory)
    target = directory / "typescript-roster.json"
    if not os.path.lexists(target):
        handle, name = tempfile.mkstemp(dir=directory, prefix=".typescript-roster-")
        temp = Path(name)
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            # Unlike a rename, a hard link never replaces a file that just appeared.
            with suppress(FileExistsError):
                os.link(temp, target)
        finally:
            temp.unlink(missing_ok=True)
    registered(base, current)


def registered(root: Path, roster: dict[str, Any]) -> bool:
    """An existing registration is a precondition, never an implicit refresh."""
    directory = root / ".s0ma"
    if not os.path.lexists(directory):
        return False
    _require_directory(directory)
    target = directory / "typescript-roster.json"
    if not os.path.lexists(target):
        return False
    payload = encoded(roster).encode()
    info = target.lstat()
    if _linked(info) or not stat.S_ISREG(info.st_mode):
        raise ValueError(f"{target}: expected a regular file, not a link or directory")
    if info.st_size != len(payload) or _read(target, info, len(payload)) != payload:
        raise ValueError(f"{target}: a different roster exists; review and remove it first")
    return True


def _linked(info: os.stat_result) -> bool:
    # Windows junctions look like directories but carry the reparse attribute.
    attributes = getattr(info, "st_file_attributes", 0)
    return stat.S_ISLNK(info.st_mode) or bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _require_directory(path: Path) -> None:
    info = path.lstat()
    if _linked(info) or not stat.S_ISDIR(info.st_mode):
        raise ValueError(f"{path}: expected a directory, not a file or link")


def _project(root: Path) -> Path:
    _require_directory(root)
    return root.resolve()


def _subdirectory(value: str) -> PurePosixPath:
    path = PurePosixPath(value)
    unsafe = path.is_absolute() or ".." in path.parts or re.search(r"[\\:\x00-\x1f]", value)
    if unsafe or not path.parts:
        raise ValueError(f"{value!r}: expected a directory inside the project")
    return path


def _require_disjoint(source: PurePosixPath, test: PurePosixPath) -> None:
    # Ignore case, since both spellings can name one directory.
    first = [part.casefold() for part in source.parts]
    second = [part.casefold() for part in test.parts]
    shared = min(len(first), len(second))
    if first[:shared] == second[:shared]:
        raise ValueError(f"Source root {source} and test root {test} overlap")


def _scan(base: Path) -> tuple[dict[str, os.stat_result], set[str]]:
    """Return regular files and directories by project path, without following links."""
    files: dict[str, os.stat_result] = {}
    directories: set[str] = set()
    todo = [base]
    while todo:
        for item in todo.pop().iterdir():
            if item.name.casefold() in _SKIPPED:
                continue
            if len(files) + len(directories) >= _MAX_ENTRIES:
                raise ValueError(f"{base}: more than {_MAX_ENTRIES} entries to scan")
            info = item.lstat()
            if "\\" in item.name or ":" in item.name:
                raise ValueError(f"{item}: nonportable path component")
            path = item.relative_to(base).as_posix()
            path.encode("utf-8")  # An undecodable name raises ValueError here.
            if _linked(info):
                raise ValueError(f"{item}: linked inputs are unsupported")
            if stat.S_ISDIR(info.st_mode):
                directories.add(path)
                todo.append(item)
            elif stat.S_ISREG(info.st_mode):
                files[path] = info
            else:
                raise ValueError(f"{item}: special files are unsupported")
    return files, directories


def _role(path: PurePosixPath, source: PurePosixPath, test: PurePosixPath) -> str | None:
    code = path.suffix.lower() in _CODE
    if path.is_relative_to(test):
        return "test" if code else "asset"
    if path.is_relative_to(source):
        if not code:
            return "asset"
        return "test" if _TEST.fullmatch(path.name) else "source"
    if len(path.parts) == 1 and _CONFIG.fullmatch(path.name):
        return "config"
    return "outside" if code else None


def _read(path: Path, info: os.stat_result, limit: int) -> bytes:
    """Read at most ``limit`` bytes of the same file that was inspected."""
    with path.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError(f"{path}: file changed during the scan")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{path}: exceeds the remaining limit of {limit} bytes")
    return data
