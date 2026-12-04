"""A deferred import cannot be caught by a ``try`` in the def that uses it.

``DEFERRED_IMPORT_ABOVE_TRY``. The emitter injects each
``deferred_requires:`` import at the top of every def that uses the name,
after the docstring and before the first authored statement (spec
§4.5.1). So a body that writes::

    try:
        textwrap.dedent("ready")
    except ImportError:
        return False

never reaches its handler: when the package is there at build time and
missing at run time, the import fails above the ``try`` and the call
raises. ``s0ma check`` said nothing. Now it warns, in every mode, once per
def and name, when every use of the name in the def sits inside a ``try``
with a handler that names ``ImportError`` or ``ModuleNotFoundError``,
alone or in a tuple.

Catch-alls do not count. A def that catches ``Exception`` or
``BaseException``, or has a bare ``except:``, around a deferred name gets
no warning: those handlers guard many failures, and an author who wants
the import to fail the call has no other way to write that handler.
"""

from __future__ import annotations

import json
import textwrap
from typing import TYPE_CHECKING

import pytest

from s0ma_dsl.cli.main import EXIT_SUCCESS, S0maCLI
from s0ma_dsl.codegen.python_emitter import PythonEmitter
from s0ma_dsl.config import ERROR_CODE_DESCRIPTIONS, SEVERITY_MATRIX, StrictnessMode
from s0ma_dsl.parser.s0ma_parser import parse_s0ma
from s0ma_dsl.resolver.dependency import DependencyResolver

if TYPE_CHECKING:
    from pathlib import Path

    from s0ma_dsl.errors import S0maResolutionError

CODE = "DEFERRED_IMPORT_ABOVE_TRY"

MODULE = "core_domain"
FILENAME = f"{MODULE}.s0ma"

HEADER = """\
module core_domain
    layer: DOMAIN
    version: 0.1.0
    intent: "The starter feature's domain surface."
    exports: []
    requires: {requires}
    uses: []

    soft_requires: {soft_requires}
    runtime_only_requires: {runtime_only_requires}
    deferred_requires: {deferred_requires}
    exports_helpers: none
"""

NERVE = '''nerve can_wrap :: DOMAIN
    kind: FUNCTION
    visibility: INTERNAL
    intent: "Say whether the optional text wrapping package can be used."
    expects: "No input."
    guarantees: "Returns True when the package loads and False when it does not."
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
    def can_wrap() -> bool:
        """Report whether the text wrapping package loads."""
{body}'''

MODEL = '''cell Wrapper :: DOMAIN
    kind: MODEL
    visibility: INTERNAL
    intent: "A small record that wraps its own text."
    schema: "class with value: str"
    invariants: none
    covered_by: none
    ---
    class Wrapper:
        value: str = "ready"

        def wrapped(self) -> bool:
{body}'''

GUARDED = """\
try:
    textwrap.dedent("ready")
except ImportError:
    return False
return True
"""

UNGUARDED = """\
textwrap.dedent("ready")
return True
"""


def body(text: str, indent: int = 8) -> str:
    return textwrap.indent(textwrap.dedent(text), " " * indent)


def guarded_by(handler: str) -> str:
    return (
        "try:\n"
        '    textwrap.dedent("ready")\n'
        f"{handler}\n"
        "    return False\n"
        "return True\n"
    )


def source(
    def_body: str = GUARDED,
    *,
    deferred_requires: str = "[textwrap]",
    requires: str = "[]",
    soft_requires: str = "none",
    runtime_only_requires: str = "none",
    extra: str = "",
) -> str:
    header = HEADER.format(
        requires=requires,
        soft_requires=soft_requires,
        runtime_only_requires=runtime_only_requires,
        deferred_requires=deferred_requires,
    )
    return header + NERVE.format(body=body(def_body)) + extra


def resolve(
    text: str, mode: StrictnessMode = StrictnessMode.DEV
) -> list[S0maResolutionError]:
    module = parse_s0ma(text, filename=FILENAME)
    return DependencyResolver(mode=mode).resolve(
        {MODULE: module}, filenames={MODULE: FILENAME}, check_imports=False
    )


def found(text: str, mode: StrictnessMode = StrictnessMode.DEV) -> list[S0maResolutionError]:
    return [error for error in resolve(text, mode) if error.code == CODE]


