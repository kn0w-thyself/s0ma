"""An ``exports:`` entry that names no declaration in its module.

``EXPORTED_NAME_NOT_FOUND``. A module with ``exports: [describe_self,
no_such_nerve]`` and no ``no_such_nerve`` passed ``s0ma check`` and
``s0ma build``; the built module's ``__all__`` listed ``no_such_nerve``, so
``from <module> import *`` raised ``AttributeError``. ``exports_helpers:``
already had this check (``EXPORTED_HELPER_NOT_FOUND``); ``exports:`` had
none. Now the validator reports each entry that names no declaration in
this module, at the line the entry is written on: an error in every mode.

An entry names a declaration in *this* module. A name brought in by
``uses:`` is not one, because ``exports:`` is the subset of this module's
components that other modules may reach (spec §4.10.1).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from s0ma_dsl.cli.main import S0maCLI
from s0ma_dsl.config import ERROR_CODE_DESCRIPTIONS, SEVERITY_MATRIX, StrictnessMode
from s0ma_dsl.parser.s0ma_parser import parse_s0ma
from s0ma_dsl.semantic.validator import validate_module

CODE = "EXPORTED_NAME_NOT_FOUND"

FILENAME = "core_domain.s0ma"

# The starter module ``s0ma new project`` writes, with its ``exports:``
# line left open. Line 5 is the ``exports:`` line.
HEADER = """\
module core_domain
    layer: DOMAIN
    version: 0.1.0
    intent: "The starter feature's domain surface."
{exports}
    requires: []
    uses: {uses}

    soft_requires: none
    runtime_only_requires: none
    deferred_requires: none
    exports_helpers: {exports_helpers}
"""

NERVE = '''nerve {name} :: DOMAIN
    kind: FUNCTION
    visibility: PUBLIC
    intent: "Return a one-line description of what this component does."
    expects: "No input."
    guarantees: "Returns a non-empty human-readable string."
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
        """Describe this starter component in one line."""
        return "A s0ma starter component."
'''

MODEL = """cell {name} :: DOMAIN
    kind: MODEL
    visibility: PUBLIC
    intent: "A small record this module publishes."
    schema: "class with value: str"
    invariants: none
    covered_by: none
    ---
    class {name}:
        value: str = "core_domain"
"""

GANGLION = """ganglion {name} :: DOMAIN
    visibility: PUBLIC
    intent: "Watches this module's nerve for slow calls."
    observes: [describe_self]
    scope: SUBSYSTEM
    priors: "Calls finish quickly."
    on_anomaly: "Log a warning."
    forbids: none
    depends_on: none
    covered_by: none
    ---
    def {name}(signals: list) -> dict:
        return {{"count": len(signals)}}
"""

HELPER = """helper {name} :: DOMAIN
    intent: "A private helper of this module."
    ---
    def {name}() -> str:
        return "core_domain"
