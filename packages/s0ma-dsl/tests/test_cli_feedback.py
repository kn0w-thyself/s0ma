"""FB-M7: the ``s0ma feedback`` command family (plan §5.9/§5.12, contract §12).

No test here touches a network. The three client calls — ``submit``,
``list_reports``, ``delete_report`` — and the token mint are replaced on
the engine module itself, so what is exercised is the CLI's own behaviour:
what it asks, what it shows, what it writes to ``~/.s0ma``, and which exit
code it returns.

The rules held here as executable facts:

* nothing is sent without the verbatim ``Send exactly this feedback data?``
  answer, and no flag skips it — a non-TTY invocation is refused, never
  submitted silently;
* the reader reviews the whole report before that answer: the card renders
  every field the report carries — including one s0ma has never heard of —
  because what is hashed and what is read may never drift apart (F-1);
* the fast path costs one answer, the one that sends: ``-m`` asks no field
  question at all, and the slim compose is one line, two menus that take a
  bare Enter, and one question offering the rest (F-1); no surface asks the
  contact question any more (S11);
* a draft exists *before* the send is attempted, so a network failure leaves
  a resumable report, and the resume submits under the SAME idempotency key;
* the plan §5.9 exit codes: 0 sent · 2 declined · 3 failed · 4 auth · 5 the
  report or the invocation cannot be used;
* A-3 plurality: bare ``delete`` deletes nothing, ``delete --all`` asks first
  and stops gracefully when the service rate-limits it;
* contract §12/A-2 and S13 voice: nothing a reader sees says "payload",
  "anonymous", license, key, account or entitlement.

Every test runs against an isolated HOME (``isolated_home`` is autouse), so
no test can read or write the developer's real ``~/.s0ma``.
"""

from __future__ import annotations

import json
import re
import sys
from typing import TYPE_CHECKING, Any

import pytest

from s0ma_dsl.cli import feedback_commands as fb
from s0ma_dsl.cli.main import S0maCLI
from s0ma_dsl.feedback import client as feedback_client
from s0ma_dsl.feedback import tokens as feedback_tokens
from s0ma_dsl.feedback.client import (
    FeedbackReceipt,
    FeedbackReportRow,
    FeedbackResult,
)
from s0ma_dsl.feedback.drafts import list_drafts, load_draft, read_receipts
from s0ma_dsl.feedback.model import (
    CATEGORIES,
    ENVELOPE_FIELDS,
    IMPACTS,
    FeedbackEnvelope,
    FeedbackPrivacy,
    payload_sha256,
)
from s0ma_dsl.feedback.redact import COUNT_KEYS
from s0ma_dsl.feedback.tokens import StoredToken

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

NOW = 1_787_850_000_000

#: A summary that cannot collide with the redactor's machine-derived rules
#: (rule 7 removes the local user name, rule 8 the local host name).
SUMMARY = "The check step stops halfway through and says nothing about why"


@pytest.fixture(autouse=True)
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point HOME (and ``%USERPROFILE%``) at a throwaway directory."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("S0MA_FEEDBACK_TOKEN", raising=False)
    monkeypatch.delenv("S0MA_CP_HOST", raising=False)
    return home


@pytest.fixture
def cli() -> S0maCLI:
    return S0maCLI()


# ---------------------------------------------------------------------------
# A terminal, scripted
# ---------------------------------------------------------------------------


class _FakeTTY:
    """Stands in for ``sys.stdin`` when a test needs to look interactive."""

    def isatty(self) -> bool:
        return True


def terminal(monkeypatch: pytest.MonkeyPatch, answers: Sequence[str]) -> list[str]:
    """Make the process look interactive and script every answer.

    Prompts are echoed to stdout exactly as :func:`input` echoes them, so a
    test can assert on the questions it was asked. The returned list records
    every prompt in order, so a test can also assert on the ones it was NOT
    asked — which is the whole of the F-1 fast path. Running out of answers
    raises ``EOFError``, which is what a closed terminal does.
    """
    pending = list(answers)
    asked: list[str] = []

    def fake_input(prompt: str = "") -> str:
        sys.stdout.write(prompt)
        asked.append(prompt)
        if not pending:
            raise EOFError
        return pending.pop(0)

    monkeypatch.setattr("builtins.input", fake_input)
    monkeypatch.setattr(sys, "stdin", _FakeTTY())
    return asked


#: The compose answers for one complete, minimal report: the one line a
#: report cannot do without, the two menus, and "no" to the question that
#: offers the longer half of the form.
COMPOSE_MINIMAL = (
    SUMMARY,  # summary
    "1",  # category: bug
    "2",  # impact: degraded
    "",  # no, do not add more detail
)


