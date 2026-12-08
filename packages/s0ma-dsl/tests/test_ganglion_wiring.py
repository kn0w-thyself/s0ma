"""The build wires each observed part to its ganglia (ADR-018 §6 to §8).

A ``FUNCTION_BOUNDARY`` ganglion is called at each call of each part it
observes. The build writes ``@observed_by(...)`` from ``s0ma.ganglia`` on
each part a wired ganglion observes, directly under ``@component(...)``,
naming each ganglion as ``"<module>:<name>"`` and marking with
``watching=`` those that also name the part in ``watches:``.

Not wired: a stub, a body the runtime could not call as written, an
observed part whose body is a class, and every ``SUBSYSTEM`` and ``SYSTEM``
ganglion. ``s0ma check`` and ``s0ma build`` report the second and third as
``GANGLION_NOT_CALLABLE``, on the ladder of ``EMPTY_OBSERVES``.

The last tests build a project from ``.s0ma`` source, import it, and call
its parts.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from s0ma_dsl.cli.main import S0maCLI
from s0ma_dsl.codegen.ganglion_wiring import (
    GANGLION_NOT_CALLABLE,
    ganglion_body_fault,
    ganglion_is_stub,
    ganglion_wired_to,
    module_part_wiring,
    wiring_cache_key,
)
from s0ma_dsl.codegen.observes_resolver import ProjectContext
from s0ma_dsl.codegen.python_emitter import PythonEmitter
from s0ma_dsl.config import ERROR_CODE_DESCRIPTIONS, SEVERITY_MATRIX
from s0ma_dsl.parser.s0ma_parser import parse_s0ma

CODE = GANGLION_NOT_CALLABLE
BUILD_DIR = "wired_build"

# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------

_MODULE_HEADER = """\
module {name}
    layer: APPLICATION
    version: 0.1.0
    intent: "{intent}"
    exports: [{exports}]
    requires: {requires}
    uses: none
    soft_requires: none
    runtime_only_requires: none
    deferred_requires: none
    exports_helpers: none
"""

_NERVE = """
nerve {name} :: APPLICATION
    kind: {kind}
    visibility: PUBLIC
    intent: "{intent}"
    expects: "A path to a note on disk."
    guarantees: "Returns what it was asked for."
    forbids: {forbids}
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
{body}
"""

_GANGLION = """
ganglion {name} :: APPLICATION
    visibility: INTERNAL
    intent: "{intent}"
    observes: [{observes}]
{watches}    scope: {scope}
    priors: "Calls go as written."
    on_anomaly: "Reports the call."
    forbids: none
    depends_on: none
    covered_by: none
{extra}    ---
{body}
"""


def _indent(body: str) -> str:
    return textwrap.indent(textwrap.dedent(body).strip("\n"), "    ")


def nerve(
    name: str,
    body: str,
    *,
    kind: str = "FUNCTION",
    forbids: str = '"Never changes the note it reads."',
) -> str:
    return _NERVE.format(
        name=name, kind=kind, intent=f"The part {name}.", forbids=forbids,
        body=_indent(body),
    )


def ganglion(
    name: str,
    observes: str,
    body: str | None = None,
    *,
    scope: str = "FUNCTION_BOUNDARY",
    watches: str | None = None,
    extra: str = "",
) -> str:
    if body is None:
        body = f"def {name}(signal):\n    return None"
    return _GANGLION.format(
        name=name,
        intent=f"The watcher {name}.",
        observes=observes,
        watches=f"    watches: [{watches}]\n" if watches else "",
        scope=scope,
        extra=extra,
        body=_indent(body),
    )


def module(
    name: str, *declarations: str, exports: str = "", requires: str = "none",
) -> str:
    return _MODULE_HEADER.format(
        name=name, intent=f"The {name} module.", exports=exports,
        requires=requires,
    ) + "".join(declarations)


def read_note_nerve() -> str:
    return nerve("read_note", """
        def read_note(path):
            with open(path, encoding="utf-8") as handle:
                return handle.read()
    """)


def note_store_nerve() -> str:
    return nerve("NoteStore", """
        class NoteStore:
            def __init__(self):
                self.notes = {}

            def get(self, key):
                return self.notes.get(key, "")
    """, kind="SERVICE")


def make_project(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "wired"
    (root / "src").mkdir(parents=True)
    (root / "pyproject.toml").write_text(
        textwrap.dedent(f"""\
            [project]
            name = "wired"
            version = "0.0.1"
            dependencies = ["s0ma-lang-core", "s0ma-lang-dsl"]

            [tool.s0ma]
            source_roots = ["src"]
            test_roots = []
            build_dir = "{BUILD_DIR}"
            bootstrap_files = []
        """),
        encoding="utf-8",
    )
    for name, text in files.items():
        (root / "src" / f"{name}.s0ma").write_text(text, encoding="utf-8")
    return root


def run(root: Path, command: str, mode: str, capsys) -> tuple[int, dict]:
    argv = ["--project-root", str(root), command, "--mode", mode, "--format", "json"]
    if command == "build":
        argv.append("--no-cache")
    code = S0maCLI().run(argv)
    return code, json.loads(capsys.readouterr().out)


def findings(report: dict, code: str = CODE) -> list[dict]:
    return [
        item
        for item in [*report["errors"], *report["warnings"]]
        if item["code"] == code
    ]


def context_of(files: dict[str, str]) -> ProjectContext:
    return ProjectContext(modules=[
        parse_s0ma(text, f"{name}.s0ma") for name, text in files.items()
    ])


def emitted(files: dict[str, str], name: str) -> str:
    context = context_of(files)
    target = next(m for m in context.modules if m.module.name == name)
    return PythonEmitter(project_context=context).emit(target)


def decorators_of(source: str, function: str) -> list[str]:
    """The decorator calls on one emitted function, by the called name, in order."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef) and node.name == function:
            return [
                ast.unparse(d.func if isinstance(d, ast.Call) else d)
                for d in node.decorator_list
            ]
    raise AssertionError(f"no function {function}")


