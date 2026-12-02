"""A body diagnostic names the line of the ``.s0ma`` file it is about.

The parser checks every declaration body: it parses the body as Python
and reports a syntax error as ``PARSE_ERROR``, and it reports a body of
the wrong shape, a bare import, or a prohibited construct. Each of those
reports names a line. That line must be the line of the ``.s0ma`` file,
counted from the first line after the ``---`` separator, not from the
declaration's header. Every fixture here has a header of many lines, so a
line counted from the header lands far too early.
"""

from __future__ import annotations

import pytest

from s0ma_dsl.config import StrictnessMode
from s0ma_dsl.errors import S0maError
from s0ma_dsl.parser.s0ma_parser import parse_s0ma_with_warnings

pytestmark = pytest.mark.xfail(
    strict=True,
    reason="the parser counts body lines from the declaration's header line",
)

_MODULE = """\
module body_lines
    layer: DOMAIN
    version: 1.0.0
    intent: "Fixture for the line a body diagnostic reports."
    exports: [demo, later]

    requires: none
    uses: none
    soft_requires: none
    runtime_only_requires: none
    deferred_requires: none
    exports_helpers: none
"""

_NERVE_HEADER = """\
nerve {name} :: DOMAIN
    kind: FUNCTION
    visibility: PUBLIC
    intent: "A nerve with a long header."
    expects: "Any input."
    guarantees: "Returns a value."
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
"""

_GOOD_BODY = """\
    def {name}(x):
        return x
"""

_EXAMPLE = """\
example demo_example
    intent: "Shows the demo nerve."
    demonstrates: [nerve::demo]
    runs_in: standalone
    ---
    value = 1
    total = value +
"""


def _nerve(name: str, body: str) -> str:
    return _NERVE_HEADER.format(name=name) + body


def _line_of(source: str, needle: str) -> int:
    """The 1-based line of the only line in *source* that contains *needle*."""
    hits = [
        number
        for number, line in enumerate(source.splitlines(), start=1)
        if needle in line
    ]
    assert len(hits) == 1, f"{needle!r} is on lines {hits}"
    return hits[0]


def _first_body_line(source: str, name: str) -> int:
    """The line right after the ``---`` that closes *name*'s header."""
    header = _line_of(source, f"nerve {name} ::")
    lines = source.splitlines()
    for number in range(header, len(lines) + 1):
        if lines[number - 1].strip() == "---":
            return number + 1
    raise AssertionError(f"no separator after nerve {name}")


def _diagnostics(source: str, mode: StrictnessMode = StrictnessMode.DEV):
    """Every body diagnostic the parser gives *source*: the raised one or the warnings."""
    try:
        _, warnings = parse_s0ma_with_warnings(source, "fixture.s0ma", mode=mode)
    except S0maError as error:
        return [error]
    return list(warnings)


def _only(diagnostics, code: str) -> S0maError:
    found = [d for d in diagnostics if d.code == code]
    assert len(found) == 1, [(d.code, d.line, d.message) for d in diagnostics]
    return found[0]


class TestSyntaxErrorLine:
    """``PARSE_ERROR`` for invalid Python names the line the error is on."""

    _BAD = "return x +"

    def _body(self, *, leading_blank: bool = False) -> str:
        body = (
            "    def demo(x):\n"
            "        y = x\n"
            "        z = y\n"
            f"        {self._BAD}\n"
        )
        return ("\n" + body) if leading_blank else body

    def test_nerve_body(self) -> None:
        source = _MODULE + _nerve("demo", self._body())
        error = _only(_diagnostics(source), "PARSE_ERROR")
        assert error.line == _line_of(source, self._BAD)

    def test_leading_blank_line_is_counted(self) -> None:
        source = _MODULE + _nerve("demo", self._body(leading_blank=True))
        error = _only(_diagnostics(source), "PARSE_ERROR")
        assert error.line == _line_of(source, self._BAD)

    def test_second_declaration(self) -> None:
        source = (
            _MODULE
            + _nerve("demo", _GOOD_BODY.format(name="demo"))
            + "\n"
            + _nerve("later", self._body().replace("def demo", "def later"))
        )
        error = _only(_diagnostics(source), "PARSE_ERROR")
        assert error.line == _line_of(source, self._BAD)

    def test_example_body(self) -> None:
        source = (
            _MODULE
            + _nerve("demo", _GOOD_BODY.format(name="demo"))
            + "\n"
            + _EXAMPLE
        )
        error = _only(_diagnostics(source), "PARSE_ERROR")
        assert error.line == _line_of(source, "total = value +")


class TestOtherBodyDiagnosticLines:
    """The other body diagnostics count from the same first body line."""

    def test_bare_import(self) -> None:
        body = (
            "    def demo(x):\n"
            "        y = x\n"
            "        import json\n"
            "        return json.dumps(y)\n"
        )
        source = _MODULE + _nerve("demo", body)
        warning = _only(_diagnostics(source), "BARE_IMPORT")
        assert warning.line == _line_of(source, "import json")

    def test_prohibited_construct(self) -> None:
        body = (
            "    def demo(x):\n"
            "        y = x\n"
            "        return eval(y)\n"
        )
        source = _MODULE + _nerve("demo", body)
        warning = _only(_diagnostics(source), "PROHIBITED_CONSTRUCT")
        assert warning.line == _line_of(source, "eval(y)")

    def test_nerve_body_that_is_not_a_function(self) -> None:
        source = _MODULE + _nerve("demo", "    demo = 1\n")
        error = _only(_diagnostics(source), "PARSE_ERROR")
        assert error.line == _first_body_line(source, "demo")

    def test_class_body_in_a_function_nerve(self) -> None:
        source = _MODULE + _nerve("demo", "    class Demo:\n        pass\n")
        error = _only(_diagnostics(source), "CLASS_BODY_IN_NERVE")
        assert error.line == _first_body_line(source, "demo")


@pytest.mark.parametrize("mode", list(StrictnessMode))
def test_line_does_not_depend_on_mode(mode: StrictnessMode) -> None:
    body = "    def demo(x):\n        return x +\n"
    source = _MODULE + _nerve("demo", body)
    error = _only(_diagnostics(source, mode), "PARSE_ERROR")
    assert error.line == _line_of(source, "return x +")
