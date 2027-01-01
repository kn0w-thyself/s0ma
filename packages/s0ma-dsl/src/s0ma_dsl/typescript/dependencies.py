"""Collect preinstalled, self-contained npm packages for the TypeScript preview.

Nothing here uses the network or executes package code. The caller must check
separately that each returned JavaScript module is isolated.
"""

from __future__ import annotations

import json
import os
import re
import stat
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

NAME = re.compile(r"[a-z][a-z0-9_]*")
VERSION = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")

MAIN = "./index.js"
TYPES = "./index.d.ts"

# Node resolves these bare names to itself, never to node_modules.
BUILTINS = frozenset(
    [
        "assert",
        "async_hooks",
        "buffer",
        "child_process",
        "cluster",
        "console",
        "constants",
        "crypto",
        "dgram",
        "diagnostics_channel",
        "dns",
        "domain",
        "events",
        "fs",
        "http",
        "http2",
        "https",
        "inspector",
        "module",
        "net",
        "os",
        "path",
        "perf_hooks",
        "process",
        "punycode",
        "querystring",
        "readline",
        "repl",
        "stream",
        "string_decoder",
        "sys",
        "timers",
        "tls",
        "trace_events",
        "tty",
        "url",
        "util",
        "v8",
        "vm",
        "wasi",
        "worker_threads",
        "zlib",
    ]
)

# Anything outside these fields may change resolution or need a host capability.
ALLOWED_FIELDS = frozenset(
    [
        "name",
        "version",
        "description",
        "keywords",
        "author",
        "contributors",
        "maintainers",
        "license",
        "repository",
        "bugs",
        "homepage",
        "funding",
        "type",
        "main",
        "types",
        "exports",
        "files",
        "sideEffects",
        "engines",
        "scripts",
        "devDependencies",
        "packageManager",
        "publishConfig",
        "private",
    ]
)
DEPENDENCY_FIELDS = (
    "dependencies",
    "peerDependencies",
    "peerDependenciesMeta",
    "optionalDependencies",
    "bundledDependencies",
    "bundleDependencies",
)
INSTALL_SCRIPTS = ("preinstall", "install", "postinstall")

LICENSES = {
    "MIT": re.compile(r"Permission is hereby granted, free of charge", re.IGNORECASE),
    "ISC": re.compile(
        r"Permission to use, copy, modify,? and(?:/or)? distribute this software", re.IGNORECASE
    ),
}


def _entry(parent: Path, name: str, *, directory: bool = False) -> Path:
    """Return an exactly spelled, unlinked child of an already checked directory."""
    path = parent / name
    try:
        # A case-insensitive filesystem would otherwise accept another spelling.
        if name not in os.listdir(parent):
            raise ValueError(f"{path}: missing, install the pinned npm dependencies first")
        mode = path.lstat().st_mode
        resolved = path.resolve(strict=True)
    except OSError as exc:
        raise ValueError(f"{path}: cannot inspect npm dependency: {exc}") from exc
    if stat.S_ISLNK(mode) or resolved != path:
        raise ValueError(f"{path}: linked npm dependency paths are unsupported")
    if directory and not stat.S_ISDIR(mode):
        raise ValueError(f"{path}: expected a directory")
    if not directory and not stat.S_ISREG(mode):
        raise ValueError(f"{path}: expected a regular file")
    return path


def _read(path: Path) -> str:
    """Decode without newline or BOM translation, so encoding restores the bytes."""
    try:
        text = path.read_bytes().decode("utf-8")
    except OSError as exc:
        raise ValueError(f"{path}: cannot read npm dependency: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path}: expected UTF-8 text") from exc
    if "\x00" in text:
        raise ValueError(f"{path}: unexpected NUL")
    if not text.strip():
        raise ValueError(f"{path}: empty file")
    return text


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate object key")
    return result


def _reject_constant(token: str) -> object:
    raise ValueError(f"invalid number {token}")