def run(cli: S0maCLI, argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    """Run one command; return its exit code and everything it printed."""
    code = cli.run(argv)
    captured = capsys.readouterr()
    return code, captured.out + captured.err


# ---------------------------------------------------------------------------
# A fake service
# ---------------------------------------------------------------------------


class _Service:
    """Records what the CLI asked the engine to do, and answers as told."""

    def __init__(self) -> None:
        self.submits: list[dict[str, Any]] = []
        self.deletes: list[str] = []
        self.lists = 0
        self.submit_results: list[FeedbackResult] = []
        self.delete_results: list[FeedbackResult] = []
        self.list_result: FeedbackResult = FeedbackResult(ok=True, reports=())

    def submit(self, envelope: FeedbackEnvelope, **kwargs: Any) -> FeedbackResult:
        self.submits.append({"envelope": envelope, **kwargs})
        if self.submit_results:
            return self.submit_results.pop(0)
        return receipt_for(envelope)

    def list_reports(self, **kwargs: Any) -> FeedbackResult:
        del kwargs
        self.lists += 1
        return self.list_result

    def delete_report(self, feedback_id: str, **kwargs: Any) -> FeedbackResult:
        del kwargs
        self.deletes.append(feedback_id)
        if self.delete_results:
            return self.delete_results.pop(0)
        return FeedbackResult(ok=True, feedback_id=feedback_id)


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> _Service:
    """Replace the three network calls on the engine module itself."""
    fake = _Service()
    monkeypatch.setattr(feedback_client, "submit", fake.submit)
    monkeypatch.setattr(feedback_client, "list_reports", fake.list_reports)
    monkeypatch.setattr(feedback_client, "delete_report", fake.delete_report)
    return fake


def receipt_for(envelope: FeedbackEnvelope, *, feedback_id: str = "fb_0001") -> FeedbackResult:
    """A success carrying the hash of exactly what was submitted."""
    receipt = FeedbackReceipt(
        feedback_id=feedback_id,
        received_ts=NOW,
        payload_sha256=envelope.payload_sha256(),
    )
    return FeedbackResult(ok=True, receipt=receipt, feedback_id=feedback_id)


def failure(code: str, **fields: Any) -> FeedbackResult:
    """A failure shaped like the engine's own, with its message + remediation."""
    return FeedbackResult(
        ok=False,
        code=code,
        message=f"The s0ma feedback service could not do this ({code}).",
        remediation=fields.pop("remediation", "Try again in a few minutes."),
        **fields,
    )


# ---------------------------------------------------------------------------
# A report with every field filled in
# ---------------------------------------------------------------------------

#: Every context key contract §5 allows, including the two sub-objects, the
#: list, and a distribution that is not installed. Hand-written rather than
#: collected, so the card is tested against the whole allow-list and not
#: against whatever this developer's machine happens to have.
FULL_CONTEXT: dict[str, Any] = {
    "s0ma_version": "0.18.0",
    "s0ma_core": "0.18.0",
    "s0ma_dsl": "0.18.0",
    "s0ma_mcp": None,
    "s0ma_studi0": "0.18.0",
    "client": {"name": "claude-code", "version": "9.9.9"},
    "surface": {"kind": "tool", "name": "check"},
    "mcp_protocol_version": "2026-03-26",
    "python": "3.13",
    "os": "macos",
    "architecture": "arm64",
    "diagnostic_codes": ["S0MA-E101", "S0MA-E207"],
    "outcome": "failure",
    "duration_bucket": "5-30s",
    "cohort": "beta",
    "pseudonym": "0123456789abcdef0123456789abcdef",
}


def full_envelope() -> FeedbackEnvelope:
    """One report with every envelope field populated."""
    return FeedbackEnvelope(
        category="bug",
        impact="blocked",
        summary=SUMMARY,
        expected="The check step finishes and tells me what it did",
        actual="The check step stops and says nothing",
        details="Only on a fresh copy of the project",
        reproduction=("Write a small project", "Run the check step"),
        context=dict(FULL_CONTEXT),
        privacy=FeedbackPrivacy(redacted={"paths": 2, "secrets": 1}),
    )


def text_leaves(value: Any) -> list[str]:
    """Every piece of text a report carries, at any depth."""
    if isinstance(value, dict):
        return [leaf for item in value.values() for leaf in text_leaves(item)]
    if isinstance(value, (list, tuple)):
        return [leaf for item in value for leaf in text_leaves(item)]
    return [value] if isinstance(value, str) and value else []


def card_of(payload: dict[str, Any]) -> str:
    """The card for *payload*, as one block of text."""
    return "\n".join(fb.render_card(payload))


def rows(count: int) -> tuple[FeedbackReportRow, ...]:
    return tuple(
        FeedbackReportRow(
            feedback_id=f"fb_{index:04d}",
            received_ts=NOW,
            category="bug",
            impact="degraded",
            summary=f"Report number {index}",
            status="received",
        )
        for index in range(1, count + 1)
    )


# ---------------------------------------------------------------------------
# Help (T3)
# ---------------------------------------------------------------------------


def feedback_help(cli: S0maCLI, capsys: pytest.CaptureFixture[str]) -> str:
    """What ``s0ma feedback --help`` actually prints."""
    with pytest.raises(SystemExit):
        cli.run(["feedback", "--help"])
    captured = capsys.readouterr()
    return captured.out + captured.err


def test_help_says_pseudonymous_not_anonymous(
    cli: S0maCLI, capsys: pytest.CaptureFixture[str]
) -> None:
    text = feedback_help(cli, capsys)
    assert "pseudonymous, not anonymous" in text
    assert "anonymous:" in text  # the claim is qualified, never made bare


def test_help_names_the_state_directory_and_the_contract(
    cli: S0maCLI, capsys: pytest.CaptureFixture[str]
) -> None:
    text = feedback_help(cli, capsys)
    assert "~/.s0ma" in text
    assert "%USERPROFILE%" in text
    assert "docs/contracts/feedback-v1.md" in text


def test_help_lists_every_subcommand(cli: S0maCLI, capsys: pytest.CaptureFixture[str]) -> None:
    text = feedback_help(cli, capsys)
    for name in ("drafts", "submit", "list", "delete"):
        assert name in text


def test_help_never_mentions_enroll_or_a_key(
    cli: S0maCLI, capsys: pytest.CaptureFixture[str]
) -> None:
    """`enroll` is hidden infrastructure: it works, and the help lists none of it."""
    text = feedback_help(cli, capsys).lower()
    for word in ("enroll", "license", "key", "account", "subscription", "entitle"):
        assert word not in text, word


def test_enroll_still_answers_its_own_help(
    cli: S0maCLI, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stopped:
        cli.run(["feedback", "enroll", "--help"])
    assert stopped.value.code == 0
    text = capsys.readouterr().out
    assert "usage: s0ma feedback enroll" in text
    assert "--key" not in text


def test_no_yes_flag_exists(cli: S0maCLI, capsys: pytest.CaptureFixture[str]) -> None:
    """Plan §5.9: there is no way to skip the approval step."""
    assert "--yes" not in feedback_help(cli, capsys)


def test_help_offers_the_fast_path_and_names_both_defaults(
    cli: S0maCLI, capsys: pytest.CaptureFixture[str]
) -> None:
    """F-1: the one-line route is discoverable, and so is what it assumes."""
    text = feedback_help(cli, capsys)
    for usage in ("[-m MESSAGE]", "[-c CATEGORY]", "[-i IMPACT]"):
        assert usage in text
    assert f"default {fb.DEFAULT_CATEGORY}" in text
    assert f"default {fb.DEFAULT_IMPACT}" in text


def test_help_lists_the_whole_frozen_vocabulary(
    cli: S0maCLI, capsys: pytest.CaptureFixture[str]
) -> None:
    """A reader who skips the menus can still find every value there is."""
    text = feedback_help(cli, capsys)
    for value in (*CATEGORIES, *IMPACTS):
        assert value in text


# ---------------------------------------------------------------------------
# Compose — the happy path (T1)
# ---------------------------------------------------------------------------


def test_compose_sends_and_records_the_receipt(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "y"])  # send: yes
    code, output = run(cli, ["feedback"], capsys)

    assert code == fb.EXIT_SENT
    assert len(service.submits) == 1
    call = service.submits[0]
    assert call["channel"] == "cli"
    assert call["approval_method"] == "cli_tty"
    assert "contact_ok" not in call

    envelope = call["envelope"]
    assert envelope.category == "bug"
    assert envelope.impact == "degraded"
    assert envelope.summary == SUMMARY

    # The one question was asked, verbatim, and no contact question.
    assert "Send exactly this feedback data? [y/N]" in output
    assert "contact" not in output.lower()

    # The card showed the exact report that was then sent, and showed it
    # before the question: approval follows the reading, not the other way
    # round.
    card = card_of(envelope.to_payload())
    assert card in output
    assert output.index(card) < output.index("Send exactly this")

    # The receipt was shown, and appended to this machine's record.
    assert "fb_0001" in output
    assert "matches the feedback data you approved" in output
    assert "s0ma feedback delete fb_0001" in output
    entries = read_receipts()
    assert len(entries) == 1
    assert entries[0].feedback_id == "fb_0001"
    assert entries[0].category == "bug"
    assert entries[0].payload_sha256 == envelope.payload_sha256()

    # The draft it was sent from is gone.
    assert list_drafts() == ()

    # S15: the person is told where an answer can come from.
    assert fb.NO_REPLY_NOTE in output
    assert "cannot reply to a report from inside s0ma" in output
    assert "https://github.com/kn0w-thyself/s0ma/issues" in output


def test_a_message_asks_only_the_one_question_that_matters(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """F-1: ``-m`` is the whole report; one answer, the one that sends."""
    asked = terminal(monkeypatch, ["y"])  # send: yes
    code, output = run(cli, ["feedback", "-m", SUMMARY], capsys)

    assert code == fb.EXIT_SENT
    assert asked == [fb.SEND_QUESTION]

    envelope = service.submits[0]["envelope"]
    assert envelope.summary == SUMMARY
    assert envelope.category == fb.DEFAULT_CATEGORY
    assert envelope.impact == fb.DEFAULT_IMPACT

    # No field question was asked — not the summary, not the menus, not the
    # one that offers the rest.
    assert "In one line, what is your feedback?" not in output
    assert "Which of these is closest to your feedback?" not in output
    assert "How much is this affecting your work?" not in output
    assert fb.DETAIL_QUESTION not in output

    # …and the reader still read the whole report before approving it.
    assert card_of(envelope.to_payload()) in output


def test_the_long_message_flag_still_works(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(monkeypatch, ["y"])
    code, _ = run(cli, ["feedback", "--message", SUMMARY], capsys)

    assert code == fb.EXIT_SENT
    assert service.submits[0]["envelope"].summary == SUMMARY


def test_the_kind_flags_override_the_defaults(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    asked = terminal(monkeypatch, ["y"])
    code, _ = run(
        cli, ["feedback", "-m", SUMMARY, "-c", "bug", "-i", "degraded"], capsys
    )

    assert code == fb.EXIT_SENT
    assert asked == [fb.SEND_QUESTION]
    envelope = service.submits[0]["envelope"]
    assert envelope.category == "bug"
    assert envelope.impact == "degraded"


@pytest.mark.parametrize(
    ("flag", "value", "label", "vocabulary"),
    [
        ("-c", "banana", "a feedback category", CATEGORIES),
        ("-i", "sideways", "an impact level", IMPACTS),
    ],
)
def test_an_unknown_kind_is_refused_and_the_choices_are_listed(
    cli: S0maCLI,
    service: _Service,
    flag: str,
    value: str,
    label: str,
    vocabulary: tuple[str, ...],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The vocabulary is frozen, so a near miss is refused — never guessed."""
    code, output = run(cli, ["feedback", "-m", SUMMARY, flag, value], capsys)

    assert code == fb.EXIT_VALIDATION
    assert service.submits == []
    assert list_drafts() == ()
    assert f"`{value}` is not {label} s0ma recognises." in output
    assert "Nothing was sent." in output
    for allowed in vocabulary:
        assert allowed in output


def test_no_contact_question_is_asked_on_any_path(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """S11: not in compose, not on the fast path, not when a draft resumes."""
    assert not hasattr(fb, "CONTACT_QUESTION")
    assert not hasattr(fb, "CONTACT_NOTE")

    asked = terminal(monkeypatch, [*COMPOSE_MINIMAL, "n"])
    compose = run(cli, ["feedback"], capsys)[1]
    asked += terminal(monkeypatch, ["y"])
    fast = run(cli, ["feedback", "-m", SUMMARY], capsys)[1]
    draft = list_drafts()[0]
    asked += terminal(monkeypatch, ["y"])
    resumed = run(cli, ["feedback", "submit", draft.draft_id], capsys)[1]

    for output in (compose, fast, resumed):
        assert "contact" not in output.lower()
        assert "May kn0wthyself" not in output
    assert all("contact" not in prompt.lower() for prompt in asked)
    for call in service.submits:
        assert "contact_ok" not in call


def test_optional_fields_and_steps_reach_the_envelope(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(
        monkeypatch,
        [
            SUMMARY,
            "2",  # friction
            "3",  # minor
            "y",  # yes, add more detail
            "It finishes and tells me what it did",
            "It stops and says nothing",
            "Write a small project",
            "Run the check step",
            "",  # end of steps
            "It only happens on a fresh copy",
            "y",
        ],
    )
    code, output = run(cli, ["feedback"], capsys)

    assert code == fb.EXIT_SENT
    envelope = service.submits[0]["envelope"]
    assert envelope.expected == "It finishes and tells me what it did"
    assert envelope.actual == "It stops and says nothing"
    assert envelope.reproduction == ("Write a small project", "Run the check step")
    assert envelope.details == "It only happens on a fresh copy"

    # Every one of them is on the card, under a label written for a reader.
    assert "What you expected" in output
    assert "What actually happened" in output
    assert "1. Write a small project" in output
    assert "2. Run the check step" in output
    assert "More detail" in output


def test_preview_reports_what_the_redactor_removed(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(
        monkeypatch,
        [
            "It failed and printed API_KEY=hunter2 into the log",
            "1",
            "1",
            "",  # no more detail
            "y",
        ],
    )
    code, output = run(cli, ["feedback"], capsys)

    assert code == fb.EXIT_SENT
    assert "What was removed" in output
    assert "Removed before anything leaves this machine: 1 secret." in output
    assert "hunter2" not in output
    assert "hunter2" not in service.submits[0]["envelope"].summary


def test_a_report_with_nothing_to_redact_says_so(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "y"])
    _, output = run(cli, ["feedback"], capsys)
    assert "Nothing needed removing." in output


def test_the_counts_are_said_in_words_not_field_names() -> None:
    payload = full_envelope().to_payload()
    assert "Removed before anything leaves this machine: 2 file paths, 1 secret." in (
        card_of(payload)
    )


def test_a_redaction_counter_without_copy_is_still_said() -> None:
    """A new redactor rule cannot make a removal invisible while copy lags."""
    payload = full_envelope().to_payload()
    payload["privacy"]["redacted"] = {"gadgets": 3}
    assert "3 gadgets" in card_of(payload)


def test_every_redaction_type_has_plain_words() -> None:
    """A new redaction rule cannot ship without copy for its counter."""
    assert set(COUNT_KEYS) == set(fb.REDACTION_NOUNS)


def test_every_envelope_field_has_a_plain_label() -> None:
    """A new envelope field cannot ship without a label on the card.

    The card renders an unlabelled field anyway — completeness does not
    depend on this map — but it would say "s0ma did not expect this" about
    a field s0ma itself writes, which is a copy bug, caught here.
    """
    assert set(fb.FIELD_LABELS) == set(ENVELOPE_FIELDS)


def test_every_frozen_vocabulary_value_has_a_gloss_in_order() -> None:
    """Order too, not just membership: the help lists these keys verbatim."""
    assert tuple(fb.CATEGORY_HELP) == CATEGORIES
    assert tuple(fb.IMPACT_HELP) == IMPACTS
    assert fb.DEFAULT_CATEGORY in CATEGORIES
    assert fb.DEFAULT_IMPACT in IMPACTS


# ---------------------------------------------------------------------------
# The card (F-1) — completeness is the trust property
# ---------------------------------------------------------------------------


def test_the_card_shows_every_piece_of_text_the_report_carries() -> None:
    """Nothing the fingerprint covers may be invisible on the card."""
    payload = full_envelope().to_payload()
    card = card_of(payload)

    leaves = text_leaves(payload)
    assert len(leaves) > 20  # a sweep over nothing would pass
    for leaf in leaves:
        assert leaf in card, leaf

    # Every top-level field has its own labelled section.
    for key in payload:
        assert fb.FIELD_LABELS[key] in card or key == "privacy"
    assert "What was removed" in card

    # The values that are not text are said in words, never in Python's
    # spelling of them.
    assert "includes source: no" in card
    assert "includes transcript: no" in card
    assert "s0ma mcp: not recorded" in card
    assert "1. Write a small project" in card
    assert "2. Run the check step" in card
    for spelling in ("None", "True", "False"):
        assert spelling not in card


def test_the_card_shows_a_field_s0ma_did_not_expect() -> None:
    """A key from a newer s0ma renders too, rather than hiding in the hash."""
    payload = {**full_envelope().to_payload(), "extra_note": "smuggled in"}
    card = card_of(payload)

    assert "smuggled in" in card
    assert "Extra note (s0ma did not expect this)" in card


def test_the_card_ends_with_the_fingerprint_of_exactly_what_it_showed() -> None:
    payload = full_envelope().to_payload()
    fingerprint = payload_sha256(payload)

    assert fingerprint.startswith("sha256:")
    card = card_of(payload)
    assert f"fingerprint: {fingerprint[: len('sha256:') + 16]}…" in card
    assert "The whole fingerprint travels with this report" in card


def test_the_card_replaces_the_raw_report_data_in_the_preview(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """F-1: a reader approves plain words, not a wall of JSON."""
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "y"])
    _, output = run(cli, ["feedback"], capsys)

    payload = service.submits[0]["envelope"].to_payload()
    assert json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) not in output
    assert '"schema"' not in output
    assert card_of(payload) in output


def test_the_card_fingerprint_is_the_hash_the_service_receipts(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The card's short form and the receipt's full form are one hash."""
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "y"])
    _, output = run(cli, ["feedback"], capsys)

    sent = service.submits[0]["envelope"].payload_sha256()
    assert f"fingerprint: {sent[: len('sha256:') + 16]}…" in output
    assert sent in output  # the receipt prints the whole of it back


def test_the_same_card_is_shown_again_when_a_draft_is_resumed(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "n"])
    _, composed = run(cli, ["feedback"], capsys)
    draft = list_drafts()[0]
    card = card_of(draft.envelope.to_payload())
    assert card in composed

    terminal(monkeypatch, ["n"])
    code, resumed = run(cli, ["feedback", "submit", draft.draft_id], capsys)

    assert code == fb.EXIT_DECLINED
    assert card in resumed
    assert '"schema"' not in resumed


# ---------------------------------------------------------------------------
# Compose — declining, aborting, and menus
# ---------------------------------------------------------------------------


def test_declining_keeps_the_draft_and_exits_two(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "n"])
    code, output = run(cli, ["feedback"], capsys)

    assert code == fb.EXIT_DECLINED
    assert service.submits == []
    drafts = list_drafts()
    assert len(drafts) == 1
    assert drafts[0].envelope.summary == SUMMARY
    assert drafts[0].draft_id in output
    assert f"s0ma feedback submit {drafts[0].draft_id}" in output
    assert "Nothing was sent." in output


def test_silence_at_the_send_question_is_a_decline(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``[y/N]`` means no by default, and end-of-input is silence."""
    terminal(monkeypatch, [*COMPOSE_MINIMAL, ""])
    code, _ = run(cli, ["feedback"], capsys)
    assert code == fb.EXIT_DECLINED
    assert service.submits == []


def test_walking_away_mid_compose_sends_and_saves_nothing(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(monkeypatch, [SUMMARY])  # input ends at the category menu
    code, output = run(cli, ["feedback"], capsys)

    assert code == fb.EXIT_DECLINED
    assert service.submits == []
    assert list_drafts() == ()
    assert "Nothing was sent, and nothing was saved." in output


def test_walking_away_at_the_detail_question_saves_nothing_either(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Silence at a compose question is leaving, not an answer to it."""
    terminal(monkeypatch, [SUMMARY, "1", "2"])  # input ends at the gate
    code, output = run(cli, ["feedback"], capsys)

    assert code == fb.EXIT_DECLINED
    assert service.submits == []
    assert list_drafts() == ()
    assert "Nothing was sent, and nothing was saved." in output


def test_menus_reject_out_of_range_and_ask_again(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(
        monkeypatch,
        [SUMMARY, "0", "99", "banana", "9", "0", "5", "4", "", "y"],
    )
    code, output = run(cli, ["feedback"], capsys)

    assert code == fb.EXIT_SENT
    assert (
        f"Please enter a number from 1 to {len(CATEGORIES)}, "
        f"or press Enter for {fb.DEFAULT_CATEGORY}." in output
    )
    assert (
        f"Please enter a number from 1 to {len(IMPACTS)}, "
        f"or press Enter for {fb.DEFAULT_IMPACT}." in output
    )
    envelope = service.submits[0]["envelope"]
    assert envelope.category == CATEGORIES[8]
    assert envelope.impact == IMPACTS[3]


def test_enter_takes_the_default_on_both_menus(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """F-1: one line, three Enters, and one yes is a whole report."""
    terminal(monkeypatch, [SUMMARY, "", "", "", "y"])
    code, output = run(cli, ["feedback"], capsys)

    assert code == fb.EXIT_SENT
    envelope = service.submits[0]["envelope"]
    assert envelope.category == fb.DEFAULT_CATEGORY
    assert envelope.impact == fb.DEFAULT_IMPACT
    # The menus say so before they are answered, not afterwards.
    assert f"[Enter = {fb.DEFAULT_CATEGORY}]" in output
    assert f"[Enter = {fb.DEFAULT_IMPACT}]" in output


def test_a_kind_given_on_the_command_line_is_not_asked_for_again(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The flags fill the menus in either mode; they only skip the fast one."""
    terminal(monkeypatch, [SUMMARY, "", "y"])
    code, output = run(cli, ["feedback", "-c", "documentation", "-i", "blocked"], capsys)

    assert code == fb.EXIT_SENT
    assert "Which of these is closest to your feedback?" not in output
    assert "How much is this affecting your work?" not in output
    envelope = service.submits[0]["envelope"]
    assert envelope.category == "documentation"
    assert envelope.impact == "blocked"
    assert envelope.summary == SUMMARY


def test_the_detail_question_skips_all_four_of_them(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """One "no" stands in for four skipped questions (F-1)."""
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "y"])
    code, output = run(cli, ["feedback"], capsys)

    assert code == fb.EXIT_SENT
    assert fb.DETAIL_QUESTION.strip() in output
    for question in (
        "What did you expect to happen?",
        "What happened instead?",
        "Steps to see it happen",
        "Anything else the s0ma team should know?",
    ):
        assert question not in output

    envelope = service.submits[0]["envelope"]
    assert envelope.expected is None
    assert envelope.actual is None
    assert envelope.details is None
    assert envelope.reproduction == ()


def test_the_detail_question_walks_all_four_when_answered_yes(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(monkeypatch, [SUMMARY, "1", "2", "y", "", "", "", "", "y"])
    code, output = run(cli, ["feedback"], capsys)

    assert code == fb.EXIT_SENT
    for question in (
        "What did you expect to happen?",
        "What happened instead?",
        "Steps to see it happen",
        "Anything else the s0ma team should know?",
    ):
        assert question in output


def test_a_blank_summary_is_asked_for_again(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(monkeypatch, ["", "   ", SUMMARY, "1", "1", "", "y"])
    code, output = run(cli, ["feedback"], capsys)

    assert code == fb.EXIT_SENT
    assert "This one is needed" in output
    assert service.submits[0]["envelope"].summary == SUMMARY


# ---------------------------------------------------------------------------
# Compose — failure paths and the resume (T1/T2)
# ---------------------------------------------------------------------------


def test_a_network_failure_keeps_the_draft_and_prints_the_retry(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    service.submit_results = [failure("NETWORK_UNREACHABLE")]
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "y"])
    code, output = run(cli, ["feedback"], capsys)

    assert code == fb.EXIT_FAILED
    drafts = list_drafts()
    assert len(drafts) == 1
    assert "Code: NETWORK_UNREACHABLE" in output
    assert f"s0ma feedback submit {drafts[0].draft_id}" in output
    assert read_receipts() == ()


def test_resuming_a_draft_reuses_its_idempotency_key(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    service.submit_results = [failure("TIMEOUT")]
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "y"])
    assert run(cli, ["feedback"], capsys)[0] == fb.EXIT_FAILED

    draft = list_drafts()[0]
    first_key = service.submits[0]["idempotency_key"]
    assert first_key == draft.idempotency_key

    terminal(monkeypatch, ["y"])
    code, output = run(cli, ["feedback", "submit", draft.draft_id], capsys)

    assert code == fb.EXIT_SENT
    assert len(service.submits) == 2
    resend = service.submits[1]
    assert resend["idempotency_key"] == first_key
    # …and the wrapper facts the draft stored, not freshly asked ones.
    assert resend["channel"] == "cli"
    assert resend["approval_method"] == "cli_tty"
    assert "contact" not in output.lower()
    assert "Send exactly this feedback data? [y/N]" in output
    assert list_drafts() == ()


def test_a_replayed_receipt_is_not_announced_as_newly_filed(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    service.submit_results = [
        FeedbackResult(
            ok=True,
            feedback_id="fb_0001",
            receipt=FeedbackReceipt(
                feedback_id="fb_0001",
                received_ts=NOW,
                payload_sha256="sha256:ignored",
                replayed=True,
            ),
        )
    ]
    # The engine checks the hash; a stand-in returns whatever it was told to.
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "y"])
    code, output = run(cli, ["feedback"], capsys)

    assert code == fb.EXIT_SENT
    assert "was already on file" in output
    assert "not filed twice" in output


def test_a_replay_of_a_deleted_report_is_not_called_received(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Contract r4 item 4: a replay reports the row's CURRENT status."""
    service.submit_results = [
        FeedbackResult(
            ok=True,
            feedback_id="fb_0001",
            receipt=FeedbackReceipt(
                feedback_id="fb_0001",
                received_ts=NOW,
                payload_sha256="sha256:ignored",
                status="deleted",
                replayed=True,
            ),
        )
    ]
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "y"])
    code, output = run(cli, ["feedback"], capsys)

    assert code == fb.EXIT_SENT
    assert "was received" not in output
    assert "status with the s0ma team is now: deleted" in output
    # A deleted report is not written into this machine's record of sends.
    assert read_receipts() == ()


#: What the control plane says while sending is paused (S6), as it says it.
PAUSED_REMEDIATION = (
    "Sending reports from s0ma is paused for now. Your report is kept as a draft on "
    "your machine. You can also open an issue at "
    "https://github.com/kn0w-thyself/s0ma/issues."
)


def no_token() -> FeedbackResult:
    """The engine's answer to listing or deleting on a machine with no token."""
    return feedback_client._failure(feedback_client.CODE_NOTHING_SENT)  # noqa: SLF001


def paused() -> FeedbackResult:
    """The engine's answer while the service is paused."""
    return feedback_client._failure(  # noqa: SLF001 - the engine's own shape
        feedback_client.CODE_PAUSED, remediation=PAUSED_REMEDIATION, status_code=503
    )


def mint_rate_limited() -> FeedbackResult:
    """The engine's answer when getting a token is rate limited."""
    return feedback_client._mint_failure(  # noqa: SLF001 - the engine's own shape
        FeedbackResult(ok=False, code="RATE_LIMITED", status_code=429, retry_after=600)
    )


def mint_unreachable() -> FeedbackResult:
    """The engine's answer when the service cannot be reached to get a token."""
    return feedback_client._mint_failure(  # noqa: SLF001 - the engine's own shape
        FeedbackResult(ok=False, code=feedback_client.CODE_UNREACHABLE)
    )


def likely_received() -> FeedbackResult:
    """The engine's answer when the one retry meets the cross-reporter 400."""
    return feedback_client._failure(  # noqa: SLF001 - the engine's own shape
        feedback_client.CODE_LIKELY_RECEIVED, status_code=400
    )


@pytest.mark.parametrize("auth_code", ["INVALID_TOKEN", "NOT_ENTITLED"])
def test_an_auth_failure_exits_four_keeps_the_draft_and_names_the_tracker(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    auth_code: str,
) -> None:
    """What is left once the engine's one replacement token is refused too."""
    service.submit_results = [
        failure(auth_code, remediation="The service says: no."),
    ]
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "y"])
    code, output = run(cli, ["feedback"], capsys)

    assert code == fb.EXIT_AUTH
    assert "The service says: no." in output  # the server's own words survive
    assert "https://github.com/kn0w-thyself/s0ma/issues" in output
    assert "Your report is kept here as draft fbd_" in output
    assert f"Code: {auth_code}" in output
    assert "enroll" not in output
    assert "not available yet" not in output


@pytest.mark.parametrize(
    ("make", "code"),
    [
        (paused, "FEEDBACK_PAUSED"),
        (mint_rate_limited, "RATE_LIMITED"),
        (mint_unreachable, "NETWORK_UNREACHABLE"),
    ],
)
def test_a_send_that_cannot_start_keeps_the_draft_and_prints_the_retry(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    make: Any,
    code: str,
) -> None:
    """A paused service, or a token that could not be had: exit 3, draft kept."""
    service.submit_results = [make()]
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "y"])
    exit_code, output = run(cli, ["feedback"], capsys)

    assert exit_code == fb.EXIT_FAILED
    drafts = list_drafts()
    assert len(drafts) == 1
    assert f"To try again, run: s0ma feedback submit {drafts[0].draft_id}" in output
    assert f"Code: {code}" in output
    assert read_receipts() == ()


