"""Discover a project's compiler target from its configuration files, as data only."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from s0ma_dsl.discovery import is_regular_file

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

_MODES = ("migration", "dev", "strict", "release")
_TYPESCRIPT_KEYS = frozenset(
    {"language", "runtime", "source_roots", "test_roots", "build_dir", "mode", "imports"}
)


class TargetError(ValueError):
    """A project's target configuration is malformed, ambiguous or unsupported."""


@dataclass(frozen=True)
class ProjectTarget:
    """The configured target and its raw s0ma settings."""

    root: Path
    language: Literal["python", "typescript"]
    runtime: Literal["python", "node"]
    settings: dict[str, object]


def discover_target(start: Path, *, explicit: bool = False) -> ProjectTarget | None:
    """Return the nearest configured target, or None when nothing is configured.

    ``start`` may be a directory, a file, or an unsaved file that does not exist
    yet. With ``explicit``, it must be a directory and only it is inspected.
    """
    path = start.resolve()
    if explicit:
        if not path.is_dir():
            raise TargetError(f"{path}: explicit project root is not a directory")
        return _inspect(path)
    folder = path if path.is_dir() else path.parent
    for candidate in (folder, *folder.parents):
        target = _inspect(candidate)
        if target is not None:
            return target
    return None


def _inspect(folder: Path) -> ProjectTarget | None:
    pyproject = folder / "pyproject.toml"
    package = folder / "package.json"
    tool = _load(pyproject, tomllib.loads).get("tool")
    python: dict[str, object] = tool if isinstance(tool, dict) else {}
    node = _load(package, _package_object)
    if "s0ma" in python and "s0ma" in node:
        raise TargetError(
            f"{folder}: conflicting s0ma configuration in pyproject.toml "
            "and package.json; keep only one"
        )
    if "s0ma" in python:
        return _python_target(pyproject, python["s0ma"])
    if "s0ma" in node:
        return _typescript_target(package, node)
    return None


def _package_object(text: str) -> object:
    def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate configuration key {key!r}")
            result[key] = value
        return result

    return json.loads(text, object_pairs_hook=unique)


def _load(path: Path, parse: Callable[[str], object]) -> dict[str, object]:
    try:
        if not is_regular_file(path):
            return {}
        data = parse(path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise TargetError(f"{path}: cannot read configuration: {exc}") from exc
    if not isinstance(data, dict):
        raise TargetError(f"{path}: expected a top-level object")
    return data


def _python_target(path: Path, section: object) -> ProjectTarget:
    if not isinstance(section, dict):
        raise TargetError(f"{path}: [tool.s0ma] must be a table")
    # Other values belong to the existing Python project loader.
    for key in ("language", "runtime"):
        if section.get(key, "python") != "python":
            raise TargetError(
                f"{path}: unsupported tool.s0ma.{key} {section[key]!r}; "
                "pyproject.toml only configures Python targets"
            )
    return ProjectTarget(path.parent, "python", "python", dict(section))


def _valid_binding(value: object) -> bool:
    if _is_text(value):
        return True
    if not isinstance(value, dict) or not _is_text(value.get("from")):
        return False
    if value.get("kind") in ("named", "type"):
        name = value.get("name")
        return (
            set(value) == {"from", "kind", "name"}
            and isinstance(name, str)
            and re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", name) is not None
        )
    return set(value) == {"from", "kind"} and value.get("kind") in (
        "namespace", "default", "require",
    )


def _typescript_target(path: Path, package: dict[str, object]) -> ProjectTarget:
    section = package["s0ma"]
    if not isinstance(section, dict):
        raise TargetError(f"{path}: s0ma must be an object")
    unknown = sorted(section.keys() - _TYPESCRIPT_KEYS)
    if unknown:
        raise TargetError(f"{path}: unknown s0ma keys: {', '.join(unknown)}")
    for key, expected in (("language", "typescript"), ("runtime", "node")):
        if section.get(key) != expected:
            raise TargetError(
                f"{path}: unsupported s0ma.{key} {section.get(key)!r}, expected {expected!r}"
            )
    aliases = section.get("imports", {})
    if not isinstance(aliases, dict) or any(
        not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k) or not _valid_binding(v)
        for k, v in aliases.items()
    ):
        raise TargetError(f"{path}: s0ma.imports needs local names and valid npm bindings")
    if package.get("type") != "module":
        raise TargetError(f"{path}: TypeScript targets require top-level type 'module'")
    for key in ("source_roots", "test_roots"):
        if key in section:
            _check_roots(path, key, section[key])
    if "build_dir" in section and not _is_text(section["build_dir"]):
        raise TargetError(f"{path}: s0ma.build_dir must be a nonempty string")
    if "mode" in section and section["mode"] not in _MODES:
        raise TargetError(f"{path}: s0ma.mode must be one of {', '.join(_MODES)}")
    return ProjectTarget(path.parent, "typescript", "node", dict(section))


def _check_roots(path: Path, key: str, value: object) -> None:
    if not isinstance(value, list) or not all(_is_text(item) for item in value):
        raise TargetError(f"{path}: s0ma.{key} must be a list of nonempty strings")
    if not value and key == "source_roots":
        raise TargetError(f"{path}: s0ma.{key} must not be empty")


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())
