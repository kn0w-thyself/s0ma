"""Tests for ``s0ma docs check-drift`` (plan M7 subtask 8).

The drift check re-renders every doc declaration into memory using the
M6 renderer and byte-compares against the committed output. It must:
- exit 0 when committed output matches re-rendered bytes,
- exit 1 (and report ``DRIFT_DETECTED``) when the on-disk file differs,
- exit 1 when the on-disk file is missing entirely,
- respect the strictness-mode severity ladder (warning in migration/dev,
  error in strict/release).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from s0ma_dsl.cli.main import S0maCLI
from s0ma_dsl.config import StrictnessMode, get_severity

FIXTURES = Path(__file__).parent / "fixtures" / "valid" / "docs" / "full_project"


@pytest.fixture()
def project_dir(tmp_path: Path) -> Path:
    target = tmp_path / "project"
    shutil.copytree(FIXTURES, target)
    cli = S0maCLI()
    rc = cli.run(["docs", "render", str(target)])
    assert rc == 0
    return target


class TestCheckDriftClean:
    def test_no_drift_after_render(self, project_dir: Path) -> None:
        cli = S0maCLI()
        rc = cli.run(["docs", "check-drift", str(project_dir), "--mode", "strict"])
        assert rc == 0


class TestCheckDriftDetected:
    def test_byte_diff_triggers_drift(self, project_dir: Path, capsys) -> None:
        # Tamper with one rendered output.
        target = project_dir / "docs" / "greetings_reference.md"
        text = target.read_text(encoding="utf-8")
        target.write_text(text + "tampered\n", encoding="utf-8")

        cli = S0maCLI()
        rc = cli.run(["docs", "check-drift", str(project_dir), "--mode", "strict"])
        assert rc == 1
        out = capsys.readouterr().out
        assert "DRIFT_DETECTED" in out
        assert "greetings_reference.md" in out

    def test_missing_output_triggers_drift(self, project_dir: Path, capsys) -> None:
        target = project_dir / "docs" / "greetings_reference.md"
        target.unlink()
        cli = S0maCLI()
        rc = cli.run(["docs", "check-drift", str(project_dir), "--mode", "strict"])
        assert rc == 1
        out = capsys.readouterr().out
        assert "DRIFT_DETECTED" in out
        assert "missing" in out


class TestCheckDriftStrictnessLadder:
    """Severity ladder for DRIFT_DETECTED: warning in migration/dev,
    error in strict/release (plan §11.11)."""

    def test_severity_matrix(self) -> None:
        assert get_severity("DRIFT_DETECTED", StrictnessMode.MIGRATION) == "warning"
        assert get_severity("DRIFT_DETECTED", StrictnessMode.DEV) == "warning"
        assert get_severity("DRIFT_DETECTED", StrictnessMode.STRICT) == "error"
        assert get_severity("DRIFT_DETECTED", StrictnessMode.RELEASE) == "error"

    def test_drift_in_migration_mode_warns_but_passes(
        self, project_dir: Path, capsys,
    ) -> None:
        target = project_dir / "docs" / "greetings_reference.md"
        target.write_text("tampered\n", encoding="utf-8")
        cli = S0maCLI()
        rc = cli.run(["docs", "check-drift", str(project_dir), "--mode", "migration"])
        # warning, not error → exit 0
        assert rc == 0
        out = capsys.readouterr().out
        assert "DRIFT_DETECTED" in out

    def test_drift_in_strict_mode_fails(
        self, project_dir: Path,
    ) -> None:
        target = project_dir / "docs" / "greetings_reference.md"
        target.write_text("tampered\n", encoding="utf-8")
        cli = S0maCLI()
        rc = cli.run(["docs", "check-drift", str(project_dir), "--mode", "strict"])
        assert rc == 1


# ---------------------------------------------------------------------------
# check-drift reads the project's settings.
#
# With no `--mode`, the command runs in the project's `[tool.s0ma].mode`
# raised to strict when the project declares a looser one, so drift always
# fails it. It also reads `test_layering`, the way `check` does. An
# explicit `--mode` still wins.
# ---------------------------------------------------------------------------


_PRESENTATION_MODULE = """\
module ui_renderer
    layer: PRESENTATION
    version: 1.0.0
    intent: "Renders HTML for the user-facing UI of the project."
    exports: [render_html]
    requires: none
    uses: none
    soft_requires: none
    runtime_only_requires: none
    deferred_requires: none
    exports_helpers: none

nerve render_html :: PRESENTATION
    kind: FUNCTION
    visibility: PUBLIC
    intent: "Render a string as an HTML span element."
    expects: "A non-empty string of arbitrary text."
    guarantees: "Returns a span element wrapping the text."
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
    def render_html(text: str) -> str:
        return "<span>" + text + "</span>"

doc-ref ui_api
    intent: "Generated reference for the ui renderer public nerves."
    format: markdown
    output: docs/ui_api.md
    covers: [nerve where module == ui_renderer]
    sections: [intent, expects, guarantees]
"""

# A same-layer test, so the PUBLIC nerve has the test coverage a release
# build asks for without any cross-layer use.
_PRESENTATION_TEST_MODULE = """\
module ui_tests
    layer: PRESENTATION
    version: 1.0.0
    intent: "Presentation-layer tests for the ui renderer."
    uses: [ui_renderer.render_html]
    exports: []
    requires: none
    soft_requires: none
    runtime_only_requires: none
    deferred_requires: none
    exports_helpers: none

test test_render_html_wraps_text :: PRESENTATION
    intent: "Verifies render_html wraps the input in a span element."
    tests: [ui_renderer.render_html]
    expects: none
    depends_on: none
    mocks: none
    ---
    def test_render_html_wraps_text():
        assert render_html("hi") == "<span>hi</span>"
