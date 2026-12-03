"""Two tests in one module that define one test function (spec §4.8.2, §4.8.3).

``TEST_NAME_COLLISION``. Every ``test`` body in a module is emitted into
one Python file, so when two bodies define the same top-level function the
later definition replaces the earlier one. When pytest collects that name,
it runs only the later test, and the earlier one still counts as coverage
for the parts it names.

``HELPER_NAME_COLLISION`` stays as it was: a warning for every top-level
clash, tests and helpers alike. The new code is reported beside it, and only
for a name pytest collects, decided the way ``TEST_NOT_COLLECTED`` decides
it, from the project's own runner settings when it has any.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from s0ma_dsl.cli.main import S0maCLI
from s0ma_dsl.config import SEVERITY_MATRIX, StrictnessMode
from s0ma_dsl.parser.s0ma_parser import parse_s0ma
from s0ma_dsl.semantic import validator
from s0ma_dsl.semantic.validator import validate_module

HEADER = """\
module probe_tests
    layer: DOMAIN
    version: 0.1.0
    intent: "Checks written to share a function name, or not."
    exports: []
    requires: none
    uses: none
    soft_requires: none
    runtime_only_requires: none
    deferred_requires: none
    exports_helpers: none
"""

TEST = """
test {name} :: DOMAIN
    intent: "Two and two make four."
    tests: [probe.add]
    expects: none
    depends_on: none
    mocks: none
    ---
{body}
"""


def block(name: str, body: str) -> str:
    """One ``test`` declaration whose code is *body*."""
    indented = "\n".join("    " + line if line else line for line in body.split("\n"))
    return TEST.format(name=name, body=indented)


def module_of(*blocks: tuple[str, str]) -> str:
    """A module holding one ``test`` declaration per ``(name, body)`` pair."""
    return HEADER + "".join(block(name, body) for name, body in blocks)


def lines_of(source: str, text: str) -> list[int]:
    """The 1-based lines of *source* that contain *text*."""
    return [number for number, line in enumerate(source.split("\n"), 1) if text in line]


def findings(
    source: str,
    *,
    mode: StrictnessMode = StrictnessMode.STRICT,
    filename: str = "probe_tests.s0ma",
) -> list:
    module = parse_s0ma(source, filename, mode=mode)
    return list(validate_module(module, mode=mode, filename=filename))


def coded(items: list, code: str) -> list:
    return [item for item in items if item.code == code]


SUMS = "def test_sums() -> None:\n    assert 2 + 2 == 4"
TWO_TESTS_ONE_NAME = module_of(("first", SUMS), ("second", SUMS))


@pytest.fixture(autouse=True)
def fresh_runner_settings():
    """The settings reading is cached per directory; each test starts clean."""
    validator._runner_settings_above.cache_clear()
    yield
    validator._runner_settings_above.cache_clear()


FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "invalid" / "test_name_collision.s0ma"
)
"""The deliberately failing fixture, named after the code it trips."""


class TestTheNegativeFixture:
    """What a person at a terminal sees: the real command, over a real file."""

    def check(self, mode: str, capsys) -> dict[str, list[dict]]:
        S0maCLI().run(["check", str(FIXTURE), "--mode", mode, "--format", "json"])
        return json.loads(capsys.readouterr().out)

    def test_strict_refuses_it_on_the_later_definition(self, capsys):
        report = self.check("strict", capsys)
        assert [item["code"] for item in report["errors"]] == ["TEST_NAME_COLLISION"]
        found = report["errors"][0]
        # The second ``def test_sums`` replaces the first.
        assert found["line"] == 31
        assert "test 'sums_are_right' at line 21" in found["message"]
        assert "test 'sums_of_three' at line 31" in found["message"]

    def test_strict_still_gives_the_helper_warning(self, capsys):
        report = self.check("strict", capsys)
        assert [item["code"] for item in report["warnings"]] == ["HELPER_NAME_COLLISION"]

    def test_dev_warns_with_both_codes(self, capsys):
        report = self.check("dev", capsys)
        assert report["errors"] == []
        assert sorted(item["code"] for item in report["warnings"]) == [
            "HELPER_NAME_COLLISION",
            "TEST_NAME_COLLISION",
        ]


class TestTwoTestsOneName:
    def test_strict_reports_an_error_that_names_both_declarations(self):
        found = coded(findings(TWO_TESTS_ONE_NAME), "TEST_NAME_COLLISION")
        assert len(found) == 1
        report = found[0]
        first, second = lines_of(TWO_TESTS_ONE_NAME, "def test_sums")
        assert report.severity == "error"
        assert report.message == (
            f"Two tests in this module define the same function, 'test_sums': "
            f"test 'first' at line {first} and test 'second' at line {second}. "
            f"pytest runs only the later one, so test 'first' never runs, while "
            f"it still counts as coverage for the parts it names."
        )
        assert report.remediation == (
            f"Give one of the two functions another name that starts with "
            f"`test`, for example the one in test 'first' at line {first}. "
            f"Then pytest runs both tests."
        )
        assert report.context == {
            "function": "test_sums",
            "declaring_tests": ["first", "second"],
            "lines": [first, second],
            "tests_not_run": ["first"],
            "collected_patterns": ["test"],
        }

    def test_the_finding_sits_on_the_later_definition(self):
        (report,) = coded(findings(TWO_TESTS_ONE_NAME), "TEST_NAME_COLLISION")
        assert report.line == lines_of(TWO_TESTS_ONE_NAME, "def test_sums")[-1]

    def test_dev_reports_a_warning(self):
        found = coded(
            findings(TWO_TESTS_ONE_NAME, mode=StrictnessMode.DEV), "TEST_NAME_COLLISION",
        )
        assert [item.severity for item in found] == ["warning"]

    def test_the_helper_warning_is_still_given_unchanged(self):
        found = coded(findings(TWO_TESTS_ONE_NAME), "HELPER_NAME_COLLISION")
        assert len(found) == 1
        report = found[0]
        assert report.severity == "warning"
        assert report.message == (
            "Helper function 'test_sums' is defined at module-scope in both "
            "test 'first' and test 'second'. The second definition will "
            "overwrite the first at module scope."
        )
        # Where it has always been: the module's first test declaration.
        assert report.line == lines_of(TWO_TESTS_ONE_NAME, "test first ::")[0]

    def test_an_async_test_function_counts(self):
        body = "async def test_sums() -> None:\n    assert 2 + 2 == 4"
        source = module_of(("first", body), ("second", body))
        assert len(coded(findings(source), "TEST_NAME_COLLISION")) == 1

    def test_three_tests_name_every_one_that_never_runs(self):
        source = module_of(("first", SUMS), ("second", SUMS), ("third", SUMS))
        (report,) = coded(findings(source), "TEST_NAME_COLLISION")
        first, second, third = lines_of(source, "def test_sums")
        assert report.message.startswith(
            f"3 tests in this module define the same function, 'test_sums': "
            f"test 'first' at line {first}, test 'second' at line {second} and "
            f"test 'third' at line {third}. pytest runs only the last one, so "
            f"tests 'first' and 'second' never run,"
        )
        assert report.line == third
        assert report.context["tests_not_run"] == ["first", "second"]

    def test_different_test_names_are_not_reported(self):
        other = "def test_other_sums() -> None:\n    assert 2 + 2 == 4"
        source = module_of(("first", SUMS), ("second", other))
        assert coded(findings(source), "TEST_NAME_COLLISION") == []

    def test_a_test_function_inside_another_def_is_not_reported(self):
        wrapped = "def test_{n}() -> None:\n    def test_inner() -> None:\n        pass"
        source = module_of(
            ("first", wrapped.format(n="one")), ("second", wrapped.format(n="two")),
        )
        assert coded(findings(source), "TEST_NAME_COLLISION") == []


class TestPlainHelpers:
    """Two helpers of one name keep the warning they had, and nothing more."""

    def test_two_helpers_of_one_name_get_only_the_helper_warning(self):
        def body(test: str) -> str:
            return (
                "def make_pair() -> tuple[int, int]:\n"
                "    return 2, 2\n"
                "\n"
                f"def {test}() -> None:\n"
                "    left, right = make_pair()\n"
                "    assert left + right == 4"
            )

        source = module_of(("first", body("test_one")), ("second", body("test_two")))
        items = findings(source)
        assert [item.code for item in coded(items, "HELPER_NAME_COLLISION")] == [
            "HELPER_NAME_COLLISION",
        ]
        assert coded(items, "HELPER_NAME_COLLISION")[0].severity == "warning"
        assert coded(items, "TEST_NAME_COLLISION") == []


class TestTheProjectsOwnRunnerSettings:
    """The names that count are the ones the project's runner collects."""

    def write(self, tmp_path: Path, source: str) -> str:
        (tmp_path / "pytest.ini").write_text(
            "[pytest]\npython_functions = check_*\n", encoding="utf-8",
        )
        path = tmp_path / "probe_tests.s0ma"
        path.write_text(source, encoding="utf-8")
        return str(path)

    def test_a_configured_name_is_reported(self, tmp_path):
        body = "def check_sums() -> None:\n    assert 2 + 2 == 4"
        source = module_of(("first", body), ("second", body))
        found = coded(
            findings(source, filename=self.write(tmp_path, source)), "TEST_NAME_COLLISION",
        )
        assert len(found) == 1
        assert "starts with `check_*`" in found[0].remediation

    def test_a_name_the_runner_does_not_collect_is_left_to_the_helper_warning(
        self, tmp_path,
    ):
        items = findings(
            TWO_TESTS_ONE_NAME, filename=self.write(tmp_path, TWO_TESTS_ONE_NAME),
        )
        assert coded(items, "TEST_NAME_COLLISION") == []
        assert len(coded(items, "HELPER_NAME_COLLISION")) == 1


class TestTheLadder:
    def test_ranked_like_a_test_that_is_not_collected(self):
        assert SEVERITY_MATRIX["TEST_NAME_COLLISION"] == {
            StrictnessMode.MIGRATION: "warning",
            StrictnessMode.DEV: "warning",
            StrictnessMode.STRICT: "error",
            StrictnessMode.RELEASE: "error",
        }
        assert SEVERITY_MATRIX["TEST_NAME_COLLISION"] == SEVERITY_MATRIX["TEST_NOT_COLLECTED"]

    @pytest.mark.parametrize(
        "mode, severity",
        [
            (StrictnessMode.MIGRATION, "warning"),
            (StrictnessMode.DEV, "warning"),
            (StrictnessMode.STRICT, "error"),
            (StrictnessMode.RELEASE, "error"),
        ],
    )
    def test_the_report_carries_the_modes_severity(self, mode, severity):
        found = coded(findings(TWO_TESTS_ONE_NAME, mode=mode), "TEST_NAME_COLLISION")
        assert [item.severity for item in found] == [severity]
