"""``s0ma check`` says which prohibitions no ganglion watches (ADR-017 §4-§5).

For every nerve or ganglion whose ``forbids:`` holds a sentence, the
report gives one state, as ADR-018 §8 sets it: **watched** when a ganglion
the build wires to the part names it in ``watches:``, **named only** when
ganglia name it and none of them is wired to it, **unwatched** when none
names it. A ganglion's own prohibition is always unwatched.

Text output carries one count line after the diagnostic block, and
``--report-unwatched`` lists each part in text or JSON. Neither changes
the exit code. These tests write ``.s0ma`` sources into a project and run
the command line.
"""

from __future__ import annotations

import json
import textwrap
from typing import TYPE_CHECKING, Any

import pytest

from s0ma_dsl.cli.main import EXIT_SUCCESS, EXIT_VALIDATION_ERROR, S0maCLI

if TYPE_CHECKING:
    from pathlib import Path

COUNT_LINE = (
    "Ganglion watchers: 1 watched, 1 named only, 3 unwatched, of 5 "
    "prohibitions. A prohibition check registered in code is not counted "
    "here."
)

_MODULE_HEADER = """\
module {name}
    layer: APPLICATION
    version: 0.1.0
    intent: "The {name} module."
    exports: [{exports}]
    requires: none
    uses: none
    soft_requires: none
    runtime_only_requires: none
    deferred_requires: none
    exports_helpers: none
"""

_NERVE = """
nerve {name} :: APPLICATION
    kind: FUNCTION
    visibility: PUBLIC
    intent: "The part {name}."
    expects: "A path to a note on disk."
    guarantees: "Returns the path it was given."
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
    def {name}(path):
        return path
"""

_GANGLION = """
ganglion {name} :: APPLICATION
    visibility: INTERNAL
    intent: "The watcher {name}."
    observes: [{observes}]
{watches}    scope: {scope}
    priors: "Calls go as written."
    on_anomaly: "Reports the call."
    forbids: {forbids}
    depends_on: none
    covered_by: none
{extra}    ---
{body}
"""


def nerve(name: str, forbids: str = '"Never changes the note it reads."') -> str:
    return _NERVE.format(name=name, forbids=forbids)


def ganglion(
    name: str,
    observes: str,
    *,
    watches: str | None = None,
    scope: str = "FUNCTION_BOUNDARY",
    forbids: str = "none",
    body: str | None = None,
    extra: str = "",
) -> str:
    if body is None:
        body = f"def {name}(signal):\n    return None"
    return _GANGLION.format(
        name=name,
        observes=observes,
        watches=f"    watches: [{watches}]\n" if watches else "",
        scope=scope,
        forbids=forbids,
        extra=extra,
        body=textwrap.indent(body, "    "),
    )


def module(name: str, *declarations: str, exports: str = "") -> str:
    return _MODULE_HEADER.format(name=name, exports=exports) + "".join(declarations)


NOTES = module(
    "notes",
    nerve("read_note"),
    nerve("write_note"),
    nerve("drop_note"),
    nerve("move_note"),
    nerve("list_notes", forbids="none"),
    nerve("sync_notes", forbids='pending("waiting on the sync design")'),
    exports=(
        "read_note, write_note, drop_note, move_note, list_notes, sync_notes"
    ),
)

WATCH = module(
    "watch",
    # Wired: FUNCTION_BOUNDARY, a real one-parameter body.
    ganglion("guard_reads", "notes::read_note", watches="notes.read_note"),
    # Names write_note and is a stub, so it is not wired.
    ganglion(
        "guard_writes", "notes::write_note", watches="notes.write_note",
        extra='    deferred: "The write check is not written yet."\n',
    ),
    # SUBSYSTEM, so its watches: entry does not stand: drop_note stays
    # unwatched. It carries a prohibition of its own, which no ganglion
    # can watch.
    ganglion(
        "audit_drops", "notes::drop_note", watches="notes.drop_note",
        scope="SUBSYSTEM",
        forbids='"Never deletes a note itself."',
    ),
)


def make_project(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "pyproject.toml").write_text(
        textwrap.dedent("""\
            [project]
            name = "proj"
            version = "0.0.1"
            dependencies = ["s0ma-lang-core", "s0ma-lang-dsl"]

            [tool.s0ma]
            source_roots = ["src"]
            test_roots = []
            build_dir = "proj_build"
            bootstrap_files = []
        """),
        encoding="utf-8",
    )
    for name, text in files.items():
        (root / "src" / f"{name}.s0ma").write_text(text, encoding="utf-8")
    return root


