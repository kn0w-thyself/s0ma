"""The "show me" walk, held to its decided words and to s0ma.

The walk's words live in one place: the page ``s0ma walkthrough`` prints,
which ships inside the dsl package as ``s0ma_dsl/_walkthrough/walkthrough.md``
and is read here through ``importlib.resources``, as the command reads it.
The start skill keeps no walk of its own. It runs the command, follows what
it prints, and adds the close with the two preferences, which stays pinned
against the skill.

The walk says its sentences word for word. Their gaps are filled from what
``s0ma new project --sample --step N --format json`` prints, so neither the
walk nor the skill holds any of the sample's own words: a new sample, or new
words for this one, needs no edit in either. The one place the skill names the
sample is the introduction for someone who wants to learn s0ma, which offers
"a support agent" in words the owner decided; a test below fails if the
sample stops being one.

Unlike ``test_skills.py``, this suite lays the sample down once, in a
temporary folder, through the CLI in this process, so the filled sentences are
checked against the JSON a person's walk would read. It makes no subprocess
call and runs no model.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest

from s0ma_dsl.cli.main import EXIT_SUCCESS, S0maCLI
from s0ma_dsl.cli.templates import FIRST_RUN_SAMPLE, Archetype, get_archetype

#: ``integrations/``, from ``integrations/claude/tests/test_show_me_walk.py``.
INTEGRATIONS = Path(__file__).resolve().parents[2]
START_SKILL = INTEGRATIONS / "claude" / "plugin" / "skills" / "start" / "SKILL.md"
MCP_SURFACE = (
    INTEGRATIONS.parent / "packages" / "s0ma-mcp" / "tests" / "snapshots" / "mcp_surface.json"
)

#: The page ``s0ma walkthrough`` prints, read the way the command reads it.
WALKTHROUGH = files("s0ma_dsl") / "_walkthrough" / "walkthrough.md"

#: The walk's decided sentences, with their gaps in braces.
WHAT_S0MA_IS = (
    "s0ma does two things. It keeps what you want from your software, its "
    "intent, requirements, and guidelines, inside the code itself, next to the "
    "part each one belongs to. And it makes that available to AI models like "
    "me, so I work from a live, accurate picture of your system instead of "
    "guessing."
)
BEFORE_THE_FIRST_STEP = (
    "This demo builds an app called {name}, {about} I'll build it one step at "
    "a time so you can watch. studi0 is open beside the chat. It's empty for "
    "now, and each step will appear there as I build it."
)
AFTER_A_STEP = '{line} Say "next" to go on, or "finish" and I\'ll build the rest.'
AFTER_THE_LAST_STEP = (
    "That's the whole {noun}: {M} steps, {N} parts, all checks pass. Now the "
    'part s0ma is for. Ask me anything about it, for example "{example_question}" '
    "I'll answer from the {noun}'s own model, not by guessing from its code."
)
PICK_UP = (
    "The sample is already in this folder, at step {K} of {M}. I'll pick up "
    "from there."
)
NOT_TO_REPEAT = "warning: Declared bootstrap_file does not exist on disk"
#: The walk's own close, for a page or skill that says nothing about one.
THE_WALKS_CLOSE = (
    "Tell me what to change, or ask how any part works. Or tell me what you "
    "want to build."
)
#: The close the start skill says in its place, with the two preferences.
THE_CLOSE = (
    THE_WALKS_CLOSE + ' Two things you can say any time: "always use s0ma" and '
    '"always show studi0".'
)
DECIDED = (
    WHAT_S0MA_IS,
    BEFORE_THE_FIRST_STEP,
    AFTER_A_STEP,
    AFTER_THE_LAST_STEP,
    PICK_UP,
    THE_WALKS_CLOSE,
)

#: The command the skill runs to print the walk.
THE_COMMAND = "s0ma walkthrough"

#: The two sentences filled from the agent sample, as the owner decided them.
FILLED_BEFORE = (
    "This demo builds an app called support-agent, a customer support agent "
    "with one guardrail: it must never promise a refund to a customer. A reply "
    "that would promise one goes to a person instead. I'll build it one step "
    "at a time so you can watch."
)
FILLED_AFTER = (
    "That's the whole agent: 5 steps, 16 parts, all checks pass. Now the part "
    "s0ma is for. Ask me anything about it, for example \"what is this agent "
    "never allowed to do?\" I'll answer from the agent's own model, not by "
    "guessing from its code."
)

#: Where the walk's own section starts in the skill.
WALK_HEADING = "## Show me, one step at a time"

#: Where the introduction for someone who wants to learn s0ma sits, and how it
#: names the sample.
TEACH_HEADING = "### When they want to learn s0ma"
NAMES_THE_SAMPLE = "Shall I build a support agent step by step"

#: An inline code span, which is how a command is named in prose.
INLINE_CODE = re.compile(r"`([^`\n]+)`")

#: What each placeholder in a walk command stands for when it is parsed.
PLACEHOLDERS = {"<folder>": "support", "<n>": "1", "<module>": "rules"}


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _fill(sentence: str, report: dict[str, Any], line: str | None = None) -> str:
    return (
        sentence.replace("{name}", report["project_name"])
        .replace("{about}", report["about"])
        .replace("{noun}", report["noun"])
        .replace("{M}", str(report["step"]["of"]))
        .replace("{N}", str(report["parts"]))
        .replace("{example_question}", report["example_question"])
        .replace("{line}", line if line is not None else report["line"])
    )


def _run(argv: list[str]) -> tuple[int, dict[str, Any]]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = S0maCLI().run([*argv, "--format", "json"])
    return code, json.loads(out.getvalue())


def _json_of(argv: list[str]) -> dict[str, Any]:
    code, report = _run(argv)
    assert code == EXIT_SUCCESS, report
    assert report["ok"] is True, report
    return report


@pytest.fixture(scope="module")
def skill() -> str:
    return START_SKILL.read_bytes().decode("utf-8")


@pytest.fixture(scope="module")
def section(skill: str) -> str:
    """The skill's "show me" section, from its heading to the end of the skill."""
    assert WALK_HEADING in skill, f"the start skill has no {WALK_HEADING!r}"
    return skill[skill.index(WALK_HEADING):]


