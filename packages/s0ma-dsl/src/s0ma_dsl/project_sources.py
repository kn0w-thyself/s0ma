"""Reading a project's ``.s0ma`` modules as ``s0ma check`` and ``s0ma build`` read them.

Both commands, given no paths, walk the project's ``source_roots`` and then
its ``test_roots``, read each ``.s0ma`` file once, parse it, and drop a
module whose name (with the test-root prefix, when the project asks for
one) is already taken. :func:`parse_source_file` is the one parse step they
share. :func:`read_project_modules` is that walk for a reader that wants
the parsed modules and nothing else, such as the ganglion-watcher block
:mod:`s0ma_dsl.graph_export` adds to a project's graph. It validates
nothing and reports no finding: it only says whether every file it found
became a module.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from s0ma.decorators import component
from s0ma.types import ComponentKind
from s0ma.types import Layer as S0maLayer

from s0ma_dsl.config import StrictnessMode
from s0ma_dsl.discovery import iter_visible_files
from s0ma_dsl.errors import S0maError

if TYPE_CHECKING:
    from pathlib import Path

    from s0ma_dsl.ast_nodes.nodes import S0maModule
    from s0ma_dsl.project import S0maProject

__all__ = [
    "ProjectModules",
    "parse_source_file",
    "project_source_files",
    "read_project_modules",
]


@component(
    name="S0maDSL_parse_source_file",
    kind=ComponentKind.FUNCTION,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "Parses one .s0ma file into a module, returning the module or None "
        "with the parse findings, and never raising for a file that does "
        "not parse."
    ),
    idempotent=True,
    is_framework=True,
)
def parse_source_file(
    source_path: Path,
    mode: StrictnessMode,
) -> tuple[S0maModule | None, list[S0maError]]:
    """Parse a single .s0ma file, returning (module, diagnostics).

    Uses ``parse_s0ma_with_warnings`` so that body-validation warnings
    (e.g. PROHIBITED_CONSTRUCT, BARE_IMPORT in MIGRATION/DEV mode)
    are surfaced to the caller instead of being silently discarded.
    """
    from s0ma_dsl.parser.s0ma_parser import parse_s0ma_with_warnings

    source_text = source_path.read_text(encoding="utf-8")
    try:
        module, warnings = parse_s0ma_with_warnings(source_text, str(source_path), mode)
        return module, list(warnings)
    except S0maError as e:
        return None, [e]
    except Exception as e:
        from s0ma_dsl.errors import S0maParseError
        return None, [S0maParseError(
            code="PARSE_ERROR",
            message=f"Unexpected error while parsing: {e}",
            file=str(source_path),
            line=1,
            column=0,
            severity="error",
            remediation=(
                f"An unexpected error occurred while parsing '{source_path.name}'. "
                "Verify the file is valid UTF-8 text with correct .s0ma syntax. "
                "If the file looks correct, this may be a transpiler bug (exit code 3)."
            ),
            context={"exception_type": type(e).__name__, "exception_message": str(e)},
        )]


@component(
    name="S0maDSL_ProjectModules",
    kind=ComponentKind.MODEL,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "The modules a project's roots hold, by declared name, with the file "
        "each was read from and whether every file found became a module."
    ),
    idempotent=True,
    is_framework=True,
)
@dataclass(frozen=True)
class ProjectModules:
    """The parsed modules of one project."""

    modules: dict[str, S0maModule]
    """Every module read, keyed by the name it declares."""

    files: dict[str, Path]
    """The file each module was read from, keyed the same way."""

    complete: bool
    """False when a file did not parse or a module name collided."""


@component(
    name="S0maDSL_project_source_files",
    kind=ComponentKind.FUNCTION,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "Lists every .s0ma file under a project's source roots and then its "
        "test roots, each file once, in the order the check and the build "
        "read them."
    ),
    idempotent=True,
    is_framework=True,
)
def project_source_files(project: S0maProject) -> list[Path]:
    """The project's ``.s0ma`` files, roots in declared order, each file once."""
    seen: set[Path] = set()
    found: list[Path] = []
    for root in (*project.source_roots, *project.test_roots):
        if not root.is_dir():
            continue
        for source_path in iter_visible_files(root, "*.s0ma"):
            resolved = source_path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            found.append(source_path)
    return found


@component(
    name="S0maDSL_read_project_modules",
    kind=ComponentKind.FUNCTION,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "Reads every .s0ma module under a project's source and test roots, "
        "each file once and in the order the check and the build read them, "
        "and says whether a file did not parse or a module name collided."
    ),
    idempotent=True,
    is_framework=True,
)
def read_project_modules(
    project: S0maProject,
    mode: StrictnessMode = StrictnessMode.DEV,
) -> ProjectModules:
    """Parse the project's modules the way a bare ``s0ma check`` finds them.

    A module whose effective name (:meth:`S0maProject.effective_module_name`)
    is already taken is dropped, as both commands drop it, and the result
    is then not complete. Nothing is validated and nothing is written.
    """
    effective_names: set[str] = set()
    modules: dict[str, S0maModule] = {}
    files: dict[str, Path] = {}
    complete = True
    for source_path in project_source_files(project):
        try:
            module, _findings = parse_source_file(source_path, mode)
        except (OSError, UnicodeDecodeError):
            module = None
        if module is None:
            complete = False
            continue
        declared_name = module.module.name
        effective_name = project.effective_module_name(
            declared_name, source_path,
        )
        if effective_name in effective_names:
            complete = False
            continue
        effective_names.add(effective_name)
        modules[declared_name] = module
        files[declared_name] = source_path
    return ProjectModules(modules=modules, files=files, complete=complete)