def observed_by_call(source: str, function: str) -> ast.Call | None:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef) and node.name == function:
            for decorator in node.decorator_list:
                if (
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Name)
                    and decorator.func.id == "observed_by"
                ):
                    return decorator
            return None
    raise AssertionError(f"no function {function}")


def wiring_of(source: str, function: str) -> tuple[list[str], list[str] | None]:
    call = observed_by_call(source, function)
    assert call is not None, f"{function} is not wired"
    names = [ast.literal_eval(arg) for arg in call.args]
    watching = None
    for keyword in call.keywords:
        if keyword.arg == "watching":
            watching = list(ast.literal_eval(keyword.value))
    return names, watching


# ---------------------------------------------------------------------------
# The code
# ---------------------------------------------------------------------------


def test_the_code_takes_the_ladder_of_empty_observes() -> None:
    assert SEVERITY_MATRIX[CODE] == SEVERITY_MATRIX["EMPTY_OBSERVES"]
    assert CODE in ERROR_CODE_DESCRIPTIONS


# ---------------------------------------------------------------------------
# The emitted decorator
# ---------------------------------------------------------------------------


class TestTheDecorator:
    def files(self) -> dict[str, str]:
        return {
            "notes": module(
                "notes",
                read_note_nerve(),
                nerve("count_words", """
                    def count_words(text):
                        return len(text.split())
                """, forbids="none"),
                ganglion(
                    "guard_reads", "read_note",
                    "def guard_reads(signal):\n    before = 1\n"
                    "    signal = yield\n    return before == 1",
                    watches="read_note",
                ),
                exports="read_note, count_words",
            ),
            "audit": module(
                "audit",
                ganglion("audit_reads", "notes::read_note"),
                ganglion("audit_all", "notes.*"),
            ),
        }

    def test_it_sits_directly_under_component_above_authored_decorators(
        self,
    ) -> None:
        files = self.files()
        files["notes"] = files["notes"].replace(
            "    def read_note(path):",
            "    @functools.lru_cache\n    def read_note(path):",
        ).replace("requires: none", "requires: [functools]")
        source = emitted(files, "notes")
        assert decorators_of(source, "read_note") == [
            "component", "observed_by", "functools.lru_cache",
        ]
        lines = source.splitlines()
        start = lines.index("@observed_by(")
        assert lines[start - 1] == ")"
        assert lines[start + 1 : start + 6] == [
            '    "audit:audit_all",',
            '    "audit:audit_reads",',
            '    "notes:guard_reads",',
            '    watching=("notes:guard_reads",),',
            ")",
        ]

    def test_names_are_sorted_by_module_then_name(self) -> None:
        names, watching = wiring_of(emitted(self.files(), "notes"), "read_note")
        assert names == ["audit:audit_all", "audit:audit_reads", "notes:guard_reads"]
        assert watching == ["notes:guard_reads"]

    def test_watching_is_left_out_when_nobody_watches(self) -> None:
        names, watching = wiring_of(emitted(self.files(), "notes"), "count_words")
        assert names == ["audit:audit_all"]
        assert watching is None
        assert "watching=" not in emitted(
            {**self.files(), "notes": self.files()["notes"].replace(
                "    watches: [read_note]\n", "",
            )},
            "notes",
        )

    def test_the_import_comes_only_when_used(self) -> None:
        source = emitted(self.files(), "notes")
        assert "from s0ma.ganglia import observed_by" in source
        audit = emitted(self.files(), "audit")
        assert "s0ma.ganglia" not in audit

    def test_a_part_nothing_observes_is_emitted_as_before(self) -> None:
        files = self.files()
        unobserved = {
            "notes": files["notes"],
            "audit": module("audit"),
        }
        without = {
            "notes": files["notes"].replace(
                "    observes: [read_note]\n", "    observes: [nowhere]\n",
            ),
            "audit": module("audit"),
        }
        source = emitted(without, "notes")
        assert "observed_by" not in source
        # With nothing wired, the emitter writes what it wrote with no context
        # for the wiring at all: the same text as a build without ganglia.
        bare = {"notes": module(
            "notes", read_note_nerve(),
            nerve("count_words", """
                def count_words(text):
                    return len(text.split())
            """, forbids="none"),
            exports="read_note, count_words",
        )}
        assert observed_by_call(emitted(bare, "notes"), "read_note") is None
        assert observed_by_call(emitted(unobserved, "notes"), "read_note") is not None

    def test_a_stub_is_not_wired(self) -> None:
        for extra, body in [
            ('    deferred: "not written yet"\n', None),
            ("", 'pending("not written yet")'),
        ]:
            text = module(
                "notes",
                read_note_nerve(),
                ganglion("stubbed", "read_note", extra=extra),
                exports="read_note",
            )
            if body is not None:
                text = text.replace(
                    "    ---\n    def stubbed(signal):\n        return None\n",
                    f"    body: {body}\n",
                )
            files = {"notes": text}
            stub = context_of(files).modules[0].ganglia[0]
            assert ganglion_is_stub(stub)
            assert observed_by_call(emitted(files, "notes"), "read_note") is None

    @pytest.mark.parametrize("scope", ["SUBSYSTEM", "SYSTEM"])
    def test_a_subsystem_or_system_ganglion_is_not_wired(self, scope) -> None:
        files = {"notes": module(
            "notes", read_note_nerve(),
            ganglion("batch", "read_note", "def batch(signals):\n    return None",
                     scope=scope),
            exports="read_note",
        )}
        assert observed_by_call(emitted(files, "notes"), "read_note") is None
        assert module_part_wiring("notes", context_of(files)) == {}

    def test_a_class_part_is_not_wired_and_the_other_parts_are(self) -> None:
        files = {"notes": module(
            "notes", read_note_nerve(), note_store_nerve(),
            ganglion("audit_notes", "read_note, NoteStore"),
            exports="read_note, NoteStore",
        )}
        source = emitted(files, "notes")
        assert wiring_of(source, "read_note") == (["notes:audit_notes"], None)
        assert observed_by_call(source, "NoteStore") is None
        context = context_of(files)
        audit = context.modules[0].ganglia[0]
        store = context.modules[0].nerves[1]
        read = context.modules[0].nerves[0]
        assert not ganglion_wired_to(audit, store)
        assert ganglion_wired_to(audit, read)

    def test_the_source_map_body_starts_at_the_authored_line(
        self, tmp_path, capsys,
    ) -> None:
        root = make_project(tmp_path, self.files())
        code, report = run(root, "build", "strict", capsys)
        assert code == 0, report
        built = (root / BUILD_DIR / "notes.py").read_text(encoding="utf-8")
        lines = built.splitlines()
        source_map = json.loads(
            (root / BUILD_DIR / "notes.s0ma.map").read_text(encoding="utf-8")
        )
        entry = next(
            d for d in source_map["mappings"]["declarations"]
            if d["name"] == "read_note"
        )
        assert lines[entry["body_output"]["start_line"] - 1] == "def read_note(path):"
        decorator_end = entry["decorator_output"]["end_line"]
        assert lines[decorator_end - 1] == ")"
        assert lines[decorator_end - 2] == '    watching=("notes:guard_reads",),'