@pytest.fixture(scope="module")
def walk() -> str:
    """The walk itself: the page ``s0ma walkthrough`` prints."""
    return WALKTHROUGH.read_bytes().decode("utf-8")


@pytest.fixture(scope="module")
def sample() -> Archetype:
    return get_archetype(FIRST_RUN_SAMPLE)


@pytest.fixture(scope="module")
def reports(
    tmp_path_factory: pytest.TempPathFactory, sample: Archetype
) -> dict[str, dict[str, Any]]:
    """The JSON of step 0 and of the last step, from a real walk.

    The folder has the name the walk's own command gives it, because the
    walk says the project's name.
    """
    folder = tmp_path_factory.mktemp("walk") / sample.default_project_name
    first = _json_of(["new", "project", str(folder), "--sample", "--step", "0"])
    root = first["project_root"]
    last = _json_of(
        ["new", "project", root, "--sample", "--step", str(first["step"]["of"])]
    )
    # A second "show me" in the same folder: step 0 refuses, and says where
    # the project is, so the walk can pick up there.
    code, again = _run(["new", "project", root, "--sample", "--step", "0"])
    assert code != EXIT_SUCCESS, again
    picked = _json_of(
        ["new", "project", again["project_root"], "--sample", "--step", str(again["at_step"])]
    )
    return {"first": first, "last": last, "again": again, "picked": picked}


class TestTheDecidedWords:
    @pytest.mark.parametrize("sentence", DECIDED)
    def test_every_sentence_is_in_the_walk_word_for_word(
        self, sentence: str, walk: str
    ) -> None:
        assert sentence in _one_line(walk), sentence

    def test_the_skill_closes_with_the_two_preferences(self, section: str) -> None:
        assert THE_CLOSE in _one_line(section)

    def test_the_terminal_says_where_studi0_is_running(self, walk: str) -> None:
        text = _one_line(walk)
        assert 'the sentence about studi0 is "studi0 is running at <address>."' in text

    def test_the_agent_sample_fills_them_as_decided(
        self, reports: dict[str, dict[str, Any]]
    ) -> None:
        first, last = reports["first"], reports["last"]
        assert _fill(BEFORE_THE_FIRST_STEP, first).startswith(FILLED_BEFORE)
        assert last["finished"] is True
        assert _fill(AFTER_THE_LAST_STEP, last) == FILLED_AFTER

    def test_after_a_step_starts_with_what_s0ma_printed(
        self, reports: dict[str, dict[str, Any]]
    ) -> None:
        last = reports["last"]
        said = _fill(AFTER_A_STEP, last)
        assert said.startswith(last["line"] + " Say ")

    def test_both_reports_say_the_same_sample(
        self, reports: dict[str, dict[str, Any]]
    ) -> None:
        first, last = reports["first"], reports["last"]
        for key in ("project_name", "about", "noun", "example_question", "project_root"):
            assert first[key] == last[key], key
        assert first["step"]["of"] == last["step"]["number"]


