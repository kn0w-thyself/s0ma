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
  ``s0ma walkthrough`` and leaves the question and the demo to it, says how to
  update a s0ma too old to have that command, and carries no plugin install
  command: the plugin is optional, and the Claude guide is where its commands
  live;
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

#: The install command the setup file runs, and the one that updates a s0ma
#: uv had already installed.
INSTALL_COMMAND = "uv tool install s0ma-lang"
UPGRADE_COMMAND = "uv tool upgrade s0ma-lang"

#: The setup file's Step 3 and the command it runs there.
STEP_3_SECTION = "## Step 3: Walk them through s0ma"
WALKTHROUGH_COMMAND = "s0ma walkthrough"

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

    @pytest.mark.parametrize("command", PLUGIN_COMMANDS)
    def test_the_setup_file_carries_no_plugin_install_command(
        self, setup_page: str, command: str
    ) -> None:
        assert command not in setup_page


class TestTheDemoSaysWhatItIs:
    def test_the_words_are_the_samples_and_not_the_pages(self, setup_page: str) -> None:
        from s0ma_dsl.cli.templates import FIRST_RUN_SAMPLE, get_archetype

        about = get_archetype(FIRST_RUN_SAMPLE).about
        assert about, "the first-run sample does not say what it is"
        assert about not in " ".join(setup_page.split())


class TestTheDemoRunsTheWalkthrough:
    """Step 3 prints the walkthrough, which ships inside s0ma.

    The walkthrough asks the question and holds the demo, so the setup file
    keeps no copy of either. ``uv tool install`` leaves a s0ma that is already
    installed as it is, so one from before 0.26.1 has no such command, and the
    setup file says how to update it.
    """

    def test_step_3_runs_the_walkthrough_and_asks_nothing_itself(self, setup_page: str) -> None:
        step3 = _section(setup_page, STEP_3_SECTION)
        assert _fenced_lines(step3)[0] == WALKTHROUGH_COMMAND
        assert "?" not in step3, step3
        assert not [line for line in step3.splitlines() if line.startswith(">")]

    def test_the_setup_file_has_no_demo_steps_of_its_own(self, setup_page: str) -> None:
        assert "new project --sample" not in setup_page
        assert "--step" not in setup_page

    def test_an_older_s0ma_is_updated_once_the_person_agrees(self, setup_page: str) -> None:
        rows = _section(setup_page, "## If something goes wrong").splitlines()
        row = next(line for line in rows if line.startswith(f"| `{WALKTHROUGH_COMMAND}` "))
        assert row.index("Ask the person") < row.index(f"`{UPGRADE_COMMAND}`")

    def test_it_says_what_each_answer_leads_to(self, setup_page: str) -> None:
        step3 = _section(setup_page, STEP_3_SECTION)
        text = " ".join(step3.split())
        for answer, heading in ANSWERS:
            assert answer in text, answer
            if heading is not None:
                assert heading in setup_page.splitlines(), heading

    def test_the_example_makes_no_folder_here(self, setup_page: str) -> None:
        text = " ".join(_section(setup_page, STEP_3_SECTION).split())
        assert f"The walkthrough opens its example with `{EXAMPLE_COMMAND}`." in text
        assert "you still make none." in text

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
