"""``s0ma walkthrough``: the page an AI model follows to walk a person through s0ma.

The page ships inside the package, at ``s0ma_dsl/_walkthrough/walkthrough.md``,
so the walk always matches the s0ma that prints it. The plugin's start skill
and the setup file both run the command rather than keep a copy of the walk.

The command needs no project. It runs here from a folder that is not a s0ma
project, in a child process, so the bytes it writes are the bytes compared.
"""

from __future__ import annotations

import os
import subprocess
import sys
from importlib.resources import files
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

#: The packaged page, read the way the command reads it.
PAGE = files("s0ma_dsl") / "_walkthrough" / "walkthrough.md"


def _run(argv: list[str], cwd: Path) -> subprocess.CompletedProcess[bytes]:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(
        [sys.executable, "-m", "s0ma_dsl", *argv],
        cwd=cwd,
        env=env,
        capture_output=True,
        check=False,
        timeout=120,
    )


@pytest.fixture(scope="module")
def outside(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A folder with no ``pyproject.toml`` anywhere it would find."""
    folder = tmp_path_factory.mktemp("not-a-project")
    assert not (folder / "pyproject.toml").exists()
    return folder


@pytest.fixture(scope="module")
def printed(outside: Path) -> subprocess.CompletedProcess[bytes]:
    return _run(["walkthrough"], outside)


class TestTheCommand:
    def test_it_exits_0(self, printed: subprocess.CompletedProcess[bytes]) -> None:
        assert printed.returncode == 0, printed.stderr.decode("utf-8", "replace")

    def test_it_prints_the_packaged_page_byte_for_byte(
        self, printed: subprocess.CompletedProcess[bytes]
    ) -> None:
        expected = PAGE.read_bytes()
        if os.linesep != "\n":
            expected = expected.replace(b"\n", os.linesep.encode())
        assert printed.stdout == expected

    def test_it_says_nothing_about_project_discovery(
        self, printed: subprocess.CompletedProcess[bytes]
    ) -> None:
        assert printed.stderr == b""
        assert b"project discovery" not in printed.stdout

    def test_it_is_listed_in_help(self, outside: Path) -> None:
        shown = _run(["--help"], outside)
        assert shown.returncode == 0
        assert b"walkthrough" in shown.stdout


class TestThePage:
    def test_it_is_ascii(self) -> None:
        """A Windows console cannot fail to print it."""
        PAGE.read_bytes().decode("ascii")

    def test_it_starts_with_its_title(self) -> None:
        assert PAGE.read_text(encoding="utf-8").startswith("# The s0ma walkthrough\n")

    def test_it_names_the_command_that_prints_it(self) -> None:
        assert "`s0ma walkthrough` prints it." in PAGE.read_text(encoding="utf-8")


def _part(page: str, heading: str) -> str:
    """The page from ``heading`` up to the next heading of the same level."""
    start = page.index(heading + "\n")
    end = page.find("\n## ", start + 1)
    return page[start:] if end == -1 else page[start:end]


@pytest.fixture(scope="module")
def page() -> str:
    """The page as one line, so a sentence is found whatever its wrapping."""
    return " ".join(PAGE.read_text(encoding="utf-8").split())


@pytest.fixture(scope="module")
def demo() -> str:
    return " ".join(_part(PAGE.read_text(encoding="utf-8"), "## Part 2: The demo").split())


class TestTheDemoLooksBeforeItWrites:
    """The sample's first command writes into a folder of the sample's name.

    It does so even when that folder is someone's unrelated work, so the page
    has the model look first, as the setup file's own demo steps do.
    """

    def test_it_reads_the_folder_before_any_s0ma_command(self, demo: str) -> None:
        look = "read its `pyproject.toml` before you run any `s0ma` command on it"
        assert look in demo
        assert demo.index(look) < demo.index("--step 0")

    def test_only_a_s0ma_project_can_be_picked_up(self, demo: str) -> None:
        assert "**It has a `[tool.s0ma]` table.**" in demo
        assert "**Anything else.** The folder is unrelated. Leave it alone" in demo

    def test_a_fresh_one_takes_a_free_name(self, demo: str) -> None:
        assert "the first free name: the example's name with `-2` after it" in demo
        assert "s0ma new project <name> --sample --step 0 --format json" in demo
        assert "s0ma new project --sample --step 0 --format json" in demo

    def test_the_orientation_says_where_the_name_comes_from(self, page: str) -> None:
        from s0ma_dsl.cli.templates import FIRST_RUN_SAMPLE, get_archetype

        assert "Its first word, before the comma, is the example's name." in page
        name = get_archetype(FIRST_RUN_SAMPLE).default_project_name
        assert "," not in name and " " not in name


class TestStudi0WhereTheSessionCannotShowIt:
    def test_the_person_can_run_it_in_a_terminal(self, page: str) -> None:
        assert "cannot bind a local port" in page
        assert "cannot give the person a link that works" in page
        assert "They stop it with Ctrl+C in that terminal." in page

    def test_the_address_is_read_from_its_own_line(self, page: str) -> None:
        assert "Read the address from the line that starts `studi0 serving`." in page
        assert "try the second address studi0 prints" in page
        assert "Read the address from the first line it prints" not in page
