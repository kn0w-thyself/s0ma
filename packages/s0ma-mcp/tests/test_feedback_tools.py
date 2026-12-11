"""The feedback pair: ``prepare_feedback`` (pure) and ``submit_feedback``.

Plan FB-M8 acceptance. The approval interaction is the point of these
tools, so almost everything here runs over a **real in-process client
session** (``create_connected_server_and_client_session``) with a fake
elicitation callback standing in for the human: a session is the only
place where ``ctx.elicit`` and the client's declared elicitation
capability exist at all.

What is held here:

* purity — ``prepare_feedback`` writes nothing under ``~/.s0ma`` and
  cannot open a socket (both enforced, not asserted by inspection);
* the approval outcomes — accept, "no" inside the form, decline, cancel,
  and a client that declared no elicitation capability (the FD-6 refusal
  path), each with the draft/receipt consequence the plan names;
* keyless sending (S9): a machine with no token is asked to approve like
  any other, and only an accept reaches the feedback service, minting the
  token first; the form has no contact question (S11);
* hash continuity — approved == transmitted == receipt, and any drift
  between the report and its fingerprint is refused before anyone is
  asked to approve anything;
* transport failure — the draft survives and the result stays structured;
* the served surface — the frozen annotations, the always-ask ``_meta``
  hint, and the fact that the injected approval parameter is NOT
  reachable from a client.

The network is faked at ``s0ma_dsl.feedback.client.request_json`` — the
single function that opens a socket — so the whole engine above it runs
for real.
"""

from __future__ import annotations

import asyncio
import json
import re
import socket
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("mcp", reason="MCP SDK not installed")

import mcp.types as types
from mcp.shared.memory import create_connected_server_and_client_session
from s0ma_dsl.feedback import client as feedback_client
from s0ma_dsl.feedback import model as feedback_model

from s0ma_mcp import create_server, tools

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

TOOL_RESULT_SCHEMA = "s0ma-tool-result@1"

#: A syntactically valid feedback token. Never a real credential.
FAKE_TOKEN = "s0ma_fb_" + "A" * 43

#: The token the fake wire hands out when the engine mints one.
MINTED_TOKEN = "s0ma_fb_" + "M" * 43

#: The one URL path that mints a token.
TOKEN_PATH = "/api/feedback/token"

REPORT: dict[str, Any] = {
    "summary": "The BARE_IMPORT remediation did not say where to move the import",
    "category": "diagnostic_quality",
    "impact": "minor",
    "actual": "It told me to declare it but my home is /Users/ada/work/app.s0ma",
    "reproduction": ["Author a nerve body with an import", "Run check"],
    "surface_kind": "tool",
    "surface_name": "check",
    "diagnostic_codes": ["BARE_IMPORT"],
}


@pytest.fixture()
def state_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A private ``$HOME`` so no test can touch the developer's ~/.s0ma."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("S0MA_FEEDBACK_TOKEN", raising=False)
    return home


