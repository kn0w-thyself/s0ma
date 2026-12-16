"""The walkthrough, held to its decided words and to s0ma.

The walkthrough's words live in one place: the page ``s0ma walkthrough``
prints, which ships inside the dsl package as
``s0ma_dsl/_walkthrough/walkthrough.md`` and is read here through
``importlib.resources``, as the command reads it. It has two parts: an
choice of paths with a guided example for the demo, followed by
the demo, which builds the sample one step at a time. The start skill keeps
no walk of its own. It runs the command, follows what it prints, says what
each answer to the question leads to, and adds the close with the two
preferences, which stays pinned against the skill. The setup file runs the
same command, and neither holds any orientation text of its own.

The walkthrough says its sentences word for word. Their gaps are filled from
what s0ma prints: ``{example}`` from the ``example:`` line of
``s0ma studi0 --sample``, and the demo's from
``s0ma new project --sample --step N --format json``. So neither the
walkthrough nor the skill holds any of the sample's own words: a new sample,
or new words for this one, needs no edit in either.

Unlike ``test_skills.py``, this suite lays the sample down once, in a
temporary folder, through the CLI in this process, so the filled sentences are
checked against the JSON a person's walk would read. It makes no subprocess
call and runs no model. It starts no studi0, so ``{example}`` is filled from
the sample's own fields, the way ``s0ma studi0 --sample`` prints them.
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
SETUP = INTEGRATIONS.parent / "docs" / "setup.md"
MCP_SURFACE = (
    INTEGRATIONS.parent / "packages" / "s0ma-mcp" / "tests" / "snapshots" / "mcp_surface.json"
)

#: The page ``s0ma walkthrough`` prints, read the way the command reads it.
WALKTHROUGH = files("s0ma_dsl") / "_walkthrough" / "walkthrough.md"

#: Where each part of the walkthrough starts.
PART_1 = "## Part 1: The orientation"
PART_2 = "## Part 2: The demo"

# Part 1, the orientation. Each paragraph of a quotation block is one string.
THE_QUESTION = (
    "Would you like to 1) try a demo, 2) start a new project, or 3) explore an existing "
    "one?"
)
THE_MAP = (
    "Meet {example}"
)
THE_PROMPT = (
    "s0ma keeps the behavior you want in the code, where I can read it. Follow Goal, "
    "Tools and Decision in studi0 to see why the same order can need a different "
    "answer."
)
THE_NEXT = (
    "Want to try your own question in the sandbox, watch me build the example step by "
    "step, or explore the graph?"
)
NOW_THE_DEMO = (
    "I'll build {name} in a new folder. You can watch it grow in studi0."
)
AFTER_THE_LAST_STEP = (
    "Your {noun} is ready with {N} parts and all checks pass. Try asking me "
    "\"{example_question}\" or say \"sandbox\" to try your own message."
)
AFTER_A_STEP = '{line} Say "next" to go on, or "finish" and I\'ll build the rest.'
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

#: The orientation's quotation blocks, in the order the walkthrough says them.
ORIENTATION: tuple[tuple[str, ...], ...] = (
    (THE_QUESTION,),
    (THE_MAP, THE_PROMPT),
    (THE_NEXT,),
)
#: Every quotation block in the walkthrough, in order, one tuple of paragraphs
#: per block.
DECIDED: tuple[tuple[str, ...], ...] = (
    *ORIENTATION,
    (PICK_UP,),
    (NOW_THE_DEMO,),
    (AFTER_A_STEP,),
    (AFTER_THE_LAST_STEP,),
    (THE_WALKS_CLOSE,),
)

#: The command the skill runs to print the walk.
THE_COMMAND = "s0ma walkthrough"

#: The sentences filled from the agent sample, as the owner decided them.
FILLED_MAP = (
    "Meet support-agent, a support agent that can use an FAQ and an order lookup "
    "together to answer a customer."
)
FILLED_NOW = (
    "I'll build support-agent in a new folder. You can watch it grow in studi0."
)
FILLED_AFTER = (
    "Your agent is ready with 16 parts and all checks pass. Try asking me \"Which tools "
    "help me answer an address question, and when can I skip one?\" or say \"sandbox\" to "
    "try your own message."
)

#: Where the walkthrough's own section starts in the skill.
WALK_HEADING = "## The walkthrough"

#: An inline code span, which is how a command is named in prose.
INLINE_CODE = re.compile(r"`([^`\n]+)`")

#: A numbered choice in the question: "1) ".
CHOICE = re.compile(r"(?<!\S)(\d)\) ")

#: What each placeholder in a walk command stands for when it is parsed.
PLACEHOLDERS = {
    "<folder>": "support",
    "<name>": "support-2",
    "<n>": "1",
    "<module>": "rules",
}


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _quotations(text: str) -> list[tuple[str, ...]]:
    """Every quotation block in ``text``, in order, as a tuple of paragraphs.

    A line of only ``>`` ends a paragraph, and any other line ends the block.
    """
    blocks: list[tuple[str, ...]] = []
    paragraphs: list[list[str]] = []
    for raw in [*text.splitlines(), ""]:
        line = raw.strip()
        if line.startswith(">"):
            body = line[1:].strip()
            if not paragraphs:
                paragraphs.append([])
            if body:
                paragraphs[-1].append(body)
            else:
                paragraphs.append([])
        elif paragraphs:
            blocks.append(tuple(" ".join(words) for words in paragraphs if words))
            paragraphs = []
    return blocks


def _the_example(sample: Archetype) -> str:
    """What follows ``example:`` on the line ``s0ma studi0 --sample`` prints."""
    return f"{sample.default_project_name}, {sample.about}"


def _fill(sentence: str, report: dict[str, Any], line: str | None = None) -> str:
    return (
        sentence.replace("{name}", report["project_name"])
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
def setup_page() -> str:
    return SETUP.read_bytes().decode("utf-8")


@pytest.fixture(scope="module")
def section(skill: str) -> str:
    """The skill's walkthrough section, from its heading to the end of the skill."""
    assert WALK_HEADING in skill.splitlines(), (
        f"the start skill has no {WALK_HEADING!r}"
    )
    return skill[skill.index(WALK_HEADING + "\n") :]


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
    # A second demo in the same folder: step 0 refuses, and says where the
    # project is, so the walk can pick up there.
    code, again = _run(["new", "project", root, "--sample", "--step", "0"])
    assert code != EXIT_SUCCESS, again
    picked = _json_of(
        ["new", "project", again["project_root"], "--sample", "--step", str(again["at_step"])]
    )
    return {"first": first, "last": last, "again": again, "picked": picked}


