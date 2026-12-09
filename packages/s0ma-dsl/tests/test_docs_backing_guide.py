"""The backing guide's worked example is run, not quoted.

``docs/guides/backing-a-contract-line.md`` backs the ``forbids`` line of the
service scaffold's ``price_of`` nerve with a check, and shows what the
contract verifier reports before and after, and what a breach raises. This
suite lifts every listing off the page, applies it to a fresh scaffold, and
compares what runs with what the page prints:

* the scaffold's ``forbids`` line is the one the page quotes;
* before the change, the verifier's ``prohibitions`` block and its rendered
  line are the ones the page shows;
* with the page's ``requires:`` line and nerve body in place, the check
  passes in release mode, the build succeeds, and the block and the line
  move to what the page shows;
* a call with quantity 0 ends in the body's own ``ValueError``, because a
  check does not run when the function raises;
* with the guard's two lines deleted, the same call raises the
  ``ContractViolationError`` the page prints.

The page then watches a prohibition with a ganglion, and a second test
runs that too:

* the page's ``stock_domain`` module, saved into a fresh scaffold, checks
  with no errors and prints the watcher count line the page shows;
* the build wires ``reserve`` to its watcher;
* an allowed call returns and prints what the page shows;
* with the page's tidy-up in the body, the generator's baseline sees the
  other SKU go, and the watched breach raises the error the page prints;
* with ``S0MA_DISPATCH_GANGLIA=0`` no ganglion is called, and the call
  returns what the page shows.

Each step runs in a subprocess, because importing a build registers its
components and its checks in process-global registries.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import textwrap
from functools import cache
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
GUIDE = REPO_ROOT / "docs" / "guides" / "backing-a-contract-line.md"

pytestmark = pytest.mark.skipif(
    not GUIDE.is_file(), reason="not a git checkout (wheel-install context)"
)

MODULE = Path("src") / "catalog" / "catalog_domain.s0ma"
SCAFFOLD_REQUIRES = "    requires: [dataclasses:dataclass]\n"
BODY_START = "    ---\n    def price_of("
GUARD = '        if quantity < 1:\n            raise ValueError("quantity must be at least 1")\n'

_FENCE = re.compile(r"```(?P<lang>\w+)\n(?P<body>.*?)```", re.DOTALL)


@cache
def _blocks() -> tuple[tuple[str, str], ...]:
    text = GUIDE.read_text(encoding="utf-8")
    return tuple((m.group("lang"), m.group("body")) for m in _FENCE.finditer(text))


def _listing(language: str, marker: str) -> str:
    """The guide's one fenced block in *language* whose text holds *marker*."""
    found = [body for lang, body in _blocks() if lang == language and marker in body]
    assert len(found) == 1, (
        f"expected one {language} listing holding {marker!r}, found {len(found)}"
    )
    return found[0]


def _prohibitions_line(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("Prohibitions:")]
    assert len(lines) == 1, text
    return lines[0]


def _env(**extra: str) -> dict[str, str]:
    env = dict(os.environ)
    env.pop("S0MA_VERIFY_CONTRACTS", None)
    env.pop("S0MA_DISPATCH_GANGLIA", None)
    env.update(extra)
    return env


def _run(
    args: list[str], cwd: Path, **extra: str,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=_env(**extra),
    )


