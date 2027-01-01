"""Verify a TypeScript build statically against a private, uncached regeneration."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from s0ma_dsl.codegen.build_manifest import ModuleManifestEntry
from s0ma_dsl.config import StrictnessMode
from s0ma_dsl.errors import S0maError
from s0ma_dsl.typescript.compiler import SCHEMA, StaticAnalysis, build, project_settings
from s0ma_dsl.typescript.publish import require_unlocked

if TYPE_CHECKING:
    from collections.abc import Iterator

EVIDENCE_SCHEMA = "s0ma-typescript-verification@1-experiment"
MANIFEST = "build.s0ma.json"

_ROLES = {"src": "source", "tests": "test"}
_RUNTIME_TOOLS = ("dispatch.mjs", "host.mjs", "inspect.mjs")
_GATES = ("migration", "dev", "strict", "release")

_CODE_SUFFIXES = {
    ".ts",
    ".tsx",
    ".mts",
    ".cts",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".node",
    ".wasm",
}


def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _walk(folder: Path) -> Iterator[Path]:
    for child in sorted(folder.iterdir()):
        if child.is_symlink():
            raise ValueError(f"{child}: linked paths are not allowed in source roots")
        if child.is_dir():
            yield from _walk(child)
        elif child.is_file():
            yield child
        else:
            raise ValueError(f"{child}: expected a regular file")


def _inputs(root: Path) -> tuple[dict[str, str], set[str]]:
    """Hash every project input and list the managed sources among them."""
    hashes: dict[str, str] = {}
    sources: set[str] = set()
    unmanaged: list[str] = []
    for folder in _ROLES:
        base = root / folder
        if base.is_symlink():
            raise ValueError(f"{folder}: linked source root")
        if not base.exists():
            continue
        if not base.is_dir():
            raise ValueError(f"{folder}: source root must be a directory")
        for path in _walk(base):
            name = path.relative_to(root).as_posix()
            suffix = path.suffix
            if suffix == ".s0ma":
                sources.add(name)
            elif suffix.lower() in _CODE_SUFFIXES or suffix.lower() == ".s0ma":
                unmanaged.append(name)
            hashes[name] = _digest(path.read_bytes())
    if unmanaged:
        raise ValueError("Unmanaged code in source roots: " + ", ".join(unmanaged))
    for name in ("package.json", "tsconfig.json", "package-lock.json"):
        config = root / name
        if config.is_symlink() or (config.exists() and not config.is_file()):
            raise ValueError(f"Expected a regular configuration file: {name}")
        if config.exists():
            hashes[name] = _digest(config.read_bytes())
    return hashes, sources


def _inventory(dest: Path) -> dict[str, bytes]:
    if dest.is_symlink():
        raise ValueError(f"{dest}: linked TypeScript build directory")
    if not dest.is_dir():
        raise ValueError("No build found. Run s0ma build first.")
    files: dict[str, bytes] = {}
    for path in sorted(dest.iterdir()):
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"{path}: build entries must be regular files")
        files[path.name] = path.read_bytes()
    if MANIFEST not in files:
        raise ValueError(f"{dest}: missing {MANIFEST}. Run s0ma build first.")
    return files


def _read_manifest(data: bytes) -> dict[str, Any]:
    try:
        raw: object = json.loads(data)
    except ValueError as err:
        raise ValueError(f"{MANIFEST} is not valid JSON") from err
    if not isinstance(raw, dict):
        raise ValueError(f"{MANIFEST} must contain an object")
    expected = {"schema": SCHEMA, "language": "typescript", "runtime": "node"}
    for key, value in expected.items():
        if raw.get(key) != value:
            raise ValueError(f"{MANIFEST}: expected {key} {value!r}, found {raw.get(key)!r}")
    if raw.get("mode") not in _GATES:
        raise ValueError(f"{MANIFEST}: unsupported mode {raw.get('mode')!r}")
    return raw


def _check_gate(gate_mode: str) -> None:
    if gate_mode not in _GATES:
        raise ValueError(f"Unknown gate mode {gate_mode!r}.")
    switches = [
        name
        for name in ("S0MA_VERIFY_CONTRACTS", "S0MA_DISPATCH_GANGLIA")
        if os.environ.get(name) == "0"
    ]
    if switches:
        raise ValueError(
            "A gate requires default dispatch and contract checks. Unset " + ", ".join(switches)
        )


def _compare(
    actual: dict[str, bytes],
    expected: dict[str, bytes],
    recorded: dict[str, Any],
    regenerated: dict[str, Any],
) -> None:
    if recorded.get("toolchain") != regenerated["toolchain"]:
        raise ValueError("Build used different tool versions. Run s0ma build again.")
    problems = []
    for label, names in (
        ("missing", expected.keys() - actual.keys()),
        ("unexpected", actual.keys() - expected.keys()),
        ("changed", {n for n in expected.keys() & actual.keys() if expected[n] != actual[n]}),
    ):
        if names:
            problems.append(f"{label}: {', '.join(sorted(names))}")
    if problems:
        raise ValueError(
            "Build does not match a fresh regeneration ("
            + "; ".join(problems)
            + "). Run s0ma build again."
        )


def _check_modules(entries: list[ModuleManifestEntry], sources: set[str]) -> None:
    recorded = {entry.source for entry in entries}
    if len(recorded) != len(entries) or len({entry.name for entry in entries}) != len(entries):
        raise ValueError("Build manifest contains duplicate modules or sources")
    if recorded != sources:
        raise ValueError(
            "Build manifest does not cover the project sources: "
            + ", ".join(sorted(recorded ^ sources))
        )
    for entry in entries:
        if entry.role != _ROLES[entry.source.partition("/")[0]]:
            raise ValueError(f"{entry.source}: unexpected module role {entry.role!r}")


def _verify(root: Path, gate_mode: str | None, score: bool) -> dict[str, Any]:
    root = root.resolve(strict=True)
    settings = project_settings(root)
    if settings[0].resolve() != root:
        raise ValueError(f"{root}: expected a project root")
    dest = root / "build"
    require_unlocked(dest)
    inputs, sources = _inputs(root)
    actual = _inventory(dest)
    recorded = _read_manifest(actual[MANIFEST])
    mode = StrictnessMode(recorded["mode"])
    if gate_mode is not None and gate_mode != mode.value:
        raise ValueError(
            f"Gate requires a {gate_mode} build, found {mode.value}. "
            f"Run s0ma build --mode {gate_mode}."
        )
    if Path(tempfile.gettempdir()).resolve().is_relative_to(root):
        raise ValueError("The temporary directory is inside the project. Set TMPDIR elsewhere.")

    findings: list[S0maError] = []
    analysis = StaticAnalysis() if score else None
    with tempfile.TemporaryDirectory(prefix="s0ma-verify-") as scratch:
        fresh = Path(scratch).resolve() / "build"
        regenerated = build(
            root, fresh, mode=mode, no_cache=True, warnings=findings, analysis=analysis
        )
        expected = _inventory(fresh)

    # Settle concurrent edits first so they are not reported as build drift.
    require_unlocked(dest)
    if (
        project_settings(root) != settings
        or _inputs(root) != (inputs, sources)
        or _inventory(dest) != actual
    ):
        raise ValueError("The project changed during verification. Run it again.")

    _compare(actual, expected, recorded, regenerated)
    missing_tools = [name for name in _RUNTIME_TOOLS if name not in actual]
    if missing_tools:
        raise ValueError("Build is missing runtime tools: " + ", ".join(missing_tools))
    entries = [ModuleManifestEntry(**data) for data in regenerated["modules"]]
    _check_modules(entries, sources)

    production = sorted(entry.source for entry in entries if entry.role == "source")
    tests = sorted(entry.source for entry in entries if entry.role == "test")
    report: dict[str, Any] = {
        "schema": EVIDENCE_SCHEMA,
        "evidence": "static",
        "host_verified": False,
        "build": _digest(actual[MANIFEST]),
        "language": "typescript",
        "runtime": "node",
        "mode": mode.value,
        "configured_mode": settings[1].value,
        "gate_mode": gate_mode,
        "toolchain": regenerated["toolchain"],
        "paths": {
            "build": "build",
            "manifest": f"build/{MANIFEST}",
            "sources": production,
            "tests": tests,
            "runtime_tools": [f"build/{name}" for name in _RUNTIME_TOOLS],
        },
        "counts": {
            "modules": len(entries),
            "source_modules": len(production),
            "test_modules": len(tests),
            "build_files": len(actual),
            "warnings": len(findings),
        },
        # Unmanaged code is rejected above, so the files on disk are the total.
        "managed_coverage": {"numerator": len(entries), "denominator": len(sources)},
    }

    if analysis is not None:
        report.update(_score(root, entries, analysis, gate_mode))
        if _inputs(root) != (inputs, sources):
            raise ValueError("Project changed while scoring.")
    return report


def _score(
    root: Path, entries: list[ModuleManifestEntry], analysis: StaticAnalysis, gate_mode: str | None
) -> dict[str, Any]:
    """Score only a fully verified, reproducible project with an exact inventory."""
    from s0ma_dsl.cli.score import _has_pending_semantic_debt, assess_evidence
    from s0ma_dsl.resolver import dependency
    from s0ma_dsl.semantic.validator import IntraModuleValidator

    # Authoring mode controls build admission, never which diagnostics earn
    # credit. Reuse the verifier's exact AST and language-specific symbol facts.
    modules = analysis.modules
    production = {entry.name for entry in entries if entry.role == "source"}
    filenames = {entry.name: entry.source for entry in entries}
    release = StrictnessMode.RELEASE
    diagnostics = [
        finding
        for name, module in modules.items()
        for finding in IntraModuleValidator(
            mode=release, filename=filenames[name]
        ).validate_declarations(module)
    ]
    resolution = dependency.resolve_dependencies(
        modules, mode=release, filenames=filenames, check_imports=False, evidence=analysis.evidence
    )
    # Registration measures files. The structural metrics count each production
    # module and its declarations, excluding test modules and generated sidecars.
    result = assess_evidence(
        modules=modules,
        production_names=production,
        filenames=filenames,
        surface={"componentized": len(entries), "adopted": 0, "unknown": 0},
        discovered_component_count=sum(1 + len(modules[n].all_declarations) for n in production),
        resolution=list(resolution),
        parse_validate=diagnostics,
        gate_mode=gate_mode,
    )
    metrics = result["faculties"]["metacognition"]["metrics"]
    return {
        "schema": "s0ma-typescript-score@2-experiment",
        "project": root.name,
        "root": str(root),
        "metric": "self_knowledge",
        "module_count": len(modules),
        "public_nerves": result["public_nerve_count"],
        "doc_ref_covered": metrics["doc_ref_coverage"]["covered"],
        "declared_test_evidence": metrics["declared_test_evidence"]["covered"],
        "pending": _has_pending_semantic_debt(modules),
        "exempt_set": {"total": 0},
        "perimeter": ["src", "tests"],
        **result,
    }


def verify(root: Path, *, gate_mode: str | None = None, score: bool = False) -> dict[str, Any]:
    """Return static evidence for the project's build, never running the application."""
    if gate_mode is not None:
        _check_gate(gate_mode)
    try:
        return _verify(root, gate_mode, score)
    except (OSError, subprocess.SubprocessError, S0maError) as err:
        raise ValueError(f"Cannot verify the TypeScript build: {err}") from err
