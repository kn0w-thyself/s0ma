"""Gates for the quick start and the setup file it sends an agent to.

``docs/quick-start.md`` is the page for a person. It holds one line to paste
into a coding agent, and that line sends the agent to ``docs/setup.md`` by its
raw address on GitHub. ``docs/setup.md`` is the page for the agent, written for
any coding agent that can run shell commands and run with Claude Code and with
Codex: the steps that install uv if it is missing and s0ma with
``uv tool install s0ma-lang``, then walk the person through s0ma with
``s0ma walkthrough``, in the same session. The walkthrough ends its first part
by asking which of three things to do.

Both pages restate facts that live elsewhere, so this suite holds each one to
its home, the way :mod:`test_docs_guide_bindings` holds the guides:

* the raw address names this repository, its ``main`` branch, and a file that
  exists here;
* the pasted line is on the quick start exactly once, so there is one line to
  copy and not two that could drift apart, and it is the line this suite
  states;
* the setup file names ``uv tool install s0ma-lang``, runs
  ``s0ma walkthrough`` before it asks anything, keeps the three-way question
  word for word for a s0ma with no ``walkthrough`` command, and carries no
  plugin install command: the plugin is optional, and the Claude guide is
  where its commands live;
* the quick start's plugin section points at the Claude guide, and the guide's
  catalog repository and plugin id are the ones the marketplace file declares;
* the uv installer lines are the Claude guide's, byte for byte;
* the skill both pages name is the launcher's ``START_SKILL``;
* the setup file is for any coding agent: its title does not say "in Claude",
  its where-are-you-running section names both Claude Code and Codex, and it
  tells an agent that its own sandbox refusing a command is not a failed step;
* neither page says "license" or "key": nobody needs either to follow them;
* both pages are in the document catalog and the classification ledger, so the
  documentation build reads them and nothing points at a page it does not know.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[3]

QUICK_START = "docs/quick-start.md"
SETUP = "docs/setup.md"
GUIDE = "docs/guides/claude-integration.md"
MARKETPLACE = "integrations/claude/.claude-plugin/marketplace.json"
LAUNCHER = "integrations/launcher/s0ma_launch.py"

#: The repository and branch the raw address must name.
REPOSITORY = "kn0w-thyself/s0ma"
BRANCH = "main"

#: The raw address, taken apart: repository, branch, path in the repository.
RAW_ADDRESS = re.compile(
    r"https://raw\.githubusercontent\.com/(?P<repository>[\w.-]+/[\w.-]+)"
    r"/refs/heads/(?P<branch>[\w.-]+)/(?P<path>[\w./-]+\.md)"
)

#: The line a person pastes, exactly.
PASTED_LINE = (
    "Install s0ma with uv and get me started, using the instructions at "
    "https://raw.githubusercontent.com/kn0w-thyself/s0ma/refs/heads/main/docs/setup.md"
)

#: The install command the setup file runs.
INSTALL_COMMAND = "uv tool install s0ma-lang"

#: The question the setup file asks, word for word, when the installed s0ma
#: has no ``walkthrough`` command to ask it.
THREE_WAY_QUESTION = (
    "s0ma is ready. Do you want to 1) walk through the support-agent demo, "
    "2) sketch a new s0ma project, or 3) evaluate an existing project for s0ma?"
)

#: What the setup file's own demo steps say before the first step. They run
#: only for a s0ma with no ``walkthrough`` command, and the JSON of such a
#: s0ma has no ``about``, so they name the sample by its ``called``. A s0ma
#: that has the walkthrough hears what the sample is in the orientation.
FALLBACK_NAMES_THE_SAMPLE = (
    "Say that you will build `called` one step at a time, and that each step "
    "appears in studi0 as it lands."
)

#: The setup file's Step 3 and the command it runs there, and its demo
#: section with the sub-heading that keeps its own steps for a s0ma with no
#: such command.
STEP_3_SECTION = "## Step 3: Walk them through s0ma"
WALKTHROUGH_COMMAND = "s0ma walkthrough"
DEMO_SECTION = "## 1) The support-agent demo"
FALLBACK_HEADING = "### With a s0ma that has no walkthrough command"
WITHOUT_WALKTHROUGH = (
    "If the installed s0ma has no `walkthrough` command, it is older than this "
    "page. Ask this instead, word for word:"
)
DEMO_IS_THE_WALKTHROUGH = (
    "With a s0ma that has the `walkthrough` command, the demo is the "
    "walkthrough's second part, and there is nothing to follow in this section."
)

#: What each answer to the walkthrough's question leads to, in Step 3, and the
#: section each names.
ANSWERS = (
    ("- **A demo.** That is the walkthrough's second part, so carry on in it.", None),
    ('- **A new project.** Follow "2) A new project" below.', "## 2) A new project"),
    (
        '- **An existing project.** Follow "3) Evaluate an existing project" below.',
        "## 3) Evaluate an existing project",
    ),
)

#: The command the walkthrough opens its example with.
EXAMPLE_COMMAND = "s0ma studi0 --sample"

#: Plugin install commands the setup file must not carry.
PLUGIN_COMMANDS = ("claude plugin marketplace add", "claude plugin install")

#: The setup file's section on where the agent is running.
WHERE_SECTION = "## Before you start: where are you running?"

#: The agents the setup file has been run with, named in that section.
TESTED_AGENTS = ("Claude Code", "Codex")

#: The setup file's rule that a sandbox refusal is the harness, not a failure,
#: with its lines joined.
SANDBOX_RULE = (
    "If your sandbox or approval prompt refuses or holds one of these "
    "commands, that is your harness, not a failed step."
)

#: The heading of the quick start's section about the optional plugin.
PLUGIN_SECTION = "## If you also want the plugin"

#: The words neither page may use. "keys" and "key" as words of their own.
KEY_WORDS = re.compile(r"license|\bkeys?\b", re.IGNORECASE)

#: The guide's uv installer lines, one per platform: each runs uv's own
#: installer from astral.sh.
INSTALLER_LINE = re.compile(
    r"^(?:macOS, Linux|Windows):\s+\S.*astral\.sh/uv/install.*$", re.MULTILINE
)


def _is_checkout() -> bool:
    return (REPO_ROOT / ".git").exists()


pytestmark = pytest.mark.skipif(
    not _is_checkout(), reason="not a git checkout (wheel-install context)"
)


def _read(relative: str) -> str:
    return (REPO_ROOT / relative).read_text(encoding="utf-8")


def _fenced_lines(text: str) -> list[str]:
    """Every line inside a fenced block, in order."""
    lines: list[str] = []
    inside = False
    for line in text.splitlines():
        if line.startswith("```"):
            inside = not inside
            continue
        if inside:
            lines.append(line)
    return lines


@pytest.fixture(scope="module")
def quick_start() -> str:
    return _read(QUICK_START)


@pytest.fixture(scope="module")
def setup_page() -> str:
    return _read(SETUP)


@pytest.fixture(scope="module")
def guide() -> str:
    return _read(GUIDE)


@pytest.fixture(scope="module")
def pasted_line(quick_start: str) -> str:
    """The one fenced line on the quick start that holds the raw address."""
    found = [line for line in _fenced_lines(quick_start) if RAW_ADDRESS.search(line)]
    assert len(found) == 1, found
    return found[0]


@pytest.fixture(scope="module")
def launcher() -> ModuleType:
    spec = importlib.util.spec_from_file_location("s0ma_launch_for_docs", REPO_ROOT / LAUNCHER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Registered first: its dataclasses look their module up while it loads.
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


class TestThePastedLine:
    def test_the_address_names_this_repository_its_main_branch_and_a_real_file(
        self, pasted_line: str
    ) -> None:
        match = RAW_ADDRESS.search(pasted_line)
        assert match is not None
        assert match["repository"] == REPOSITORY
        assert match["branch"] == BRANCH
        assert match["path"] == SETUP
        assert (REPO_ROOT / match["path"]).is_file()

    def test_the_line_is_on_the_quick_start_exactly_once(
        self, quick_start: str, pasted_line: str
    ) -> None:
        assert quick_start.count(pasted_line) == 1

    def test_the_line_is_the_uv_install_line(self, pasted_line: str) -> None:
        assert pasted_line == PASTED_LINE


class TestTheSetupFileInstallsWithUv:
    def test_the_setup_file_names_the_uv_tool_install(self, setup_page: str) -> None:
        assert INSTALL_COMMAND in _fenced_lines(setup_page)

    def test_the_setup_file_asks_the_three_way_question_word_for_word(
        self, setup_page: str
    ) -> None:
        assert f"> {THREE_WAY_QUESTION}" in setup_page.splitlines()

    @pytest.mark.parametrize("command", PLUGIN_COMMANDS)
    def test_the_setup_file_carries_no_plugin_install_command(
        self, setup_page: str, command: str
    ) -> None:
        assert command not in setup_page


class TestTheDemoSaysWhatItIs:
    def test_the_fallback_names_the_sample_before_its_first_step(self, setup_page: str) -> None:
        text = " ".join(_section(setup_page, FALLBACK_HEADING).split())
        assert FALLBACK_NAMES_THE_SAMPLE in text
        assert text.index(FALLBACK_NAMES_THE_SAMPLE) < text.index("--sample --step <n>")

    def test_the_words_are_the_samples_and_not_the_pages(self, setup_page: str) -> None:
        from s0ma_dsl.cli.templates import FIRST_RUN_SAMPLE, get_archetype

        about = get_archetype(FIRST_RUN_SAMPLE).about
        assert about, "the first-run sample does not say what it is"
        assert about not in " ".join(setup_page.split())


class TestTheDemoRunsTheWalkthrough:
    """Step 3 prints the walkthrough, which ships inside s0ma.

    The setup file is read from ``main``, while the s0ma it installs is the
    last release, which may have no ``walkthrough`` command. So it keeps the
    three-way question and the demo's own steps for that case.
    """

    def test_step_3_runs_the_walkthrough_before_it_asks_anything(self, setup_page: str) -> None:
        step3 = _section(setup_page, STEP_3_SECTION)
        assert _fenced_lines(step3)[0] == WALKTHROUGH_COMMAND
        before = step3[: step3.index(WALKTHROUGH_COMMAND)]
        assert "?" not in before, before
        assert not [line for line in before.splitlines() if line.startswith(">")]

    def test_it_names_the_command_before_the_fallback(self, setup_page: str) -> None:
        step3 = _section(setup_page, STEP_3_SECTION)
        text = " ".join(step3.split())
        assert WITHOUT_WALKTHROUGH in text
        assert (
            text.index(WALKTHROUGH_COMMAND)
            < text.index(WITHOUT_WALKTHROUGH)
            < text.index(THREE_WAY_QUESTION)
        )
        assert f"> {THREE_WAY_QUESTION}" in step3.splitlines()
        assert "Then follow the section below that has their answer's number." in text

    def test_it_says_what_each_answer_leads_to(self, setup_page: str) -> None:
        step3 = _section(setup_page, STEP_3_SECTION)
        text = " ".join(step3.split())
        for answer, heading in ANSWERS:
            assert answer in text, answer
            assert text.index(answer) < text.index(WITHOUT_WALKTHROUGH)
            if heading is not None:
                assert heading in setup_page.splitlines(), heading

    def test_the_example_makes_no_folder_here(self, setup_page: str) -> None:
        text = " ".join(_section(setup_page, STEP_3_SECTION).split())
        assert f"The walkthrough opens its example with `{EXAMPLE_COMMAND}`." in text
        assert "you still make none." in text

    def test_the_demo_section_sends_a_newer_s0ma_to_the_walkthrough(self, setup_page: str) -> None:
        demo = _section(setup_page, DEMO_SECTION)
        text = " ".join(demo.split())
        assert DEMO_IS_THE_WALKTHROUGH in text
        assert FALLBACK_HEADING in demo.splitlines()
        assert text.index(DEMO_IS_THE_WALKTHROUGH) < text.index(FALLBACK_HEADING)

    def test_the_fallback_keeps_the_steps(self, setup_page: str) -> None:
        fallback = _section(setup_page, FALLBACK_HEADING)
        assert "**Always pass `--step`.**" in fallback
        assert "s0ma new project --sample --step 0 --format json" in fallback

    @pytest.mark.parametrize("command", [WALKTHROUGH_COMMAND, EXAMPLE_COMMAND])
    def test_the_command_is_one_s0ma_has(self, command: str) -> None:
        from s0ma_dsl.cli.main import S0maCLI

        words = command.split()
        parsed = S0maCLI().build_parser().parse_args(words[1:])
        assert parsed.command == words[1]


def _section(text: str, heading: str) -> str:
    """The lines under ``heading`` up to the next heading of the same level."""
    level = heading.split(" ", 1)[0]
    lines = text.splitlines()
    start = lines.index(heading) + 1
    end = next(
        (i for i in range(start, len(lines)) if lines[i].startswith(f"{level} ")),
        len(lines),
    )
    return "\n".join(lines[start:end])


class TestThePluginIsTheGuides:
    def test_the_quick_start_sends_the_plugin_to_the_guide(self, quick_start: str) -> None:
        section = _section(quick_start, PLUGIN_SECTION)
        assert "](guides/claude-integration.md#" in section

    def test_the_catalog_repository_is_the_guides(self, guide: str) -> None:
        assert "/plugin marketplace add kn0w-thyself/claude-plugins" in guide

    def test_the_plugin_id_is_the_guides_and_the_marketplace_files(self, guide: str) -> None:
        marketplace: dict[str, Any] = json.loads(_read(MARKETPLACE))
        names = [plugin["name"] for plugin in marketplace["plugins"]]
        assert names == ["s0ma"]
        plugin_id = f"{names[0]}@{marketplace['name']}"
        assert plugin_id == "s0ma@kn0wthyself"
        assert f"/plugin install {plugin_id}" in guide


class TestTheSetupFileAgreesWithTheGuide:
    def test_the_uv_installer_lines_are_the_guides(self, setup_page: str, guide: str) -> None:
        in_guide = INSTALLER_LINE.findall("\n".join(_fenced_lines(guide)))
        in_setup = INSTALLER_LINE.findall("\n".join(_fenced_lines(setup_page)))
        assert len(in_guide) == 2, in_guide
        assert in_setup == in_guide


class TestTheSkillNamed:
    def test_both_pages_name_the_launchers_start_skill(
        self, quick_start: str, setup_page: str, launcher: ModuleType
    ) -> None:
        skill = launcher.START_SKILL
        assert skill == "/s0ma:start"
        assert f"`{skill}`" in quick_start
        assert f"`{skill}`" in setup_page


class TestTheSetupFileIsForAnyCodingAgent:
    def test_the_title_does_not_say_in_claude(self, setup_page: str) -> None:
        title = setup_page.splitlines()[0]
        assert title.startswith("# ")
        assert "in Claude" not in title

    @pytest.mark.parametrize("agent", TESTED_AGENTS)
    def test_where_you_are_running_names_the_agent(self, setup_page: str, agent: str) -> None:
        assert agent in _section(setup_page, WHERE_SECTION)

    def test_a_sandbox_refusal_is_not_a_failed_step(self, setup_page: str) -> None:
        rules = " ".join(_section(setup_page, "## Rules you keep").split())
        assert SANDBOX_RULE in rules
        assert "Never get round a refusal by installing somewhere else" in rules

    def test_readme_and_quick_start_name_the_tested_agents(self, quick_start: str) -> None:
        for page in (_section(_read("README.md"), "## Install"), quick_start):
            for agent in TESTED_AGENTS:
                assert agent in page
        assert "[the setup page](setup.md)" in quick_start

    def test_check_the_host_before_installing(self, setup_page: str) -> None:
        assert setup_page.index(WHERE_SECTION) < setup_page.index("## Consent")
        assert "cloud environment" in _section(setup_page, WHERE_SECTION)
        assert "approval is unavailable or refused, stop" in " ".join(setup_page.split())

    @pytest.mark.parametrize("program", ["uv", "s0ma"])
    def test_windows_paths_match_the_shell(self, setup_page: str, program: str) -> None:
        lines = _fenced_lines(setup_page)
        assert rf'PowerShell:    & "$env:USERPROFILE\.local\bin\{program}.exe" --version' in lines
        assert rf'cmd.exe:       "%USERPROFILE%\.local\bin\{program}.exe" --version' in lines
        assert "In WSL, follow the Linux instructions" in setup_page

    def test_demo_checks_the_name_before_step_zero(self, setup_page: str) -> None:
        demo = _section(setup_page, "## 1) The support-agent demo")
        assert demo.index("Check whether `support-agent` exists") < demo.index("--step 0")
        assert "support-agent-2" in demo
        assert "s0ma new project <name> --sample --step 0 --format json" in demo
        assert "`studi0 serving`" in demo
        assert "second address" in demo

    def test_demo_resumes_only_a_s0ma_project(self, setup_page: str) -> None:
        demo = " ".join(_section(setup_page, "## 1) The support-agent demo").split())
        test = "only if that file has a `[tool.s0ma]` table"
        assert test in demo
        assert "read its `pyproject.toml` before you run any `s0ma` command on it" in demo
        assert demo.index(test) < demo.index("--step 0")
        assert "Any other folder of that name is unrelated" in demo

    def test_studi0_fallback_names_what_the_session_cannot_do(self, setup_page: str) -> None:
        demo = " ".join(_section(setup_page, "## 1) The support-agent demo").split())
        assert "cannot bind a local port" in demo
        assert "cannot give the person a link that works" in demo
        assert "keep studi0 running, bind a local port" not in demo

    def test_a_new_folder_goes_beside_an_existing_project(self, setup_page: str) -> None:
        rules = " ".join(_section(setup_page, "## Rules you keep").split())
        assert "holds `.git` or a `pyproject.toml`" in rules
        assert "The highest folder that holds one is the project" in rules
        assert "home folder never counts as a project" in rules
        assert "If you are not inside a project, use this folder as the parent" in rules
        assert "by listing folders, not by running `git`" in rules
        assert "put it beside that project, in the project's parent folder" in rules
        assert "ask the person where to put the new folder" not in rules

    def test_optional_server_is_verified_without_a_codex_recipe(self, setup_page: str) -> None:
        section = _section(setup_page, "## From here")
        assert "`project_status`" in section
        assert "stdio" in section
        assert "codex mcp add" not in setup_page


class TestNoKeyIsMentioned:
    @pytest.mark.parametrize("relative", [QUICK_START, SETUP])
    def test_the_page_never_says_license_or_key(self, relative: str) -> None:
        found = KEY_WORDS.findall(_read(relative))
        assert not found, f"{relative}: {found}"


class TestBothPagesAreDocuments:
    @pytest.mark.parametrize("relative", [QUICK_START, SETUP])
    def test_the_page_is_catalogued_and_classified(self, relative: str) -> None:
        catalog = json.loads(_read("docs/s0ma_src/catalog.json"))
        owners = [row["id"] for row in catalog["documents"] if row["canonical_source"] == relative]
        assert len(owners) == 1, owners
        ledger = json.loads(_read("docs/s0ma_src/doc-classification.json"))
        rows = [row for row in ledger["entries"] if row["path"] == relative]
        assert len(rows) == 1, rows
        assert rows[0]["disposition"] == "living-authored"