class TestASecondWalkPicksUp:
    def test_the_refusal_carries_what_the_walk_needs(
        self, reports: dict[str, dict[str, Any]]
    ) -> None:
        again, last = reports["again"], reports["last"]
        assert again["ok"] is False
        assert again["project_root"] == last["project_root"]
        assert again["at_step"] == last["step"]["number"]
        assert again["of"] == last["step"]["of"]
        said = PICK_UP.replace("{K}", str(again["at_step"])).replace("{M}", str(again["of"]))
        assert said == "The sample is already in this folder, at step 5 of 5. I'll pick up from there."

    def test_reading_the_step_it_is_at_changes_nothing(
        self, reports: dict[str, dict[str, Any]]
    ) -> None:
        picked, last = reports["picked"], reports["last"]
        assert picked["unchanged"] is True
        assert picked["files_written"] == []
        for key in ("line", "finished", "parts", "noun", "example_question", "about"):
            assert picked[key] == last[key], key
        assert _fill(AFTER_THE_LAST_STEP, picked) == FILLED_AFTER

    def test_the_walk_says_it_is_the_one_exception(self, walk: str) -> None:
        text = _one_line(walk)
        assert "The one exception is a sample that is already in this folder" in text
        assert "That refusal does not stop the walk." in text
        assert "A refusal with no `at_step` is not this case: say what it printed and stop." in text

    def test_the_step_0_warning_is_not_repeated(self, walk: str) -> None:
        text = _one_line(walk)
        assert f'"{NOT_TO_REPEAT}"' in text
        assert "do not repeat it to the person and do not act on it" in text


def _without_the_introduction(skill: str) -> str:
    """The skill less the introduction's quotation block, the one place it
    names the sample on purpose."""
    start = skill.index(TEACH_HEADING)
    end = skill.index("\n## ", start)
    section = skill[start:end]
    kept = "\n".join(line for line in section.splitlines() if not line.startswith(">"))
    assert NAMES_THE_SAMPLE in section and NAMES_THE_SAMPLE not in kept
    return skill[:start] + kept + skill[end:]


def _the_samples_words(sample: Archetype) -> list[str]:
    words = [
        sample.name,
        sample.default_project_name,
        sample.called,
        sample.noun,
        sample.example_question,
        sample.about,
    ]
    for step in sample.steps:
        words += [step.name, step.intent]
    assert all(words), "the sample left a field empty"
    return words


class TestNeitherHoldsTheSamplesWords:
    """Both the skill and the walk it prints fill every gap from s0ma."""

    @pytest.mark.parametrize("where", ["skill", "walk"])
    def test_none_of_what_the_sample_says_about_itself(
        self, where: str, skill: str, walk: str, sample: Archetype
    ) -> None:
        source = _without_the_introduction(skill) if where == "skill" else walk
        text = _one_line(source).lower()
        for word in _the_samples_words(sample):
            found = re.search(rf"(?<![\w-]){re.escape(word.lower())}(?![\w-])", text)
            assert found is None, f"the {where} holds the sample's own {word!r}"

    @pytest.mark.parametrize("where", ["skill", "walk"])
    def test_no_count_of_steps_or_parts(
        self, where: str, skill: str, walk: str, reports: dict[str, dict[str, Any]]
    ) -> None:
        last = reports["last"]
        text = _one_line(skill if where == "skill" else walk)
        assert f"{last['step']['of']} steps" not in text
        assert f"of {last['step']['of']}" not in text
        assert f"{last['parts']} parts" not in text
        assert f"{last['modules']} modules" not in text

    def test_the_introduction_names_the_sample_as_it_is(
        self, skill: str, sample: Archetype
    ) -> None:
        """The introduction offers "a support agent". If the sample becomes
        something else, this fails, and the introduction needs new words."""
        assert NAMES_THE_SAMPLE in _one_line(skill)
        assert sample.default_project_name == "support-agent"
        assert sample.noun == "agent"

    @pytest.mark.parametrize("where", ["skill", "walk"])
    def test_no_template_name_and_no_folder_for_the_sample(
        self, where: str, skill: str, walk: str, sample: Archetype
    ) -> None:
        text = skill if where == "skill" else walk
        assert "tip-calculator" not in text
        assert "--template pipeline" not in text
        assert f"--template {sample.name}" not in text
        assert sample.default_project_name not in text