# ---------------------------------------------------------------------------
# GANGLION_NOT_CALLABLE
# ---------------------------------------------------------------------------

NOT_CALLABLE = {
    "no parameter": (
        "def watch():\n    return None",
        "parameters",
        "its body takes no parameter",
    ),
    "two parameters": (
        "def watch(signal, extra):\n    return None",
        "parameters",
        "its body takes 2 parameters ('signal', 'extra')",
    ),
    "keyword only": (
        "def watch(*, signal):\n    return None",
        "parameters",
        "only the parameter 'signal', which is not positional",
    ),
    "async": (
        "async def watch(signal):\n    return None",
        "async",
        "its body is an async def",
    ),
    "a list": (
        "def watch(signals: list[dict]):\n    return None",
        "collection_parameter",
        "its parameter 'signals' is annotated as a list",
    ),
    "a tuple": (
        "def watch(signals: tuple):\n    return None",
        "collection_parameter",
        "annotated as a tuple",
    ),
    "a Sequence": (
        "def watch(signals: typing.Sequence[object]):\n    return None",
        "collection_parameter",
        "annotated as a Sequence",
    ),
    "an Iterable in quotes": (
        "def watch(signals: 'Iterable[object]'):\n    return None",
        "collection_parameter",
        "annotated as a Iterable",
    ),
}


