"""One nerve, cell or ganglion name in two modules of a project.

``COMPONENT_NAME_COLLISION``. The emitted code registers every nerve, cell
and ganglion in the core registry under its bare name, whatever its kind.
Two modules that each declare a nerve ``main`` passed ``s0ma check`` and
built, and the build then raised ``RegistrationError`` at bootstrap. Two
TYPE cells of one name were worse: the registry kept one and dropped the
other without a word. Now ``s0ma check`` reports the clash first: an error
in every mode, once per name, on the first declaration in module order,
naming the kind, module and line of each declaration.

The check runs in the cross-module resolver beside
``CONSTANT_NAME_COLLISION``, which keeps a name whose declarations are all
CONSTANT cells. Two of one name in one module are ``DUPLICATE_DECLARATION``
and are not reported again here. Declarations the registry keys by module
are not counted: an integration's helpers register as ``module::name``,
tests register as ``module::name`` in a registry of their own, and helpers
are not registered.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from s0ma.exceptions import RegistrationError
from s0ma.registry import ComponentRegistry, reset_registry, set_registry

from s0ma_dsl.cli.main import S0maCLI
from s0ma_dsl.codegen.python_emitter import PythonEmitter
from s0ma_dsl.config import ERROR_CODE_DESCRIPTIONS, SEVERITY_MATRIX, StrictnessMode
from s0ma_dsl.parser.s0ma_parser import parse_s0ma
from s0ma_dsl.resolver.dependency import DependencyResolver

CODE = "COMPONENT_NAME_COLLISION"

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "component_name_collision"
"""A two-module project in which both modules declare a nerve named main."""

HEADER = """\
module {module}
    layer: DOMAIN
    version: 0.1.0
    intent: "A module that declares a few things, for a name clash check."
    requires: none
    exports: [{exports}]

    uses: none
    soft_requires: none
    runtime_only_requires: none
    deferred_requires: none
    exports_helpers: none