class TestTheDecidedWords:
    """Every quotation block in the walkthrough, word for word and in order."""

    @pytest.mark.parametrize("block", DECIDED)
    def test_every_block_is_in_the_walk_word_for_word(
        self, block: tuple[str, ...], walk: str
    ) -> None:
        assert block in _quotations(walk), block

    def test_the_walk_says_nothing_else_word_for_word(self, walk: str) -> None:
        assert tuple(_quotations(walk)) == DECIDED

    def test_the_skill_closes_with_the_two_preferences(self, section: str) -> None:
        assert THE_CLOSE in _one_line(section)

    def test_the_example_is_filled_from_what_studi0_prints(
        self, walk: str, sample: Archetype
    ) -> None:
        text = _one_line(walk)
        assert "s0ma studi0 --sample --no-open" in text
        assert "give the address as a link" in text
        assert "the rest of that line goes in place of `{example}` in step 3" in text
        assert THE_MAP.replace("{example}", _the_example(sample)) == FILLED_MAP

    def test_the_agent_sample_fills_them_as_decided(
        self, reports: dict[str, dict[str, Any]]
    ) -> None:
        first, last = reports["first"], reports["last"]
        assert _fill(NOW_THE_DEMO, first).startswith(FILLED_NOW)
        assert last["finished"] is True
        assert _fill(AFTER_THE_LAST_STEP, last) == FILLED_AFTER

    def test_the_demo_is_the_same_sample_as_the_example(
        self, reports: dict[str, dict[str, Any]], sample: Archetype
    ) -> None:
        first = reports["first"]
        assert first["project_name"] == sample.default_project_name
        assert first["about"] == sample.about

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