@pytest.fixture()
def enrolled(state_home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A machine that holds a feedback token (the environment override)."""
    monkeypatch.setenv("S0MA_FEEDBACK_TOKEN", FAKE_TOKEN)
    return state_home


@pytest.fixture()
def wire() -> list[dict[str, Any]]:
    """Every request the engine made, mints included, in order."""
    return []


@pytest.fixture()
def sent(wire: list[dict[str, Any]]) -> Iterator[list[dict[str, Any]]]:
    """Capture every submission body; answer with a matching receipt.

    A mint is answered with :data:`MINTED_TOKEN` and recorded on ``wire``
    only, so ``sent`` holds the reports alone.
    """
    bodies: list[dict[str, Any]] = []

    def fake_request_json(
        method: str,
        url: str,
        *,
        bearer: str | None,
        body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
        timeout: float = 10.0,
    ) -> feedback_client.FeedbackResult:
        wire.append({"method": method, "url": url, "bearer": bearer, "body": body})
        if url.endswith(TOKEN_PATH):
            return feedback_client.FeedbackResult(
                ok=True,
                status_code=200,
                data={"ok": True, "token": MINTED_TOKEN, "token_prefix": MINTED_TOKEN[:12]},
            )
        assert body is not None
        bodies.append(
            {"body": body, "headers": dict(extra_headers or {}), "bearer": bearer}
        )
        return feedback_client.FeedbackResult(
            ok=True,
            status_code=200,
            data={
                "schema": "s0ma-feedback-receipt@1",
                "ok": True,
                "feedback_id": "fb_00000000000000000000000000000001",
                "received_ts": 1787850000000,
                "payload_sha256": feedback_model.payload_sha256(body["envelope"]),
                "status": "received",
            },
        )

    original = feedback_client.request_json
    feedback_client.request_json = fake_request_json  # type: ignore[assignment]
    try:
        yield bodies
    finally:
        feedback_client.request_json = original  # type: ignore[assignment]


def _elicitation(answer: types.ElicitResult) -> Callable[..., Any]:
    """A client-side elicitation callback that always answers *answer*."""
    seen: list[types.ElicitRequestParams] = []

    async def callback(
        context: Any, params: types.ElicitRequestParams
    ) -> types.ElicitResult:
        seen.append(params)
        return answer

    callback.seen = seen  # type: ignore[attr-defined]
    return callback


def _journey(
    *,
    elicitation: Callable[..., Any] | None,
    arguments: dict[str, Any] | None = None,
    submit_with: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run prepare → submit over one in-process client session."""

    async def run() -> tuple[dict[str, Any], dict[str, Any]]:
        options: dict[str, Any] = {}
        if elicitation is not None:
            options["elicitation_callback"] = elicitation
        server = create_server()
        async with create_connected_server_and_client_session(
            server._mcp_server,  # noqa: SLF001 - the SDK's own in-process helper
            **options,
        ) as session:
            prepared = await session.call_tool(
                "prepare_feedback", arguments if arguments is not None else REPORT
            )
            prepare_result = prepared.structuredContent
            assert isinstance(prepare_result, dict)
            submit_arguments = (
                submit_with(prepare_result)
                if submit_with is not None
                else {
                    "envelope": prepare_result["envelope"],
                    "payload_sha256": prepare_result["payload_sha256"],
                }
            )
            submitted = await session.call_tool("submit_feedback", submit_arguments)
            submit_result = submitted.structuredContent
            assert isinstance(submit_result, dict)
            return prepare_result, submit_result

    return asyncio.run(run())


def _drafts(home: Path) -> list[dict[str, Any]]:
    directory = home / ".s0ma" / "feedback-drafts"
    if not directory.is_dir():
        return []
    return [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(directory.glob("fbd_*.json"))
    ]


def _receipts(home: Path) -> list[dict[str, Any]]:
    path = home / ".s0ma" / "feedback-receipts.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


class TestPrepareIsPure:
    """``readOnlyHint=true`` is a claim about behavior, so behavior holds it."""

    def test_it_writes_no_state_and_opens_no_socket(
        self, state_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def refuse(*args: Any, **kwargs: Any) -> None:
            raise AssertionError("prepare_feedback opened a socket")

        monkeypatch.setattr(socket, "create_connection", refuse)
        monkeypatch.setattr(socket.socket, "connect", refuse)

        result = tools.prepare_feedback_tool(**REPORT)

        assert result["ok"] is True
        assert not (state_home / ".s0ma" / "feedback-drafts").exists()
        assert not (state_home / ".s0ma" / "feedback-receipts.jsonl").exists()
        # Not even the installation pseudonym: minting it would be a write,
        # and readOnlyHint=true is a literal claim (0.14 budget §10.3).
        assert not (state_home / ".s0ma" / "installation_id").exists()
        assert "pseudonym" not in result["envelope"]["context"]

    def test_a_submission_establishes_the_pseudonym_prepare_would_not_mint(
        self, enrolled: Path, sent: list[dict[str, Any]]
    ) -> None:
        """So the report after this one carries a stable installation id."""
        assert not (enrolled / ".s0ma" / "installation_id").exists()

        first, result = _journey(
            elicitation=_elicitation(
                types.ElicitResult(action="accept", content={"send": True})
            )
        )
        assert result["ok"] is True
        assert "pseudonym" not in first["envelope"]["context"]
        assert (enrolled / ".s0ma" / "installation_id").is_file()

        second = tools.prepare_feedback_tool(**REPORT)
        assert second["envelope"]["context"]["pseudonym"] == (
            (enrolled / ".s0ma" / "installation_id").read_text(encoding="utf-8").strip()
        )

    def test_the_form_names_an_installation_id_only_when_the_report_carries_one(
        self, state_home: Path
    ) -> None:
        """A first report from an MCP-only machine carries none, so says none."""
        envelope = tools.prepare_feedback_tool(**REPORT)["envelope"]
        assert "pseudonym" not in envelope["context"]
        without = tools._feedback_approval_request(envelope)["message"]
        assert "installation id" not in without
        assert "your coding client's name. No source code" in without

        with_id = json.loads(json.dumps(envelope))
        with_id["context"]["pseudonym"] = "inst_" + "0" * 32
        message = tools._feedback_approval_request(with_id)["message"]
        assert "a random installation id that is not tied to you" in message

    def test_it_redacts_before_anything_is_shown_and_reports_what_it_removed(
        self, state_home: Path
    ) -> None:
        result = tools.prepare_feedback_tool(**REPORT)

        assert "/Users/ada" not in json.dumps(result["envelope"])
        assert "<PATH_1>" in result["envelope"]["actual"]
        assert result["redaction_report"]["profile"] == "v1"
        assert result["redaction_report"]["redacted"]["paths"] >= 1
        assert result["envelope"]["privacy"]["redacted"] == (
            result["redaction_report"]["redacted"]
        )
        assert any("replaced" in warning for warning in result["warnings"])

    def test_its_fingerprint_is_the_contract_hash_of_what_it_returned(
        self, state_home: Path
    ) -> None:
        result = tools.prepare_feedback_tool(**REPORT)

        assert result["payload_sha256"] == feedback_model.payload_sha256(
            result["envelope"]
        )

    def test_a_machine_with_no_token_is_not_warned_and_nothing_is_requested(
        self, state_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """S9: there is nothing to set up, so there is nothing to warn about."""

        def refuse(*args: Any, **kwargs: Any) -> None:
            raise AssertionError("prepare_feedback opened a socket")

        monkeypatch.setattr(socket, "create_connection", refuse)
        monkeypatch.setattr(socket.socket, "connect", refuse)

        result = tools.prepare_feedback_tool(
            summary="The check command stopped and said nothing",
            category="bug",
            impact="minor",
        )

        assert result["ok"] is True
        assert result["warnings"] == []
        assert not (state_home / ".s0ma" / "feedback-token").exists()

    def test_the_context_carries_the_calling_client_over_a_session(
        self, state_home: Path
    ) -> None:
        prepared, _ = _journey(
            elicitation=_elicitation(types.ElicitResult(action="decline"))
        )
        context = prepared["envelope"]["context"]

        assert context["client"]["name"]
        assert context["mcp_protocol_version"]
        assert context["surface"] == {"kind": "tool", "name": "check"}
        assert set(context) <= set(feedback_model.CONTEXT_ALLOWED_KEYS)

    def test_it_refuses_a_report_no_service_could_accept(
        self, state_home: Path
    ) -> None:
        result = tools.prepare_feedback_tool(
            summary="x" * 401, category="bug", impact="minor"
        )

        assert result["ok"] is False
        assert result["code"] == "SCHEMA_INVALID"
        assert result["problems"]


class TestApprovalOutcomes:
    """One elicitation round, five honest endings."""

    def test_accept_sends_and_relays_a_matching_receipt(
        self, enrolled: Path, sent: list[dict[str, Any]]
    ) -> None:
        prepared, result = _journey(
            elicitation=_elicitation(
                types.ElicitResult(action="accept", content={"send": True})
            )
        )

        assert result["ok"] is True
        assert result["receipt"]["feedback_id"].startswith("fb_")
        assert result["receipt"]["payload_sha256"] == prepared["payload_sha256"]
        assert "contact_ok" not in result
        assert "cannot reply to a report from inside s0ma" in result["message"]
        assert "https://github.com/kn0w-thyself/s0ma/issues" in result["message"]
        assert len(sent) == 1
        wrapper = sent[0]["body"]
        assert wrapper["schema"] == "s0ma-feedback-submission@1"
        assert wrapper["channel"] == "mcp"
        assert wrapper["approval_method"] == "mcp_elicitation"
        assert wrapper["contact_ok"] is False, "S11: always false"
        assert sent[0]["headers"]["Idempotency-Key"]

    def test_accept_leaves_a_receipt_in_the_log_and_no_unsent_draft(
        self, enrolled: Path, sent: list[dict[str, Any]]
    ) -> None:
        _, result = _journey(
            elicitation=_elicitation(
                types.ElicitResult(action="accept", content={"send": True})
            )
        )

        assert result["ok"] is True
        assert _drafts(enrolled) == []
        logged = _receipts(enrolled)
        assert len(logged) == 1
        assert logged[0]["feedback_id"] == result["receipt"]["feedback_id"]
        assert logged[0]["payload_sha256"] == result["receipt"]["payload_sha256"]

    def test_answering_no_inside_the_form_is_a_decline_not_a_send(
        self, enrolled: Path, sent: list[dict[str, Any]]
    ) -> None:
        _, result = _journey(
            elicitation=_elicitation(
                types.ElicitResult(action="accept", content={"send": False})
            )
        )

        assert result["ok"] is False
        assert result["code"] == "APPROVAL_DECLINED"
        assert sent == []
        assert len(_drafts(enrolled)) == 1

    @pytest.mark.parametrize(
        ("action", "code"),
        [("decline", "APPROVAL_DECLINED"), ("cancel", "APPROVAL_CANCELLED")],
    )
    def test_decline_and_cancel_save_the_draft_and_send_nothing(
        self,
        enrolled: Path,
        sent: list[dict[str, Any]],
        action: str,
        code: str,
    ) -> None:
        _, result = _journey(
            elicitation=_elicitation(types.ElicitResult(action=action))
        )

        assert result["ok"] is False
        assert result["code"] == code
        assert sent == []
        drafts = _drafts(enrolled)
        assert len(drafts) == 1
        assert drafts[0]["draft_id"] == result["draft_id"]
        assert result["draft_id"] in result["remediation"]

    def test_a_client_without_elicitation_gets_the_refusal_path(
        self, enrolled: Path, sent: list[dict[str, Any]]
    ) -> None:
        """FD-6: no trustworthy approval interaction, no MCP submission."""
        _, result = _journey(elicitation=None)

        assert result["ok"] is False
        assert result["code"] == "APPROVAL_UNAVAILABLE"
        assert result["remediation"] == (
            f"run: s0ma feedback submit {result['draft_id']}"
        )
        assert sent == []
        assert len(_drafts(enrolled)) == 1
        assert _drafts(enrolled)[0]["draft_id"] == result["draft_id"]

    def test_the_user_reads_the_exact_report_before_approving(
        self, enrolled: Path, sent: list[dict[str, Any]]
    ) -> None:
        """Trust rule 3: the approval question carries the real data."""
        callback = _elicitation(types.ElicitResult(action="decline"))
        prepared, _ = _journey(elicitation=callback)

        asked = callback.seen[0]  # type: ignore[attr-defined]
        message = str(asked.message)
        envelope = prepared["envelope"]
        assert "Send exactly this feedback data" in message
        assert envelope["summary"] in message
        assert envelope["actual"] in message
        for step in envelope["reproduction"]:
            assert step in message
        assert "payload" not in message.lower()
        assert "contact" not in message.lower()
        assert "cannot reply to a report from inside s0ma" in message
        schema = asked.requestedSchema
        assert set(schema["properties"]) == {"send"}, "S11: no contact field"


class TestTheDataIsTheApprovedData:
    """Approved == transmitted == stored == receipt, or nothing happens."""

    def test_hash_continuity_holds_from_prepare_to_receipt(
        self, enrolled: Path, sent: list[dict[str, Any]]
    ) -> None:
        prepared, result = _journey(
            elicitation=_elicitation(
                types.ElicitResult(action="accept", content={"send": True})
            )
        )

        transmitted = sent[0]["body"]["envelope"]
        assert transmitted == prepared["envelope"]
        assert feedback_model.payload_sha256(transmitted) == (
            prepared["payload_sha256"]
        )
        assert result["receipt"]["payload_sha256"] == prepared["payload_sha256"]

    def test_an_edited_report_is_refused_before_anyone_is_asked(
        self, enrolled: Path, sent: list[dict[str, Any]]
    ) -> None:
        callback = _elicitation(
            types.ElicitResult(action="accept", content={"send": True})
        )

        def tamper(prepared: dict[str, Any]) -> dict[str, Any]:
            edited = dict(prepared["envelope"])
            edited["summary"] = "Something the user never wrote"
            return {
                "envelope": edited,
                "payload_sha256": prepared["payload_sha256"],
            }

        _, result = _journey(elicitation=callback, submit_with=tamper)

        assert result["ok"] is False
        assert result["code"] == "HASH_MISMATCH"
        assert "prepare_feedback" in result["remediation"]
        assert callback.seen == []  # type: ignore[attr-defined]
        assert sent == []
        assert _drafts(enrolled) == []

    def test_an_unknown_field_cannot_ride_along_under_a_stale_fingerprint(
        self, enrolled: Path, sent: list[dict[str, Any]]
    ) -> None:
        def smuggle(prepared: dict[str, Any]) -> dict[str, Any]:
            edited = dict(prepared["envelope"])
            edited["transcript"] = "everything the user said today"
            return {
                "envelope": edited,
                "payload_sha256": prepared["payload_sha256"],
            }

        _, result = _journey(
            elicitation=_elicitation(
                types.ElicitResult(action="accept", content={"send": True})
            ),
            submit_with=smuggle,
        )

        assert result["ok"] is False
        assert result["code"] == "HASH_MISMATCH"
        assert sent == []

    def test_a_wrong_fingerprint_names_the_right_one(
        self, enrolled: Path, sent: list[dict[str, Any]]
    ) -> None:
        def restamp(prepared: dict[str, Any]) -> dict[str, Any]:
            return {
                "envelope": prepared["envelope"],
                "payload_sha256": "sha256:" + "0" * 64,
            }

        _, result = _journey(
            elicitation=_elicitation(
                types.ElicitResult(action="accept", content={"send": True})
            ),
            submit_with=restamp,
        )

        assert result["ok"] is False
        assert result["code"] == "HASH_MISMATCH"
        assert result["expected_payload_sha256"].startswith("sha256:")
        assert sent == []


class TestFailuresKeepTheUsersWords:
    """Feedback is never load-bearing, and never silently lost."""

    def test_a_transport_failure_preserves_the_draft_and_stays_structured(
        self, enrolled: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def unreachable(*args: Any, **kwargs: Any) -> feedback_client.FeedbackResult:
            return feedback_client.FeedbackResult(
                ok=False,
                code=feedback_client.CODE_UNREACHABLE,
                message="The s0ma feedback service could not be reached.",
                remediation="Try again when the machine is back online.",
            )

        monkeypatch.setattr(feedback_client, "request_json", unreachable)

        _, result = _journey(
            elicitation=_elicitation(
                types.ElicitResult(action="accept", content={"send": True})
            )
        )

        assert result["ok"] is False
        assert result["code"] == "NETWORK_UNREACHABLE"
        assert result["error"]
        assert result["remediation"]
        drafts = _drafts(enrolled)
        assert len(drafts) == 1
        assert drafts[0]["draft_id"] == result["draft_id"]
        assert _receipts(enrolled) == []

    def test_a_machine_with_no_token_mints_only_after_the_user_accepts(
        self,
        state_home: Path,
        wire: list[dict[str, Any]],
        sent: list[dict[str, Any]],
    ) -> None:
        """S9: approval first, then the mint, then the report."""
        requests_when_asked: list[int] = []
        answer = types.ElicitResult(action="accept", content={"send": True})

        async def callback(
            context: Any, params: types.ElicitRequestParams
        ) -> types.ElicitResult:
            requests_when_asked.append(len(wire))
            return answer

        prepared, result = _journey(elicitation=callback)

        assert requests_when_asked == [0], "nothing is requested before approval"
        assert result["ok"] is True
        assert [entry["url"].endswith(TOKEN_PATH) for entry in wire] == [True, False]
        assert wire[0]["bearer"] is None
        assert wire[0]["body"] is None
        assert sent[0]["bearer"] == MINTED_TOKEN
        assert sent[0]["body"]["envelope"] == prepared["envelope"]
        stored = json.loads(
            (state_home / ".s0ma" / "feedback-token").read_text(encoding="utf-8")
        )
        assert stored["token"] == MINTED_TOKEN
        assert _drafts(state_home) == []

    @pytest.mark.parametrize("action", ["decline", "cancel"])
    def test_a_machine_with_no_token_that_declines_asks_nothing(
        self,
        state_home: Path,
        wire: list[dict[str, Any]],
        sent: list[dict[str, Any]],
        action: str,
    ) -> None:
        _, result = _journey(elicitation=_elicitation(types.ElicitResult(action=action)))

        assert result["ok"] is False
        assert wire == []
        assert not (state_home / ".s0ma" / "feedback-token").exists()
        assert len(_drafts(state_home)) == 1

    def test_a_machine_with_no_token_and_no_approval_form_asks_nothing(
        self,
        state_home: Path,
        wire: list[dict[str, Any]],
        sent: list[dict[str, Any]],
    ) -> None:
        _, result = _journey(elicitation=None)

        assert result["ok"] is False
        assert result["code"] == "APPROVAL_UNAVAILABLE"
        assert wire == []
        assert not (state_home / ".s0ma" / "feedback-token").exists()

    def test_a_mint_that_fails_keeps_the_draft_and_says_so_plainly(
        self, state_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[str] = []

        def busy(
            method: str, url: str, **kwargs: Any
        ) -> feedback_client.FeedbackResult:
            calls.append(url)
            return feedback_client.FeedbackResult(
                ok=False,
                code="RATE_LIMITED",
                status_code=429,
                retry_after=900,
                remediation="Too many keyless mints from this address.",
            )

        monkeypatch.setattr(feedback_client, "request_json", busy)

        _, result = _journey(
            elicitation=_elicitation(
                types.ElicitResult(action="accept", content={"send": True})
            )
        )

        assert result["ok"] is False
        assert result["code"] == "RATE_LIMITED"
        assert result["retry_after"] == 900
        assert "nothing was sent" in result["error"]
        assert "in about 15 minutes" in result["remediation"]
        assert "keyless" not in result["remediation"]
        assert len(calls) == 1 and calls[0].endswith(TOKEN_PATH)
        drafts = _drafts(state_home)
        assert len(drafts) == 1
        assert drafts[0]["draft_id"] == result["draft_id"]
        assert not (state_home / ".s0ma" / "feedback-token").exists()

    def test_a_paused_service_keeps_the_draft_and_shows_its_words(
        self, enrolled: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        remediation = (
            "Sending reports is paused. Your report is kept as a draft on your "
            "machine; you can open an issue at "
            "https://github.com/kn0w-thyself/s0ma/issues."
        )
        calls: list[str] = []

        def paused(
            method: str, url: str, **kwargs: Any
        ) -> feedback_client.FeedbackResult:
            calls.append(url)
            return feedback_client._server_failure(  # noqa: SLF001 - the engine's shape
                {"ok": False, "code": "FEEDBACK_PAUSED", "remediation": remediation},
                503,
                None,
            )

        monkeypatch.setattr(feedback_client, "request_json", paused)

        _, result = _journey(
            elicitation=_elicitation(
                types.ElicitResult(action="accept", content={"send": True})
            )
        )

        assert result["ok"] is False
        assert result["code"] == "FEEDBACK_PAUSED"
        assert result["remediation"] == remediation
        assert len(calls) == 1, "no mint and no retry after a pause"
        assert len(_drafts(enrolled)) == 1

    def test_a_direct_python_call_never_sends_without_an_approval(
        self, enrolled: Path, sent: list[dict[str, Any]]
    ) -> None:
        """The injected approval defaults to absent, and absent means no."""
        prepared = tools.prepare_feedback_tool(**REPORT)

        result = tools.submit_feedback_tool(
            envelope=prepared["envelope"],
            payload_sha256=prepared["payload_sha256"],
        )

        assert result["ok"] is False
        assert result["code"] == "APPROVAL_UNAVAILABLE"
        assert sent == []


class TestTheServedSurface:
    """The client-visible contract: FD-5 annotations and no forged approval."""

    def test_annotations_match_the_authored_attributes(self) -> None:
        served = {
            tool.name: tool
            for tool in asyncio.run(create_server().list_tools())
            if tool.name in {"prepare_feedback", "submit_feedback"}
        }
        assert set(served) == {"prepare_feedback", "submit_feedback"}

        prepare = served["prepare_feedback"].annotations
        assert prepare is not None
        assert (
            prepare.readOnlyHint,
            prepare.destructiveHint,
            prepare.idempotentHint,
            prepare.openWorldHint,
        ) == (True, None, None, False)

        submit = served["submit_feedback"].annotations
        assert submit is not None
        assert (
            submit.readOnlyHint,
            submit.destructiveHint,
            submit.idempotentHint,
            submit.openWorldHint,
        ) == (False, False, True, True)

    def test_the_authored_attributes_are_the_only_source_of_those_hints(
        self,
    ) -> None:
        """F-M3-4 parity: the .s0ma source, not the factory, decides."""
        authored = {
            "prepare_feedback": ["readOnlyHint=true", "openWorldHint=false"],
            "submit_feedback": [
                "readOnlyHint=false",
                "destructiveHint=false",
                "idempotentHint=true",
                "openWorldHint=true",
            ],
        }
        for served_name, entries in authored.items():
            declaration = getattr(tools, f"{served_name}_tool")
            assert declaration.__component__.metadata[
                "mcp_tool_annotations"
            ] == entries

    def test_submit_carries_the_always_ask_hint_and_prepare_does_not(
        self,
    ) -> None:
        served = {tool.name: tool for tool in asyncio.run(create_server().list_tools())}

        assert served["submit_feedback"].meta == {
            "anthropic/requiresUserInteraction": True
        }
        assert served["prepare_feedback"].meta is None

    def test_a_client_cannot_reach_the_injected_interaction_parameters(
        self,
    ) -> None:
        """An agent that could pass mcp_approval could skip the user."""
        served = {tool.name: tool for tool in asyncio.run(create_server().list_tools())}

        assert set(served["submit_feedback"].inputSchema["properties"]) == {
            "envelope",
            "payload_sha256",
        }
        properties = set(served["prepare_feedback"].inputSchema["properties"])
        assert "mcp_client" not in properties
        assert "mcp_approval" not in properties
        assert served["prepare_feedback"].inputSchema["required"] == [
            "summary",
            "category",
            "impact",
        ]

    def test_the_served_vocabulary_is_the_contract_vocabulary(self) -> None:
        """The Literal enums mirror §4; drift here is a contract change."""
        served = {tool.name: tool for tool in asyncio.run(create_server().list_tools())}
        properties = served["prepare_feedback"].inputSchema["properties"]

        assert properties["category"]["enum"] == list(feedback_model.CATEGORIES)
        assert properties["impact"]["enum"] == list(feedback_model.IMPACTS)

    def test_every_feedback_result_is_common_envelope_data(
        self, enrolled: Path, sent: list[dict[str, Any]]
    ) -> None:
        prepared, result = _journey(
            elicitation=_elicitation(types.ElicitResult(action="decline"))
        )

        for document in (prepared, result):
            assert document["schema"] == TOOL_RESULT_SCHEMA
            assert isinstance(document["ok"], bool)
            assert isinstance(document["next_actions"], list)
        assert prepared["next_actions"][0]["tool"] == "submit_feedback"
        assert prepared["next_actions"][0]["arguments"] == {
            "envelope": prepared["envelope"],
            "payload_sha256": prepared["payload_sha256"],
        }
        assert result["next_actions"] == []

    def test_the_tool_descriptions_stay_inside_the_four_line_budget(
        self,
    ) -> None:
        """0.14 surface budget §10.4: tool descriptions are ≤ 4 lines."""
        served = {tool.name: tool for tool in asyncio.run(create_server().list_tools())}

        for name in ("prepare_feedback", "submit_feedback"):
            description = served[name].description or ""
            lines = [line for line in description.splitlines() if line.strip()]
            assert len(lines) <= 4, f"{name} description is {len(lines)} lines"
            assert "payload" not in description.lower().replace(
                "payload_sha256", ""
            )


#: S13's forbidden words, as a person would read them. ``key`` is matched as
#: a word, so an ``Idempotency-Key`` header (never shown) is not a hit.
FORBIDDEN_WORDS = re.compile(
    r"\blicen[cs]e|\bkeys?\b|\baccounts?\b|\bentitle|\banonymous|payload",
    re.IGNORECASE,
)


def _readable(document: dict[str, Any]) -> list[str]:
    """The fields of a tool result that a person or an agent reads as prose."""
    texts = [
        str(document[name])
        for name in ("error", "remediation", "message")
        if document.get(name)
    ]
    texts.extend(str(warning) for warning in document.get("warnings") or [])
    request = document.get("approval_request") or {}
    texts.extend(str(value) for value in request.values())
    return texts


def test_no_feedback_tool_text_says_a_forbidden_word(
    state_home: Path,
    wire: list[dict[str, Any]],
    sent: list[dict[str, Any]],
) -> None:
    """S13: no license, key, account, entitlement, anonymous or payload."""
    shown: list[str] = []
    callback = _elicitation(types.ElicitResult(action="decline"))
    prepared, declined = _journey(elicitation=callback)
    shown += _readable(prepared) + _readable(declined)
    shown.append(str(callback.seen[0].message))  # type: ignore[attr-defined]
    shown += _readable(_journey(elicitation=None)[1])
    shown += _readable(
        _journey(
            elicitation=_elicitation(
                types.ElicitResult(action="accept", content={"send": True})
            )
        )[1]
    )
    preview = tools.submit_feedback_tool(
        envelope=prepared["envelope"],
        payload_sha256=prepared["payload_sha256"],
        mcp_approval={"action": "preview"},
    )
    shown += _readable(preview)
    served = {tool.name: tool for tool in asyncio.run(create_server().list_tools())}
    for name in ("prepare_feedback", "submit_feedback"):
        shown.append(
            (served[name].description or "").replace("payload_sha256", "")
        )

    # Assigned and restored by hand rather than through monkeypatch: the
    # ``sent`` fixture already replaced this function, and monkeypatch would
    # put that fake back at teardown, after ``sent`` restored the original.
    in_place = feedback_client.request_json
    try:
        for refusal in (
            feedback_client.FeedbackResult(ok=False, code="RATE_LIMITED", retry_after=60),
            feedback_client.FeedbackResult(ok=False, code="NETWORK_UNREACHABLE"),
        ):
            (state_home / ".s0ma" / "feedback-token").unlink(missing_ok=True)
            feedback_client.request_json = (  # type: ignore[assignment]
                lambda *args, answer=refusal, **kwargs: answer
            )
            shown += _readable(
                _journey(
                    elicitation=_elicitation(
                        types.ElicitResult(action="accept", content={"send": True})
                    )
                )[1]
            )
    finally:
        feedback_client.request_json = in_place  # type: ignore[assignment]

    assert len(shown) > 10
    for text in shown:
        assert not FORBIDDEN_WORDS.search(text), text