def test_a_paused_service_shows_its_own_words(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    service.submit_results = [paused()]
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "y"])
    _, output = run(cli, ["feedback"], capsys)

    assert PAUSED_REMEDIATION in output


def test_a_rate_limited_mint_says_when(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    service.submit_results = [mint_rate_limited()]
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "y"])
    _, output = run(cli, ["feedback"], capsys)

    assert "Try again in about 10 minutes." in output


def test_a_report_that_most_likely_arrived_is_not_offered_again(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    service.submit_results = [likely_received()]
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "y"])
    code, output = run(cli, ["feedback"], capsys)

    assert code == fb.EXIT_FAILED
    assert "most likely received" in output
    assert "Your report is kept here as draft fbd_" in output
    assert "To try again" not in output
    assert len(list_drafts()) == 1
    assert read_receipts() == ()


# ---------------------------------------------------------------------------
# The real engine under the CLI: the mint happens after the yes, not before
# ---------------------------------------------------------------------------


class _Wire:
    """Stands in for ``request_json``, the one function that opens a socket."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.mint_answer: FeedbackResult | None = None
        self.answers: list[FeedbackResult] = []
        """Answers for requests that are not a mint, used in order."""

    def __call__(
        self,
        method: str,
        url: str,
        *,
        bearer: str | None,
        body: Any = None,
        extra_headers: Any = None,
        timeout: float = 10.0,
    ) -> FeedbackResult:
        del timeout
        self.calls.append(
            {"method": method, "url": url, "bearer": bearer, "body": body,
             "headers": dict(extra_headers or {})}
        )
        if url.endswith("/api/feedback/token"):
            if self.mint_answer is not None:
                return self.mint_answer
            return FeedbackResult(
                ok=True,
                status_code=200,
                data={"ok": True, "token": "s0ma_fb_minted_for_the_cli_test",
                      "token_prefix": "s0ma_fb_mint", "expires_ts": NOW,
                      "scopes": ["feedback:write", "feedback:delete-own"]},
            )
        if self.answers:
            return self.answers.pop(0)
        assert body is not None
        return FeedbackResult(
            ok=True,
            status_code=200,
            data={"schema": "s0ma-feedback-receipt@1", "ok": True,
                  "feedback_id": "fb_00000000000000000000000000000001",
                  "received_ts": NOW,
                  "payload_sha256": payload_sha256(body["envelope"]),
                  "status": "received"},
        )


@pytest.fixture
def wire(monkeypatch: pytest.MonkeyPatch) -> _Wire:
    fake = _Wire()
    monkeypatch.setattr(feedback_client, "request_json", fake)
    monkeypatch.setenv("S0MA_CP_HOST", "http://127.0.0.1:1")
    return fake


def test_the_first_send_mints_after_the_yes_and_then_sends(
    cli: S0maCLI,
    wire: _Wire,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(monkeypatch, ["y"])
    code, output = run(cli, ["feedback", "-m", SUMMARY], capsys)

    assert code == fb.EXIT_SENT
    assert [call["url"].rsplit("/api", 1)[1] for call in wire.calls] == [
        "/feedback/token",
        "/feedback",
    ]
    assert wire.calls[0]["bearer"] is None
    assert wire.calls[0]["body"] is None
    assert wire.calls[1]["bearer"] == "s0ma_fb_minted_for_the_cli_test"
    assert wire.calls[1]["body"]["contact_ok"] is False
    assert feedback_tokens.token_path().is_file()
    assert "Your feedback report was received." in output
    assert fb.NO_REPLY_NOTE in output


def test_declining_asks_the_service_nothing(
    cli: S0maCLI,
    wire: _Wire,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(monkeypatch, ["n"])
    code, _ = run(cli, ["feedback", "-m", SUMMARY], capsys)

    assert code == fb.EXIT_DECLINED
    assert wire.calls == []
    assert not feedback_tokens.token_path().exists()
    assert len(list_drafts()) == 1


def test_a_mint_that_fails_keeps_the_draft_and_sends_nothing(
    cli: S0maCLI,
    wire: _Wire,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    wire.mint_answer = FeedbackResult(
        ok=False, code="RATE_LIMITED", status_code=429, retry_after=120,
        message="ignored", remediation="Too many mints from this address.",
    )
    terminal(monkeypatch, ["y"])
    code, output = run(cli, ["feedback", "-m", SUMMARY], capsys)

    assert code == fb.EXIT_FAILED
    assert len(wire.calls) == 1
    assert not feedback_tokens.token_path().exists()
    draft = list_drafts()[0]
    assert f"To try again, run: s0ma feedback submit {draft.draft_id}" in output
    assert "Too many mints" not in output, "the client says this in its own words"
    assert "Try again in about 2 minutes." in output


def test_list_and_delete_with_no_token_ask_the_service_nothing(
    cli: S0maCLI, wire: _Wire, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(cli, ["feedback", "list"], capsys)[0] == fb.EXIT_SENT
    assert run(cli, ["feedback", "delete", "fb_0001"], capsys)[0] == fb.EXIT_VALIDATION
    assert wire.calls == []
    assert not feedback_tokens.token_path().exists()


def test_a_refused_report_exits_five(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    service.submit_results = [failure("SENSITIVE_CONTENT")]
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "y"])
    code, output = run(cli, ["feedback"], capsys)

    assert code == fb.EXIT_VALIDATION
    assert "Code: SENSITIVE_CONTENT" in output


def test_declining_a_resumed_draft_keeps_it(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "n"])
    assert run(cli, ["feedback"], capsys)[0] == fb.EXIT_DECLINED
    draft = list_drafts()[0]

    terminal(monkeypatch, ["n"])
    code, _ = run(cli, ["feedback", "submit", draft.draft_id], capsys)

    assert code == fb.EXIT_DECLINED
    assert service.submits == []
    assert load_draft(draft.draft_id) is not None


def test_an_unknown_draft_id_is_refused_not_crashed(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(monkeypatch, ["y"])
    code, output = run(cli, ["feedback", "submit", "fbd_deadbeef"], capsys)

    assert code == fb.EXIT_VALIDATION
    assert service.submits == []
    assert "s0ma feedback drafts" in output


# ---------------------------------------------------------------------------
# drafts
# ---------------------------------------------------------------------------


def test_drafts_lists_what_is_waiting(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "n"])
    assert run(cli, ["feedback"], capsys)[0] == fb.EXIT_DECLINED
    draft = list_drafts()[0]

    code, output = run(cli, ["feedback", "drafts"], capsys)

    assert code == fb.EXIT_SENT
    assert draft.draft_id in output
    assert SUMMARY[:60] in output
    assert "s0ma feedback submit <draft-id>" in output


def test_drafts_on_a_clean_machine_says_so(
    cli: S0maCLI, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run(cli, ["feedback", "drafts"], capsys)
    assert code == fb.EXIT_SENT
    assert "no unsent feedback reports" in output


def test_drafts_purges_expired_reports(
    cli: S0maCLI, capsys: pytest.CaptureFixture[str]
) -> None:
    from s0ma_dsl.feedback.drafts import DRAFT_TTL_DAYS, save_draft

    envelope = FeedbackEnvelope(category="bug", impact="minor", summary=SUMMARY)
    old = save_draft(envelope, created_ts=NOW - (DRAFT_TTL_DAYS + 1) * 86_400_000)

    code, output = run(cli, ["feedback", "drafts"], capsys)

    assert code == fb.EXIT_SENT
    assert old.draft_id not in output
    assert load_draft(old.draft_id) is None


# ---------------------------------------------------------------------------
# list (A-3, contract r4 item 3)
# ---------------------------------------------------------------------------


def test_list_shows_the_reports_the_service_returned(
    cli: S0maCLI, service: _Service, capsys: pytest.CaptureFixture[str]
) -> None:
    service.list_result = FeedbackResult(ok=True, reports=rows(3))
    code, output = run(cli, ["feedback", "list"], capsys)

    assert code == fb.EXIT_SENT
    assert "3 feedback reports" in output
    for row in rows(3):
        assert row.feedback_id in output
    assert "s0ma feedback delete <report-id>" in output


def test_list_with_nothing_on_file_says_so(
    cli: S0maCLI, service: _Service, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run(cli, ["feedback", "list"], capsys)
    assert code == fb.EXIT_SENT
    assert "no feedback reports on file" in output


def test_list_falls_back_to_this_machines_record_when_offline(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "y"])
    assert run(cli, ["feedback"], capsys)[0] == fb.EXIT_SENT

    service.list_result = failure("NETWORK_UNREACHABLE")
    code, output = run(cli, ["feedback", "list"], capsys)

    assert code == fb.EXIT_SENT
    assert "recorded on this machine" in output
    assert "fb_0001" in output
    assert "Code: NETWORK_UNREACHABLE" in output


def test_list_does_not_pretend_an_auth_failure_is_offline(
    cli: S0maCLI, service: _Service, capsys: pytest.CaptureFixture[str]
) -> None:
    service.list_result = failure("INVALID_TOKEN")
    code, output = run(cli, ["feedback", "list"], capsys)

    assert code == fb.EXIT_AUTH
    assert "Nothing is recorded on this machine" not in output
    assert "https://github.com/kn0w-thyself/s0ma/issues" in output
    assert "enroll" not in output


def test_list_with_no_token_says_nothing_was_sent_from_here(
    cli: S0maCLI, service: _Service, capsys: pytest.CaptureFixture[str]
) -> None:
    """S14: no request, no mint, and a plain sentence."""
    service.list_result = no_token()
    code, output = run(cli, ["feedback", "list"], capsys)

    assert code == fb.EXIT_SENT
    assert "Nothing has been sent from this machine" in output
    assert "recorded on this machine" not in output
    assert "Code:" not in output


def test_list_with_no_token_still_shows_this_machines_record(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "y"])
    assert run(cli, ["feedback"], capsys)[0] == fb.EXIT_SENT

    service.list_result = no_token()
    code, output = run(cli, ["feedback", "list"], capsys)

    assert code == fb.EXIT_SENT
    assert "Nothing has been sent from this machine" in output
    assert "recorded on this machine" in output
    assert "fb_0001" in output


# ---------------------------------------------------------------------------
# delete (A-3)
# ---------------------------------------------------------------------------


def test_bare_delete_deletes_nothing(
    cli: S0maCLI, service: _Service, capsys: pytest.CaptureFixture[str]
) -> None:
    service.list_result = FeedbackResult(ok=True, reports=rows(2))
    code, output = run(cli, ["feedback", "delete"], capsys)

    assert code == fb.EXIT_VALIDATION
    assert service.deletes == []
    assert "does not delete anything" in output
    assert "fb_0001" in output  # the list is shown
    assert "s0ma feedback delete <report-id>" in output
    assert "s0ma feedback delete --all" in output


def test_deleting_one_report_needs_no_confirmation(
    cli: S0maCLI, service: _Service, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run(cli, ["feedback", "delete", "fb_0007"], capsys)

    assert code == fb.EXIT_SENT
    assert service.deletes == ["fb_0007"]
    assert "fb_0007 was deleted" in output


def test_deleting_an_unknown_report_reports_the_service_answer(
    cli: S0maCLI, service: _Service, capsys: pytest.CaptureFixture[str]
) -> None:
    service.delete_results = [failure("NOT_FOUND")]
    code, output = run(cli, ["feedback", "delete", "fb_nope"], capsys)

    assert code == fb.EXIT_FAILED
    assert "Code: NOT_FOUND" in output


def test_deleting_with_no_token_says_nothing_was_sent_from_here(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    service.delete_results = [no_token()]
    code, output = run(cli, ["feedback", "delete", "fb_0007"], capsys)
    assert code == fb.EXIT_VALIDATION
    assert "Nothing has been sent from this machine, so nothing was deleted." in output

    service.list_result = no_token()
    code, output = run(cli, ["feedback", "delete"], capsys)
    assert code == fb.EXIT_VALIDATION
    assert "Nothing has been sent from this machine" in output

    terminal(monkeypatch, ["y"])
    code, output = run(cli, ["feedback", "delete", "--all"], capsys)
    assert code == fb.EXIT_SENT
    assert "Nothing has been sent from this machine" in output
    assert service.deletes == ["fb_0007"]


def test_an_id_and_all_together_is_refused(
    cli: S0maCLI, service: _Service, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run(cli, ["feedback", "delete", "fb_0001", "--all"], capsys)

    assert code == fb.EXIT_VALIDATION
    assert service.deletes == []
    assert "not both" in output


def test_delete_all_asks_the_verbatim_question_then_deletes(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    service.list_result = FeedbackResult(ok=True, reports=rows(3))
    terminal(monkeypatch, ["y"])
    code, output = run(cli, ["feedback", "delete", "--all"], capsys)

    assert code == fb.EXIT_SENT
    assert "Delete all 3 feedback reports? [y/N]" in output
    assert service.deletes == ["fb_0001", "fb_0002", "fb_0003"]
    assert "Deleted 3 feedback reports." in output


def test_delete_all_declined_deletes_nothing(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    service.list_result = FeedbackResult(ok=True, reports=rows(2))
    terminal(monkeypatch, ["n"])
    code, output = run(cli, ["feedback", "delete", "--all"], capsys)

    assert code == fb.EXIT_DECLINED
    assert service.deletes == []
    assert "Nothing was deleted." in output


def test_delete_all_stops_gracefully_when_rate_limited(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Contract r4 item 7: report progress and when to retry — never loop."""
    service.list_result = FeedbackResult(ok=True, reports=rows(5))
    service.delete_results = [
        FeedbackResult(ok=True, feedback_id="fb_0001"),
        FeedbackResult(ok=True, feedback_id="fb_0002"),
        failure("RATE_LIMITED", status_code=429, retry_after=1800),
    ]
    terminal(monkeypatch, ["y"])
    code, output = run(cli, ["feedback", "delete", "--all"], capsys)

    assert code == fb.EXIT_FAILED
    # It stopped at the refusal: three attempts, not five.
    assert service.deletes == ["fb_0001", "fb_0002", "fb_0003"]
    assert "Deleted so far   2" in output
    assert "Still to delete  3" in output
    assert "in about 30 minutes" in output
    assert "Code: RATE_LIMITED" in output