class TestTheOrientationComesFirst:
    def test_the_choice_precedes_the_example(self, walk: str) -> None:
        order = [PART_1, THE_QUESTION, "s0ma studi0 --sample", THE_MAP, THE_PROMPT, THE_NEXT, PART_2]
        places = [walk.index(item) for item in order]
        assert places == sorted(places)
        assert CHOICE.findall(THE_QUESTION) == ["1", "2", "3"]

    def test_both_questions_wait_for_the_person(self, walk: str) -> None:
        text = _one_line(walk)
        for question in (THE_QUESTION, THE_NEXT):
            assert text.split(question)[1].startswith(" Then stop and wait for the person.")

    def test_each_answer_has_a_way_on(self, walk: str) -> None:
        text = _one_line(walk)
        assert "- **1, or the demo**: open the example below." in text
        assert "- **2 or 3**: do what the page or skill that sent you here says" in text
        assert "`s0ma docs show journey:first-project` for a new project" in text
        assert "`s0ma docs show journey:retrofit-existing-codebase` for an existing one" in text
        assert "- **Anything else**: answer it, then ask again." in text
        assert "skip the question and open the example" in text
        assert "Stop the example's studi0 when they are done or before switching projects." in text

    def test_the_sandbox_runs_only_on_request(self, walk: str) -> None:
        text = _one_line(walk)
        assert "go directly to Part 2 step 8. They already saw the demo." in text
        assert "Optional sandbox, only on request." in text
        assert "take the first unused folder name" in text
        assert "a fresh, unmodified sample made in this session that passed step 5" in text
        assert "uv run python bootstrap/main.py --tool <id> <input>" in text
        assert "Never interpolate a message into shell code" in text
        assert "Never present a guessed result as a run" in text

    def test_the_orientation_says_nothing_more(self, walk: str) -> None:
        text = _one_line(walk)
        assert (
            "**In the orientation, say the quoted sentences and nothing more.**"
        ) in text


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
        text = _one_line(skill if where == "skill" else walk).lower()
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

    @pytest.mark.parametrize("where", ["skill", "walk"])
    def test_no_template_name_and_no_folder_for_the_sample(
        self, where: str, skill: str, walk: str, sample: Archetype
    ) -> None:
        text = skill if where == "skill" else walk
        assert "tip-calculator" not in text
        assert "--template pipeline" not in text
        assert f"--template {sample.name}" not in text
        assert sample.default_project_name not in text


class TestNeitherCarriesTheOrientation:
    """The orientation is said only from the page ``s0ma walkthrough`` prints."""

    @pytest.mark.parametrize("where", ["skill", "setup"])
    def test_none_of_its_decided_sentences(
        self, where: str, skill: str, setup_page: str
    ) -> None:
        text = _one_line(skill if where == "skill" else setup_page)
        for block in (*ORIENTATION, (THE_QUESTION,)):
            for paragraph in block:
                assert paragraph not in text, f"the {where} holds {paragraph!r}"
        assert "s0ma studi0 --sample --no-open" not in text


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
        assert "--sample" not in skill
        for block in DECIDED:
            if block == (THE_WALKS_CLOSE,):
                continue  # the skill's own close starts with the walk's
            for paragraph in block:
                assert paragraph not in _one_line(skill), paragraph

    def test_the_walkthrough_is_the_skills_last_section(self, skill: str) -> None:
        headings = [line for line in skill.splitlines() if line.startswith("## ")]
        assert headings[-1] == WALK_HEADING, headings

    def test_show_me_goes_straight_into_the_demo(self, section: str) -> None:
        text = _one_line(section)
        assert 'For "show me", skip the opening question and start the example.' in text
        assert "Wait for their choice before building a project or trying the sandbox." in text

    def test_it_says_what_each_answer_leads_to(self, section: str) -> None:
        text = _one_line(section)
        assert "What each answer to the walkthrough's question leads to:" in text
        assert "- **The demo**: carry on in the walkthrough." in text
        assert (
            "- **A new project**: ask in one sentence what they want to build, "
            "unless they have already said, and go on from step 5 of this skill."
        ) in text
        assert "- **An existing project**: hand over to `/s0ma:retrofit`." in text

    def test_a_failed_command_stops_it(self, section: str) -> None:
        assert "If the command fails, say plainly what it printed and stop." in (
            _one_line(section)
        )


class TestTheWalksCommands:
    def test_the_walk_names_each_command_it_runs(self, walk: str) -> None:
        named = {" ".join(words) for words in _walk_commands(walk)}
        assert {
            "s0ma studi0 --sample --no-open",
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
        demo = text[text.index(PART_2) :]
        assert "Then stop and wait for the person." in demo
        for said in ('"next"', '"go on"', '"continue"', '"finish"', '"build the rest"', '"all of it"'):
            assert said in demo, said

    def test_a_failure_stops_the_walk(self, walk: str) -> None:
        text = _one_line(walk)
        assert (
            "**If a command fails or refuses, stop the walk there** and say "
            "plainly what it printed."
        ) in text
        assert '`"ok": false`' in text
