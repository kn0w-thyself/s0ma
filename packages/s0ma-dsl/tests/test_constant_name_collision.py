"""Two CONSTANT cells of one name in two modules of a project.

``CONSTANT_NAME_COLLISION``. The core registry stores a CONSTANT cell
under its bare name. Before, a second constant of the same name from
another module was taken for the first one declared again and dropped at
bootstrap, without a word. Now ``register_constant`` refuses it with
``RegistrationError``, so ``s0ma check`` reports the clash first: an error
in every mode, on the first declaration in module order, naming each
module and the line of each declaration.

The check runs in the cross-module resolver, beside the project-scope
``SERVES_AS_COLLISION`` check. Two constants of one name in one module are
``DUPLICATE_DECLARATION`` and are not reported again here.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from s0ma.exceptions import RegistrationError
from s0ma.registry import ComponentRegistry, reset_registry, set_registry
from s0ma.types import Layer

from s0ma_dsl.cli.main import S0maCLI
from s0ma_dsl.config import ERROR_CODE_DESCRIPTIONS, SEVERITY_MATRIX, StrictnessMode
from s0ma_dsl.parser.s0ma_parser import parse_s0ma
from s0ma_dsl.resolver.dependency import DependencyResolver
from s0ma_dsl.runtime_bridge import registration

CODE = "CONSTANT_NAME_COLLISION"

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "constant_name_collision"
"""A two-module project in which both modules declare a CONSTANT named MARKER."""

HEADER = """\
module {module}
    layer: DOMAIN
    version: 0.1.0
    intent: "A settings module that publishes constants."
    requires: none
    exports: [{exports}]

    uses: none
    soft_requires: none
    runtime_only_requires: none
    deferred_requires: none
    exports_helpers: none
"""

CELL = """cell {name} :: DOMAIN
    kind: CONSTANT
    visibility: PUBLIC
    intent: "A setting this module publishes."
    schema: "str"
    invariants: none
    covered_by: none
    ---
    {name} = "{value}"
