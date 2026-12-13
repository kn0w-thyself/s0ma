"""The owner's ruling of 2026-11-30, held for every surface it cleared.

The ruling, in the owner's words: "we aren't doing anything with license keys
at the moment. It's OK to maintain them in the infrastructure, but no part of
the UI, interface, or our internal processes should concern them at all."
PRD v1.22 records it as a note at the head of section 7.5.

So the line runs between two kinds of thing. The infrastructure stays and keeps
working: the launcher's keyed install, update, pin and ``activate`` code,
``scripts/install.sh``, the feedback function's token exchange, the release
workflow's mirror and verify-served jobs, and the tests of each. Those are held
by their own suites and are not read here. What a person or an agent meets is
the other half, and this suite holds it: every page, setting, skill, help text
and message the ruling cleared says nothing about a key, an activation, a
subscription, an entitlement, the keyed installer, enrolment, or access to new
versions.

Read the way the reader meets it:

* **files**, read whole: the Claude Desktop extension's manifest, the plugin's
  README, manifest and every skill, the documentation pages that used to
  explain a key, the front door pages, ``SECURITY.md`` and the release runbook;
* **generated text**, produced here the way its reader gets it: the
  marketplace README and privacy page that
  ``scripts/export_claude_marketplace.py`` writes into the public catalog, and
  ``s0ma feedback --help``;
* **the keyed installer's page is gone**, and no authored page links to it.

The launcher's keyless output (``status``, ``status --json``, the session-start
lines, ``--help``) is held where it is made, by
``integrations/launcher/tests/test_keyless.py`` and ``test_status.py``.

Three records are not surfaces and are deliberately not read: the PRD (it
describes the infrastructure, and says so), the frozen feedback contract and
ADR-004 (records of decisions, changed only by a re-freeze), and the released
history in ``CHANGELOG.md`` (its ``[Unreleased]`` block, the next release's
notes, is read).

One name is allowed: ``account.kn0wthyself.ai``. A network or privacy page
must still say which host the code can reach. Since feedback contract r7 an
approved feedback report goes there, with a token that needs no key to get;
the launcher's hosted channel at the same host is named in one neutral
sentence about a channel this release does not offer, without a word about
what would turn it on.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from s0ma_dsl.cli.main import S0maCLI

if TYPE_CHECKING:
    from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[3]

#: What the ruling cleared, as words a reader would meet. Each pattern is a
#: phrase, not a bare ``key``: a JSON key (the ``on`` skill takes one out of
#: ``preferences.json``), a dictionary keyed by name, a diagnostic about a
#: mock's key set and an ``Idempotency-Key`` header are not what the ruling is
#: about.
FORBIDDEN: dict[str, re.Pattern[str]] = {
    "a license key": re.compile(r"licen[cs]e[ _-]?keys?", re.IGNORECASE),
    "the key variable": re.compile(r"S0MA_LICENSE_KEY"),
    "a key, by article": re.compile(
        r"\b(?:your|a|no|with a|without a) key\b(?! set\b)", re.IGNORECASE
    ),
    "the key, as a credential": re.compile(
        r"\bthe key (?:was|is|travels|goes|you)\b", re.IGNORECASE
    ),
    "activate": re.compile(r"s0ma-launch activate|`activate`"),
    "a subscription": re.compile(r"\bsubscri(?:ption|ber)s?\b", re.IGNORECASE),
    "an entitlement": re.compile(r"\bentitle(?:d|ment|ments)?\b", re.IGNORECASE),
    "access to new versions": re.compile(r"access to new versions", re.IGNORECASE),
    "the keyed installer": re.compile(
        r"\bkeyed (?:install|installer|route|channel|beta)\b", re.IGNORECASE
    ),
    "enrolment": re.compile(r"\benrol(?:l|ls|led|ling|ment)\b", re.IGNORECASE),
    "feedback access": re.compile(r"feedback access", re.IGNORECASE),
}

#: Every file the ruling cleared, relative to the repository root, with why a
#: reader meets it.
SURFACE_FILES: dict[str, str] = {
    "integrations/claude/desktop/manifest.json": (
        "what Claude Desktop shows before install, and its settings"
    ),
    "integrations/claude/plugin/README.md": "the plugin's own page",
    "integrations/claude/plugin/.claude-plugin/plugin.json": "the plugin's manifest",
    "docs/guides/claude-integration.md": "the Claude guide",
    "docs/troubleshooting.md": "troubleshooting",
    "docs/uninstall.md": "removing s0ma",
    "docs/trust-model.md": "what s0ma trusts and every connection it can make",
    "docs/guides/studi0-feedback.md": "feedback from studi0",
    "docs/walkthrough.md": "the MCP walkthrough",
    "docs/getting-started.md": "the front door",
    "docs/quick-start.md": "the quick start",
    "docs/setup.md": "what a coding agent reads to set s0ma up",
    "docs/README.md": "the documentation index",
    "docs/reference/cli.md": "the generated CLI reference",
    "docs/reference/surfaces-index.md": "the generated surfaces index",
    "SECURITY.md": "the security policy",
    "docs/RELEASING.md": "the release runbook, an internal process",
}

SKILLS_DIR = "integrations/claude/plugin/skills"

#: The keyed installer's page, removed with the ruling.
REMOVED_PAGE = "docs/hosting-getting-started.md"


def _hits(text: str) -> list[str]:
    """Each forbidden phrase *text* contains, with the words around it."""
    found = []
    for name, pattern in FORBIDDEN.items():
        for match in pattern.finditer(text):
            start = max(match.start() - 40, 0)
            context = text[start : match.end() + 40].replace("\n", " ")
            found.append(f"{name}: ...{context}...")
    return found


def _skill_files() -> list[str]:
    skills = sorted(
        str(path.relative_to(REPO_ROOT)) for path in (REPO_ROOT / SKILLS_DIR).glob("*/SKILL.md")
    )
    assert skills, f"no skills found under {SKILLS_DIR}"
    return skills


@pytest.mark.parametrize("relative", [*SURFACE_FILES, *_skill_files()])
def test_a_cleared_file_names_no_key(relative: str) -> None:
    path = REPO_ROOT / relative
    assert path.is_file(), f"{relative} is listed as a surface and does not exist"
    hits = _hits(path.read_text(encoding="utf-8"))
    assert not hits, (
        f"{relative} speaks about license keys, which the owner's ruling of "
        "2026-11-30 (PRD v1.22, section 7.5) keeps off every surface:\n  " + "\n  ".join(hits)
    )


def _export_module() -> ModuleType:
    script = REPO_ROOT / "scripts" / "export_claude_marketplace.py"
    name = "s0ma_export_for_key_ruling"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Its dataclasses look themselves up by module name while being defined.
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("name", ["README_MD", "PRIVACY_MD"])
def test_the_public_catalog_pages_name_no_key(name: str) -> None:
    text = getattr(_export_module(), name)
    hits = _hits(text)
    assert not hits, f"the marketplace's {name} names a license key:\n  " + "\n  ".join(hits)


def test_the_unreleased_changelog_names_no_key() -> None:
    """What will become the next release's notes is a surface too.

    Released history is a record and is not read; the ``[Unreleased]`` block
    is what a person will read as the next release's notes.
    """
    text = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    start = text.index("## [Unreleased]")
    end = text.find("\n## [", start + 1)
    hits = _hits(text[start : end if end != -1 else len(text)])
    assert not hits, "the [Unreleased] block of CHANGELOG.md names a key:\n  " + "\n  ".join(hits)


def test_feedback_help_names_no_key(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        S0maCLI().run(["feedback", "--help"])
    captured = capsys.readouterr()
    hits = _hits(captured.out + captured.err)
    assert not hits, "`s0ma feedback --help` names a key:\n  " + "\n  ".join(hits)


def test_the_keyed_installer_page_is_gone_and_unlinked() -> None:
    assert not (REPO_ROOT / REMOVED_PAGE).exists(), f"{REMOVED_PAGE} is back"
    name = Path(REMOVED_PAGE).name
    linking = []
    for path in sorted((REPO_ROOT / "docs").rglob("*.md")):
        relative = path.relative_to(REPO_ROOT).as_posix()
        if relative.startswith(("docs/_generated/", "docs/_built/")):
            continue
        if name in path.read_text(encoding="utf-8"):
            linking.append(relative)
    assert not linking, f"pages still link to {REMOVED_PAGE}: {linking}"


def test_a_planted_phrase_is_caught() -> None:
    """The battery is live: each pattern finds the sentence it exists for."""
    planted = {
        "a license key": "Paste your license key here.",
        "the key variable": "Set S0MA_LICENSE_KEY first.",
        "a key, by article": "If you have a key, save it.",
        "the key, as a credential": "The key was refused the last time.",
        "activate": "Run `s0ma-launch activate` in a terminal.",
        "a subscription": "Your subscription is at the account site.",
        "an entitlement": "The account is not entitled.",
        "access to new versions": "This account's access to new versions has ended.",
        "the keyed installer": "Re-run the keyed installer.",
        "enrolment": "Run `s0ma feedback enroll` first.",
        "feedback access": "It needs feedback access.",
    }
    assert set(planted) == set(FORBIDDEN)
    for name, sentence in planted.items():
        assert FORBIDDEN[name].search(sentence), name