"""

NERVE = '''nerve {name} :: DOMAIN
    kind: FUNCTION
    visibility: PUBLIC
    intent: "Return the name of the module that holds it."
    expects: "Nothing."
    guarantees: "Returns a string."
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
    def {name}() -> str:
        """Return the module name."""
        return "{module}"
'''

MODEL = '''cell {name} :: DOMAIN
    kind: MODEL
    visibility: PUBLIC
    intent: "A small record this module publishes."
    schema: "class with value: str"
    invariants: none
    covered_by: none
    ---
    class {name}:
        value: str = "{module}"
'''

CONSTANT = '''cell {name} :: DOMAIN
    kind: CONSTANT
    visibility: PUBLIC
    intent: "A marker string this module publishes."
    schema: "str"
    invariants: none
    covered_by: none
    ---
    {name} = "{module}"
'''

TYPE = '''cell {name} :: DOMAIN
    kind: TYPE
    visibility: PUBLIC
    intent: "An alias this module publishes."
    schema: "type alias for str"
    invariants: none
    covered_by: none
    ---
    {name} = str
'''

GANGLION = '''ganglion {name} :: DOMAIN
    visibility: INTERNAL
    intent: "Watches this module's nerve for slow calls."
    observes: [probe_{module}]
    scope: SUBSYSTEM
    priors: "Calls finish quickly."
    on_anomaly: "Log a warning."
    forbids: none
    depends_on: none
    covered_by: none
    ---
    def {name}(signals: list) -> dict:
        return {{"count": len(signals)}}
'''

HELPER = '''helper {name} :: DOMAIN
    intent: "A private helper of this module."
    ---
    def {name}() -> str:
        """Return the module name."""
        return "{module}"
'''

TEST = '''test {name} :: DOMAIN
    intent: "The module's nerve returns the module name."
    tests: [probe_{module}]
    expects: none
    depends_on: none
    mocks: none
    ---
    def {name}() -> None:
        assert probe_{module}() == "{module}"
'''

TEMPLATES = {
    "nerve": NERVE,
    "MODEL": MODEL,
    "CONSTANT": CONSTANT,
    "TYPE": TYPE,
    "ganglion": GANGLION,
    "helper": HELPER,
    "test": TEST,
}

#: What the finding calls each kind.
LABELS = {
    "nerve": "nerve",
    "MODEL": "MODEL cell",
    "CONSTANT": "CONSTANT cell",
    "TYPE": "TYPE cell",
    "ganglion": "ganglion",
}


def module_source(module: str, *decls: tuple[str, str]) -> str:
    """A module named *module* holding one declaration per ``(kind, name)``.

    A ganglion or a test needs a nerve to point at, so a module that holds
    one also gets a nerve ``probe_<module>``.
    """
    body = [TEMPLATES[kind].format(name=name, module=module) for kind, name in decls]
    if any(kind in {"ganglion", "test"} for kind, _ in decls):
        body.insert(0, NERVE.format(name=f"probe_{module}", module=module))
    exported = [
        name for kind, name in decls if kind not in {"ganglion", "helper", "test"}
    ]
    if any(kind in {"ganglion", "test"} for kind, _ in decls):
        exported.insert(0, f"probe_{module}")
    exports = ", ".join(dict.fromkeys(exported))
    return HEADER.format(module=module, exports=exports) + "\n".join(body)


def decl_line(source: str, keyword: str, name: str) -> int:
    """The 1-based line of the first ``<keyword> <name> ::`` in *source*."""
    for number, line in enumerate(source.split("\n"), 1):
        if line.startswith(f"{keyword} {name} ::"):
            return number
    raise AssertionError(f"no {keyword} {name}")


def keyword_of(kind: str) -> str:
    return "cell" if kind in {"MODEL", "CONSTANT", "TYPE"} else kind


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


CLI_A = module_source("cli_a", ("nerve", "main"))
CLI_B = module_source("cli_b", ("nerve", "main"))
TWO_MODULES = {"cli_a": CLI_A, "cli_b": CLI_B}


class TestTheCode:
    def test_it_is_an_error_in_every_mode(self):
        assert SEVERITY_MATRIX[CODE] == dict.fromkeys(StrictnessMode, "error")

    def test_it_has_a_description(self):
        description = ERROR_CODE_DESCRIPTIONS[CODE]
        assert "RegistrationError" in description
        assert "another name" in description


class TestTwoNervesOneName:
    def test_strict_reports_one_error_naming_both_modules_and_lines(self):
        found = coded(resolve(TWO_MODULES))
        assert len(found) == 1
        report = found[0]
        line_a = decl_line(CLI_A, "nerve", "main")
        line_b = decl_line(CLI_B, "nerve", "main")
        assert report.severity == "error"
        assert report.message == (
            f"'main' is declared in more than one module: the nerve in "
            f"'cli_a' at line {line_a} and the nerve in 'cli_b' at line "
            f"{line_b}. The registry keeps each component by its name alone, "
            f"so the built application raises RegistrationError at bootstrap, "
            f"or keeps one and drops the other."
        )
        assert report.remediation == (
            "Give one of them another name, and change the code and the "
            "declarations that refer to it. A nerve, cell or ganglion name "
            "can be used in one module of a project only."
        )
        assert report.context == {
            "component": "main",
            "declarations": [
                {
                    "module": "cli_a",
                    "kind": "nerve",
                    "file": "src/cli_a.s0ma",
                    "line": line_a,
                },
                {
                    "module": "cli_b",
                    "kind": "nerve",
                    "file": "src/cli_b.s0ma",
                    "line": line_b,
                },
            ],
        }

    def test_the_finding_sits_on_the_first_declaration_in_module_order(self):
        (report,) = coded(resolve({"cli_b": CLI_B, "cli_a": CLI_A}))
        assert report.file == "src/cli_a.s0ma"
        assert report.line == decl_line(CLI_A, "nerve", "main")

    def test_dev_reports_an_error(self):
        found = coded(resolve(TWO_MODULES, mode=StrictnessMode.DEV))
        assert [item.severity for item in found] == ["error"]

    @pytest.mark.parametrize("mode", list(StrictnessMode))
    def test_every_mode_reports_an_error(self, mode):
        found = coded(resolve(TWO_MODULES, mode=mode))
        assert [item.severity for item in found] == ["error"]


#: Pairs of kinds that share one registry key. Every pair but two CONSTANT
#: cells, which ``CONSTANT_NAME_COLLISION`` keeps.
CLASHING_PAIRS = [
    ("nerve", "MODEL"),
    ("MODEL", "nerve"),
    ("TYPE", "TYPE"),
    ("CONSTANT", "TYPE"),
    ("TYPE", "CONSTANT"),
    ("CONSTANT", "nerve"),
    ("MODEL", "MODEL"),
    ("ganglion", "nerve"),
    ("ganglion", "ganglion"),
]


class TestAcrossKinds:
    @pytest.mark.parametrize(("first", "second"), CLASHING_PAIRS)
    def test_the_pair_is_reported_with_both_kinds(self, first, second):
        name = "Thing"
        one = module_source("mod_a", (first, name))
        two = module_source("mod_b", (second, name))
        found = coded(resolve({"mod_a": one, "mod_b": two}))
        assert len(found) == 1
        report = found[0]
        line_a = decl_line(one, keyword_of(first), name)
        line_b = decl_line(two, keyword_of(second), name)
        assert report.message.startswith(
            f"'{name}' is declared in more than one module: the "
            f"{LABELS[first]} in 'mod_a' at line {line_a} and the "
            f"{LABELS[second]} in 'mod_b' at line {line_b}."
        )
        assert [item["kind"] for item in report.context["declarations"]] == [
            LABELS[first], LABELS[second],
        ]

    def test_a_nerve_and_a_cell_of_one_name(self):
        nerve = module_source("cli_a", ("nerve", "main"))
        cell = module_source("cli_b", ("MODEL", "main"))
        (report,) = coded(resolve({"cli_a": nerve, "cli_b": cell}))
        assert "the nerve in 'cli_a'" in report.message
        assert "the MODEL cell in 'cli_b'" in report.message

    def test_two_type_cells_of_one_name(self):
        one = module_source("catalog_types", ("TYPE", "Sku"))
        two = module_source("probe_types", ("TYPE", "Sku"))
        (report,) = coded(resolve({"catalog_types": one, "probe_types": two}))
        assert report.context["component"] == "Sku"
        assert [item["module"] for item in report.context["declarations"]] == [
            "catalog_types", "probe_types",
        ]


class TestManyModulesAndNames:
    def test_three_modules_are_all_named(self):
        third = module_source("cli_c", ("nerve", "main"))
        found = coded(resolve({**TWO_MODULES, "cli_c": third}))
        assert len(found) == 1
        report = found[0]
        assert (
            f"the nerve in 'cli_a' at line {decl_line(CLI_A, 'nerve', 'main')}, "
            f"the nerve in 'cli_b' at line {decl_line(CLI_B, 'nerve', 'main')} and "
            f"the nerve in 'cli_c' at line {decl_line(third, 'nerve', 'main')}."
        ) in report.message
        assert report.remediation.startswith("Give all but one of them another name")

    def test_one_finding_per_name(self):
        one = module_source("cli_a", ("nerve", "main"), ("nerve", "usage"))
        two = module_source("cli_b", ("nerve", "main"), ("MODEL", "usage"))
        found = coded(resolve({"cli_a": one, "cli_b": two}))
        assert [item.context["component"] for item in found] == ["main", "usage"]


class TestNoFinding:
    def test_different_names(self):
        one = module_source("cli_a", ("nerve", "main"))
        two = module_source("cli_b", ("nerve", "main_b"))
        assert coded(resolve({"cli_a": one, "cli_b": two})) == []

    def test_two_of_one_name_in_one_module_are_left_to_duplicate_declaration(self):
        both = module_source("cli_a", ("nerve", "main"), ("MODEL", "main"))
        other = module_source("cli_b", ("nerve", "run"))
        assert coded(resolve({"cli_a": both, "cli_b": other})) == []

    def test_two_constants_stay_constant_name_collision(self):
        one = module_source("catalog_settings", ("CONSTANT", "MARKER"))
        two = module_source("probe_settings", ("CONSTANT", "MARKER"))
        found = resolve({"catalog_settings": one, "probe_settings": two})
        assert coded(found) == []
        assert len(coded(found, "CONSTANT_NAME_COLLISION")) == 1

    def test_helpers_of_one_name_are_not_registered(self):
        one = module_source("cli_a", ("helper", "_format"))
        two = module_source("cli_b", ("helper", "_format"))
        assert coded(resolve({"cli_a": one, "cli_b": two})) == []

    def test_a_helper_and_a_nerve_of_one_name(self):
        one = module_source("cli_a", ("helper", "render"))
        two = module_source("cli_b", ("nerve", "render"))
        assert coded(resolve({"cli_a": one, "cli_b": two})) == []

    def test_tests_of_one_name_register_by_module(self):
        one = module_source("cli_a", ("test", "test_it_runs"))
        two = module_source("cli_b", ("test", "test_it_runs"))
        assert coded(resolve({"cli_a": one, "cli_b": two})) == []

    def test_module_scoped_integration_helpers(self):
        """Two integrations each emit ``get_factory`` and three more helpers.

        They register with ``module_scoped=True``, under
        ``<module>::get_factory``, so they share their names freely.
        """
        sources = {
            "calendar_integration": integration_module(
                "calendar_integration", "CalendarIntegration", "CalendarClient",
                "smoke_calendar",
            ),
            "mail_integration": integration_module(
                "mail_integration", "MailIntegration", "MailClient", "smoke_mail",
            ),
        }
        assert coded(resolve(sources)) == []


class TestConstantsBesideOtherKinds:
    """A name CONSTANT cells share with another kind gets one finding, this one."""

    def test_two_constants_and_a_nerve_in_a_third_module(self):
        one = module_source("catalog_settings", ("CONSTANT", "MARKER"))
        two = module_source("probe_settings", ("CONSTANT", "MARKER"))
        three = module_source("ui_markers", ("nerve", "MARKER"))
        found = resolve({
            "catalog_settings": one, "probe_settings": two, "ui_markers": three,
        })
        assert coded(found, "CONSTANT_NAME_COLLISION") == []
        (report,) = coded(found)
        assert [
            (item["module"], item["kind"]) for item in report.context["declarations"]
        ] == [
            ("catalog_settings", "CONSTANT cell"),
            ("probe_settings", "CONSTANT cell"),
            ("ui_markers", "nerve"),
        ]
        assert report.remediation.startswith("Give all but one of them another name")

    def test_two_constants_and_a_type_cell_beside_one_of_them(self):
        one = module_source("catalog_settings", ("CONSTANT", "Marker"), ("TYPE", "Marker"))
        two = module_source("probe_settings", ("CONSTANT", "Marker"))
        found = resolve({"catalog_settings": one, "probe_settings": two})
        assert coded(found, "CONSTANT_NAME_COLLISION") == []
        (report,) = coded(found)
        assert [
            (item["module"], item["kind"]) for item in report.context["declarations"]
        ] == [
            ("catalog_settings", "CONSTANT cell"),
            ("catalog_settings", "TYPE cell"),
            ("probe_settings", "CONSTANT cell"),
        ]


def integration_module(module: str, integration: str, factory: str, smoke: str) -> str:
    """A module with a SERVICE factory, a smoke-test nerve and an integration."""
    nerve_fields = (
        "    visibility: PUBLIC\n"
        '    expects: "Nothing."\n'
        "    forbids: none\n"
        "    evaluates_at: FUNCTION_BOUNDARY\n"
        "    returns: none\n"
        "    raises: none\n"
        "    interface: none\n"
        "    latency_ms: none\n"
        "    depends_on: none\n"
        "    internal: none\n"
        "    expected_exceptions: none\n"
        "    consumes_via_dict: none\n"
        "    declares_attributes: none\n"
        "    covered_by: none\n"
    )
    return (
        f"module {module}\n"
        "    layer: INFRASTRUCTURE\n"
        "    version: 0.1.0\n"
        '    intent: "An adapter to an outside service."\n'
        f"    exports: [{integration}, {factory}, {smoke}]\n"
        "    requires: none\n"
        "    uses: none\n"
        "    soft_requires: none\n"
        "    runtime_only_requires: none\n"
        "    deferred_requires: none\n"
        "    exports_helpers: none\n"
        "\n"
        f"nerve {factory} :: INFRASTRUCTURE\n"
        "    kind: SERVICE\n"
        '    intent: "Build the client the integration hands out."\n'
        '    guarantees: "Returns a bundle of callables."\n'
        f"{nerve_fields}"
        "    provides: [fetch]\n"
        "    ---\n"
        f"    def {factory}():\n"
        "        def fetch(): return []\n"
        '        return {"fetch": fetch}\n'
        "\n"
        f"nerve {smoke} :: INFRASTRUCTURE\n"
        "    kind: FUNCTION\n"
        '    intent: "Check that the outside service answers."\n'
        '    guarantees: "Returns a status map."\n'
        f"{nerve_fields}"
        "    provides: none\n"
        "    ---\n"
        f"    def {smoke}():\n"
        '        return {"status": "ok"}\n'
        "\n"
        f"integration {integration} :: INFRASTRUCTURE\n"
        "    version: 0.1.0\n"
        '    intent: "Read-only adapter to an outside service."\n'
        f"    factory: {factory}\n"
        f"    smoke_test_primary: {smoke}\n"
        "    manifest: {}\n"
        "    requires: none\n"
        "    uses: none\n"
        "    raises: none\n"
    )


class TestTheRegistryItGuards:
    """Why the check exists: what the emitted code does in a fresh registry.

    If the registry ever keys these by ``module::name``, these tests fail,
    and the check and spec §4.10.4 need another look.
    """

    @pytest.fixture
    def registry(self):
        fresh = ComponentRegistry(persist=False)
        set_registry(fresh)
        try:
            yield fresh
        finally:
            reset_registry()

    @staticmethod
    def load(module: str, source: str) -> None:
        parsed = parse_s0ma(source, f"{module}.s0ma")
        code = PythonEmitter(module_name=module).emit(parsed)
        namespace: dict = {"__name__": module}
        exec(compile(code, f"{module}.py", "exec"), namespace)  # noqa: S102

    def test_two_nerves_of_one_name_raise_at_the_second(self, registry):
        self.load("cli_a", CLI_A)
        with pytest.raises(RegistrationError) as caught:
            self.load("cli_b", CLI_B)
        assert str(caught.value) == (
            "Component 'main' is already registered (first registered from "
            "'cli_a'). Attempted re-registration from 'cli_b'."
        )

    def test_two_type_cells_of_one_name_keep_the_first(self, registry):
        self.load("catalog_types", module_source("catalog_types", ("TYPE", "Sku")))
        self.load("probe_types", module_source("probe_types", ("TYPE", "Sku")))
        stored = registry.get("Sku")
        assert stored is not None
        assert stored.module_path == "catalog_types"
        assert "probe_types::Sku" not in registry


class TestTheRealCommands:
    """What a person at a terminal sees: ``s0ma check`` and ``s0ma build``."""

    @pytest.fixture
    def project(self, tmp_path: Path) -> Path:
        root = tmp_path / "component_name_collision"
        shutil.copytree(FIXTURE, root)
        return root

    @staticmethod
    def run(root: Path, command: list[str], capsys) -> tuple[int, dict]:
        code = S0maCLI().run(["--project-root", str(root), *command, "--format", "json"])
        return code, json.loads(capsys.readouterr().out)

    @staticmethod
    def assert_the_one_finding(report: dict) -> None:
        assert [item["code"] for item in report["errors"]] == [CODE]
        found = report["errors"][0]
        assert found["severity"] == "error"
        assert Path(found["file"]).name == "cli_a.s0ma"
        assert found["line"] == 13
        assert (
            "the nerve in 'cli_a' at line 13 and the nerve in 'cli_b' at line 13"
            in found["message"]
        )

    @pytest.mark.parametrize("mode", ["strict", "dev"])
    def test_check_refuses_it(self, project, mode, capsys):
        code, report = self.run(project, ["check", "--mode", mode], capsys)
        assert code == 1
        self.assert_the_one_finding(report)
        assert report["warnings"] == []

    @pytest.mark.parametrize("mode", ["strict", "dev"])
    def test_build_refuses_it(self, project, mode, capsys):
        code, report = self.run(project, ["build", "--mode", mode], capsys)
        assert code == 1
        self.assert_the_one_finding(report)

    def test_renaming_one_clears_it(self, project, capsys):
        cli_b = project / "src" / "cli_b.s0ma"
        cli_b.write_text(
            cli_b.read_text(encoding="utf-8")
            .replace("[main]", "[main_b]")
            .replace("nerve main ::", "nerve main_b ::")
            .replace("def main()", "def main_b()"),
            encoding="utf-8",
        )
        code, report = self.run(project, ["check", "--mode", "strict"], capsys)
        assert report["errors"] == []
        assert code == 0