def line_of(text: str, needle: str) -> int:
    """The 1-based line of the first line of *text* that is *needle* once stripped."""
    for number, line in enumerate(text.split("\n"), start=1):
        if line.strip() == needle:
            return number
    raise AssertionError(f"{needle!r} not in source")


class TestTheCode:
    def test_it_is_a_warning_in_every_mode(self):
        assert SEVERITY_MATRIX[CODE] == dict.fromkeys(StrictnessMode, "warning")

    def test_it_has_a_description(self):
        assert "ImportError" in ERROR_CODE_DESCRIPTIONS[CODE]
        assert "soft_requires:" in ERROR_CODE_DESCRIPTIONS[CODE]


class TestTheBuiltModule:
    def test_the_import_lands_above_the_try(self):
        """The premise: the emitter puts the import before the author's ``try``."""
        module = parse_s0ma(source(), filename=FILENAME)
        emitted = PythonEmitter(module_name=MODULE).emit(module)
        assert (
            "def can_wrap() -> bool:\n"
            '    """Report whether the text wrapping package loads."""\n'
            "    import textwrap\n"
            "    try:\n"
        ) in emitted


class TestAGuardedUse:
    @pytest.mark.parametrize("mode", list(StrictnessMode))
    def test_one_warning_in_every_mode(self, mode):
        text = source()
        (finding,) = found(text, mode)
        assert finding.severity == "warning"
        assert finding.file == FILENAME
        assert finding.line == line_of(text, "try:")
        assert finding.context == {
            "module": MODULE,
            "declaration": "can_wrap",
            "def": "can_wrap",
            "target": "textwrap",
            "local_name": "textwrap",
        }

    def test_the_message_says_the_import_runs_before_the_try(self):
        (finding,) = found(source())
        assert "injected at the top of 'can_wrap', before the 'try'" in finding.message
        assert "the handler never sees the failure" in finding.message
        assert "'soft_requires:'" in finding.remediation
        assert "'textwrap is None'" in finding.remediation
        assert "keep it in 'deferred_requires:'" in finding.remediation

    def test_no_warning_without_the_try(self):
        assert found(source(UNGUARDED)) == []

    def test_an_alias_is_the_name_that_counts(self):
        text = source(
            GUARDED.replace("textwrap.", "tw."), deferred_requires="[textwrap as tw]"
        )
        (finding,) = found(text)
        assert finding.context["local_name"] == "tw"

    def test_a_from_import_leaf_is_the_name_that_counts(self):
        text = source(
            GUARDED.replace("textwrap.dedent", "dedent"),
            deferred_requires="[textwrap:dedent]",
        )
        (finding,) = found(text)
        assert finding.context["local_name"] == "dedent"


class TestHandlerForms:
    @pytest.mark.parametrize(
        "handler",
        [
            "except ImportError:",
            "except ModuleNotFoundError:",
            "except (ImportError, ValueError):",
            "except (ValueError, ModuleNotFoundError):",
            "except ImportError as exc:",
            "except ModuleNotFoundError as exc:",
            "except (OSError, ImportError) as exc:",
        ],
    )
    def test_a_handler_that_names_the_import_failure_warns(self, handler):
        assert len(found(source(guarded_by(handler)))) == 1

    @pytest.mark.parametrize(
        "handler",
        [
            "except Exception:",
            "except BaseException:",
            "except:",
            "except Exception as exc:",
            "except ValueError:",
            "except (ValueError, OSError):",
        ],
    )
    def test_catch_alls_and_other_handlers_do_not(self, handler):
        assert found(source(guarded_by(handler))) == []

    def test_one_import_handler_among_others_is_enough(self):
        text = source(
            "try:\n"
            '    textwrap.dedent("ready")\n'
            "except ValueError:\n"
            "    return True\n"
            "except ImportError:\n"
            "    return False\n"
            "return True\n"
        )
        assert len(found(text)) == 1