"""


def module_source(module: str, *names: str) -> str:
    """A module named *module* holding one CONSTANT cell per name in *names*."""
    exports = ", ".join(dict.fromkeys(names))
    cells = "\n".join(CELL.format(name=name, value=module) for name in names)
    return HEADER.format(module=module, exports=exports) + cells


def cell_line(source: str, name: str) -> int:
    """The 1-based line of the first ``cell <name>`` in *source*."""
    for number, line in enumerate(source.split("\n"), 1):
        if line.startswith(f"cell {name} ::"):
            return number
    raise AssertionError(f"no cell {name}")


def resolve(
    sources: dict[str, str], mode: StrictnessMode = StrictnessMode.STRICT,
) -> list:
    """Parse each module in *sources* and run the cross-module resolver."""
    modules = {}
    filenames = {}
    for module, source in sources.items():
        filename = f"src/{module}.s0ma"
        modules[module] = parse_s0ma(source, filename, mode=mode)
        filenames[module] = filename
    resolver = DependencyResolver(mode=mode)
    return resolver.resolve(modules, filenames=filenames, check_imports=False)


def coded(items: list, code: str = CODE) -> list:
    return [item for item in items if item.code == code]


CATALOG = module_source("catalog_settings", "PAGE_SIZE", "MARKER")
PROBE = module_source("probe_settings", "MARKER")
TWO_MODULES = {"catalog_settings": CATALOG, "probe_settings": PROBE}


class TestTheCode:
    def test_it_is_an_error_in_every_mode(self):
        assert SEVERITY_MATRIX[CODE] == dict.fromkeys(StrictnessMode, "error")

    def test_it_has_a_description(self):
        description = ERROR_CODE_DESCRIPTIONS[CODE]
        assert "RegistrationError" in description
        assert "another name" in description


class TestTwoModulesOneName:
    def test_strict_reports_one_error_naming_both_modules_and_lines(self):
        found = coded(resolve(TWO_MODULES))
        assert len(found) == 1
        report = found[0]
        catalog_line = cell_line(CATALOG, "MARKER")
        probe_line = cell_line(PROBE, "MARKER")
        assert report.severity == "error"
        assert report.message == (
            f"CONSTANT 'MARKER' is declared in more than one module: "
            f"'catalog_settings' at line {catalog_line} and 'probe_settings' "
            f"at line {probe_line}. The registry keeps a constant by its name "
            f"alone, so the built application raises RegistrationError at "
            f"bootstrap when the second one registers."
        )
        assert report.remediation == (
            "Give one of them another name, and change the code that reads "
            "it. A CONSTANT name can be used in one module of a project only."
        )
        assert report.context == {
            "constant": "MARKER",
            "declarations": [
                {
                    "module": "catalog_settings",
                    "file": "src/catalog_settings.s0ma",
                    "line": catalog_line,
                },
                {
                    "module": "probe_settings",
                    "file": "src/probe_settings.s0ma",
                    "line": probe_line,
                },
            ],
        }

    def test_the_finding_sits_on_the_first_declaration_in_module_order(self):
        (report,) = coded(resolve(TWO_MODULES))
        assert report.file == "src/catalog_settings.s0ma"
        assert report.line == cell_line(CATALOG, "MARKER")

    def test_dev_reports_an_error(self):
        found = coded(resolve(TWO_MODULES, mode=StrictnessMode.DEV))
        assert [item.severity for item in found] == ["error"]

    @pytest.mark.parametrize("mode", list(StrictnessMode))
    def test_every_mode_reports_an_error(self, mode):
        found = coded(resolve(TWO_MODULES, mode=mode))
        assert [item.severity for item in found] == ["error"]

    def test_three_modules_are_all_named(self):
        third = module_source("ui_settings", "MARKER")
        found = coded(resolve({**TWO_MODULES, "ui_settings": third}))
        assert len(found) == 1
        report = found[0]
        assert (
            f"'catalog_settings' at line {cell_line(CATALOG, 'MARKER')}, "
            f"'probe_settings' at line {cell_line(PROBE, 'MARKER')} and "
            f"'ui_settings' at line {cell_line(third, 'MARKER')}."
        ) in report.message
        assert report.remediation.startswith("Give all but one of them another name")

    def test_one_finding_per_name(self):
        catalog = module_source("catalog_settings", "MARKER", "PAGE_SIZE")
        probe = module_source("probe_settings", "MARKER", "PAGE_SIZE")
        found = coded(resolve({"catalog_settings": catalog, "probe_settings": probe}))
        assert [item.context["constant"] for item in found] == ["MARKER", "PAGE_SIZE"]


class TestNoFinding:
    def test_one_constant_per_module_with_different_names(self):
        probe = module_source("probe_settings", "PROBE_MARKER")
        found = coded(resolve({"catalog_settings": CATALOG, "probe_settings": probe}))
        assert found == []

    def test_two_of_one_name_in_one_module_are_left_to_duplicate_declaration(self):
        both = module_source("catalog_settings", "MARKER", "MARKER")
        other = module_source("probe_settings", "PROBE_MARKER")
        found = coded(resolve({"catalog_settings": both, "probe_settings": other}))
        assert found == []


class TestTheRealCommand:
    """What a person at a terminal sees: ``s0ma check`` over a real project."""

    @pytest.fixture
    def project(self, tmp_path: Path) -> Path:
        root = tmp_path / "constant_name_collision"
        shutil.copytree(FIXTURE, root)
        return root

    def check(self, root: Path, mode: str, capsys) -> tuple[int, dict]:
        code = S0maCLI().run([
            "--project-root", str(root), "check", "--mode", mode, "--format", "json",
        ])
        return code, json.loads(capsys.readouterr().out)

    @pytest.mark.parametrize("mode", ["strict", "dev"])
    def test_check_refuses_it(self, project, mode, capsys):
        code, report = self.check(project, mode, capsys)
        assert code != 0
        assert [item["code"] for item in report["errors"]] == [CODE]
        assert report["warnings"] == []
        found = report["errors"][0]
        assert found["severity"] == "error"
        assert Path(found["file"]).name == "catalog_settings.s0ma"
        assert found["line"] == 23
        assert (
            "'catalog_settings' at line 23 and 'probe_settings' at line 13"
            in found["message"]
        )

    def test_renaming_one_clears_it(self, project, capsys):
        probe = project / "src" / "probe_settings.s0ma"
        probe.write_text(
            probe.read_text(encoding="utf-8").replace("MARKER", "PROBE_MARKER"),
            encoding="utf-8",
        )
        code, report = self.check(project, "strict", capsys)
        assert report["errors"] == []
        assert code == 0


class TestTheRuntimeBridge:
    """The emitted ``register_constant`` call, through the bridge, into core."""

    @pytest.fixture
    def registry(self):
        fresh = ComponentRegistry(persist=False)
        set_registry(fresh)
        try:
            yield fresh
        finally:
            reset_registry()

    @staticmethod
    def emit(module_path: str | None, value: str) -> None:
        kwargs = {
            "name": "MARKER",
            "layer": Layer.DOMAIN,
            "intent": "A marker string a module publishes.",
            "metadata": {"visibility": "PUBLIC", "schema": "str"},
            "value": value,
        }
        if module_path is not None:
            kwargs["module_path"] = module_path
        registration.register_constant(**kwargs)

    def test_a_second_module_is_refused(self, registry):
        self.emit("catalog_settings", "catalog")
        with pytest.raises(RegistrationError) as caught:
            self.emit("probe_settings", "probe")
        assert str(caught.value) == (
            "Component 'MARKER' is already registered (first registered from "
            "'catalog_settings'). Attempted re-registration from 'probe_settings'."
        )
        stored = registry.get("MARKER")
        assert stored is not None
        assert stored.module_path == "catalog_settings"

    def test_the_same_module_again_is_idempotent(self, registry):
        self.emit("catalog_settings", "catalog")
        self.emit("catalog_settings", "catalog")
        stored = registry.get("MARKER")
        assert stored is not None
        assert stored.module_path == "catalog_settings"

    def test_code_emitted_without_module_path_behaves_as_before(self, registry):
        self.emit(None, "catalog")
        self.emit(None, "probe")
        stored = registry.get("MARKER")
        assert stored is not None
        assert stored.module_path == ""
        assert stored.metadata["value"] == "catalog"