"""


def inline(*names: str) -> str:
    return f"    exports: [{', '.join(names)}]"


def block(*names: str) -> str:
    return "\n".join(["    exports:", *(f"      - {name}" for name in names)])


def source(
    exports: str,
    *declarations: str,
    uses: str = "[]",
    exports_helpers: str = "none",
) -> str:
    header = HEADER.format(exports=exports, uses=uses, exports_helpers=exports_helpers)
    return header + "".join("\n" + d for d in declarations)


def starter(exports: str, **kwargs: str) -> str:
    return source(exports, NERVE.format(name="describe_self"), **kwargs)


def findings(text: str, mode: StrictnessMode = StrictnessMode.STRICT, code: str = CODE):
    module = parse_s0ma(text, FILENAME, mode=mode)
    errors = validate_module(module, mode=mode, filename=FILENAME)
    return [e for e in errors if e.code == code]


class TestTheCode:
    def test_it_is_an_error_in_every_mode(self):
        assert SEVERITY_MATRIX[CODE] == dict.fromkeys(StrictnessMode, "error")

    def test_it_has_a_description(self):
        assert "`exports:`" in ERROR_CODE_DESCRIPTIONS[CODE]
        assert "`__all__`" in ERROR_CODE_DESCRIPTIONS[CODE]


class TestTheEntryThatNamesNothing:
    @pytest.mark.parametrize("mode", [StrictnessMode.STRICT, StrictnessMode.DEV])
    def test_it_fails_at_the_exports_line(self, mode):
        found = findings(starter(inline("describe_self", "no_such_nerve")), mode)
        assert len(found) == 1
        finding = found[0]
        assert finding.severity == "error"
        assert finding.line == 5
        assert finding.file == FILENAME
        assert "'no_such_nerve'" in finding.message
        assert "`exports:`" in finding.message
        assert "'no_such_nerve'" in finding.remediation
        assert finding.context == {
            "module": "core_domain",
            "missing_export": "no_such_nerve",
            "declared_names": ["describe_self"],
        }

    @pytest.mark.parametrize("mode", list(StrictnessMode))
    def test_every_mode_reports_an_error(self, mode):
        found = findings(starter(inline("describe_self", "no_such_nerve")), mode)
        assert [f.severity for f in found] == ["error"]

    def test_the_block_form_reports_each_entry_at_its_own_line(self):
        text = starter(block("no_such_nerve", "describe_self", "no_such_cell"))
        found = findings(text)
        assert [(f.context["missing_export"], f.line) for f in found] == [
            ("no_such_nerve", 6),
            ("no_such_cell", 8),
        ]
        lines = text.splitlines()
        assert lines[5].strip() == "- no_such_nerve"
        assert lines[7].strip() == "- no_such_cell"

    def test_one_finding_per_missing_entry(self):
        found = findings(starter(inline("ghost_a", "describe_self", "ghost_b")))
        assert [f.context["missing_export"] for f in found] == ["ghost_a", "ghost_b"]
        assert {f.line for f in found} == {5}

    def test_a_typo_is_reported(self):
        found = findings(starter(inline("describe_slef")))
        assert [f.context["missing_export"] for f in found] == ["describe_slef"]

    def test_a_name_brought_in_by_uses_is_not_this_modules_declaration(self):
        text = starter(
            inline("describe_self", "format_line"),
            uses="[shared.format_line]",
        )
        found = findings(text)
        assert [f.context["missing_export"] for f in found] == ["format_line"]


class TestACorrectList:
    def test_the_starter_module_gets_no_finding(self):
        assert findings(starter(inline("describe_self"))) == []

    def test_the_block_form_gets_no_finding(self):
        assert findings(starter(block("describe_self"))) == []

    def test_an_empty_list_gets_no_finding(self):
        assert findings(source(inline())) == []

    def test_a_cell_and_a_ganglion_get_no_finding(self):
        text = source(
            inline("describe_self", "Record", "watch_self"),
            NERVE.format(name="describe_self"),
            MODEL.format(name="Record"),
            GANGLION.format(name="watch_self"),
        )
        assert findings(text) == []

    def test_the_parser_keeps_each_entry_line(self):
        inline_module = parse_s0ma(starter(inline("describe_self", "x")), FILENAME)
        assert inline_module.module.export_lines == (5, 5)
        block_module = parse_s0ma(starter(block("describe_self", "x")), FILENAME)
        assert block_module.module.export_lines == (6, 7)
        empty_module = parse_s0ma(source(inline()), FILENAME)
        assert empty_module.module.export_lines == ()


class TestExportsHelpersIsUnchanged:
    def test_a_missing_helper_is_still_exported_helper_not_found(self):
        text = source(
            inline("describe_self"),
            NERVE.format(name="describe_self"),
            HELPER.format(name="_format"),
            exports_helpers="[_formatt]",
        )
        helper_found = findings(text, code="EXPORTED_HELPER_NOT_FOUND")
        assert [f.context["missing_helper"] for f in helper_found] == ["_formatt"]
        assert findings(text) == []

    def test_a_listed_helper_gets_neither_finding(self):
        text = source(
            inline("describe_self"),
            NERVE.format(name="describe_self"),
            HELPER.format(name="_format"),
            exports_helpers="[_format]",
        )
        assert findings(text, code="EXPORTED_HELPER_NOT_FOUND") == []
        assert findings(text) == []

    def test_a_helper_named_only_in_exports_helpers_is_not_needed_in_exports(self):
        text = source(
            inline(),
            HELPER.format(name="_format"),
            exports_helpers="[_format]",
        )
        assert findings(text) == []


PYPROJECT = """\
[project]
name = "exports_probe"
version = "0.0.1"

[tool.s0ma]
source_roots = ["src"]
test_roots = []
build_dir = "exports_probe_build"
bootstrap_files = []
"""


class TestTheRealCommands:
    """What a person at a terminal sees: ``s0ma check`` and ``s0ma build``."""

    @pytest.fixture
    def project(self, tmp_path: Path) -> Path:
        root = tmp_path / "exports_probe"
        (root / "src").mkdir(parents=True)
        (root / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
        (root / "src" / FILENAME).write_text(
            starter(inline("describe_self", "no_such_nerve")), encoding="utf-8"
        )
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
        assert Path(found["file"]).name == FILENAME
        assert found["line"] == 5
        assert "'no_such_nerve' in `exports:`" in found["message"]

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
        assert not (project / "exports_probe_build" / "core_domain.py").exists()

    def test_removing_the_entry_clears_it(self, project, capsys):
        module = project / "src" / FILENAME
        module.write_text(
            module.read_text(encoding="utf-8").replace(", no_such_nerve]", "]"),
            encoding="utf-8",
        )
        code, report = self.run(project, ["check", "--mode", "strict"], capsys)
        assert report["errors"] == []
        assert code == 0