class TestWhereTheUsesSit:
    def test_a_use_inside_and_a_use_outside_get_none(self):
        text = source('textwrap.dedent("first")\n' + GUARDED)
        assert found(text) == []

    def test_a_use_in_the_else_clause_gets_none(self):
        text = source(
            "try:\n"
            '    textwrap.dedent("ready")\n'
            "except ImportError:\n"
            "    return False\n"
            "else:\n"
            '    textwrap.dedent("again")\n'
            "return True\n"
        )
        assert found(text) == []

    def test_an_inner_try_for_another_error_is_still_inside_the_guard(self):
        text = source(
            "try:\n"
            "    try:\n"
            '        textwrap.dedent("ready")\n'
            "    except ValueError:\n"
            "        return True\n"
            "except ImportError:\n"
            "    return False\n"
            "return True\n"
        )
        (finding,) = found(text)
        assert finding.line == line_of(text, "try:")

    def test_a_nested_def_counts_for_the_def_that_receives_the_import(self):
        text = source(
            "def inner() -> bool:\n"
            "    try:\n"
            '        textwrap.dedent("ready")\n'
            "    except ImportError:\n"
            "        return False\n"
            "    return True\n"
            "return inner()\n"
        )
        (finding,) = found(text)
        assert finding.context["def"] == "can_wrap"

    def test_one_finding_per_def_and_name(self):
        text = source(
            "try:\n"
            '    textwrap.dedent("ready")\n'
            '    textwrap.indent("ready", " ")\n'
            "except ImportError:\n"
            "    return False\n"
            "try:\n"
            '    textwrap.shorten("ready", 3)\n'
            "except ModuleNotFoundError:\n"
            "    return False\n"
            "return True\n"
        )
        (finding,) = found(text)
        assert finding.line == line_of(text, "try:")

    def test_a_method_of_a_class_cell_is_its_own_def(self):
        text = source(UNGUARDED, extra="\n" + MODEL.format(body=body(GUARDED, 12)))
        (finding,) = found(text)
        assert finding.context["declaration"] == "Wrapper"
        assert finding.context["def"] == "wrapped"
        assert "'wrapped' in 'Wrapper'" in finding.message
        assert finding.line == line_of(text, "try:")


class TestOtherLists:
    @pytest.mark.parametrize(
        "field", ["requires", "soft_requires", "runtime_only_requires"]
    )
    def test_a_name_from_another_list_gets_none(self, field):
        text = source(deferred_requires="none", **{field: "[textwrap]"})
        assert found(text) == []


PYPROJECT = """\
[project]
name = "guard_probe"
version = "0.0.1"

[tool.s0ma]
source_roots = ["src"]
test_roots = []
build_dir = "guard_probe_build"
bootstrap_files = []
"""


class TestTheRealCommand:
    """What a person at a terminal sees from ``s0ma check``."""

    @pytest.fixture
    def project(self, tmp_path: Path) -> Path:
        root = tmp_path / "guard_probe"
        (root / "src").mkdir(parents=True)
        (root / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
        (root / "src" / FILENAME).write_text(source(), encoding="utf-8")
        return root

    @pytest.mark.parametrize("mode", ["dev", "strict", "release"])
    def test_check_prints_the_warning_and_passes(self, project, mode, capsys):
        code = S0maCLI().run(["--project-root", str(project), "check", "--mode", mode])
        out = capsys.readouterr().out
        assert code == EXIT_SUCCESS
        assert f"{FILENAME}:{line_of(source(), 'try:')}: WARNING [{CODE}]" in out
        assert "Results: 0 error(s), 1 warning(s)" in out

    def test_the_json_report_carries_one_warning_and_no_errors(self, project, capsys):
        code = S0maCLI().run(
            ["--project-root", str(project), "check", "--mode", "strict", "--format", "json"]
        )
        report = json.loads(capsys.readouterr().out)
        assert code == EXIT_SUCCESS
        assert report["errors"] == []
        assert [item["code"] for item in report["warnings"]] == [CODE]
        assert report["warnings"][0]["severity"] == "warning"

    def test_moving_the_use_out_of_the_try_clears_it(self, project, capsys):
        module = project / "src" / FILENAME
        module.write_text(source(UNGUARDED), encoding="utf-8")
        code = S0maCLI().run(
            ["--project-root", str(project), "check", "--mode", "strict", "--format", "json"]
        )
        report = json.loads(capsys.readouterr().out)
        assert code == EXIT_SUCCESS
        assert report["warnings"] == []
