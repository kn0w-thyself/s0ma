"""Tests for compiler target discovery."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from s0ma_dsl.targets import ProjectTarget, TargetError, discover_target

if TYPE_CHECKING:
    from pathlib import Path

TYPESCRIPT: dict[str, object] = {"language": "typescript", "runtime": "node"}


def write_package(folder: Path, section: object, **top: object) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    data = {"type": "module", **top, "s0ma": section}
    (folder / "package.json").write_text(json.dumps(data), encoding="utf-8")


def write_pyproject(folder: Path, text: str = "[tool.s0ma]") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "pyproject.toml").write_text(text, encoding="utf-8")


def test_typescript_from_directory_file_and_unsaved_buffer(tmp_path: Path) -> None:
    write_package(tmp_path, TYPESCRIPT)
    source = tmp_path / "src"
    source.mkdir()
    saved = source / "saved.s0ma"
    saved.touch()
    expected = ProjectTarget(tmp_path.resolve(), "typescript", "node", TYPESCRIPT)
    unsaved = source / "new" / "unsaved.s0ma"
    for start in (tmp_path, source, saved, unsaved):
        assert discover_target(start) == expected


def test_nearest_configured_package_wins(tmp_path: Path) -> None:
    write_pyproject(tmp_path)
    web = tmp_path / "packages" / "web"
    write_package(web, TYPESCRIPT)
    nested = discover_target(web / "src" / "a.s0ma")
    outer = discover_target(tmp_path / "packages")
    assert nested is not None and nested.root == web.resolve()
    assert outer is not None and outer.language == "python"


def test_ordinary_files_are_transparent(tmp_path: Path) -> None:
    write_package(tmp_path, TYPESCRIPT)
    leaf = tmp_path / "leaf"
    write_pyproject(leaf, "[tool.ruff]")
    (leaf / "package.json").write_text('{"name": "leaf"}', encoding="utf-8")
    target = discover_target(leaf)
    assert target is not None and target.root == tmp_path.resolve()


def test_explicit_inspects_only_that_directory(tmp_path: Path) -> None:
    write_package(tmp_path, TYPESCRIPT)
    leaf = tmp_path / "leaf"
    leaf.mkdir()
    assert discover_target(leaf, explicit=True) is None
    assert discover_target(tmp_path, explicit=True) is not None
    with pytest.raises(TargetError, match="not a directory"):
        discover_target(tmp_path / "missing", explicit=True)


def test_legacy_python_without_section_returns_none(tmp_path: Path) -> None:
    write_pyproject(tmp_path, '[project]\nname = "legacy"')
    assert discover_target(tmp_path, explicit=True) is None


def test_python_values_are_passed_through(tmp_path: Path) -> None:
    write_pyproject(tmp_path, "[tool.s0ma]\nsource_roots = 3\ncustom = true")
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    assert discover_target(tmp_path) == ProjectTarget(
        tmp_path.resolve(), "python", "python", {"source_roots": 3, "custom": True}
    )


def test_conflicting_configuration(tmp_path: Path) -> None:
    write_pyproject(tmp_path)
    write_package(tmp_path, TYPESCRIPT)
    with pytest.raises(TargetError, match="conflicting"):
        discover_target(tmp_path)


@pytest.mark.parametrize(
    "text",
    [
        "[tool.s0ma",
        "[tool]\ns0ma = 1",
        '[tool.s0ma]\nlanguage = "typescript"',
        '[tool.s0ma]\nruntime = "node"',
    ],
)
def test_invalid_pyproject(tmp_path: Path, text: str) -> None:
    write_pyproject(tmp_path, text)
    with pytest.raises(TargetError, match="pyproject.toml"):
        discover_target(tmp_path)


@pytest.mark.parametrize("text", ["{", "[]"])
def test_malformed_package_json(tmp_path: Path, text: str) -> None:
    (tmp_path / "package.json").write_text(text, encoding="utf-8")
    with pytest.raises(TargetError, match="package.json"):
        discover_target(tmp_path)


@pytest.mark.parametrize("section", [None, [], "typescript", True])
def test_section_must_be_an_object(tmp_path: Path, section: object) -> None:
    write_package(tmp_path, section)
    with pytest.raises(TargetError, match="must be an object"):
        discover_target(tmp_path)


@pytest.mark.parametrize(
    ("section", "message"),
    [
        ({}, "language"),
        ({"language": "typescript"}, "runtime"),
        ({"language": "typescipt", "runtime": "node"}, "language"),
        ({"language": "python", "runtime": "python"}, "language"),
        ({"language": "typescript", "runtime": "deno"}, "runtime"),
        ({"langauge": "typescript", "runtime": "node"}, "unknown.*langauge"),
        ({**TYPESCRIPT, "source_roots": []}, "source_roots"),
        ({**TYPESCRIPT, "source_roots": "src"}, "source_roots"),
        ({**TYPESCRIPT, "source_roots": [""]}, "source_roots"),
        ({**TYPESCRIPT, "test_roots": [1]}, "test_roots"),
        ({**TYPESCRIPT, "test_roots": None}, "test_roots"),
        ({**TYPESCRIPT, "build_dir": ""}, "build_dir"),
        ({**TYPESCRIPT, "build_dir": 1}, "build_dir"),
        ({**TYPESCRIPT, "mode": "fast"}, "mode"),
        ({**TYPESCRIPT, "mode": []}, "mode"),
    ],
)
def test_invalid_typescript_settings(
    tmp_path: Path, section: dict[str, object], message: str
) -> None:
    write_package(tmp_path, section)
    with pytest.raises(TargetError, match=f"package.json: .*{message}"):
        discover_target(tmp_path)


def test_typescript_requires_module_type(tmp_path: Path) -> None:
    write_package(tmp_path, TYPESCRIPT, type="commonjs")
    with pytest.raises(TargetError, match="type 'module'"):
        discover_target(tmp_path)


@pytest.mark.parametrize("mode", ["migration", "dev", "strict", "release"])
def test_optional_typescript_settings(tmp_path: Path, mode: str) -> None:
    section = {
        **TYPESCRIPT,
        "source_roots": ["src", "lib"],
        "test_roots": [],
        "build_dir": "build",
        "mode": mode,
    }
    write_package(tmp_path, section)
    target = discover_target(tmp_path)
    assert target is not None and target.settings == section


def test_duplicate_settings_are_ambiguous(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text('{"s0ma": {}, "s0ma": {}}', encoding="utf-8")
    with pytest.raises(TargetError, match="duplicate"):
        discover_target(tmp_path)


@pytest.mark.parametrize("route", ["positional", "explicit", "cwd"])
def test_cli_never_writes_python_for_typescript(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], route: str
) -> None:
    from s0ma_dsl.cli.main import EXIT_USAGE_ERROR, S0maCLI

    root = tmp_path / "node"
    write_package(root, TYPESCRIPT)
    (root / "shop.s0ma").write_text("module shop", encoding="utf-8")
    monkeypatch.chdir(root if route == "cwd" else tmp_path)
    args = ["--project-root", str(root)] if route == "explicit" else []
    args.extend(["build", str(root) if route == "positional" else ".", "--clean"])
    assert S0maCLI().run(args) == EXIT_USAGE_ERROR
    assert "TypeScript" in capsys.readouterr().err
    assert sorted(p.name for p in root.iterdir()) == ["package.json", "shop.s0ma"]


def test_foreign_manifest_refused_before_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from s0ma_dsl.cli.main import EXIT_USAGE_ERROR, S0maCLI

    monkeypatch.chdir(tmp_path)
    out = tmp_path / "build"
    out.mkdir()
    manifest = out / "build.s0ma.json"
    payload = '{"schema":"s0ma-build-manifest@2","language":"typescript"}'
    manifest.write_text(payload, encoding="utf-8")
    assert S0maCLI().run(["build", ".", "--output-dir", "build", "--clean"]) == EXIT_USAGE_ERROR
    assert "foreign target" in capsys.readouterr().err
    assert manifest.read_text(encoding="utf-8") == payload