def _not_callable_files(body: str) -> dict[str, str]:
    requires = "[typing]" if "typing." in body else "none"
    return {
        "notes": module(
            "notes", read_note_nerve(), exports="read_note",
        ),
        "watchers": module(
            "watchers", ganglion("watch", "notes::read_note", body),
            requires=requires,
        ),
    }


class TestNotCallable:
    @pytest.mark.parametrize("command", ["check", "build"])
    @pytest.mark.parametrize(
        ("mode", "severity"), [("dev", "warning"), ("strict", "error")],
    )
    @pytest.mark.parametrize("case", sorted(NOT_CALLABLE))
    def test_each_body_case_is_reported(
        self, tmp_path, case, mode, severity, command, capsys,
    ) -> None:
        body, kind, words = NOT_CALLABLE[case]
        root = make_project(tmp_path, _not_callable_files(body))
        code, report = run(root, command, mode, capsys)
        found = findings(report)
        assert len(found) == 1, found
        assert found[0]["severity"] == severity
        assert found[0]["context"] == {"ganglion": "watch", "case": kind}
        assert "Ganglion 'watch'" in found[0]["message"]
        assert words in found[0]["message"]
        assert Path(found[0]["file"]).name == "watchers.s0ma"
        assert code == (1 if severity == "error" else 0)
        if command == "build" and severity == "warning":
            built = (root / BUILD_DIR / "notes.py").read_text(encoding="utf-8")
            assert "observed_by" not in built

    @pytest.mark.parametrize("command", ["check", "build"])
    @pytest.mark.parametrize(
        ("mode", "severity"), [("dev", "warning"), ("strict", "error")],
    )
    def test_a_class_part_is_reported_naming_the_part(
        self, tmp_path, mode, severity, command, capsys,
    ) -> None:
        root = make_project(tmp_path, {
            "notes": module(
                "notes", read_note_nerve(), note_store_nerve(),
                exports="read_note, NoteStore",
            ),
            "watchers": module(
                "watchers", ganglion("watch", "notes.*"),
            ),
        })
        code, report = run(root, command, mode, capsys)
        found = findings(report)
        assert len(found) == 1, found
        assert found[0]["severity"] == severity
        assert found[0]["context"] == {
            "ganglion": "watch", "case": "class_part", "part": "notes::NoteStore",
        }
        assert "notes::NoteStore" in found[0]["message"]
        assert "stays wired to its other parts" in found[0]["message"]
        assert code == (1 if severity == "error" else 0)
        if command == "build" and severity == "warning":
            built = (root / BUILD_DIR / "notes.py").read_text(encoding="utf-8")
            assert wiring_of(built, "read_note") == (["watchers:watch"], None)
            assert observed_by_call(built, "NoteStore") is None

    @pytest.mark.parametrize("case", sorted(NOT_CALLABLE))
    def test_check_and_build_report_the_same_finding(
        self, tmp_path, case, capsys,
    ) -> None:
        root = make_project(tmp_path, _not_callable_files(NOT_CALLABLE[case][0]))
        _code, checked = run(root, "check", "dev", capsys)
        _code, built = run(root, "build", "dev", capsys)
        assert findings(checked) == findings(built)

    def test_a_stub_or_a_subsystem_ganglion_is_not_reported(
        self, tmp_path, capsys,
    ) -> None:
        root = make_project(tmp_path, {
            "notes": module(
                "notes", read_note_nerve(), note_store_nerve(),
                exports="read_note, NoteStore",
            ),
            "watchers": module(
                "watchers",
                ganglion("stubbed", "notes.*", "def stubbed():\n    pass",
                         extra='    deferred: "not written yet"\n'),
                ganglion("batch", "notes.*", "def batch(signals: list):\n    pass",
                         scope="SUBSYSTEM"),
            ),
        })
        for command in ("check", "build"):
            code, report = run(root, command, "strict", capsys)
            assert findings(report) == [], report
            assert code == 0, report

    def test_the_shape_is_read_from_the_def_the_name_loads(self) -> None:
        # The parser holds the first statement of a ganglion body to
        # ``def <name>(...)``; what follows it is not the body's shape.
        files = {"notes": module(
            "notes", read_note_nerve(),
            ganglion(
                "watch", "read_note",
                "def watch(signal):\n    return helper(signal, 1) is not None\n\n"
                "def helper(a, b):\n    return a",
            ),
            exports="read_note",
        )}
        watch = context_of(files).modules[0].ganglia[0]
        assert ganglion_body_fault(watch) is None
        assert wiring_of(emitted(files, "notes"), "read_note") == (
            ["notes:watch"], None,
        )


