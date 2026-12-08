"""A ganglion's ``watches:`` line (ADR-017 §1-§3, as ADR-018 §1 and §6 change them).

The line names the nerves whose prohibitions a ganglion watches. It is
optional, holds at least one name when written, and each entry is a bare
name, ``module.name``, or ``module::name`` (ADR-017's amendment of
2026-12-08), canonicalised to ``module::name`` the way a ``tests:`` entry
is. An entry holds only when it names a nerve that has a
prohibition sentence, that the ganglion observes, and whose body is a
function, on a ``FUNCTION_BOUNDARY`` ganglion; every other case is one
``WATCH_TARGET_INVALID`` finding, which ``s0ma check`` and ``s0ma build``
both report.

The fixture project under ``fixtures/watches_line/project`` has a
``settings`` module of five nerves and a ``guards`` module of two ganglia,
neither of which writes the line. Each test copies it and writes the line
it needs. ``fixtures/watches_line/unwatched_build`` holds what the build
emitted for that project before the line existed.

``guard_settings`` observes ``SettingsStore``, a nerve whose body is a
class. The build does not wire a ganglion to such a part, and reports it
as ``GANGLION_NOT_CALLABLE`` (ADR-018 §6), an error in ``strict``. A test
that needs a clean strict run leaves ``SettingsStore`` out of the line, and
the others set that one finding aside.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from s0ma_dsl.cli.main import S0maCLI
from s0ma_dsl.codegen.observes_resolver import ProjectContext
from s0ma_dsl.codegen.watches_resolver import resolve_watches
from s0ma_dsl.config import ERROR_CODE_DESCRIPTIONS, SEVERITY_MATRIX, StrictnessMode
from s0ma_dsl.errors import S0maParseError
from s0ma_dsl.ir.schema import RESERVED_COMPONENT_METADATA_KEYS
from s0ma_dsl.parser.s0ma_parser import parse_s0ma
from s0ma_dsl.semantic_state import FIELD_CLASSIFICATIONS

HERE = Path(__file__).parent
FIXTURE = HERE / "fixtures" / "watches_line" / "project"
GOLDEN = HERE / "fixtures" / "watches_line" / "unwatched_build"
CODE = "WATCH_TARGET_INVALID"
BUILD_DIR = "watches_line_build"

# The first ``observes:`` line in guards.s0ma is guard_settings's.
_GUARD_OBSERVES = (
    "    observes: [read_settings, settings::write_settings, list_keys, "
    "rename_key, SettingsStore]\n"
)


def make_project(
    tmp_path: Path,
    watches: str | None,
    *,
    scope: str | None = None,
    settings_edit: tuple[str, str] | None = None,
    observe_store: bool = True,
) -> Path:
    """Copy the fixture and write ``watches`` after guard_settings's observes.

    ``observe_store=False`` takes ``SettingsStore`` out of the observes line.
    """
    root = tmp_path / "watches_line"
    shutil.copytree(FIXTURE, root)
    guards = root / "src" / "guards.s0ma"
    text = guards.read_text(encoding="utf-8")
    assert text.count(_GUARD_OBSERVES) == 1
    if watches is not None:
        text = text.replace(_GUARD_OBSERVES, _GUARD_OBSERVES + watches, 1)
    if scope is not None:
        text = text.replace(
            "    scope: FUNCTION_BOUNDARY\n", f"    scope: {scope}\n", 1,
        )
    if not observe_store:
        text = text.replace("rename_key, SettingsStore]", "rename_key]", 1)
    guards.write_text(text, encoding="utf-8")
    if settings_edit is not None:
        settings = root / "src" / "settings.s0ma"
        before, after = settings_edit
        source = settings.read_text(encoding="utf-8")
        assert source.count(before) == 1
        settings.write_text(source.replace(before, after), encoding="utf-8")
    return root


def run(root: Path, command: str, mode: str, capsys) -> tuple[int, dict]:
    argv = ["--project-root", str(root), command, "--mode", mode, "--format", "json"]
    if command == "build":
        argv.append("--no-cache")
    code = S0maCLI().run(argv)
    return code, json.loads(capsys.readouterr().out)


def findings(report: dict, code: str) -> list[dict]:
    return [
        item
        for item in [*report["errors"], *report["warnings"]]
        if item["code"] == code
    ]


def _is_store_finding(item: dict) -> bool:
    """The ``GANGLION_NOT_CALLABLE`` finding the observed ``SettingsStore`` brings."""
    return (
        item["code"] == "GANGLION_NOT_CALLABLE"
        and item["context"].get("part") == "settings::SettingsStore"
    )


def emitted_metadata(root: Path, ganglion: str) -> dict:
    """The ``metadata=`` dict of one emitted ganglion, read without importing."""
    import ast

    source = (root / BUILD_DIR / "guards.py").read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.FunctionDef) or node.name != ganglion:
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call):
                continue
            for keyword in decorator.keywords:
                if keyword.arg == "metadata":
                    return ast.literal_eval(keyword.value)
    raise AssertionError(f"no metadata for {ganglion}")


def self_context_entry(root: Path, component_id: str) -> dict:
    document = json.loads(
        (root / BUILD_DIR / "self_context.json").read_text(encoding="utf-8")
    )
    for component in document["components"]:
        if component["id"] == component_id:
            return component
    raise AssertionError(f"no self-context entry for {component_id}")


def ir_fields(root: Path, ganglion: str) -> dict:
    document = json.loads(
        (root / BUILD_DIR / "guards.s0ma.json").read_text(encoding="utf-8")
    )
    for component in document["components"]:
        if component["canonical_id"] == f"guards::{ganglion}":
            return component["fields"]
    raise AssertionError(f"no IR record for {ganglion}")


# ---------------------------------------------------------------------------
# The code and the field
# ---------------------------------------------------------------------------


def test_the_code_takes_the_ladder_of_empty_observes() -> None:
    assert SEVERITY_MATRIX[CODE] == SEVERITY_MATRIX["EMPTY_OBSERVES"]
    assert SEVERITY_MATRIX[CODE][StrictnessMode.DEV] == "warning"
    assert SEVERITY_MATRIX[CODE][StrictnessMode.MIGRATION] == "warning"
    assert SEVERITY_MATRIX[CODE][StrictnessMode.STRICT] == "error"
    assert SEVERITY_MATRIX[CODE][StrictnessMode.RELEASE] == "error"
    assert CODE in ERROR_CODE_DESCRIPTIONS


def test_the_field_is_semantic_conditional_with_a_value_only() -> None:
    row = FIELD_CLASSIFICATIONS["ganglion"]["watches"]
    assert row.field_class == "semantic-conditional-state"
    assert (row.allow_value, row.allow_none, row.allow_pending) == (True, False, False)
    assert "watches" not in FIELD_CLASSIFICATIONS["nerve"]


def test_watches_is_a_reserved_metadata_key() -> None:
    assert "watches" in RESERVED_COMPONENT_METADATA_KEYS


# ---------------------------------------------------------------------------
# Accepted forms: parsed, checked, built, and carried
# ---------------------------------------------------------------------------


# form -> (the line, the entries as written, the emitted module::name targets)
ACCEPTED = {
    "bare": (
        "    watches: [read_settings]\n",
        ["read_settings"],
        ["settings::read_settings"],
    ),
    "dotted": (
        "    watches: [settings.read_settings, settings.write_settings]\n",
        ["settings.read_settings", "settings.write_settings"],
        ["settings::read_settings", "settings::write_settings"],
    ),
    "block": (
        "    watches:\n        - write_settings\n        - settings.read_settings\n",
        ["write_settings", "settings.read_settings"],
        ["settings::read_settings", "settings::write_settings"],
    ),
    # The ``observes:`` spelling, which gives the same targets as "dotted".
    "double colon": (
        "    watches: [settings::read_settings, settings::write_settings]\n",
        ["settings::read_settings", "settings::write_settings"],
        ["settings::read_settings", "settings::write_settings"],
    ),
    "double colon in a block": (
        "    watches:\n        - settings::write_settings\n        - read_settings\n",
        ["settings::write_settings", "read_settings"],
        ["settings::read_settings", "settings::write_settings"],
    ),
}


class TestAcceptedForms:
    @pytest.mark.parametrize("form", sorted(ACCEPTED))
    def test_it_parses_as_written(self, form) -> None:
        line, written, _targets = ACCEPTED[form]
        source = (FIXTURE / "src" / "guards.s0ma").read_text(encoding="utf-8")
        module = parse_s0ma(
            source.replace(_GUARD_OBSERVES, _GUARD_OBSERVES + line, 1),
            "guards.s0ma",
        )
        assert module.ganglia[0].watches == tuple(written)
        assert module.ganglia[1].watches == ()

    @pytest.mark.parametrize("mode", ["dev", "strict"])
    @pytest.mark.parametrize("form", sorted(ACCEPTED))
    def test_check_and_build_are_clean(self, tmp_path, form, mode, capsys) -> None:
        line, written, targets = ACCEPTED[form]
        root = make_project(tmp_path, line, observe_store=False)
        code, report = run(root, "check", mode, capsys)
        assert findings(report, CODE) == []
        assert report["errors"] == []
        assert code == 0
        code, report = run(root, "build", mode, capsys)
        assert findings(report, CODE) == []
        assert report["errors"] == []
        assert code == 0

        metadata = emitted_metadata(root, "guard_settings")
        assert metadata["watches"] == targets
        keys = list(metadata)
        assert keys.index("watches") == keys.index("observes_patterns") + 1
        assert "watches" not in emitted_metadata(root, "review_settings")

        # The IR and the self-context keep the entries as written, like
        # ``observes`` and ``tests``; the metadata holds the resolved targets.
        expected = {"state": "value", "value": written}
        assert ir_fields(root, "guard_settings")["watches"] == expected
        assert "watches" not in ir_fields(root, "review_settings")
        guard = self_context_entry(root, "guards::guard_settings")
        assert guard["watches"] == expected
        assert "watches" not in self_context_entry(root, "guards::review_settings")

    def test_a_repeated_entry_is_listed_once(self, tmp_path, capsys) -> None:
        root = make_project(
            tmp_path,
            "    watches: [read_settings, settings.read_settings, "
            "settings::read_settings]\n",
            observe_store=False,
        )
        code, _report = run(root, "build", "strict", capsys)
        assert code == 0
        assert emitted_metadata(root, "guard_settings")["watches"] == [
            "settings::read_settings"
        ]

    @pytest.mark.parametrize("mode", ["dev", "strict"])
    def test_the_double_colon_form_gives_the_dotted_forms_metadata(
        self, tmp_path, mode, capsys,
    ) -> None:
        built = {}
        for form in ("dotted", "double colon"):
            root = make_project(
                tmp_path / form, ACCEPTED[form][0], observe_store=False,
            )
            code, report = run(root, "build", mode, capsys)
            assert code == 0, report
            built[form] = emitted_metadata(root, "guard_settings")
        assert built["double colon"] == built["dotted"]
        assert built["double colon"]["watches"] == [
            "settings::read_settings", "settings::write_settings",
        ]

    @pytest.mark.parametrize("mode", ["dev", "strict"])
    def test_observes_and_watches_write_the_same_double_colon_entry(
        self, tmp_path, mode, capsys,
    ) -> None:
        """One ganglion names one nerve the same way on both lines."""
        observes = "    observes: [settings::write_settings]\n"
        root = make_project(tmp_path, None)
        guards = root / "src" / "guards.s0ma"
        guards.write_text(
            guards.read_text(encoding="utf-8").replace(
                _GUARD_OBSERVES,
                observes + "    watches: [settings::write_settings]\n",
                1,
            ),
            encoding="utf-8",
        )
        for command in ("check", "build"):
            code, report = run(root, command, mode, capsys)
            assert findings(report, CODE) == []
            assert report["errors"] == []
            assert code == 0
        metadata = emitted_metadata(root, "guard_settings")
        assert metadata["watches"] == ["settings::write_settings"]
        assert ir_fields(root, "guard_settings")["watches"] == {
            "state": "value", "value": ["settings::write_settings"],
        }


def test_a_ganglion_without_the_line_emits_what_it_emitted_before(
    tmp_path, capsys,
) -> None:
    """Byte for byte what the build wrote for this project before the line existed.

    In ``dev``, where the observed ``SettingsStore`` is the one warning: in
    ``strict`` that finding is an error and the build writes no self-context.
    """
    root = make_project(tmp_path, None)
    code, report = run(root, "build", "dev", capsys)
    assert code == 0, report
    assert report["errors"] == []
    assert [_is_store_finding(item) for item in report["warnings"]] == [True]
    for name in ("guards.py", "guards.s0ma.json", "self_context.json"):
        built = (root / BUILD_DIR / name).read_bytes()
        assert built == (GOLDEN / f"{name}.golden").read_bytes(), name


# ---------------------------------------------------------------------------
# Refused line forms
# ---------------------------------------------------------------------------


REFUSED = {
    "empty list": ("    watches: []\n", "PARSE_ERROR"),
    "no value": ("    watches:\n", "PARSE_ERROR"),
    "module glob": ("    watches: [settings.*]\n", "PARSE_ERROR"),
    "layer glob": ("    watches: [APPLICATION::*]\n", "PARSE_ERROR"),
    "layer glob in a block": ("    watches:\n        - DOMAIN::*\n", "PARSE_ERROR"),
    "module glob, double colon": ("    watches: [settings::*]\n", "PARSE_ERROR"),
    "three parts": ("    watches: [a::b::c]\n", "PARSE_ERROR"),
    "mixed separators": ("    watches: [a.b::c]\n", "PARSE_ERROR"),
    "glob in a block": ("    watches:\n        - read_*\n", "PARSE_ERROR"),
    "unbracketed": ("    watches: read_settings\n", "PARSE_ERROR"),
    "none": ("    watches: none\n", "SEMANTIC_NONE_NOT_ALLOWED"),
    "pending": (
        '    watches: pending("decide what it watches")\n',
        "SEMANTIC_PENDING_NOT_ALLOWED",
    ),
}


class TestRefusedForms:
    @pytest.mark.parametrize("form", sorted(REFUSED))
    def test_the_parser_refuses_it(self, form) -> None:
        line, expected = REFUSED[form]
        source = (FIXTURE / "src" / "guards.s0ma").read_text(encoding="utf-8")
        with pytest.raises(S0maParseError) as caught:
            parse_s0ma(
                source.replace(_GUARD_OBSERVES, _GUARD_OBSERVES + line, 1),
                "guards.s0ma",
            )
        assert caught.value.code == expected

    @pytest.mark.parametrize("command", ["check", "build"])
    @pytest.mark.parametrize("mode", ["dev", "strict"])
    @pytest.mark.parametrize("form", sorted(REFUSED))
    def test_check_and_build_refuse_it(
        self, tmp_path, form, mode, command, capsys,
    ) -> None:
        line, expected = REFUSED[form]
        root = make_project(tmp_path, line)
        code, report = run(root, command, mode, capsys)
        assert code == 1
        refused = findings(report, expected)
        assert len(refused) == 1
        assert refused[0]["severity"] == "error"
        assert Path(refused[0]["file"]).name == "guards.s0ma"


# ---------------------------------------------------------------------------
# WATCH_TARGET_INVALID, each case
# ---------------------------------------------------------------------------


CASES = {
    "no part": (
        {"watches": "    watches: [read_everything]\n"},
        "no_part",
        "resolves to no part in the project",
    ),
    "no part in that module": (
        {"watches": "    watches: [guards.read_settings]\n"},
        "no_part",
        "resolves to no part in the project",
    ),
    "no part, double colon": (
        {"watches": "    watches: [settings::nowhere]\n"},
        "no_part",
        "watches: entry 'settings::nowhere' on ganglion 'guard_settings' "
        "resolves to no part in the project",
    ),
    "no such module, double colon": (
        {"watches": "    watches: [elsewhere::read_settings]\n"},
        "no_part",
        "resolves to no part in the project",
    ),
    "a ganglion": (
        {"watches": "    watches: [review_settings]\n"},
        "ganglion",
        "names a ganglion, guards::review_settings; watches: names nerves only",
    ),
    "forbids none": (
        {"watches": "    watches: [list_keys]\n"},
        "no_prohibition",
        "whose forbids: is none; there is no prohibition to watch",
    ),
    "forbids pending": (
        {
            "watches": "    watches: [rename_key]\n",
            "settings_edit": (
                '    forbids: "Never drops the value it moves."\n',
                '    forbids: pending("decide what a rename may overwrite")\n',
            ),
        },
        "no_prohibition",
        "whose forbids: is pending(...); there is no prohibition to watch",
    ),
    "not observed": (
        {
            "watches": "    watches: [read_settings]\n",
            "observes": "    observes: [write_settings]\n",
        },
        "not_observed",
        "names nerve settings::read_settings, which the ganglion does not observe",
    ),
    "scope": (
        {"watches": "    watches: [read_settings]\n", "scope": "SUBSYSTEM"},
        "scope",
        "its scope is SUBSYSTEM; watches: is accepted only on a "
        "FUNCTION_BOUNDARY ganglion",
    ),
    "class body": (
        {"watches": "    watches: [SettingsStore]\n"},
        "class_body",
        "names nerve settings::SettingsStore, whose body is a class",
    ),
}


def _case_project(tmp_path: Path, case: str) -> Path:
    spec = CASES[case][0]
    root = make_project(
        tmp_path,
        spec["watches"],
        scope=spec.get("scope"),
        settings_edit=spec.get("settings_edit"),
    )
    if "observes" in spec:
        guards = root / "src" / "guards.s0ma"
        guards.write_text(
            guards.read_text(encoding="utf-8").replace(
                _GUARD_OBSERVES, spec["observes"], 1,
            ),
            encoding="utf-8",
        )
    return root


class TestEachCase:
    @pytest.mark.parametrize("command", ["check", "build"])
    @pytest.mark.parametrize(
        ("mode", "severity"), [("dev", "warning"), ("strict", "error")],
    )
    @pytest.mark.parametrize("case", sorted(CASES))
    def test_it_is_reported(
        self, tmp_path, case, mode, severity, command, capsys,
    ) -> None:
        _spec, kind, words = CASES[case]
        root = _case_project(tmp_path, case)
        code, report = run(root, command, mode, capsys)
        found = findings(report, CODE)
        if case == "forbids pending" and command == "build" and mode == "strict":
            # A pending line is itself an error in strict (SEMANTIC_PENDING_DEBT),
            # and the build emits nothing once a module has an error, so no
            # emitter finding can be reported. ``check`` still reports it.
            assert found == []
            assert [item["code"] for item in report["errors"]] == [
                "SEMANTIC_PENDING_DEBT"
            ]
            assert code == 1
            return
        assert len(found) == 1, found
        assert found[0]["severity"] == severity
        assert found[0]["context"]["case"] == kind
        assert found[0]["context"]["ganglion"] == "guard_settings"
        assert words in found[0]["message"]
        assert Path(found[0]["file"]).name == "guards.s0ma"
        assert found[0]["line"] == 13
        others = [
            item for item in report["errors"]
            if item["code"] not in {CODE, "SEMANTIC_PENDING_DEBT"}
            and not _is_store_finding(item)
        ]
        assert others == []
        assert code == (1 if severity == "error" else 0)

    @pytest.mark.parametrize("case", sorted(CASES))
    def test_check_and_build_report_the_same_finding(
        self, tmp_path, case, capsys,
    ) -> None:
        root = _case_project(tmp_path, case)
        _code, checked = run(root, "check", "dev", capsys)
        _code, built = run(root, "build", "dev", capsys)
        assert findings(checked, CODE) == findings(built, CODE)

    @pytest.mark.parametrize("case", sorted(CASES))
    def test_an_entry_that_does_not_hold_stays_out_of_the_metadata(
        self, tmp_path, case, capsys,
    ) -> None:
        root = _case_project(tmp_path, case)
        code, _report = run(root, "build", "dev", capsys)
        assert code == 0
        assert emitted_metadata(root, "guard_settings")["watches"] == []

    def test_each_entry_is_reported_on_its_own(self, tmp_path, capsys) -> None:
        root = make_project(
            tmp_path,
            "    watches: [read_settings, list_keys, SettingsStore, nowhere]\n",
        )
        code, report = run(root, "check", "strict", capsys)
        assert code == 1
        assert sorted(item["context"]["case"] for item in findings(report, CODE)) == [
            "class_body", "no_part", "no_prohibition",
        ]
        code, _report = run(root, "build", "dev", capsys)
        assert emitted_metadata(root, "guard_settings")["watches"] == [
            "settings::read_settings"
        ]


def test_without_a_project_context_the_entries_are_canonicalised_by_spelling() -> None:
    source = (FIXTURE / "src" / "guards.s0ma").read_text(encoding="utf-8")
    module = parse_s0ma(
        source.replace(
            _GUARD_OBSERVES,
            _GUARD_OBSERVES + "    watches: [read_settings, settings.write_settings]\n",
            1,
        ),
        "guards.s0ma",
    )
    resolved = resolve_watches(module.ganglia[0], "guards", None)
    assert resolved.targets == ("guards::read_settings", "settings::write_settings")
    colon = parse_s0ma(
        source.replace(
            _GUARD_OBSERVES,
            _GUARD_OBSERVES + "    watches: [settings::write_settings]\n",
            1,
        ),
        "guards.s0ma",
    )
    assert resolve_watches(colon.ganglia[0], "guards", None).targets == (
        "settings::write_settings",
    )
    assert resolved.errors == ()
    with_context = resolve_watches(
        module.ganglia[0],
        "guards",
        ProjectContext(modules=[
            module,
            parse_s0ma(
                (FIXTURE / "src" / "settings.s0ma").read_text(encoding="utf-8"),
                "settings.s0ma",
            ),
        ]),
    )
    assert with_context.targets == (
        "settings::read_settings", "settings::write_settings",
    )
    assert with_context.errors == ()