def test_delete_all_without_a_retry_after_still_says_when(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    service.list_result = FeedbackResult(ok=True, reports=rows(2))
    service.delete_results = [failure("RATE_LIMITED", status_code=429)]
    terminal(monkeypatch, ["y"])
    code, output = run(cli, ["feedback", "delete", "--all"], capsys)

    assert code == fb.EXIT_FAILED
    assert "in about an hour" in output


def test_delete_all_treats_an_already_deleted_report_as_gone(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    service.list_result = FeedbackResult(ok=True, reports=rows(2))
    service.delete_results = [
        failure("NOT_FOUND"),
        FeedbackResult(ok=True, feedback_id="fb_0002"),
    ]
    terminal(monkeypatch, ["y"])
    code, output = run(cli, ["feedback", "delete", "--all"], capsys)

    assert code == fb.EXIT_SENT
    assert service.deletes == ["fb_0001", "fb_0002"]
    assert "already been deleted" in output


def test_delete_all_with_nothing_on_file_says_so(
    cli: S0maCLI,
    service: _Service,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal(monkeypatch, ["y"])
    code, output = run(cli, ["feedback", "delete", "--all"], capsys)

    assert code == fb.EXIT_SENT
    assert service.deletes == []
    assert "no feedback reports to delete" in output


# ---------------------------------------------------------------------------
# enroll (S12): a keyless mint, unlisted
# ---------------------------------------------------------------------------


@pytest.fixture
def minted(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Count the mints ``enroll`` asks for; answer with a stored token."""
    calls: list[int] = []

    def fake_mint_token(**kwargs: Any) -> FeedbackResult:
        del kwargs
        calls.append(1)
        return FeedbackResult(
            ok=True,
            token=StoredToken(
                token="s0ma_fb_abcdefghijklmnop",
                token_prefix="s0ma_fb_abcd",
                expires_ts=NOW,
                cp_host="account.kn0wthyself.ai",
            ),
        )

    monkeypatch.setattr(feedback_client, "mint_token", fake_mint_token)
    return calls


def test_enroll_mints_with_nothing_to_supply(
    cli: S0maCLI, minted: list[int], capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run(cli, ["feedback", "enroll"], capsys)

    assert code == fb.EXIT_SENT
    assert minted == [1]
    assert "s0ma_fb_abcd" in output  # the short name it is known by
    assert "s0ma_fb_abcdefghijklmnop" not in output, "the token itself is not shown"
    assert "~/.s0ma/feedback-token" in output


def test_enroll_takes_no_key(cli: S0maCLI, capsys: pytest.CaptureFixture[str]) -> None:
    """S12: neither a flag nor the old variable is read."""
    from pathlib import Path

    with pytest.raises(SystemExit):
        cli.run(["feedback", "enroll", "--key", "anything"])
    capsys.readouterr()
    source = Path(fb.__file__).read_text(encoding="utf-8")
    assert "S0MA_LICENSE_KEY" not in source


def test_enroll_reports_a_mint_that_did_not_succeed(
    cli: S0maCLI, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        feedback_client, "mint_token", lambda **kwargs: mint_rate_limited()  # noqa: ARG005
    )
    code, output = run(cli, ["feedback", "enroll"], capsys)

    assert code == fb.EXIT_FAILED
    assert "Code: RATE_LIMITED" in output
    assert "To try again, run: s0ma feedback enroll" in output


def test_enroll_is_the_real_engine_call_by_default(
    cli: S0maCLI, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """With nothing faked above the wire, enroll is one keyless request."""
    seen: list[tuple[str, str | None]] = []

    def fake_request_json(method: str, url: str, **kwargs: Any) -> FeedbackResult:
        seen.append((url, kwargs.get("bearer")))
        return FeedbackResult(
            ok=True, status_code=200, data={"ok": True, "token": "s0ma_fb_real_engine_0001"}
        )

    monkeypatch.setattr(feedback_client, "request_json", fake_request_json)
    monkeypatch.setenv("S0MA_CP_HOST", "http://127.0.0.1:1")
    code, _ = run(cli, ["feedback", "enroll"], capsys)

    assert code == fb.EXIT_SENT
    assert seen == [("http://127.0.0.1:1/api/feedback/token", None)]
    stored = feedback_tokens.read_token().token
    assert stored is not None
    assert stored.token == "s0ma_fb_real_engine_0001"


# ---------------------------------------------------------------------------
# Non-TTY refusals (plan §5.9: no silent submission)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "argv",
    [
        ["feedback"],
        ["feedback", "--message", SUMMARY],
        ["feedback", "-m", SUMMARY],
        ["feedback", "-m", SUMMARY, "-c", "bug", "-i", "blocked"],
        ["feedback", "submit", "fbd_1a2b3c4d"],
        ["feedback", "delete", "--all"],
    ],
)
def test_the_approval_commands_refuse_without_a_terminal(
    cli: S0maCLI, service: _Service, argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = run(cli, argv, capsys)

    assert code == fb.EXIT_VALIDATION
    assert service.submits == []
    assert service.deletes == []
    assert "needs a terminal" in output
    assert "No flag skips the approval step" in output


@pytest.mark.parametrize(
    "argv",
    [
        ["feedback", "drafts"],
        ["feedback", "list"],
        ["feedback", "delete", "fb_0001"],
        ["feedback", "enroll"],
    ],
)
def test_the_reading_commands_work_without_a_terminal(
    cli: S0maCLI,
    service: _Service,
    minted: list[int],
    argv: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, output = run(cli, argv, capsys)

    assert code == fb.EXIT_SENT
    assert "needs a terminal" not in output


# ---------------------------------------------------------------------------
# Contract §12/A-2 — voice
# ---------------------------------------------------------------------------


def _voice_transcripts(
    cli: S0maCLI,
    service: _Service,
    minted: list[int],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> list[str]:
    """Everything a reader can be shown, across every path this family has."""
    transcripts = [feedback_help(cli, capsys)]

    service.list_result = FeedbackResult(ok=True, reports=rows(2))
    for argv in (
        ["feedback", "drafts"],
        ["feedback", "list"],
        ["feedback", "delete"],
        ["feedback", "delete", "fb_0001"],
        ["feedback", "enroll"],
        ["feedback"],  # refused: no terminal
        ["feedback", "-m", SUMMARY, "-c", "banana"],  # refused: unknown kind
    ):
        transcripts.append(run(cli, argv, capsys)[1])

    # Offline listing, and a listing that fails on auth.
    service.list_result = failure("NETWORK_UNREACHABLE")
    transcripts.append(run(cli, ["feedback", "list"], capsys)[1])
    service.list_result = failure("INVALID_TOKEN")
    transcripts.append(run(cli, ["feedback", "list"], capsys)[1])
    service.list_result = no_token()
    transcripts.append(run(cli, ["feedback", "list"], capsys)[1])
    service.list_result = FeedbackResult(ok=True, reports=rows(2))

    # A full compose that is declined, then resumed, failed, and sent.
    terminal(monkeypatch, [*COMPOSE_MINIMAL, "n"])
    transcripts.append(run(cli, ["feedback"], capsys)[1])
    draft = list_drafts()[0]

    service.submit_results = [failure("PAYLOAD_TOO_LARGE")]
    terminal(monkeypatch, ["y"])
    transcripts.append(run(cli, ["feedback", "submit", draft.draft_id], capsys)[1])

    service.submit_results = [failure("TIMEOUT")]
    terminal(monkeypatch, ["y"])
    transcripts.append(run(cli, ["feedback", "submit", draft.draft_id], capsys)[1])

    # The ways getting a token, or keeping one, can end (S10).
    for refusal in (paused(), mint_rate_limited(), mint_unreachable(), likely_received()):
        service.submit_results = [refusal]
        terminal(monkeypatch, ["y"])
        transcripts.append(run(cli, ["feedback", "submit", draft.draft_id], capsys)[1])

    terminal(monkeypatch, ["y"])
    transcripts.append(run(cli, ["feedback", "submit", draft.draft_id], capsys)[1])

    # The bulk path, refused part way through.
    service.delete_results = [failure("RATE_LIMITED", retry_after=600)]
    terminal(monkeypatch, ["y"])
    transcripts.append(run(cli, ["feedback", "delete", "--all"], capsys)[1])

    # The F-1 fast path, sent: the shortest route to the most copy.
    terminal(monkeypatch, ["y"])
    transcripts.append(run(cli, ["feedback", "-m", SUMMARY], capsys)[1])

    return transcripts


def test_no_user_facing_string_ever_says_payload(
    cli: S0maCLI,
    service: _Service,
    minted: list[int],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """§12/A-2: it is "feedback data" or "feedback report", never that word.

    Technical identifiers are exempt, so the ``PAYLOAD_TOO_LARGE`` *code* is
    allowed through — it is a code, printed as one, not prose.
    """
    transcripts = _voice_transcripts(cli, service, minted, monkeypatch, capsys)
    assert len(transcripts) == 21
    for transcript in transcripts:
        # A sweep over nothing would pass; every path must have spoken.
        assert len(transcript) > 40, transcript
        cleaned = transcript.replace("PAYLOAD_TOO_LARGE", "")
        assert "payload" not in cleaned.lower(), transcript


def test_no_user_facing_string_ever_claims_anonymity(
    cli: S0maCLI,
    service: _Service,
    minted: list[int],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """FR-FB-11: pseudonymous is claimed; anonymous is never claimed."""
    for transcript in _voice_transcripts(cli, service, minted, monkeypatch, capsys):
        lowered = transcript.lower()
        if "anonymous" in lowered:
            assert "pseudonymous, not anonymous" in lowered, transcript


#: S13's forbidden words, as a person would read them. ``key`` is matched as
#: a word, so the ``Idempotency-Key`` header (never shown) is not a hit, and
#: technical codes such as ``PAYLOAD_TOO_LARGE`` are removed before the check.
FORBIDDEN_WORDS = re.compile(
    r"\blicen[cs]e|\bkeys?\b|\baccounts?\b|\bentitle|\banonymous|payload",
    re.IGNORECASE,
)


def _spoken(text: str) -> str:
    """*text* without codes such as ``PAYLOAD_TOO_LARGE``, which are not prose."""
    return re.sub(r"\b[A-Z]+(?:_[A-Z]+)+\b", "", text).replace(
        "pseudonymous, not anonymous", ""
    )


def test_no_user_facing_feedback_string_says_a_forbidden_word(
    cli: S0maCLI,
    service: _Service,
    minted: list[int],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """S13: no license, key, account, entitlement, anonymous or payload.

    "Pseudonymous, not anonymous" is the one sanctioned use of the word,
    and the help text makes it; it is taken out before the check.
    """
    transcripts = _voice_transcripts(cli, service, minted, monkeypatch, capsys)
    for transcript in transcripts:
        assert not FORBIDDEN_WORDS.search(_spoken(transcript)), transcript

    module_copy = [
        fb.HELP_DESCRIPTION,
        fb.HELP_EPILOG,
        fb.NO_REPLY_NOTE,
        fb.SEND_QUESTION,
        fb.DETAIL_QUESTION,
        fb.PREVIEW_HEADING,
        fb.NON_INTERACTIVE_REFUSAL,
        fb.NON_INTERACTIVE_REMEDIATION,
        fb.FINGERPRINT_NOTE,
    ]
    for text in module_copy:
        assert not FORBIDDEN_WORDS.search(_spoken(text)), text


# ---------------------------------------------------------------------------
# The client's own words, through the real engine
# ---------------------------------------------------------------------------

#: What the control plane says, word for word. Each names a step, a header,
#: an admin or an account that a person using s0ma does not have.
SERVER_INVALID_TOKEN = (
    "Send your s0ma feedback token as 'Authorization: Bearer <token>'. If you have one "
    "and it is being refused, it may have expired or been withdrawn, so run the "
    "enrollment step again to get a fresh token."
)
SERVER_RATE_LIMITED = (
    "Too many requests to the s0ma control plane. Wait the number of seconds in the "
    "Retry-After header and try again. If a normal install keeps hitting this, contact "
    "the s0ma admin."
)
SERVER_NOT_FOUND = (
    "No feedback report of yours has that id. Check the receipt id: 's0ma feedback "
    "list' shows the reports this account can manage."
)

#: Words from the server's texts that must never reach a person.
SERVER_ONLY_WORDS = ("enrollment", "account", "Retry-After", "admin", "Bearer")


def refusal(code: str, status: int, remediation: str, retry_after: int | None = None) -> Any:
    """A refusal exactly as ``request_json`` would build it from a D-5 body."""
    return feedback_client._server_failure(  # noqa: SLF001 - the engine's own shape
        {"ok": False, "code": code, "remediation": remediation}, status, retry_after
    )


def stored_file_token() -> None:
    """Give this machine a token in the file, as an earlier report would have."""
    feedback_tokens.write_token(
        token="s0ma_fb_stored_by_an_earlier_report", cp_host="http://127.0.0.1:1"
    )


def assert_no_server_words(output: str) -> None:
    for word in SERVER_ONLY_WORDS:
        assert word not in output, word


def test_a_refused_token_on_list_asks_nothing_more_and_shows_local_receipts(
    cli: S0maCLI, wire: _Wire, capsys: pytest.CaptureFixture[str]
) -> None:
    from s0ma_dsl.feedback.drafts import append_receipt

    stored_file_token()
    append_receipt(
        feedback_id="fb_sent_from_here_earlier",
        category="bug",
        summary="an earlier report",
        payload_sha256="sha256:" + "0" * 64,
    )
    wire.answers = [refusal("INVALID_TOKEN", 401, SERVER_INVALID_TOKEN)]

    code, output = run(cli, ["feedback", "list"], capsys)

    assert code == fb.EXIT_AUTH
    assert [call["method"] for call in wire.calls] == ["GET"], "no token request"
    assert "The s0ma feedback service no longer recognizes this machine." in output
    assert "can no longer be listed or deleted from this" in output
    assert "The next report you approve is sent as usual." in output
    assert "give its report id" in output
    assert "fb_sent_from_here_earlier" in output
    assert "You have no feedback reports" not in output
    assert_no_server_words(output)


def test_a_refused_token_on_delete_asks_nothing_more(
    cli: S0maCLI, wire: _Wire, capsys: pytest.CaptureFixture[str]
) -> None:
    stored_file_token()
    wire.answers = [refusal("NOT_ENTITLED", 403, "This account is not entitled.")]

    code, output = run(cli, ["feedback", "delete", "fb_0001"], capsys)

    assert code == fb.EXIT_AUTH
    assert [call["method"] for call in wire.calls] == ["DELETE"], "no token request"
    assert "The s0ma feedback service no longer recognizes this machine." in output
    assert "Code: NOT_ENTITLED" in output
    assert_no_server_words(output)
    assert feedback_tokens.read_token().token is not None


def test_a_refused_environment_token_names_the_variable_when_sending(
    cli: S0maCLI,
    wire: _Wire,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv(feedback_tokens.TOKEN_ENV_VAR, "s0ma_fb_from_the_environment")
    wire.answers = [refusal("INVALID_TOKEN", 401, SERVER_INVALID_TOKEN)]
    terminal(monkeypatch, ["y"])

    code, output = run(cli, ["feedback", "-m", SUMMARY], capsys)

    assert code == fb.EXIT_AUTH
    assert len(wire.calls) == 1, "an environment token is never replaced"
    assert (
        "The s0ma feedback service did not accept the token set in S0MA_FEEDBACK_TOKEN."
        in output
    )
    assert "Unset S0MA_FEEDBACK_TOKEN, and s0ma gets its own token" in output
    draft = list_drafts()[0]
    assert f"Your report is kept here as draft {draft.draft_id}." in output
    assert f"To try again, run: s0ma feedback submit {draft.draft_id}" in output
    assert_no_server_words(output)


def test_a_refused_environment_token_names_the_variable_when_listing(
    cli: S0maCLI,
    wire: _Wire,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv(feedback_tokens.TOKEN_ENV_VAR, "s0ma_fb_from_the_environment")
    wire.answers = [refusal("INVALID_TOKEN", 401, SERVER_INVALID_TOKEN)]

    code, output = run(cli, ["feedback", "list"], capsys)

    assert code == fb.EXIT_AUTH
    assert len(wire.calls) == 1
    assert "S0MA_FEEDBACK_TOKEN" in output
    assert_no_server_words(output)


@pytest.mark.parametrize(
    ("retry_after", "wait"), [(600, "in about 10 minutes"), (None, "later")]
)
def test_a_limit_on_sending_does_not_blame_this_machine(
    cli: S0maCLI,
    wire: _Wire,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    retry_after: int | None,
    wait: str,
) -> None:
    stored_file_token()
    wire.answers = [refusal("RATE_LIMITED", 429, SERVER_RATE_LIMITED, retry_after)]
    terminal(monkeypatch, ["y"])

    code, output = run(cli, ["feedback", "-m", SUMMARY], capsys)

    assert code == fb.EXIT_FAILED
    assert (
        "The s0ma feedback service cannot take a new report right now, so nothing was sent."
        in output
    )
    assert f"Try again {wait}. Your feedback report is kept as a draft on this machine." in output
    assert "This machine has sent" not in output
    assert_no_server_words(output)


@pytest.mark.parametrize(
    ("retry_after", "wait"), [(3600, "in about 60 minutes"), (None, "later")]
)
def test_a_limit_on_the_token_request_reads_the_same(
    cli: S0maCLI,
    wire: _Wire,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    retry_after: int | None,
    wait: str,
) -> None:
    wire.mint_answer = refusal("RATE_LIMITED", 429, SERVER_RATE_LIMITED, retry_after)
    terminal(monkeypatch, ["y"])

    code, output = run(cli, ["feedback", "-m", SUMMARY], capsys)

    assert code == fb.EXIT_FAILED
    assert (
        "The s0ma feedback service cannot take a new report right now, so nothing was sent."
        in output
    )
    assert f"Try again {wait}." in output
    assert "from this machine right now" not in output
    assert_no_server_words(output)


@pytest.mark.parametrize("argv", [["feedback", "list"], ["feedback", "delete", "fb_0001"]])
@pytest.mark.parametrize(
    ("retry_after", "wait"), [(120, "in about 2 minutes"), (None, "later")]
)
def test_a_limit_on_listing_or_deleting_says_the_service_is_busy(
    cli: S0maCLI,
    wire: _Wire,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    retry_after: int | None,
    wait: str,
) -> None:
    stored_file_token()
    wire.answers = [refusal("RATE_LIMITED", 429, SERVER_RATE_LIMITED, retry_after)]

    code, output = run(cli, argv, capsys)

    assert code == fb.EXIT_FAILED
    assert "The s0ma feedback service is busy right now." in output
    assert f"Try again {wait}." in output
    assert "Code: RATE_LIMITED" in output
    assert_no_server_words(output)


def test_deleting_an_unknown_id_says_what_can_be_deleted_from_here(
    cli: S0maCLI, wire: _Wire, capsys: pytest.CaptureFixture[str]
) -> None:
    stored_file_token()
    wire.answers = [refusal("NOT_FOUND", 404, SERVER_NOT_FOUND)]

    code, output = run(cli, ["feedback", "delete", "fb_0001"], capsys)

    assert code == fb.EXIT_FAILED
    assert "No feedback report with that id can be deleted from this machine." in output
    assert "It may already be deleted, or it was not sent from here." in output
    assert "`s0ma feedback list` shows the reports that can be deleted from here." in output
    assert_no_server_words(output)


def test_a_draft_saved_by_a_coding_agent_is_sent_as_approved_at_the_terminal(
    cli: S0maCLI,
    wire: _Wire,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The consent record says how the approval was really given."""
    from s0ma_dsl.feedback.drafts import save_draft
    from s0ma_dsl.feedback.redact import redact_envelope

    # prepare_feedback stores a report already redacted, so redacting it
    # again at the terminal changes nothing.
    envelope, _ = redact_envelope(
        FeedbackEnvelope(category="friction", impact="minor", summary=SUMMARY)
    )
    draft = save_draft(envelope, channel="mcp", approval_method="mcp_elicitation")
    assert draft.envelope.payload_sha256() == envelope.payload_sha256()
    stored_file_token()
    terminal(monkeypatch, ["y"])

    code, output = run(cli, ["feedback", "submit", draft.draft_id], capsys)

    assert code == fb.EXIT_SENT
    sent = wire.calls[-1]
    assert sent["body"]["channel"] == "cli"
    assert sent["body"]["approval_method"] == "cli_tty"
    assert sent["headers"]["Idempotency-Key"] == draft.idempotency_key
    assert payload_sha256(sent["body"]["envelope"]) == envelope.payload_sha256()
    assert envelope.payload_sha256() in output, "the fingerprint the person saw"