# ---------------------------------------------------------------------------
# The build cache
# ---------------------------------------------------------------------------


def test_a_ganglion_edited_in_another_module_rebuilds_the_part(
    tmp_path, capsys,
) -> None:
    files = {
        "notes": module("notes", read_note_nerve(), exports="read_note"),
        "watchers": module("watchers", ganglion("watch", "notes::nowhere")),
    }
    root = make_project(tmp_path, files)
    argv = ["--project-root", str(root), "build", "--mode", "dev", "--format", "json"]
    assert S0maCLI().run(argv) == 0
    capsys.readouterr()
    built = root / BUILD_DIR / "notes.py"
    assert "observed_by" not in built.read_text(encoding="utf-8")
    key_before = wiring_cache_key("notes", context_of(files))
    assert key_before is None

    # Only the other module changes: now its ganglion observes read_note.
    watchers = root / "src" / "watchers.s0ma"
    watchers.write_text(
        watchers.read_text(encoding="utf-8").replace(
            "notes::nowhere", "notes::read_note",
        ),
        encoding="utf-8",
    )
    assert S0maCLI().run(argv) == 0
    capsys.readouterr()
    assert wiring_of(built.read_text(encoding="utf-8"), "read_note") == (
        ["watchers:watch"], None,
    )

    # A watches: line on that ganglion changes the wiring, and the key.
    files_after = {
        "notes": files["notes"],
        "watchers": watchers.read_text(encoding="utf-8"),
    }
    key_observed = wiring_cache_key("notes", context_of(files_after))
    watchers.write_text(
        watchers.read_text(encoding="utf-8").replace(
            "    scope: FUNCTION_BOUNDARY\n",
            "    watches: [notes.read_note]\n    scope: FUNCTION_BOUNDARY\n",
        ),
        encoding="utf-8",
    )
    files_after["watchers"] = watchers.read_text(encoding="utf-8")
    key_watched = wiring_cache_key("notes", context_of(files_after))
    assert key_observed is not None
    assert key_watched is not None
    assert key_observed != key_watched
    assert S0maCLI().run(argv) == 0
    capsys.readouterr()
    assert wiring_of(built.read_text(encoding="utf-8"), "read_note") == (
        ["watchers:watch"], ["watchers:watch"],
    )

    # And a ganglion that becomes a stub unwires it again.
    watchers.write_text(
        watchers.read_text(encoding="utf-8").replace(
            "    covered_by: none\n",
            '    covered_by: none\n    deferred: "rewriting it"\n',
        ),
        encoding="utf-8",
    )
    assert S0maCLI().run(argv) == 0
    capsys.readouterr()
    assert "observed_by" not in built.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# End to end: a built project, imported and called