def _read_manifest(path: Path) -> dict[str, object]:
    text = _read(path)
    try:
        data: object = json.loads(text, object_pairs_hook=_unique, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return data


def _pinned_version(project: dict[str, object], name: str, path: Path) -> str:
    dependencies = project.get("dependencies")
    if not isinstance(dependencies, dict) or name not in dependencies:
        raise ValueError(f"{path}: {name} is not listed in dependencies")
    for field in ("devDependencies", "optionalDependencies", "peerDependencies"):
        other = project.get(field)
        if isinstance(other, dict) and name in other:
            raise ValueError(f"{path}: {name} is also listed in {field}")
    version = dependencies[name]
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise ValueError(f"{path}: {name} needs an exact x.y.z version, got {version!r}")
    return version


def _check_entry_points(manifest: dict[str, object], path: Path) -> None:
    for field, target in (("main", MAIN), ("types", TYPES)):
        if field in manifest:
            if manifest[field] not in (target, target.removeprefix("./")):
                raise ValueError(f"{path}: {field} must be {target}, got {manifest[field]!r}")
        elif "exports" not in manifest:
            raise ValueError(f"{path}: {field} must be {target}")
    if "exports" not in manifest:
        return
    exports = manifest["exports"]
    if isinstance(exports, dict) and list(exports) == ["."]:
        exports = exports["."]
    conditions = {"default": exports} if isinstance(exports, str) else exports
    if (
        not isinstance(conditions, dict)
        or conditions.keys() - {"types", "import", "default"}
        or not conditions.keys() & {"import", "default"}
    ):
        raise ValueError(f"{path}: exports must expose only the package root")
    for condition, value in conditions.items():
        target = TYPES if condition == "types" else MAIN
        if value != target:
            raise ValueError(f"{path}: exports {condition} must be {target}, got {value!r}")
    if "types" not in conditions and "types" not in manifest:
        raise ValueError(f"{path}: types must be {TYPES}")


def _check_manifest(manifest: dict[str, object], name: str, version: str, path: Path) -> str:
    """Validate an installed package.json and return its license identifier."""
    for field, expected in (("name", name), ("version", version), ("type", "module")):
        if manifest.get(field) != expected:
            raise ValueError(f"{path}: expected {field} {expected!r}, got {manifest.get(field)!r}")
    for field in DEPENDENCY_FIELDS:
        value = manifest.get(field, {})
        if value is not False and value not in ({}, []):
            raise ValueError(f"{path}: {field} are unsupported, the package must stand alone")
    unsupported = sorted(manifest.keys() - ALLOWED_FIELDS - set(DEPENDENCY_FIELDS))
    if unsupported:
        raise ValueError(f"{path}: unsupported package fields {', '.join(unsupported)}")
    scripts = manifest.get("scripts", {})
    if not isinstance(scripts, dict):
        raise ValueError(f"{path}: scripts must be an object")
    for script in INSTALL_SCRIPTS:
        if script in scripts:
            raise ValueError(f"{path}: {script} scripts are unsupported")
    _check_entry_points(manifest, path)
    license_id = manifest.get("license")
    if not isinstance(license_id, str) or license_id not in LICENSES:
        raise ValueError(f"{path}: license must be MIT or ISC, got {license_id!r}")
    return license_id


def _collect_package(modules: Path, name: str, version: str) -> dict[str, str]:
    package = _entry(modules, name, directory=True)
    manifest_path = _entry(package, "package.json")
    license_id = _check_manifest(_read_manifest(manifest_path), name, version, manifest_path)
    for unsafe in ("node_modules", "binding.gyp"):
        if os.path.lexists(package / unsafe):
            raise ValueError(f"{package / unsafe}: the package must stand alone")

    javascript = _read(_entry(package, "index.js"))
    types_path = _entry(package, "index.d.ts")
    types = _read(types_path)
    license_path = _entry(package, "LICENSE")
    license_text = _read(license_path)
    if not LICENSES[license_id].search(" ".join(license_text.split())):
        raise ValueError(f"{license_path}: text does not match the declared {license_id} license")
    return {
        f"__npm_{name}.mjs": javascript,
        f"__npm_{name}.d.mts": types,
        f"__npm_{name}.LICENSE": license_text,
        f"__npm_{name}.version": f"{name}@{version}\n",
    }


def collect(root: Path, names: set[str]) -> dict[str, str]:
    """Return flat vendored files for the named, exactly pinned npm packages."""
    if not names:
        return {}
    root = root.resolve()
    project_path = root / "package.json"
    for name in sorted(names):
        if not NAME.fullmatch(name):
            raise ValueError(
                f"{project_path}: unsupported npm package name {name!r}, "
                "use a lowercase unscoped identifier"
            )
        if name in BUILTINS or name == "node_modules":
            raise ValueError(f"{project_path}: npm package name {name!r} is reserved by Node")
    project = _read_manifest(_entry(root, "package.json"))
    versions = {name: _pinned_version(project, name, project_path) for name in sorted(names)}
    modules = _entry(root, "node_modules", directory=True)
    files: dict[str, str] = {}
    for name, version in versions.items():
        files.update(_collect_package(modules, name, version))
    return files
