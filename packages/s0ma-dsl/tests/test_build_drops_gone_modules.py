"""A build drops a module whose ``.s0ma`` source is gone.

``s0ma build`` merges the manifest it writes with the one already on
disk, so ``s0ma test``'s test pass keeps the entries the source pass
wrote. That merge used to keep every earlier entry, including one for a
module whose source file had been renamed or deleted. The build folder
then kept the module's ``.py``, ``.s0ma.json`` and ``.s0ma.map``, and the
manifest, the ``.pyi`` stub and the project's self-context all still
named it. ``s0ma build --check`` said every file matched.

A build that is not ``--clean`` now drops each entry whose source is gone
from the roots the build searched, and prunes that module's files.
Entries for sources the build did not search are kept, so the test pass
still keeps the source pass. ``s0ma build --check`` reports a leftover
module as drift and fails.
"""

from __future__ import annotations

import shutil
import textwrap
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from s0ma_dsl.cli.main import EXIT_SUCCESS, EXIT_VALIDATION_ERROR, S0maCLI
from s0ma_dsl.codegen.build_manifest import MANIFEST_FILENAME, load_manifest
from s0ma_dsl.codegen.manifest_stub_emitter import STUB_FILENAME
from s0ma_dsl.codegen.self_context import (
    SELF_CONTEXT_FILENAME,
    SELF_PROMPT_CARD_FILENAME,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

FIXTURE = Path(__file__).parent / "fixtures" / "cross_module_test_project"


def _module(name: str) -> str:
    return textwrap.dedent(f'''\
        module {name}
            layer: DOMAIN
            version: 1.0.0
            intent: "A module for the gone-module build tests."
            uses: none
            exports: [{name}_value]

            requires: none
            soft_requires: none
            runtime_only_requires: none
            deferred_requires: none
            exports_helpers: none
        nerve {name}_value :: DOMAIN
            kind: FUNCTION
            visibility: PUBLIC
            intent: "Returns one."
            expects: "No arguments."
            guarantees: "Returns 1."
            forbids: none
            evaluates_at: FUNCTION_BOUNDARY
            provides: none
            returns: none
            raises: none
            interface: none
            latency_ms: none
            depends_on: none
            internal: none
            expected_exceptions: none
            consumes_via_dict: none
            declares_attributes: none
            covered_by: none
            ---
            def {name}_value() -> int:
                return 1
        ''')


def _project(
    root: Path,
    modules: dict[str, Sequence[str]],
) -> Path:
    """Write a project whose source roots map to the modules they hold."""
    root.mkdir()
    roots = ", ".join(f'"{name}"' for name in modules)
    (root / "pyproject.toml").write_text(textwrap.dedent(f'''\
        [project]
        name = "gone_modules"
        version = "0.0.1"

        [tool.s0ma]
        source_roots = [{roots}]
        build_dir = "build"
        '''))
    for source_root, names in modules.items():
        (root / source_root).mkdir()
        for name in names:
            (root / source_root / f"{name}.s0ma").write_text(_module(name))
    return root


def _build(project: Path, *extra: str, target: Path | None = None) -> int:
    return S0maCLI().run([
        "--project-root", str(project),
        "build", str(target or project), *extra,
    ])


def _assert_gone(build_dir: Path, gone: str, kept: Sequence[str]) -> None:
    manifest = load_manifest(build_dir)
    names = [entry.name for entry in manifest.modules]
    assert sorted(names) == sorted(kept)
    assert gone not in manifest.topological_import_order
    for suffix in (".py", ".s0ma.json", ".s0ma.map"):
        assert not (build_dir / f"{gone}{suffix}").exists()
        for name in kept:
            assert (build_dir / f"{name}{suffix}").is_file()
    for filename in (
        MANIFEST_FILENAME,
        STUB_FILENAME,
        SELF_CONTEXT_FILENAME,
        SELF_PROMPT_CARD_FILENAME,
    ):
        text = (build_dir / filename).read_text(encoding="utf-8")
        assert gone not in text, f"{filename} still names {gone}"
        for name in kept:
            assert name in text, f"{filename} does not name {name}"


@pytest.mark.parametrize("cache_args", [("--no-cache",), ()])
def test_renamed_module_leaves_nothing_behind(
    tmp_path: Path, cache_args: tuple[str, ...],
) -> None:
    project = _project(
        tmp_path / "proj", {"src": ["alpha_mod", "beta_mod"]},
    )
    assert _build(project, *cache_args) == EXIT_SUCCESS
    build_dir = project / "build"
    assert (build_dir / "beta_mod.py").is_file()

    old = project / "src" / "beta_mod.s0ma"
    old.unlink()
    (project / "src" / "gamma_mod.s0ma").write_text(_module("gamma_mod"))

    assert _build(project, *cache_args) == EXIT_SUCCESS
    _assert_gone(build_dir, "beta_mod", ["alpha_mod", "gamma_mod"])


def test_deleted_module_leaves_nothing_behind(tmp_path: Path) -> None:
    project = _project(
        tmp_path / "proj", {"src": ["alpha_mod", "beta_mod"]},
    )
    assert _build(project) == EXIT_SUCCESS
    (project / "src" / "beta_mod.s0ma").unlink()

    assert _build(project) == EXIT_SUCCESS
    _assert_gone(project / "build", "beta_mod", ["alpha_mod"])
    assert _build(project, "--check") == EXIT_SUCCESS


def test_build_of_one_root_keeps_modules_of_another(tmp_path: Path) -> None:
    project = _project(
        tmp_path / "proj",
        {"src": ["alpha_mod"], "lib": ["beta_mod", "delta_mod"]},
    )
    assert _build(project) == EXIT_SUCCESS
    # A source deleted from a root this build does not search stays in
    # the manifest: the build has no evidence about that root.
    (project / "lib" / "delta_mod.s0ma").unlink()

    assert _build(project, target=project / "src") == EXIT_SUCCESS
    build_dir = project / "build"
    names = {entry.name for entry in load_manifest(build_dir).modules}
    assert names == {"alpha_mod", "beta_mod", "delta_mod"}
    assert (build_dir / "beta_mod.py").is_file()

    # The build that searches that root drops it.
    assert _build(project, target=project / "lib") == EXIT_SUCCESS
    names = {entry.name for entry in load_manifest(build_dir).modules}
    assert names == {"alpha_mod", "beta_mod"}
    assert not (build_dir / "delta_mod.py").exists()


def test_build_check_names_a_leftover_module(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    project = _project(
        tmp_path / "proj", {"src": ["alpha_mod", "beta_mod"]},
    )
    assert _build(project) == EXIT_SUCCESS
    assert _build(project, "--check") == EXIT_SUCCESS
    capsys.readouterr()

    (project / "src" / "beta_mod.s0ma").unlink()
    assert _build(project, "--check") == EXIT_VALIDATION_ERROR
    out = capsys.readouterr().out
    assert "DRIFT" in out
    assert "beta_mod.py" in out
    assert "module beta_mod has no .s0ma source" in out
    assert "1 file(s) have drifted" in out
    # --check writes nothing: the leftover is still there.
    assert (project / "build" / "beta_mod.py").is_file()


def test_build_check_names_a_manifest_entry_with_no_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    project = _project(
        tmp_path / "proj", {"src": ["alpha_mod", "beta_mod"]},
    )
    assert _build(project) == EXIT_SUCCESS
    (project / "src" / "beta_mod.s0ma").unlink()
    build_dir = project / "build"
    for suffix in (".py", ".s0ma.json", ".s0ma.map"):
        (build_dir / f"beta_mod{suffix}").unlink()
    capsys.readouterr()

    assert _build(project, "--check") == EXIT_VALIDATION_ERROR
    out = capsys.readouterr().out
    assert MANIFEST_FILENAME in out
    assert "module beta_mod has no .s0ma source" in out


def test_s0ma_test_keeps_source_and_test_entries(tmp_path: Path) -> None:
    """``s0ma test`` builds source roots, then test roots, into one folder.

    The test pass searches only the test roots, so it keeps the source
    pass's entries. A test module whose source is deleted is dropped by
    the next test pass, and the source entries still survive it.
    """
    project = tmp_path / "proj"
    shutil.copytree(FIXTURE, project)
    build_dir = project / "cross_module_test_project_build"
    cli = S0maCLI()

    assert cli.run(["--project-root", str(project), "test"]) == EXIT_SUCCESS
    roles = {entry.name: entry.role for entry in load_manifest(build_dir).modules}
    assert roles == {
        "calculator": "source",
        "formatter": "source",
        "calculator_tests": "test",
        "test_formatter": "test",
    }

    (project / "tests" / "test_formatter.s0ma").unlink()
    assert cli.run(["--project-root", str(project), "test"]) == EXIT_SUCCESS
    roles = {entry.name: entry.role for entry in load_manifest(build_dir).modules}
    assert roles == {
        "calculator": "source",
        "formatter": "source",
        "calculator_tests": "test",
    }
    assert not (build_dir / "test_formatter.py").exists()