# ---------------------------------------------------------------------------

E2E_FILES = {
    "notes": module(
        "notes",
        nerve("read_note", """
            def read_note(path):
                if path.endswith(".touch"):
                    with open(path, "a", encoding="utf-8") as handle:
                        handle.write("!")
                with open(path, encoding="utf-8") as handle:
                    return handle.read()
        """),
        ganglion(
            "guard_reads",
            "read_note",
            """
            def guard_reads(signal):
                with open(signal.args[0], "rb") as handle:
                    before = handle.read()
                signal = yield
                with open(signal.args[0], "rb") as handle:
                    after = handle.read()
                if after != before:
                    return EvaluationResult(False, "the note changed during a read")
                return None
            """,
            watches="read_note",
        ),
        exports="read_note",
        requires="[s0ma.ganglia:EvaluationResult]",
    ),
    "audit": module(
        "audit",
        ganglion(
            "audit_reads",
            "notes::read_note",
            """
            def audit_reads(signal):
                audit_reads.calls = getattr(audit_reads, "calls", 0) + 1
                if signal.result == "":
                    return EvaluationResult(False, "the note was empty")
                return True
            """,
        ),
        requires="[s0ma.ganglia:EvaluationResult]",
    ),
}

_DRIVER = r"""
import json, logging, sys
from pathlib import Path

build_dir, notes_dir = Path(sys.argv[1]), Path(sys.argv[2])
records = []

class Keep(logging.Handler):
    def emit(self, record):
        records.append(record.getMessage())

logging.getLogger("s0ma.ganglia").addHandler(Keep())
logging.getLogger("s0ma.ganglia").setLevel(logging.WARNING)

from s0ma.bootstrap import bootstrap_imports
from s0ma.exceptions import ContractViolationError

modules = bootstrap_imports(build_dir)
read_note = modules["notes"].read_note
out = {}
out["plain"] = read_note(str(notes_dir / "plain.txt"))
out["empty"] = read_note(str(notes_dir / "empty.txt"))
try:
    read_note(str(notes_dir / "note.touch"))
except ContractViolationError as error:
    out["raised"] = str(error)
else:
    out["raised"] = None
out["touched"] = (notes_dir / "note.touch").read_text(encoding="utf-8")
out["audit_calls"] = getattr(modules["audit"].audit_reads, "calls", 0)
out["log"] = records
print(json.dumps(out))
"""


_PACKAGE_DRIVER = r"""
import importlib, json, logging, sys
from pathlib import Path

build_dir, notes_dir = Path(sys.argv[1]), Path(sys.argv[2])
records = []

class Keep(logging.Handler):
    def emit(self, record):
        records.append(record.getMessage())

logging.getLogger("s0ma.ganglia").addHandler(Keep())
logging.getLogger("s0ma.ganglia").setLevel(logging.WARNING)

# The build's parent is on sys.path, not the build directory itself, and
# the project is imported as a package, the form ``s0ma build`` prints.
sys.path.insert(0, str(build_dir.parent))
from s0ma.exceptions import ContractViolationError

notes = importlib.import_module(build_dir.name + ".notes")
read_note = notes.read_note
out = {"build_dir_on_path": any(
    Path(entry or ".").resolve() == build_dir.resolve() for entry in sys.path
)}
out["held"] = read_note(str(notes_dir / "plain.txt"))
out["empty"] = read_note(str(notes_dir / "empty.txt"))
try:
    read_note(str(notes_dir / "note.touch"))
except ContractViolationError as error:
    out["raised"] = str(error)
else:
    out["raised"] = None
audit = sys.modules.get(build_dir.name + ".audit")
out["audit_calls"] = getattr(getattr(audit, "audit_reads", None), "calls", 0)
out["bare_modules"] = sorted(name for name in ("notes", "audit") if name in sys.modules)
out["log"] = records
print(json.dumps(out))
"""


