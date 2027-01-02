"""Snapshot the locked, installed npm closure used by experimental Node ESM.

Nothing here uses the network or executes package code. Declared ranges are only
compared with the lockfile as text here. The companion checks semver ranges
and static ESM resolution against this inventory.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from s0ma_dsl.typescript.dependencies import BUILTINS, INSTALL_SCRIPTS, _entry, _unique

if TYPE_CHECKING:
    from pathlib import Path

SCHEMA = "s0ma-npm@2-experiment"
INSTALL = "run npm ci --ignore-scripts"

MAX_PACKAGES = 256
MAX_ENTRIES = 20_000
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024
MAX_TYPES_BYTES = 32 * 1024 * 1024

IDENTIFIER = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")
NAME = re.compile(r"(?:@[a-z0-9~-][a-z0-9._~-]*/)?[a-z0-9~-][a-z0-9._~-]*")
# No segment may start with a dot, which also excludes traversal.
SUBPATH = re.compile(r"(?:/[A-Za-z0-9_@$~+-][A-Za-z0-9._@$~+-]*)*")
VERSION = re.compile(r"[0-9]+[.][0-9]+[.][0-9]+(?:[-+][0-9A-Za-z.+-]+)?")
# Without a colon or slash this cannot be an alias, URL, git, file or link.
RANGE = re.compile(r"[0-9A-Za-z.*^~<>=|+ -]*")
DECLARATIONS = (".d.ts", ".d.mts", ".d.cts")


@dataclass
class _Budget:
    """Totals across the closure, so many small packages cannot evade a limit."""

    entries: int = 0
    size: int = 0
    types: int = 0


@dataclass(frozen=True)
class _Ranges:
    required: dict[str, str]
    optional: dict[str, str]
    peer: dict[str, str]
    optional_peers: frozenset[str]


def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _read(path: Path) -> bytes:
    try:
        with path.open("rb") as stream:
            data = stream.read(MAX_FILE_BYTES + 1)
    except OSError as exc:
        raise ValueError(f"{path}: cannot read npm file: {exc}") from exc
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(f"{path}: exceeds the {MAX_FILE_BYTES} byte file limit")
    return data


def _text(data: bytes, path: Path) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path}: expected UTF-8 text") from exc


def _object(text: str, path: Path) -> dict[str, Any]:
    try:
        data: object = json.loads(text, object_pairs_hook=_unique)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return data


def _table(owner: dict[str, Any], field: str, where: str) -> dict[str, str]:
    value = owner.get(field, {})
    if not isinstance(value, dict) or not all(isinstance(v, str) for v in value.values()):
        raise ValueError(f"{where}: {field} must map package names to version ranges")
    return value


def _ranges(owner: dict[str, Any], where: str) -> _Ranges:
    """Read ranges from a manifest or lock entry in one comparable form."""
    optional = _table(owner, "optionalDependencies", where)
    dependencies = _table(owner, "dependencies", where)
    peer = _table(owner, "peerDependencies", where)
    meta = owner.get("peerDependenciesMeta", {})
    if not isinstance(meta, dict):
        raise ValueError(f"{where}: peerDependenciesMeta must be an object")
    return _Ranges(
        # npm gives optionalDependencies precedence over a repeated name.
        {name: value for name, value in dependencies.items() if name not in optional},
        optional,
        peer,
        frozenset(
            name
            for name in peer
            if isinstance(meta.get(name), dict) and meta[name].get("optional") is True
        ),
    )


def _check_name(name: str, where: str) -> None:
    if not NAME.fullmatch(name) or name == "node_modules":
        raise ValueError(f"{where}: unsupported npm package name {name!r}")
    if name in BUILTINS:
        raise ValueError(f"{where}: npm package name {name!r} is reserved by Node")


def _package_name(local: str, specifier: str) -> str:
    where = f"import {local!r} from {specifier!r}"
    if not IDENTIFIER.fullmatch(local):
        raise ValueError(f"{where}: the local name must be an ASCII identifier")
    parts = specifier.split("/")
    name = "/".join(parts[: 2 if specifier.startswith("@") else 1])
    _check_name(name, where)
    if not SUBPATH.fullmatch(specifier[len(name) :]) or "node_modules" in parts:
        raise ValueError(f"{where}: use a bare npm package name with an optional subpath")
    return name


def _resolve(root: Path, packages: dict[str, Any], parent: str, name: str) -> str | None:
    """Return the directory Node selects, never searching above the project root."""
    base = parent
    while True:
        if base.rpartition("/")[2] != "node_modules":
            found = f"{base}/node_modules/{name}".lstrip("/")
            entry = packages.get(found)
            if os.path.lexists(root / found):
                if entry is None:
                    raise ValueError(f"{root / found}: not in package-lock.json, {INSTALL}")
                return found
            if entry is not None and not (
                isinstance(entry, dict)
                and any(entry.get(flag) is True for flag in ("optional", "devOptional", "dev"))
            ):
                raise ValueError(f"{root / found}: locked but not installed, {INSTALL}")
        if not base:
            return None
        base = base.rpartition("/")[0]


def _children(folder: Path) -> list[tuple[str, int]]:
    try:
        if folder.resolve(strict=True) != folder:
            raise ValueError(f"{folder}: linked npm dependency paths are unsupported")
        return [(name, (folder / name).lstat().st_mode) for name in sorted(os.listdir(folder))]
    except OSError as exc:
        raise ValueError(f"{folder}: cannot inspect npm dependency: {exc}") from exc


def _scan(
    package: Path, budget: _Budget, *, dist: bool = False, declarations_only: bool = False,
) -> tuple[dict[str, str], dict[str, str]]:
    """Inventory files and types. Projected type packages never open runtime payloads."""
    files: dict[str, str] = {}
    types: dict[str, str] = {}
    folders = [""]
    while folders:
        folder = folders.pop()
        for name, mode in _children(package / folder):
            relative = folder + name
            path = package / relative
            budget.entries += 1
            if budget.entries > MAX_ENTRIES:
                raise ValueError(f"{path}: npm closure exceeds {MAX_ENTRIES} files and folders")
            if not name.isprintable() or "\\" in name:
                raise ValueError(f"{package}: unsupported file name {relative!r}")
            if stat.S_ISLNK(mode):
                raise ValueError(f"{path}: linked npm dependency paths are unsupported")
            if name.lower() == "node_modules":
                # Packages in the top one are walked separately when they are used.
                if not dist and relative == "node_modules" and stat.S_ISDIR(mode):
                    continue
                raise ValueError(f"{path}: embedded node_modules are unsupported")
            if stat.S_ISDIR(mode):
                folders.append(f"{relative}/")
                continue
            if not stat.S_ISREG(mode):
                raise ValueError(f"{path}: expected a regular file")
            if declarations_only and not (
                name == "package.json" or name.endswith(DECLARATIONS)
                or (not folder and re.fullmatch(
                    r"(?:licen[sc]es?|copying|copyright|notice|third[-_ ]?party[-_ ]?notices?)"
                    r"(?:[.-](?:md|txt|rst|mit|apache(?:-2\.0)?))?", name, re.I
                ))
            ):
                continue
            if name.lower().endswith(".node") or name.lower() == "binding.gyp":
                raise ValueError(f"{path}: native addons are unsupported")
            data = _read(path)
            budget.size += len(data)
            if budget.size > MAX_TOTAL_BYTES:
                raise ValueError(f"{path}: npm closure exceeds {MAX_TOTAL_BYTES} bytes")
            files[relative] = _digest(data)
            if name == "package.json" or name.endswith(DECLARATIONS):
                budget.types += len(data)
                if budget.types > MAX_TYPES_BYTES:
                    raise ValueError(f"{path}: npm declarations exceed {MAX_TYPES_BYTES} bytes")
                types[relative] = _text(data, path)
    if not dist and "package.json" not in files:
        raise ValueError(f"{package}: missing package.json, {INSTALL}")
    return files, types


def _check_locked(entry: object, name: str, where: str) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise ValueError(f"{where}: lock entry must be an object")
    resolved = entry.get("resolved", "https://")
    if (
        entry.get("link")
        or not isinstance(resolved, str)
        or not resolved.startswith(("https://", "http://"))
    ):
        raise ValueError(f"{where}: local, linked and git packages are unsupported")
    if entry.get("name", name) != name:
        raise ValueError(f"{where}: expected {name!r}, got {entry['name']!r}")
    if entry.get("hasInstallScript"):
        raise ValueError(f"{where}: packages with install scripts are unsupported")
    version = entry.get("version")
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise ValueError(f"{where}: expected an exact locked version, got {version!r}")
    return entry


def _check_manifest(
    manifest: dict[str, Any], entry: dict[str, Any], name: str, where: str
) -> _Ranges:
    for field, expected in (("name", name), ("version", entry["version"])):
        if manifest.get(field) != expected:
            raise ValueError(
                f"{where}: expected {field} {expected!r}, got {manifest.get(field)!r}, {INSTALL}"
            )
    scripts = manifest.get("scripts", {})
    if not isinstance(scripts, dict):
        raise ValueError(f"{where}: scripts must be an object")
    if manifest.get("gypfile") or any(script in scripts for script in INSTALL_SCRIPTS):
        raise ValueError(f"{where}: native builds and install scripts are unsupported")
    ranges = _ranges(manifest, where)
    if ranges != _ranges(entry, f"package-lock.json entry for {where}"):
        raise ValueError(f"{where}: dependency ranges differ from package-lock.json, {INSTALL}")
    return ranges


def _registry_target(name: str, wanted: str, where: str) -> tuple[str, str]:
    """npm aliases retain their installed directory but pin a different manifest name."""
    if wanted.startswith("npm:"):
        target, separator, wanted = wanted[4:].rpartition("@")
        if not separator or not wanted:
            raise ValueError(f"{where}: npm alias {name} needs a registry version range")
        _check_name(target, where)
        name = target
    if not RANGE.fullmatch(wanted):
        raise ValueError(f"{where}: {name} needs a registry version range, got {wanted!r}")
    return name, wanted


def _types_name(name: str) -> str:
    return "@types/" + name.removeprefix("@").replace("/", "__")


def snapshot(
    root: Path, imports: dict[str, dict[str, str]], *, node_types: bool = True,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Return the npm closure record and its virtual TypeScript files."""
    root = root.resolve()
    project_path = _entry(root, "package.json")
    lock_path = _entry(root, "package-lock.json")
    project_bytes = _read(project_path)
    project = _object(_text(project_bytes, project_path), project_path)
    lock_bytes = _read(lock_path)
    lock = _object(_text(lock_bytes, lock_path), lock_path)
    packages = lock.get("packages")
    if lock.get("lockfileVersion") not in (2, 3) or not isinstance(packages, dict):
        raise ValueError(f"{lock_path}: expected lockfileVersion 2 or 3 with a packages table")
    declared = _ranges(project, str(project_path))
    locked_root = packages.get("")
    if not isinstance(locked_root, dict) or _ranges(locked_root, str(lock_path)) != declared:
        raise ValueError(
            f"{lock_path}: dependencies differ from package.json {sorted(declared.required)}, "
            "run npm install to update it"
        )

    # Each edge is the importing directory, package name, range and whether it is required.
    pending: list[tuple[str, str, str, bool]] = []
    companions = {"@types/node"} if node_types else set()
    for local, binding in sorted(imports.items()):
        specifier = binding["from"]
        name = _package_name(local, specifier)
        if name == project.get("name"):
            raise ValueError(f"{name}: project self-references are unsupported")
        if name not in declared.required:
            raise ValueError(f"{project_path}: {name} is not listed in dependencies")
        pending.append(("", name, declared.required[name], True))

        companions.add(_types_name(name))
    dev = _table(project, "devDependencies", str(project_path))
    locked_dev = _table(locked_root, "devDependencies", str(lock_path))
    for name in sorted(companions):
        if name in declared.required:
            pending.append(("", name, declared.required[name], True))
        elif name in dev:
            if locked_dev.get(name) != dev[name]:
                raise ValueError(f"{lock_path}: {name} range differs from package.json")
            pending.append(("", name, dev[name], True))

    edges: dict[tuple[str, str], dict[str, Any]] = {}
    budget = _Budget()
    peers: dict[str, set[str]] = {}
    closure: dict[str, dict[str, Any]] = {}
    virtual: dict[str, str] = {}
    while pending:
        parent, name, wanted, required = pending.pop()
        importer = str(root / parent / "package.json")
        _check_name(name, importer)
        actual, wanted = _registry_target(name, wanted, importer)
        folder = _resolve(root, packages, parent, name)
        edge = edges.setdefault(
            (parent, name), {"parent": parent, "name": name, "folder": folder, "ranges": []}
        )
        if wanted not in edge["ranges"]:
            edge["ranges"].append(wanted)
        if folder is None:
            if required:
                raise ValueError(f"{importer}: dependency {name} is not installed, {INSTALL}")
            continue
        if folder in closure:
            if closure[folder]["name"] != actual:
                raise ValueError(f"{importer}: inconsistent alias for {name}")
            continue
        if len(closure) >= MAX_PACKAGES:
            raise ValueError(f"{importer}: npm closure exceeds {MAX_PACKAGES} packages")
        entry = _check_locked(packages[folder], actual, f"{lock_path}: {folder}")
        package = root
        for part in folder.split("/"):
            package = _entry(package, part, directory=True)
        files, types = _scan(package, budget)
        manifest_path = package / "package.json"
        manifest = _object(types["package.json"], manifest_path)
        ranges = _check_manifest(manifest, entry, actual, str(manifest_path))
        peers[folder] = ranges.peer.keys() - ranges.required.keys() - ranges.optional.keys()
        closure[folder] = {
            "name": actual, "version": entry["version"], "files": dict(sorted(files.items()))
        }
        virtual.update({f"{folder}/{path}": text for path, text in types.items()})
        pending += [(folder, dep, value, True) for dep, value in ranges.required.items()]
        pending += [(folder, dep, value, False) for dep, value in ranges.optional.items()]
        pending += [
            (folder, dep, value, dep not in ranges.optional_peers)
            for dep, value in ranges.peer.items()
        ]
    # A peer belongs to the host. A nested copy can pass every semver
    # check and still split the runtime identity seen by the host and plugin.
    host_ranges = {**declared.peer, **declared.required, **declared.optional}
    consumers = list(edges.values())
    while consumers:
        edge = consumers.pop()
        host = edge["parent"]
        plugin = edge["folder"]
        if not plugin:
            continue
        for name in sorted(peers[plugin]):
            provider = edges[plugin, name]["folder"]
            if _resolve(root, packages, host, name) != provider:
                raise ValueError(f"{plugin}: incompatible {name} peer in {host or 'app'}")
            if not host and name in host_ranges and ("", name) not in edges:
                # A host declaration still constrains a peer used indirectly.
                actual, wanted = _registry_target(name, host_ranges[name], str(project_path))
                if provider is None:
                    if name in declared.required or (
                        name in declared.peer and name not in declared.optional_peers
                    ):
                        raise ValueError(f"{project_path}: missing required peer {name}")
                    continue
                if closure[provider]["name"] != actual:
                    raise ValueError(f"{project_path}: inconsistent peer alias for {name}")
                edges["", name] = {
                    "parent": "", "name": name, "folder": provider, "ranges": [wanted],
                }
                consumers.append(edges["", name])
    record = {
        "schema": SCHEMA,
        "imports": dict(sorted(imports.items())),
        "packages": dict(sorted(closure.items())),
        "edges": [edges[key] for key in sorted(edges)],
        "manifest": _digest(project_bytes),
        "lock": _digest(lock_bytes),
    }
    return record, dict(sorted(virtual.items()))