def _walk_commands(walk: str) -> list[list[str]]:
    """The words of every ``s0ma`` command the walk names."""
    found: list[list[str]] = []
    in_fence = False
    for line in walk.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        for candidate in [line.strip()] if in_fence else INLINE_CODE.findall(line):
            words = candidate.split()
            if len(words) > 1 and words[0] == "s0ma":
                found.append(words)
    return found


def _parse_each(commands: list[list[str]]) -> None:
    parser = S0maCLI().build_parser()
    assert commands
    for words in commands:
        argv = [PLACEHOLDERS.get(word, word) for word in words[1:]]
        assert not any(w.startswith("<") for w in argv), words
        try:
            parsed = parser.parse_args(argv)
        except SystemExit as exc:  # argparse refuses by exiting
            raise AssertionError(f"`{' '.join(words)}` does not parse") from exc
        assert isinstance(parsed, argparse.Namespace)


class TestTheSkillRunsTheWalk:
    def test_the_skill_names_the_command(self, section: str) -> None:
        named = {" ".join(words) for words in _walk_commands(section)}
        assert THE_COMMAND in named, sorted(named)

    def test_the_command_parses(self, section: str) -> None:
        _parse_each(_walk_commands(section))

    def test_the_skill_carries_no_walk_of_its_own(self, skill: str) -> None:
        assert "--sample --step" not in skill
        for sentence in (WHAT_S0MA_IS, BEFORE_THE_FIRST_STEP, PICK_UP, AFTER_THE_LAST_STEP):
            assert sentence not in _one_line(skill), sentence

    def test_it_skips_the_walks_first_step_after_the_introduction(
        self, section: str, walk: str
    ) -> None:
        text = _one_line(section)
        assert (
            "Skip the walk's step 1 when the person heard the introduction in "
            "step 4 of this skill, which already said what s0ma is."
        ) in text
        assert "1. **Say what s0ma is.**" in walk

    def test_a_failed_command_stops_it(self, section: str) -> None:
        assert "If the command fails, say plainly what it printed and stop." in (
            _one_line(section)
        )


class TestTheWalksCommands:
    def test_the_walk_names_each_command_it_runs(self, walk: str) -> None:
        named = {" ".join(words) for words in _walk_commands(walk)}
        assert {
            "s0ma new project --sample --step 0 --format json",
            "s0ma studi0 --no-open <folder>",
            "s0ma new project <folder> --sample --step <n> --format json",
            "s0ma check",
            "s0ma build .",
            "s0ma inspect --all",
            "s0ma inspect <module> --format json",
        } <= named, sorted(named)

    def test_every_command_parses(self, walk: str) -> None:
        commands = _walk_commands(walk)
        _parse_each(commands)

    def test_the_tools_it_names_are_served(self, walk: str) -> None:
        served = {
            tool["name"]
            for tool in json.loads(MCP_SURFACE.read_text(encoding="utf-8"))["tools"]
        }
        for tool in ("project_status", "inspect_module"):
            assert f"`{tool}`" in walk, f"the walk never names `{tool}`"
            assert tool in served, f"the server serves no tool called {tool}"

    def test_it_answers_from_the_model_and_not_the_code(self, walk: str) -> None:
        text = _one_line(walk)
        assert "Answer from the project's own model." in text
        assert "Do not read the `.s0ma` sources, the `build/` folder or `bootstrap/` to answer" in text

    def test_it_waits_for_the_person_between_steps(self, walk: str) -> None:
        text = _one_line(walk)
        assert "Then stop and wait for the person." in text
        for said in ('"next"', '"go on"', '"continue"', '"finish"', '"build the rest"', '"all of it"'):
            assert said in text, said

    def test_a_failure_stops_the_walk(self, walk: str) -> None:
        text = _one_line(walk)
        assert (
            "**If a command fails or refuses, stop the walk there** and say "
            "plainly what it printed."
        ) in text
        assert '`"ok": false`' in text