@pytest.fixture
def built_e2e(tmp_path, capsys) -> Path:
    root = make_project(tmp_path, E2E_FILES)
    code, report = run(root, "build", "strict", capsys)
    assert code == 0, report
    assert report["errors"] == [] and report["warnings"] == [], report
    return root


def _drive(
    root: Path, tmp_path: Path, driver_text: str = _DRIVER, **env: str,
) -> dict:
    notes = tmp_path / "notes"
    notes.mkdir(exist_ok=True)
    (notes / "plain.txt").write_text("a plain note", encoding="utf-8")
    (notes / "empty.txt").write_text("", encoding="utf-8")
    (notes / "note.touch").write_text("touched", encoding="utf-8")
    driver = tmp_path / "driver.py"
    driver.write_text(driver_text, encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(driver), str(root / BUILD_DIR), str(notes)],
        capture_output=True,
        text=True,
        env={**os.environ, **env},
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    result: dict = json.loads(proc.stdout.strip().splitlines()[-1])
    return result


class TestEndToEnd:
    def test_the_built_part_is_wired(self, built_e2e) -> None:
        built = (built_e2e / BUILD_DIR / "notes.py").read_text(encoding="utf-8")
        assert wiring_of(built, "read_note") == (
            ["audit:audit_reads", "notes:guard_reads"], ["notes:guard_reads"],
        )

    def test_ganglia_judge_each_call(self, built_e2e, tmp_path) -> None:
        out = _drive(built_e2e, tmp_path)
        # A call that keeps everything returns as written.
        assert out["plain"] == "a plain note"
        # An observed-only breach is logged and the call returns.
        assert out["empty"] == ""
        assert out["log"] == [
            "Ganglion audit:audit_reads found a breach in a call of "
            "read_note: the note was empty",
        ]
        # The generator took its baseline before the call, saw the file
        # change during it, and the watched breach failed the call.
        assert out["raised"] == (
            "Prohibition breached for read_note, watched by "
            "notes:guard_reads: the note changed during a read"
        )
        assert out["touched"] == "touched!"
        assert out["audit_calls"] == 3

    def test_with_dispatch_off_no_ganglion_is_called(
        self, built_e2e, tmp_path,
    ) -> None:
        out = _drive(built_e2e, tmp_path, S0MA_DISPATCH_GANGLIA="0")
        assert out["plain"] == "a plain note"
        assert out["empty"] == ""
        assert out["raised"] is None
        assert out["touched"] == "touched!"
        assert out["audit_calls"] == 0
        assert out["log"] == []

    def test_a_build_imported_as_a_package_loads_its_ganglia(
        self, built_e2e, tmp_path,
    ) -> None:
        """``from <build_dir> import notes``, with only the build's parent on sys.path.

        The ganglia are named by their bare modules, and each is loaded
        beside the part's own package, so no bare copy of a module is made.
        """
        out = _drive(built_e2e, tmp_path, _PACKAGE_DRIVER)
        assert out["build_dir_on_path"] is False
        # A watched part whose prohibition held returns as written.
        assert out["held"] == "a plain note"
        # An observed-only breach is logged and the call returns.
        assert out["empty"] == ""
        assert out["log"] == [
            "Ganglion audit:audit_reads found a breach in a call of "
            "read_note: the note was empty",
        ]
        # A watched breach fails the call.
        assert out["raised"] == (
            "Prohibition breached for read_note, watched by "
            "notes:guard_reads: the note changed during a read"
        )
        assert out["audit_calls"] == 3
        assert out["bare_modules"] == []