"""

# A DOMAIN test module that uses a PRESENTATION nerve. Strict layering
# reports it as CROSS_LAYER_DEPENDENCY; permissive layering allows it.
_DOMAIN_TEST_MODULE = """\
module model_tests
    layer: DOMAIN
    version: 1.0.0
    intent: "Domain-layer tests that reach up into PRESENTATION via uses."
    uses: [ui_renderer.render_html]
    exports: []
    requires: none
    soft_requires: none
    runtime_only_requires: none
    deferred_requires: none
    exports_helpers: none

test test_render_html_returns_span :: DOMAIN
    intent: "Verifies render_html wraps the input in a span element."
    tests: [render_html]
    expects: none
    depends_on: none
    mocks: none
    ---
    def test_render_html_returns_span():
        assert render_html("hi") == "<span>hi</span>"
"""


def _settings_project(
    tmp_path: Path,
    *,
    mode: str | None,
    test_layering: str | None = None,
    with_test_module: bool = False,
) -> Path:
    """A `[tool.s0ma]` project with one doc-ref, built so its docs exist."""
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    table = ['source_roots = ["src"]', 'build_dir = "_built"']
    if mode is not None:
        table.append(f'mode = "{mode}"')
    if test_layering is not None:
        table.append(f'test_layering = "{test_layering}"')
    (root / "pyproject.toml").write_text(
        "[project]\n"
        'name = "drift-settings"\n'
        'version = "0.1.0"\n'
        "[tool.s0ma]\n" + "\n".join(table) + "\n",
        encoding="utf-8",
    )
    (root / "src" / "ui_renderer.s0ma").write_text(
        _PRESENTATION_MODULE, encoding="utf-8",
    )
    (root / "src" / "ui_tests.s0ma").write_text(
        _PRESENTATION_TEST_MODULE, encoding="utf-8",
    )
    if with_test_module:
        (root / "src" / "model_tests.s0ma").write_text(
            _DOMAIN_TEST_MODULE, encoding="utf-8",
        )
    assert S0maCLI().run(
        ["--project-root", str(root), "build", str(root), "--quiet"]
    ) == 0
    assert (root / "_built" / "docs" / "ui_api.md").is_file()
    return root


def _tamper(root: Path) -> None:
    target = root / "_built" / "docs" / "ui_api.md"
    target.write_text("tampered\n", encoding="utf-8")


def _drift(root: Path, *extra: str) -> list[str]:
    return [
        "--project-root", str(root), "docs", "check-drift",
        str(root / "src"), *extra,
    ]


class TestCheckDriftReadsProjectSettings:
    def test_permissive_test_layering_is_honored(
        self, tmp_path: Path, capsys,
    ) -> None:
        root = _settings_project(
            tmp_path, mode="release", test_layering="permissive",
            with_test_module=True,
        )
        capsys.readouterr()
        rc = S0maCLI().run(_drift(root))
        out = capsys.readouterr().out
        assert "CROSS_LAYER_DEPENDENCY" not in out
        assert rc == 0

    def test_strict_test_layering_still_reports(
        self, tmp_path: Path, capsys,
    ) -> None:
        # The same test module in a project that keeps the strict default
        # is still reported, so the pass above comes from the setting.
        root = tmp_path / "strict"
        (root / "src").mkdir(parents=True)
        (root / "pyproject.toml").write_text(
            "[project]\n"
            'name = "drift-strict-layering"\n'
            'version = "0.1.0"\n'
            "[tool.s0ma]\n"
            'source_roots = ["src"]\n',
            encoding="utf-8",
        )
        (root / "src" / "ui_renderer.s0ma").write_text(
            _PRESENTATION_MODULE, encoding="utf-8",
        )
        (root / "src" / "model_tests.s0ma").write_text(
            _DOMAIN_TEST_MODULE, encoding="utf-8",
        )
        rc = S0maCLI().run(_drift(root))
        out = capsys.readouterr().out
        assert "CROSS_LAYER_DEPENDENCY" in out
        assert rc == 1

    def test_dev_project_runs_strict(self, tmp_path: Path, capsys) -> None:
        root = _settings_project(tmp_path, mode="dev")
        _tamper(root)
        capsys.readouterr()
        rc = S0maCLI().run(_drift(root, "--format", "json"))
        report = json.loads(capsys.readouterr().out)
        assert rc == 1
        assert report["summary"]["mode"] == "strict"
        assert [e["code"] for e in report["errors"]] == ["DRIFT_DETECTED"]

    def test_project_without_mode_runs_strict(
        self, tmp_path: Path, capsys,
    ) -> None:
        root = _settings_project(tmp_path, mode=None)
        _tamper(root)
        capsys.readouterr()
        rc = S0maCLI().run(_drift(root))
        out = capsys.readouterr().out
        assert rc == 1
        assert "[mode: strict]" in out

    def test_release_project_runs_release(
        self, tmp_path: Path, capsys,
    ) -> None:
        root = _settings_project(tmp_path, mode="release")
        capsys.readouterr()
        rc = S0maCLI().run(_drift(root, "--format", "json"))
        report = json.loads(capsys.readouterr().out)
        assert rc == 0
        assert report["summary"]["mode"] == "release"

    def test_explicit_mode_wins(self, tmp_path: Path, capsys) -> None:
        root = _settings_project(tmp_path, mode="release")
        _tamper(root)
        capsys.readouterr()
        rc = S0maCLI().run(_drift(root, "--mode", "dev", "--format", "json"))
        report = json.loads(capsys.readouterr().out)
        assert rc == 0
        assert report["summary"]["mode"] == "dev"
        assert report["errors"] == []
        assert [w["code"] for w in report["warnings"]] == ["DRIFT_DETECTED"]