def _s0ma(project: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return _run([sys.executable, "-m", "s0ma_dsl", *args], project)


def _python(
    project: Path, script: str, **extra: str,
) -> subprocess.CompletedProcess[str]:
    return _run([sys.executable, script], project, **extra)


def _last_line(text: str) -> str:
    return text.strip().splitlines()[-1]


def _assert_count(project: Path, marker: str) -> None:
    """``count.py`` prints the block and the line of the page's output block."""
    shown = _listing("text", marker)
    done = _python(project, "count.py")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[0] == shown.splitlines()[0]
    assert _prohibitions_line(done.stdout) == _prohibitions_line(shown)


def test_the_worked_example_runs_as_the_guide_shows(tmp_path: Path) -> None:
    made = _s0ma(tmp_path, "new", "project", "shop", "--template", "service", "--quiet")
    project = tmp_path / "shop"
    assert made.returncode == 0, made.stdout + made.stderr
    source = project / MODULE
    text = source.read_text(encoding="utf-8")

    # The line the page backs is the one the scaffold writes.
    quoted = _listing("text", "forbids:").strip()
    number, _, line = quoted.partition(":")
    assert text.splitlines()[int(number) - 1] == line

    (project / "count.py").write_text(_listing("python", "verify_contracts"), encoding="utf-8")
    (project / "call.py").write_text(_listing("python", "price_of(widget, 0)"), encoding="utf-8")

    # Before: nothing backs either prohibition.
    _assert_count(project, "'backed': 0")

    # Apply the page's two listings: the header's requires line, and the
    # nerve body from its divider to the end of the file.
    assert text.count(SCAFFOLD_REQUIRES) == 1
    text = text.replace(SCAFFOLD_REQUIRES, _listing("s0ma", "s0ma.verifiers.contracts:prohibition"))
    start = text.index(BODY_START)
    body = _listing("s0ma", "@prohibition(")
    assert body.count(GUARD) == 1
    text = text[:start] + body
    source.write_text(text, encoding="utf-8")

    checked = _s0ma(project, "check", "--mode", "release")
    assert checked.returncode == 0, checked.stdout + checked.stderr
    built = _s0ma(project, "build")
    assert built.returncode == 0, built.stdout + built.stderr

    # After: one of the two is backed.
    _assert_count(project, "'backed': 1")

    # The project's own tests still pass.
    tested = _s0ma(project, "test")
    assert tested.returncode == 0, tested.stdout + tested.stderr

    # The guard raises first, so the check does not run.
    guarded = _python(project, "call.py")
    assert guarded.returncode != 0
    assert guarded.stdout.splitlines() == ["750"]
    assert _last_line(guarded.stderr) == _listing("text", "ValueError:").strip()

    # Without the guard, the check catches the breach.
    source.write_text(text.replace(GUARD, ""), encoding="utf-8")
    rebuilt = _s0ma(project, "build")
    assert rebuilt.returncode == 0, rebuilt.stdout + rebuilt.stderr
    breached = _python(project, "call.py")
    assert breached.returncode != 0
    assert breached.stdout.splitlines() == ["750"]
    assert _last_line(breached.stderr) == _listing(
        "text", "Prohibition breached for price_of"
    ).strip()


STOCK_MODULE = Path("src") / "stock" / "stock_domain.s0ma"
TIDY_UP = (
    "        for empty in [key for key, count in stock.items() if count == 0]:\n"
    "            del stock[empty]\n"
)


def _shown(marker: str) -> list[str]:
    """The lines of the page's one ``text`` block holding *marker*, dedented."""
    return textwrap.dedent(_listing("text", marker)).strip().splitlines()


def test_the_watched_prohibition_runs_as_the_guide_shows(tmp_path: Path) -> None:
    made = _s0ma(tmp_path, "new", "project", "shop", "--template", "service", "--quiet")
    project = tmp_path / "shop"
    assert made.returncode == 0, made.stdout + made.stderr

    # The page's module, saved where the page says.
    module = _listing("s0ma", "ganglion guard_other_skus")
    assert "    watches: [reserve]\n" in module
    assert "    scope: FUNCTION_BOUNDARY\n" in module
    source = project / STOCK_MODULE
    source.parent.mkdir(parents=True)
    source.write_text(module, encoding="utf-8")
    (project / "reserve.py").write_text(
        _listing("python", "stock_domain.reserve("), encoding="utf-8"
    )

    # The check passes and ends with the count line the page shows.
    checked = _s0ma(project, "check")
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert "No errors." in checked.stdout
    count = _listing("text", "Ganglion watchers:").strip()
    assert _last_line(checked.stdout) == count

    built = _s0ma(project, "build")
    assert built.returncode == 0, built.stdout + built.stderr
    emitted = (project / "build" / "stock_domain.py").read_text(encoding="utf-8")
    assert "@observed_by(" in emitted
    assert "watching=(\"stock_domain:guard_other_skus\",)" in emitted

    # An allowed call returns as written.
    allowed = _python(project, "reserve.py")
    assert allowed.returncode == 0, allowed.stderr
    assert allowed.stdout.splitlines() == _shown("'W2': 0}")

    # The page's tidy-up: its listing is the scaffold's lines with two more.
    edited = _listing("s0ma", "del stock[empty]")
    assert edited.count(TIDY_UP) == 1
    original = edited.replace(TIDY_UP, "")
    text = source.read_text(encoding="utf-8")
    assert text.count(original) == 1
    source.write_text(text.replace(original, edited), encoding="utf-8")
    rebuilt = _s0ma(project, "build")
    assert rebuilt.returncode == 0, rebuilt.stdout + rebuilt.stderr

    # The baseline sees the other SKU go, and the watched breach fails the call.
    breached = _python(project, "reserve.py")
    assert breached.returncode != 0
    assert breached.stdout == ""
    assert _last_line(breached.stderr) == _listing(
        "text", "Prohibition breached for reserve"
    ).strip()

    # With dispatch off, the edited part runs bare.
    bare = _python(project, "reserve.py", S0MA_DISPATCH_GANGLIA="0")
    assert bare.returncode == 0, bare.stderr
    assert bare.stdout.splitlines() == _shown("{'W1': 3}\n")