def check(
    root: Path, capsys: pytest.CaptureFixture[str], *flags: str,
    mode: str = "dev",
) -> tuple[int, str]:
    code = S0maCLI().run([
        "--project-root", str(root), "check", "--mode", mode, *flags,
    ])
    return code, capsys.readouterr().out


def json_documents(text: str) -> list[dict[str, Any]]:
    """Every JSON document on stdout; ``--report-deferred`` adds a second."""
    decoder = json.JSONDecoder()
    documents: list[dict[str, Any]] = []
    index = 0
    while True:
        while index < len(text) and text[index].isspace():
            index += 1
        if index >= len(text):
            return documents
        document, index = decoder.raw_decode(text, index)
        documents.append(document)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return make_project(tmp_path, {"notes": NOTES, "watch": WATCH})


class TestTheCountLine:
    def test_the_line_counts_each_state(
        self, project: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        code, out = check(project, capsys)
        assert code == EXIT_SUCCESS
        lines = out.splitlines()
        assert COUNT_LINE in lines
        # After the diagnostic block and the "No errors" line.
        assert lines.index(COUNT_LINE) > next(
            i for i, line in enumerate(lines) if "No errors." in line
        )
        assert lines[-1] == COUNT_LINE

    def test_a_move_watched_by_a_second_wired_ganglion_counts(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        watch = WATCH + ganglion(
            "guard_moves", "notes::move_note", watches="move_note",
        )
        root = make_project(tmp_path, {"notes": NOTES, "watch": watch})
        _code, out = check(root, capsys)
        assert (
            "Ganglion watchers: 2 watched, 1 named only, 2 unwatched, of 5 "
            "prohibitions."
        ) in out

    def test_no_line_without_a_prohibition_sentence(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        notes = module(
            "notes",
            nerve("list_notes", forbids="none"),
            nerve("sync_notes", forbids='pending("waiting on the sync design")'),
            exports="list_notes, sync_notes",
        )
        root = make_project(tmp_path, {"notes": notes})
        code, out = check(root, capsys)
        assert code == EXIT_SUCCESS
        assert "No errors." in out
        assert "Ganglion watchers" not in out

    def test_no_line_under_quiet(
        self, project: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        code, out = check(project, capsys, "--quiet")
        assert code == EXIT_SUCCESS
        assert "Ganglion watchers" not in out

    def test_no_line_in_json_without_the_flag(
        self, project: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        code, out = check(project, capsys, "--format", "json")
        assert code == EXIT_SUCCESS
        documents = json_documents(out)
        assert len(documents) == 1
        assert "ganglion_watchers" not in documents[0]
        assert "Ganglion watchers" not in out

    def test_no_line_when_a_file_does_not_parse(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        broken = NOTES + "\nnerve half_written :: APPLICATION\n"
        root = make_project(tmp_path, {"notes": broken, "watch": WATCH})
        code, out = check(root, capsys)
        assert code == EXIT_VALIDATION_ERROR
        assert "Ganglion watchers" not in out


class TestReportUnwatched:
    def test_text_lists_each_part_with_its_state(
        self, project: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        code, out = check(project, capsys, "--report-unwatched")
        assert code == EXIT_SUCCESS
        lines = out.splitlines()
        start = lines.index(COUNT_LINE)
        # One count line only, heading the list.
        assert lines.count(COUNT_LINE) == 1
        listing = lines[start + 1:]
        notes = str(project / "src" / "notes.s0ma")
        watch = str(project / "src" / "watch.s0ma")
        assert listing[0] == "  notes::read_note [nerve] watched"
        assert listing[1] == "    watched by: watch:guard_reads"
        assert listing[2].startswith(f"    at: {notes}:")
        assert listing[3] == "  notes::write_note [nerve] named only"
        assert listing[4] == (
            "    named by: watch:guard_writes, not wired: it is a stub: its "
            "body is absent or pending(...), or it carries a deferred: line"
        )
        assert listing[6] == "  notes::drop_note [nerve] unwatched"
        assert listing[7].startswith(f"    at: {notes}:")
        assert listing[8] == "  notes::move_note [nerve] unwatched"
        assert listing[10] == "  watch::audit_drops [ganglion] unwatched"
        assert listing[11].startswith(f"    at: {watch}:")
        assert len(listing) == 12
        assert "list_notes" not in out.split(COUNT_LINE, 1)[1]
        assert "sync_notes" not in out.split(COUNT_LINE, 1)[1]

    def test_the_line_numbers_point_at_the_declarations(
        self, project: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        _code, out = check(project, capsys, "--report-unwatched", "--format", "json")
        parts = json_documents(out)[-1]["ganglion_watchers"]["parts"]
        sources = {
            "notes": (project / "src" / "notes.s0ma").read_text().splitlines(),
            "watch": (project / "src" / "watch.s0ma").read_text().splitlines(),
        }
        for part in parts:
            written = sources[part["module"]][part["line"] - 1]
            assert written.startswith(
                f"{part['declaration_type']} {part['name']} ::"
            )

    def test_json_lists_each_part_with_its_state(
        self, project: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        code, out = check(project, capsys, "--report-unwatched", "--format", "json")
        assert code == EXIT_SUCCESS
        # One JSON document: the report is a key beside the diagnostics.
        (document,) = json_documents(out)
        assert document["summary"]["errors"] == 0
        watchers = document["ganglion_watchers"]
        assert watchers["reported"] is True
        assert watchers["reason"] is None
        assert watchers["note"] == (
            "A prohibition check registered in code is not counted here."
        )
        assert watchers["counts"] == {
            "watched": 1, "named_only": 1, "unwatched": 3, "prohibitions": 5,
        }
        by_name = {part["name"]: part for part in watchers["parts"]}
        assert list(by_name) == [
            "read_note", "write_note", "drop_note", "move_note", "audit_drops",
        ]
        assert by_name["read_note"]["state"] == "watched"
        assert by_name["read_note"]["watched_by"] == ["watch:guard_reads"]
        assert by_name["write_note"]["state"] == "named_only"
        assert by_name["write_note"]["watched_by"] == []
        assert [g["ganglion"] for g in by_name["write_note"]["named_only_by"]] == [
            "watch:guard_writes",
        ]
        assert "stub" in by_name["write_note"]["named_only_by"][0]["not_wired"]
        assert by_name["drop_note"]["state"] == "unwatched"
        assert by_name["drop_note"]["named_only_by"] == []
        assert by_name["audit_drops"]["declaration_type"] == "ganglion"
        assert by_name["audit_drops"]["state"] == "unwatched"
        assert by_name["audit_drops"]["file"] == str(project / "src" / "watch.s0ma")

    @pytest.mark.parametrize("output", ["text", "json"])
    def test_a_double_colon_entry_watches_like_the_dotted_one(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        output: str,
    ) -> None:
        """``watches: [notes::read_note]``, as ``observes:`` writes it.

        The amendment to ADR-017 §1 lets an entry take ``module::name``; a
        wired ``FUNCTION_BOUNDARY`` ganglion so naming a part watches it.
        """
        notes = module(
            "notes",
            nerve("read_note"),
            nerve("list_notes", forbids="none"),
            exports="read_note, list_notes",
        )
        watch = module(
            "watch",
            ganglion("guard_reads", "notes::read_note", watches="notes::read_note"),
        )
        root = make_project(tmp_path, {"notes": notes, "watch": watch})
        code, out = check(
            root, capsys, "--report-unwatched", "--format", output,
            mode="strict",
        )
        assert code == EXIT_SUCCESS
        if output == "text":
            lines = out.splitlines()
            count_line = (
                "Ganglion watchers: 1 watched, 0 named only, 0 unwatched, of "
                "1 prohibition. A prohibition check registered in code is "
                "not counted here."
            )
            listing = lines[lines.index(count_line) + 1:]
            assert listing[0] == "  notes::read_note [nerve] watched"
            assert listing[1] == "    watched by: watch:guard_reads"
            return
        (document,) = json_documents(out)
        assert document["summary"]["errors"] == 0
        watchers = document["ganglion_watchers"]
        assert watchers["counts"] == {
            "watched": 1, "named_only": 0, "unwatched": 0, "prohibitions": 1,
        }
        (part,) = watchers["parts"]
        assert part["name"] == "read_note"
        assert part["state"] == "watched"
        assert part["watched_by"] == ["watch:guard_reads"]

    def test_a_body_the_runtime_cannot_call_gives_its_reason(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        watch = module(
            "watch",
            ganglion(
                "guard_reads", "notes::read_note", watches="read_note",
                body="async def guard_reads(signal):\n    return None",
            ),
        )
        root = make_project(tmp_path, {"notes": NOTES, "watch": watch})
        _code, out = check(root, capsys, "--report-unwatched", "--format", "json")
        parts = json_documents(out)[-1]["ganglion_watchers"]["parts"]
        read_note = next(p for p in parts if p["name"] == "read_note")
        assert read_note["state"] == "named_only"
        assert read_note["named_only_by"] == [{
            "ganglion": "watch:guard_reads",
            "not_wired": (
                "its body is an async def; the runtime calls a plain def or "
                "a generator function on the caller's thread"
            ),
        }]

    def test_quiet_keeps_the_list_the_flag_asks_for(
        self, project: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        code, out = check(project, capsys, "--quiet", "--report-unwatched")
        assert code == EXIT_SUCCESS
        assert COUNT_LINE in out.splitlines()

    def test_after_the_deferred_report(
        self, project: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        _code, out = check(
            project, capsys, "--report-unwatched", "--report-deferred",
        )
        assert out.index("Deferred surface") < out.index(COUNT_LINE)
        _code, out = check(
            project, capsys, "--report-unwatched", "--report-deferred",
            "--format", "json",
        )
        diagnostics, deferred = json_documents(out)
        assert diagnostics["ganglion_watchers"]["reported"] is True
        assert list(deferred) == ["deferred"]

    def test_says_when_there_is_nothing_to_report(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        notes = module(
            "notes", nerve("list_notes", forbids="none"), exports="list_notes",
        )
        root = make_project(tmp_path, {"notes": notes})
        _code, out = check(root, capsys, "--report-unwatched")
        assert out.splitlines()[-1] == (
            "Ganglion watchers: no prohibition sentence found; no forbids: "
            "line holds one."
        )
        _code, out = check(root, capsys, "--report-unwatched", "--format", "json")
        watchers = json_documents(out)[-1]["ganglion_watchers"]
        assert watchers["counts"]["prohibitions"] == 0
        assert watchers["parts"] == []

    def test_says_it_was_not_made_when_a_file_does_not_parse(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        broken = NOTES + "\nnerve half_written :: APPLICATION\n"
        root = make_project(tmp_path, {"notes": broken, "watch": WATCH})
        code, out = check(root, capsys, "--report-unwatched")
        assert code == EXIT_VALIDATION_ERROR
        assert out.splitlines()[-1] == (
            "Ganglion watchers: not reported, because a file does not parse "
            "or a module name collides. Fix the errors above first."
        )
        code, out = check(root, capsys, "--report-unwatched", "--format", "json")
        assert code == EXIT_VALIDATION_ERROR
        watchers = json_documents(out)[-1]["ganglion_watchers"]
        assert watchers["reported"] is False
        assert watchers["counts"] is None
        assert watchers["parts"] == []


class TestTheExitCode:
    @pytest.mark.parametrize("output", ["text", "json"])
    @pytest.mark.parametrize("flag", [(), ("--report-unwatched",)])
    @pytest.mark.parametrize("mode", ["dev", "strict"])
    def test_the_report_never_changes_it(
        self,
        project: Path,
        capsys: pytest.CaptureFixture[str],
        output: str,
        flag: tuple[str, ...],
        mode: str,
    ) -> None:
        baseline, _out = check(project, capsys, "--format", output, mode=mode)
        code, _out = check(
            project, capsys, "--format", output, *flag, mode=mode,
        )
        assert code == baseline
        # The project holds unwatched and named-only prohibitions, and in
        # dev mode nothing else stops it.
        if mode == "dev":
            assert code == EXIT_SUCCESS

    @pytest.mark.parametrize("output", ["text", "json"])
    @pytest.mark.parametrize("flag", [(), ("--report-unwatched",)])
    def test_a_file_that_does_not_parse_still_exits_one(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        output: str,
        flag: tuple[str, ...],
    ) -> None:
        broken = NOTES + "\nnerve half_written :: APPLICATION\n"
        root = make_project(tmp_path, {"notes": broken, "watch": WATCH})
        code, _out = check(root, capsys, "--format", output, *flag)
        assert code == EXIT_VALIDATION_ERROR

    @pytest.mark.parametrize("output", ["text", "json"])
    @pytest.mark.parametrize("flag", [(), ("--report-unwatched",)])
    @pytest.mark.parametrize("mode", ["strict", "release"])
    def test_errors_that_leave_every_module_parsed_keep_the_count(
        self,
        project: Path,
        capsys: pytest.CaptureFixture[str],
        output: str,
        flag: tuple[str, ...],
        mode: str,
    ) -> None:
        # In strict and release the pending forbids: line and the
        # SUBSYSTEM ganglion's watches: line are errors. Every file still
        # parses, so the count is made and the exit code is the errors'.
        code, out = check(project, capsys, "--format", output, *flag, mode=mode)
        assert code == EXIT_VALIDATION_ERROR
        if output == "text":
            assert COUNT_LINE in out.splitlines()
        elif flag:
            assert json_documents(out)[-1]["ganglion_watchers"]["reported"]
        else:
            assert len(json_documents(out)) == 1
