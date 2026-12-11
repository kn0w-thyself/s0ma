"""FB-M6: the token store and the HTTPS client (contract §2, §3, §8, r3/r4).

No test here touches a real network. A threaded ``http.server`` on
127.0.0.1 plays the control plane: it implements the contract's four
endpoints, the D-5 error shape, idempotent replay, and the r4 rulings
(a listing omits deleted reports; a replay reports the row's *current*
status). Tests that need a specific failure queue a canned response.

The rules held here as executable facts:

* the request body is the r3 submission wrapper, and nothing else;
* hash continuity — approved == transmitted == stored == receipt — and a
  receipt that confirms a different hash is a failure, never a success;
* a failure returns a structured result and the draft survives; retrying
  with the same key replays rather than files a second report;
* the server's ``code`` is always surfaced; its ``remediation`` is shown
  verbatim for the codes that carry specifics, unless it names a license,
  an account, an entitlement or enrollment, while a refused token, a limit
  and an unknown report are said in the client's own words; transport
  failures speak in contract §12's voice;
* a token is minted with no credential and no body, only when an approved
  report needs one; a file token refused while sending is replaced once
  and the report sent once more under the same ``Idempotency-Key``; a
  refused token while listing or deleting gets no further request; an
  environment token is never replaced; listing and deleting with no token
  ask nothing;
* the token is stored owner-only, and the plaintext never appears in a
  result's ``repr`` or a stored log;
* importing the engine and working locally opens no socket at all — only
  an explicit client call does.

Every test runs against an isolated HOME (``isolated_home`` is autouse), so
no test can read or write the developer's real ``~/.s0ma``.
"""

from __future__ import annotations

import importlib
import inspect
import json
import os
import re
import socket
import stat
import sys
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any

import pytest

from s0ma_dsl.feedback import client as client_module
from s0ma_dsl.feedback.client import (
    CODE_HASH_MISMATCH,
    CODE_INVALID_RESPONSE,
    CODE_LIKELY_RECEIVED,
    CODE_NOTHING_SENT,
    CODE_PAUSED,
    CODE_SERVER_ERROR,
    CODE_TIMEOUT,
    CODE_UNREACHABLE,
    DEFAULT_TIMEOUT_SECONDS,
    SUBMISSION_SCHEMA,
    WRAPPER_FIELDS,
    FeedbackResult,
    build_submission,
    delete_report,
    list_reports,
    mint_token,
    submit,
    user_agent,
)
from s0ma_dsl.feedback.drafts import (
    load_draft,
    new_idempotency_key,
    save_draft,
)
from s0ma_dsl.feedback.model import (
    BODY_MAX_BYTES,
    RECEIPT_SCHEMA,
    FeedbackEnvelope,
    FeedbackPrivacy,
    build_envelope,
    canonical_bytes,
    payload_sha256,
)
from s0ma_dsl.feedback.tokens import (
    DEFAULT_CP_HOST,
    ISSUE_TRACKER_URL,
    TOKEN_ABSENT,
    TOKEN_ENV_VAR,
    TOKEN_UNREADABLE,
    base_url,
    clear_token,
    mint,
    read_token,
    token_path,
    write_token,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

#: A fixed "now" so expiry assertions never depend on the wall clock.
NOW = 1_787_850_000_000

#: A feedback token the fake control plane accepts. Its ``s0ma_fb_``
#: prefix is the contract §2.2 format.
TEST_TOKEN = "s0ma_fb_Zm9ydGhlZmFrZWNvbnRyb2xwbGFuZW9ubHlfMDAx"

#: The stem of every token the fake control plane mints; each mint appends
#: its own serial, so a replaced token is visibly a different one.
MINTED_STEM = "s0ma_fb_bWludGVkYnl0aGVmYWtlcGxhbmU"


def minted_token(serial: int) -> str:
    """The token the fake control plane hands out on its *serial*-th mint."""
    return f"{MINTED_STEM}{serial:04d}"

PROXY_VARS = (
    "http_proxy",
    "HTTP_PROXY",
    "https_proxy",
    "HTTPS_PROXY",
    "all_proxy",
    "ALL_PROXY",
)


@pytest.fixture(autouse=True)
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point HOME (and ``%USERPROFILE%``) at a throwaway directory."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv(TOKEN_ENV_VAR, raising=False)
    monkeypatch.delenv("S0MA_CP_HOST", raising=False)
    return home


# ---------------------------------------------------------------------------
# The fake control plane
# ---------------------------------------------------------------------------


@dataclass
class Recorded:
    """One request the fake control plane received."""

    method: str
    path: str
    headers: dict[str, str]
    body: bytes

    def header(self, name: str) -> str:
        """Header value by case-insensitive name (HTTP headers are)."""
        return self.headers.get(name.lower(), "")

    def json(self) -> dict[str, Any]:
        """The request body, decoded."""
        document: dict[str, Any] = json.loads(self.body.decode("utf-8"))
        return document


@dataclass
class Canned:
    """A response forced onto the next request, whatever it asks for."""

    status: int
    body: object = None
    headers: dict[str, str] = field(default_factory=dict)
    delay: float = 0.0


@dataclass
class Plane:
    """The fake control plane's state and the assertions' way into it."""

    base: str = ""
    requests: list[Recorded] = field(default_factory=list)
    rows: dict[str, dict[str, Any]] = field(default_factory=dict)
    receipts: dict[str, dict[str, Any]] = field(default_factory=dict)
    queued: list[Canned] = field(default_factory=list)
    mints: int = 0
    refused: set[str] = field(default_factory=set)
    clock: int = NOW
    serial: int = 0

    def queue(
        self,
        status: int,
        body: object = None,
        headers: dict[str, str] | None = None,
        delay: float = 0.0,
    ) -> None:
        """Force the next request's response."""
        self.queued.append(Canned(status, body, dict(headers or {}), delay))

    def next_id(self) -> str:
        """A new server-side feedback id (contract §6: ``fb_`` + hex)."""
        self.serial += 1
        return f"fb_{self.serial:032x}"

    def feedback_requests(self) -> list[Recorded]:
        """Every request that was not a mint."""
        return [request for request in self.requests if request.path != "/api/feedback/token"]

    def live_rows(self) -> list[dict[str, Any]]:
        """Rows a listing may show — deleted reports are absent (r4 item 3)."""
        rows = [row for row in self.rows.values() if row["status"] != "deleted"]
        return sorted(rows, key=lambda row: row["received_ts"], reverse=True)


def _error(code: str, remediation: str) -> dict[str, Any]:
    """The D-5 structured-error body every refusal carries."""
    return {"ok": False, "code": code, "remediation": remediation}


class _Handler(BaseHTTPRequestHandler):
    """The contract's four endpoints, just real enough to hold a client."""

    protocol_version = "HTTP/1.1"

    # Silence the per-request stderr logging; pytest output stays readable.
    def log_message(self, fmt: str, *args: object) -> None:  # noqa: A002
        return

    @property
    def _plane(self) -> Plane:
        return self.server.plane  # type: ignore[attr-defined]

    def _send(self, status: int, body: bytes, headers: dict[str, str]) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            # The client timed out and walked away. That is the scenario
            # under test, not a failure of the fake.
            return

    def _json(
        self, status: int, payload: object, headers: dict[str, str] | None = None
    ) -> None:
        self._send(status, json.dumps(payload).encode("utf-8"), headers or {})

    def _bearer(self) -> str:
        value = self.headers.get("Authorization", "")
        return value[len("Bearer ") :] if value.startswith("Bearer ") else ""

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler's API
        self._dispatch("POST")

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler's API
        self._dispatch("GET")

    def do_DELETE(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler's API
        self._dispatch("DELETE")

    def _dispatch(self, method: str) -> None:
        plane = self._plane
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        path = self.path.split("?", 1)[0]
        plane.requests.append(
            Recorded(
                method=method,
                path=path,
                headers={key.lower(): value for key, value in self.headers.items()},
                body=raw,
            )
        )
        if plane.queued:
            canned = plane.queued.pop(0)
            if canned.delay:
                time.sleep(canned.delay)
            if isinstance(canned.body, bytes):
                self._send(canned.status, canned.body, canned.headers)
            else:
                self._json(canned.status, canned.body, canned.headers)
            return
        if method == "POST" and path == "/api/feedback/token":
            self._mint()
        elif method == "POST" and path == "/api/feedback":
            self._submit(raw)
        elif method == "GET" and path == "/api/feedback":
            self._list()
        elif method == "DELETE" and path.startswith("/api/feedback/"):
            self._delete(path.rsplit("/", 1)[-1])
        else:
            self._json(404, _error("NOT_FOUND", "Check the address."))

    def _mint(self) -> None:
        plane = self._plane
        if "Authorization" in self.headers:
            # S1: a header that is present stays on the keyed path.
            self._json(401, _error("INVALID_KEY", "The keyed path refused this."))
            return
        plane.mints += 1
        token = minted_token(plane.mints)
        self._json(
            200,
            {
                "ok": True,
                "token": token,
                "token_prefix": token[:12],
                "expires_ts": plane.clock + 180 * 86_400_000,
                # r2 item 1: scopes are a JSON array on the wire.
                "scopes": ["feedback:write", "feedback:delete-own"],
            },
        )

    def _feedback_token_ok(self) -> bool:
        bearer = self._bearer()
        if bearer.startswith("s0ma_fb_") and bearer not in self._plane.refused:
            return True
        self._json(401, _error("INVALID_TOKEN", "The service did not take this token."))
        return False

    def _submit(self, raw: bytes) -> None:
        plane = self._plane
        if not self._feedback_token_ok():
            return
        key = self.headers.get("Idempotency-Key")
        if not key:
            self._json(400, _error("BAD_REQUEST", "Send an Idempotency-Key header."))
            return
        if len(raw) > BODY_MAX_BYTES:
            self._json(413, _error("PAYLOAD_TOO_LARGE", "Shorten the report."))
            return
        try:
            wrapper = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._json(400, _error("BAD_REQUEST", "Send valid JSON."))
            return
        if not isinstance(wrapper, dict) or set(wrapper) - set(WRAPPER_FIELDS):
            self._json(400, _error("SCHEMA_INVALID", "Send the documented fields."))
            return
        if wrapper.get("schema") != SUBMISSION_SCHEMA:
            self._json(400, _error("SCHEMA_INVALID", "Send a supported schema."))
            return
        if key in plane.receipts:
            if plane.receipts[key]["_bearer"] != self._bearer():
                # r4 item 5: another reporter's key is a 400, never a receipt.
                self._json(400, _error("BAD_REQUEST", "Send a fresh Idempotency-Key."))
                return
            replay = {k: v for k, v in plane.receipts[key].items() if k != "_bearer"}
            # r4 item 4: a replay reports the row's CURRENT status.
            replay["status"] = plane.rows[replay["feedback_id"]]["status"]
            replay["replayed"] = True
            self._json(200, replay)
            return
        envelope = wrapper["envelope"]
        digest = payload_sha256(envelope)
        feedback_id = plane.next_id()
        plane.rows[feedback_id] = {
            "feedback_id": feedback_id,
            "received_ts": plane.clock,
            "category": envelope.get("category", ""),
            "impact": envelope.get("impact", ""),
            "summary": envelope.get("summary", ""),
            "status": "received",
            "payload_sha256": digest,
            "envelope": envelope,
            "channel": wrapper.get("channel"),
            "approval_method": wrapper.get("approval_method"),
            "contact_ok": wrapper.get("contact_ok", False),
        }
        receipt = {
            "schema": RECEIPT_SCHEMA,
            "ok": True,
            "feedback_id": feedback_id,
            "received_ts": plane.clock,
            "payload_sha256": digest,
            "status": "received",
        }
        plane.receipts[key] = {**receipt, "_bearer": self._bearer()}
        self._json(200, receipt)

    def _list(self) -> None:
        if not self._feedback_token_ok():
            return
        rows = [
            {
                "feedback_id": row["feedback_id"],
                "received_ts": row["received_ts"],
                "category": row["category"],
                "impact": row["impact"],
                "summary": row["summary"],
                "status": row["status"],
            }
            for row in self._plane.live_rows()
        ]
        self._json(200, {"ok": True, "count": len(rows), "reports": rows})

    def _delete(self, feedback_id: str) -> None:
        if not self._feedback_token_ok():
            return
        row = self._plane.rows.get(feedback_id)
        if row is None or row["status"] == "deleted":
            # Ownership failure and non-existence are indistinguishable.
            self._json(404, _error("NOT_FOUND", "Check the id with `s0ma feedback list`."))
            return
        row["status"] = "deleted"
        # r5 item 2: deletion blanks the denormalized summary too.
        row["summary"] = ""
        row["envelope"] = None
        self._json(200, {"ok": True, "feedback_id": feedback_id, "status": "deleted"})


class _Server(ThreadingHTTPServer):
    """A control plane that shrugs at a client which walked away."""

    daemon_threads = True

    def handle_error(self, request: object, client_address: object) -> None:
        return


@pytest.fixture
def plane(monkeypatch: pytest.MonkeyPatch) -> Iterator[Plane]:
    """A running fake control plane on 127.0.0.1, torn down after the test."""
    for name in PROXY_VARS:
        monkeypatch.delenv(name, raising=False)
    # Belt and braces: no proxy may intercept the loopback requests.
    monkeypatch.setenv("no_proxy", "*")
    monkeypatch.setenv("NO_PROXY", "*")

    state = Plane()
    server = _Server(("127.0.0.1", 0), _Handler)
    server.plane = state  # type: ignore[attr-defined]
    # A short poll interval: the default makes every teardown wait half a
    # second, and this fixture runs dozens of times.
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    )
    thread.start()
    host, port = server.server_address[0], server.server_address[1]
    state.base = f"http://{host}:{port}"
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.fixture
def enrolled(plane: Plane) -> Plane:
    """A machine already holding a stored feedback token for *plane*."""
    write_token(token=TEST_TOKEN, expires_ts=NOW + 86_400_000, cp_host=plane.base)
    return plane


def an_envelope(summary: str = "the check command explained nothing") -> FeedbackEnvelope:
    """One valid envelope, rich enough that a lossy transport would show."""
    result = build_envelope(
        category="friction",
        impact="degraded",
        summary=summary,
        expected="a reason for the refusal",
        actual="one line, no reason — and a naïve ünicode summary ✓",
        reproduction=["run s0ma new project", "run s0ma check"],
        context={"cohort": "beta", "os": "macos", "python": "3.11"},
        privacy=FeedbackPrivacy(redacted={"paths": 2}),
    )
    assert result.ok, result.problems
    assert result.envelope is not None
    return result.envelope


def send(
    plane: Plane, envelope: FeedbackEnvelope | None = None, **overrides: Any
) -> FeedbackResult:
    """Submit one report to *plane* with the defaults these tests share."""
    arguments: dict[str, Any] = {
        "idempotency_key": new_idempotency_key(),
        "channel": "cli",
        "approval_method": "cli_tty",
        "cp_host": plane.base,
    }
    arguments.update(overrides)
    return submit(envelope if envelope is not None else an_envelope(), **arguments)


# ---------------------------------------------------------------------------
# The submission wrapper (contract r3)
# ---------------------------------------------------------------------------


def test_the_wrapper_carries_the_envelope_and_the_five_request_facts() -> None:
    envelope = an_envelope()
    wrapper = build_submission(
        envelope,
        channel="mcp",
        approval_method="mcp_elicitation",
        created_ts=NOW,
    )
    assert set(wrapper) == set(WRAPPER_FIELDS)
    assert wrapper["schema"] == SUBMISSION_SCHEMA
    assert wrapper["envelope"] == envelope.to_payload()
    assert wrapper["channel"] == "mcp"
    assert wrapper["created_ts"] == NOW
    assert wrapper["approval_method"] == "mcp_elicitation"
    assert wrapper["contact_ok"] is False, "S11: no surface asks, so it is always false"


def test_no_caller_can_ask_for_contact_any_more() -> None:
    """S11: the wrapper builder and the transport take no contact answer."""
    assert "contact_ok" not in inspect.signature(build_submission).parameters
    assert "contact_ok" not in inspect.signature(submit).parameters


def test_the_hash_covers_the_envelope_alone_not_the_wrapper() -> None:
    envelope = an_envelope()
    wrapper = build_submission(envelope, channel="cli", approval_method="cli_tty")
    assert payload_sha256(wrapper["envelope"]) == envelope.payload_sha256()
    assert payload_sha256(wrapper) != envelope.payload_sha256()


def test_a_created_ts_is_minted_when_the_caller_gives_none() -> None:
    before = int(time.time() * 1000)
    wrapper = build_submission(an_envelope(), channel="cli", approval_method="cli_tty")
    assert before <= wrapper["created_ts"] <= int(time.time() * 1000)


@pytest.mark.parametrize(
    ("channel", "approval_method"),
    [("web", "cli_tty"), ("email", "cli_tty"), ("cli", "trust_me"), ("cli", "")],
)
def test_a_wrapper_fact_outside_the_frozen_vocabulary_is_a_bug_not_a_request(
    channel: str, approval_method: str
) -> None:
    with pytest.raises(ValueError, match="must be one of"):
        build_submission(an_envelope(), channel=channel, approval_method=approval_method)


# ---------------------------------------------------------------------------
# Submitting
# ---------------------------------------------------------------------------


def test_a_submission_sends_the_wrapper_and_returns_a_matching_receipt(
    enrolled: Plane,
) -> None:
    envelope = an_envelope()
    key = new_idempotency_key()

    result = send(enrolled, envelope, idempotency_key=key)

    assert result.ok is True
    assert result.status_code == 200
    assert result.receipt is not None
    assert result.receipt.status == "received"
    assert result.receipt.replayed is False
    assert result.replayed is False
    assert result.feedback_id == result.receipt.feedback_id

    sent = enrolled.requests[-1]
    assert (sent.method, sent.path) == ("POST", "/api/feedback")
    assert sent.header("Idempotency-Key") == key
    assert sent.header("Content-Type") == "application/json"
    assert sent.header("Authorization") == f"Bearer {TEST_TOKEN}"
    assert sent.header("User-Agent") == user_agent()
    assert sent.header("User-Agent").startswith("s0ma-feedback/")

    body = sent.json()
    assert set(body) == set(WRAPPER_FIELDS)
    assert body["schema"] == SUBMISSION_SCHEMA
    assert body["envelope"] == envelope.to_payload()
    assert body["channel"] == "cli"
    assert body["approval_method"] == "cli_tty"
    assert body["contact_ok"] is False
    assert abs(body["created_ts"] - int(time.time() * 1000)) < 60_000


def test_hash_continuity_holds_from_approval_to_receipt(enrolled: Plane) -> None:
    """Approved == transmitted == stored == receipt (contract §3.4)."""
    envelope = an_envelope()
    approved = envelope.payload_sha256()

    result = send(enrolled, envelope)

    transmitted = payload_sha256(enrolled.requests[-1].json()["envelope"])
    assert result.receipt is not None
    stored = enrolled.rows[result.receipt.feedback_id]["payload_sha256"]
    assert approved == transmitted == stored == result.receipt.payload_sha256


def test_a_receipt_confirming_a_different_report_is_not_a_success(
    enrolled: Plane,
) -> None:
    enrolled.queue(
        200,
        {
            "schema": RECEIPT_SCHEMA,
            "ok": True,
            "feedback_id": "fb_somethingelse",
            "received_ts": NOW,
            "payload_sha256": "sha256:" + "0" * 64,
            "status": "received",
        },
    )

    result = send(enrolled)

    assert result.ok is False
    assert result.code == CODE_HASH_MISMATCH
    assert result.receipt is not None, "the mismatching receipt is kept for diagnosis"
    assert "approved" in result.message


def test_non_ascii_text_survives_the_round_trip_byte_for_byte(
    enrolled: Plane,
) -> None:
    envelope = an_envelope("a naïve summary with ✓ and 日本語")

    result = send(enrolled, envelope)

    assert result.ok is True
    received = enrolled.requests[-1].json()["envelope"]
    assert received["summary"] == envelope.summary
    assert payload_sha256(received) == envelope.payload_sha256()




def test_the_same_key_replays_the_first_receipt_and_files_nothing_new(
    enrolled: Plane,
) -> None:
    key = new_idempotency_key()

    first = send(enrolled, idempotency_key=key)
    second = send(enrolled, idempotency_key=key)

    assert first.ok and second.ok
    assert first.receipt is not None and second.receipt is not None
    assert second.receipt.feedback_id == first.receipt.feedback_id
    assert second.receipt.payload_sha256 == first.receipt.payload_sha256
    assert first.replayed is False
    assert second.replayed is True
    assert len(enrolled.rows) == 1


def test_a_replay_reports_the_rows_current_status(enrolled: Plane) -> None:
    """r4 item 4: a deleted report is never re-announced as received."""
    key = new_idempotency_key()
    first = send(enrolled, idempotency_key=key)
    assert first.receipt is not None
    delete_report(first.receipt.feedback_id, cp_host=enrolled.base)

    replay = send(enrolled, idempotency_key=key)

    assert replay.ok is True
    assert replay.receipt is not None
    assert replay.receipt.replayed is True
    assert replay.receipt.status == "deleted"


def test_a_report_too_large_to_send_is_refused_before_anything_leaves(
    enrolled: Plane,
) -> None:
    # Built directly: the caps validator would refuse this at composition,
    # which is the point — the transport must refuse it too, on its own.
    oversized = FeedbackEnvelope(
        category="bug",
        impact="blocked",
        summary="too much",
        details="日" * 12_000,
        expected="本" * 4_000,
        actual="語" * 4_000,
    )

    result = send(enrolled, oversized)

    assert result.ok is False
    assert result.code == "PAYLOAD_TOO_LARGE"
    assert "too large" in result.message
    assert enrolled.requests == [], "nothing may be sent once it is known too large"


def test_the_cap_is_measured_on_the_whole_body_not_the_envelope_alone(
    enrolled: Plane,
) -> None:
    """r3: the 32 KB limit applies to the wrapper, envelope included."""
    empty = FeedbackEnvelope(
        category="bug", impact="blocked", summary="just under", details=""
    )
    room = BODY_MAX_BYTES - len(canonical_bytes(empty.to_payload()))
    envelope = FeedbackEnvelope(
        category="bug", impact="blocked", summary="just under", details="d" * room
    )
    assert len(canonical_bytes(envelope.to_payload())) == BODY_MAX_BYTES

    result = send(enrolled, envelope)

    assert result.ok is False
    assert result.code == "PAYLOAD_TOO_LARGE"
    assert enrolled.requests == []


def test_the_plans_name_for_deletion_is_the_same_function() -> None:
    assert client_module.delete is delete_report


def test_a_result_serializes_for_a_json_surface(enrolled: Plane) -> None:
    sent = send(enrolled).to_dict()
    assert sent["ok"] is True
    assert sent["receipt"]["schema"] == RECEIPT_SCHEMA
    assert sent["receipt"]["replayed"] is False
    assert sent["status_code"] == 200
    assert "data" not in sent and "token" not in sent

    enrolled.queue(429, _error("RATE_LIMITED", "Try later."), {"Retry-After": "60"})
    refused = send(enrolled).to_dict()
    assert refused == {
        "ok": False,
        "code": "RATE_LIMITED",
        "message": (
            "The s0ma feedback service cannot take a new report right now, "
            "so nothing was sent."
        ),
        "remediation": (
            "Try again in about 1 minute. Your feedback report is kept as a draft "
            "on this machine."
        ),
        "status_code": 429,
        "retry_after": 60,
    }


def test_the_default_timeout_is_the_contracted_ten_seconds() -> None:
    assert DEFAULT_TIMEOUT_SECONDS == 10.0
    for function in (submit, list_reports, delete_report):
        assert (
            inspect.signature(function).parameters["timeout"].default
            == DEFAULT_TIMEOUT_SECONDS
        )


# ---------------------------------------------------------------------------
# Refusals: the server's own words, surfaced verbatim
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "code", "remediation"),
    [
        (413, "PAYLOAD_TOO_LARGE", "Shorten the description and try again."),
        (422, "SENSITIVE_CONTENT", "Remove the credential from the description."),
        (400, "SCHEMA_INVALID", "Choose one of the listed categories."),
        (500, "INTERNAL", "Try again in a few minutes."),
    ],
)
def test_every_refusal_surfaces_its_code_and_remediation_verbatim(
    enrolled: Plane, status: int, code: str, remediation: str
) -> None:
    enrolled.queue(status, _error(code, remediation))

    result = send(enrolled)

    assert result.ok is False
    assert result.code == code
    assert result.remediation == remediation
    assert result.status_code == status
    assert result.message, "a refusal always says something a person can read"
    assert "payload" not in result.message.lower()


def test_a_rate_limit_surfaces_the_retry_after_the_service_sent(
    enrolled: Plane,
) -> None:
    enrolled.queue(
        429,
        _error("RATE_LIMITED", "Wait for the limit to reset, then try again."),
        headers={"Retry-After": "300"},
    )

    result = send(enrolled)

    assert result.ok is False
    assert result.code == "RATE_LIMITED"
    assert result.retry_after == 300
    assert result.status_code == 429


def test_an_unparseable_retry_after_is_simply_absent(enrolled: Plane) -> None:
    enrolled.queue(
        429,
        _error("RATE_LIMITED", "Try later."),
        headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"},
    )
    assert send(enrolled).retry_after is None


def test_a_reply_that_is_not_json_is_reported_not_guessed_at(enrolled: Plane) -> None:
    enrolled.queue(200, b"<html>the wrong door</html>")

    result = send(enrolled)

    assert result.ok is False
    assert result.code == CODE_INVALID_RESPONSE
    assert result.receipt is None


def test_a_json_reply_that_is_not_a_receipt_is_reported(enrolled: Plane) -> None:
    enrolled.queue(200, {"ok": True, "nearly": "a receipt"})

    result = send(enrolled)

    assert result.ok is False
    assert result.code == CODE_INVALID_RESPONSE


def test_an_error_status_without_a_body_still_reads_as_its_code(
    enrolled: Plane,
) -> None:
    enrolled.queue(413, b"")

    result = send(enrolled)

    assert result.ok is False
    assert result.code == "PAYLOAD_TOO_LARGE"
    assert result.remediation is not None


def test_a_five_hundred_without_a_body_reads_as_a_service_problem(
    enrolled: Plane,
) -> None:
    enrolled.queue(500, b"upstream exploded")

    result = send(enrolled)

    assert result.ok is False
    assert result.code == "SERVER_ERROR"
    assert "at its end" in result.message


# ---------------------------------------------------------------------------
# Failures that never reached the service
# ---------------------------------------------------------------------------


def test_a_timeout_returns_a_structured_failure_and_keeps_the_draft(
    enrolled: Plane,
) -> None:
    envelope = an_envelope()
    draft = save_draft(envelope, channel="cli", approval_method="cli_tty")
    enrolled.queue(200, {"ok": True}, delay=0.6)

    result = send(
        enrolled, envelope, idempotency_key=draft.idempotency_key, timeout=0.05
    )

    assert result.ok is False
    assert result.code == CODE_TIMEOUT
    assert result.status_code is None
    assert result.receipt is None
    assert result.remediation is not None
    assert "safe" in result.remediation
    assert load_draft(draft.draft_id) is not None, "the draft is the user's safety net"


def test_the_explicit_retry_after_a_failure_replays_rather_than_duplicates(
    enrolled: Plane,
) -> None:
    """The whole point of storing the key with the draft."""
    envelope = an_envelope()
    draft = save_draft(envelope, channel="cli", approval_method="cli_tty")
    enrolled.queue(200, {"ok": True}, delay=0.6)

    failed = send(
        enrolled, envelope, idempotency_key=draft.idempotency_key, timeout=0.05
    )
    kept = load_draft(draft.draft_id)
    assert failed.ok is False
    assert kept is not None

    first = send(enrolled, kept.envelope, idempotency_key=kept.idempotency_key)
    again = send(enrolled, kept.envelope, idempotency_key=kept.idempotency_key)

    assert first.ok and again.ok
    assert again.replayed is True
    assert len(enrolled.rows) == 1


def test_an_unreachable_service_is_reported_in_plain_language(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in PROXY_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "*")
    # Port 9 is discard; nothing answers on it, and nothing leaves the host.
    write_token(token=TEST_TOKEN, cp_host="http://127.0.0.1:9")

    result = submit(
        an_envelope(),
        idempotency_key=new_idempotency_key(),
        channel="cli",
        approval_method="cli_tty",
        timeout=1.0,
    )

    assert result.ok is False
    # Either refusal flavour is honest here: Windows commonly reports a
    # connection to a closed local port as a timeout rather than an
    # immediate refusal. What must hold is the plain-language reporting.
    assert result.code in {CODE_UNREACHABLE, CODE_TIMEOUT}
    assert result.status_code is None
    assert result.receipt is None
    assert result.message.startswith("The s0ma feedback service")
    assert result.message.endswith("so nothing was sent.")
    assert "payload" not in result.message.lower()
    assert result.remediation is not None
    assert "safe" in result.remediation
    assert "payload" not in result.remediation.lower()


# ---------------------------------------------------------------------------
# Listing and deleting (contract §2, r4 item 3)
# ---------------------------------------------------------------------------


def test_listing_nothing_is_an_empty_answer_not_a_failure(enrolled: Plane) -> None:
    result = list_reports(cp_host=enrolled.base)

    assert result.ok is True
    assert result.reports == ()
    assert (result.data or {})["count"] == 0
    assert enrolled.requests[-1].method == "GET"


def test_listing_returns_typed_rows_newest_first(enrolled: Plane) -> None:
    send(enrolled, an_envelope("first report"))
    enrolled.clock += 1_000
    send(enrolled, an_envelope("second report"))

    result = list_reports(cp_host=enrolled.base)

    assert result.ok is True
    assert [row.summary for row in result.reports] == ["second report", "first report"]
    assert result.reports[0].category == "friction"
    assert result.reports[0].impact == "degraded"
    assert result.reports[0].status == "received"
    assert result.reports[0].feedback_id.startswith("fb_")


def test_a_deleted_report_is_absent_from_the_listing(enrolled: Plane) -> None:
    kept = send(enrolled, an_envelope("kept"))
    gone = send(enrolled, an_envelope("removed"))
    assert gone.receipt is not None and kept.receipt is not None

    deletion = delete_report(gone.receipt.feedback_id, cp_host=enrolled.base)
    listed = list_reports(cp_host=enrolled.base)

    assert deletion.ok is True
    assert deletion.feedback_id == gone.receipt.feedback_id
    assert [row.feedback_id for row in listed.reports] == [kept.receipt.feedback_id]


def test_deleting_an_unknown_report_says_not_found(enrolled: Plane) -> None:
    result = delete_report("fb_0000000000000000", cp_host=enrolled.base)

    assert result.ok is False
    assert result.code == "NOT_FOUND"
    assert result.status_code == 404


def test_deleting_nothing_deletes_nothing(enrolled: Plane) -> None:
    result = delete_report("   ", cp_host=enrolled.base)

    assert result.ok is False
    assert result.code == "BAD_REQUEST"
    assert enrolled.requests == []


def test_a_report_id_is_escaped_into_the_url(enrolled: Plane) -> None:
    delete_report("fb_../../admin", cp_host=enrolled.base)

    assert enrolled.requests[-1].path == "/api/feedback/fb_..%2F..%2Fadmin"


def test_a_listing_that_is_not_a_listing_is_reported(enrolled: Plane) -> None:
    enrolled.queue(200, {"ok": True, "count": 1, "reports": "lots"})
    assert list_reports(cp_host=enrolled.base).code == CODE_INVALID_RESPONSE

    enrolled.queue(200, {"ok": True, "count": 1, "reports": [{"no": "id"}]})
    assert list_reports(cp_host=enrolled.base).code == CODE_INVALID_RESPONSE


# ---------------------------------------------------------------------------
# The token store (contract §2.2, §8)
# ---------------------------------------------------------------------------


def test_a_stored_token_round_trips_with_the_four_contract_keys(
    isolated_home: Path,
) -> None:
    write_token(token=TEST_TOKEN, expires_ts=NOW + 1_000, cp_host="account.example.test")

    document = json.loads(token_path().read_text("utf-8"))
    lookup = read_token()

    assert set(document) == {"token", "token_prefix", "expires_ts", "cp_host"}
    assert document["token_prefix"] == TEST_TOKEN[:12]
    assert token_path() == isolated_home / ".s0ma" / "feedback-token"
    assert lookup.ok is True
    assert lookup.token is not None
    assert lookup.token.token == TEST_TOKEN
    assert lookup.token.cp_host == "account.example.test"
    assert lookup.token.source == "file"


@pytest.mark.skipif(os.name != "posix", reason="POSIX modes; Windows is best-effort")
def test_the_token_file_is_owner_only() -> None:
    write_token(token=TEST_TOKEN)
    assert stat.S_IMODE(token_path().stat().st_mode) == 0o600


def test_the_plaintext_token_never_appears_in_a_repr() -> None:
    write_token(token=TEST_TOKEN, expires_ts=NOW + 1_000)
    lookup = read_token()
    result = FeedbackResult(ok=True, token=lookup.token)

    assert TEST_TOKEN not in repr(lookup)
    assert TEST_TOKEN not in repr(result)
    assert TEST_TOKEN not in json.dumps(result.to_dict())
    assert TEST_TOKEN[:12] in repr(lookup), "the prefix is what people recognise"


def test_the_environment_overrides_the_stored_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    write_token(token="s0ma_fb_from_the_file", cp_host="stored.example.test")
    monkeypatch.setenv(TOKEN_ENV_VAR, "  s0ma_fb_from_the_environment  ")
    monkeypatch.setenv("S0MA_CP_HOST", "env.example.test")

    lookup = read_token()

    assert lookup.token is not None
    assert lookup.token.token == "s0ma_fb_from_the_environment"
    assert lookup.token.cp_host == "env.example.test"
    assert lookup.token.source == "environment"
    assert lookup.token.expires_ts is None


def test_a_token_past_its_recorded_expiry_is_still_the_one_used() -> None:
    """S10: the control plane is the authority, not the local clock."""
    write_token(token=TEST_TOKEN, expires_ts=1)

    lookup = read_token()

    assert lookup.ok is True
    assert lookup.token is not None
    assert lookup.token.token == TEST_TOKEN
    assert "now_ms" not in inspect.signature(read_token).parameters


def test_a_missing_token_reads_as_absent_with_a_reason() -> None:
    lookup = read_token()

    assert lookup.token is None
    assert lookup.reason == TOKEN_ABSENT


@pytest.mark.parametrize(
    "content",
    ["{not json", "[]", '{"token": ""}', '{"token": "x", "expires_ts": "soon"}'],
)
def test_an_unreadable_token_file_reads_as_absent_with_a_reason(content: str) -> None:
    write_token(token=TEST_TOKEN)
    token_path().write_text(content, encoding="utf-8")

    lookup = read_token()

    assert lookup.token is None
    assert lookup.reason == TOKEN_UNREADABLE


def test_the_issue_tracker_is_the_public_one() -> None:
    assert ISSUE_TRACKER_URL == "https://github.com/kn0w-thyself/s0ma/issues"


def test_clearing_the_token_reports_whether_one_was_there() -> None:
    write_token(token=TEST_TOKEN)
    assert clear_token() is True
    assert clear_token() is False
    assert read_token().reason == TOKEN_ABSENT


def test_an_empty_token_is_never_stored() -> None:
    with pytest.raises(ValueError, match="cannot be empty"):
        write_token(token="   ")


# ---------------------------------------------------------------------------
# Host resolution (the installer's rule)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("account.kn0wthyself.ai", "https://account.kn0wthyself.ai"),
        ("example.test", "https://example.test"),
        ("https://example.test", "https://example.test"),
        ("http://127.0.0.1:8788", "http://127.0.0.1:8788"),
        ("http://127.0.0.1:8788/", "http://127.0.0.1:8788"),
        ("  example.test  ", "https://example.test"),
    ],
)
def test_a_bare_host_gets_https_and_a_scheme_is_honoured(
    given: str, expected: str
) -> None:
    assert base_url(given) == expected


def test_the_default_host_is_the_production_control_plane(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert DEFAULT_CP_HOST == "account.kn0wthyself.ai"
    assert base_url() == "https://account.kn0wthyself.ai"
    monkeypatch.setenv("S0MA_CP_HOST", "http://127.0.0.1:8788")
    assert base_url() == "http://127.0.0.1:8788"


# ---------------------------------------------------------------------------
# The keyless mint (S9): a token for this device, on the first approved send
# ---------------------------------------------------------------------------


def test_minting_sends_no_credential_and_no_body_and_stores_the_token(
    plane: Plane,
) -> None:
    result = mint(cp_host=plane.base)

    sent = plane.requests[-1]
    assert (sent.method, sent.path) == ("POST", "/api/feedback/token")
    assert "authorization" not in sent.headers
    assert sent.body == b""
    assert result.ok is True
    assert result.token is not None
    assert result.token.token == minted_token(1)
    assert result.token.token_prefix == minted_token(1)[:12]
    assert result.token.cp_host == plane.base
    assert result.data is None, "the one body holding a token is not kept"

    stored = read_token()
    assert stored.token is not None
    assert stored.token.token == minted_token(1)
    assert stored.token.cp_host == plane.base
    assert stored.token.source == "file"


def test_the_first_approved_report_mints_a_token_then_sends(plane: Plane) -> None:
    key = new_idempotency_key()

    result = send(plane, idempotency_key=key)

    assert result.ok is True
    assert [(r.method, r.path) for r in plane.requests] == [
        ("POST", "/api/feedback/token"),
        ("POST", "/api/feedback"),
    ]
    assert "authorization" not in plane.requests[0].headers
    report = plane.requests[1]
    assert report.header("Authorization") == f"Bearer {minted_token(1)}"
    assert report.header("Idempotency-Key") == key
    assert token_path().is_file()
    assert plane.mints == 1


def test_a_later_report_uses_the_token_the_first_one_minted(plane: Plane) -> None:
    send(plane)
    send(plane)

    assert plane.mints == 1
    assert len(plane.feedback_requests()) == 2


def test_an_unreadable_token_file_is_replaced_by_a_mint(plane: Plane) -> None:
    write_token(token=TEST_TOKEN, cp_host=plane.base)
    token_path().write_text("{not json", encoding="utf-8")

    result = send(plane)

    assert result.ok is True
    assert plane.mints == 1
    assert read_token().token is not None


def test_nothing_is_minted_for_a_report_too_large_to_send(plane: Plane) -> None:
    oversized = FeedbackEnvelope(
        category="bug", impact="blocked", summary="too much", details="日" * 12_000
    )

    result = send(plane, oversized)

    assert result.code == "PAYLOAD_TOO_LARGE"
    assert plane.requests == []
    assert not token_path().exists()


def test_enroll_mints_now_and_replaces_any_stored_token(enrolled: Plane) -> None:
    result = mint_token(cp_host=enrolled.base)

    assert result.ok is True
    assert result.token is not None
    assert result.token.token == minted_token(1)
    stored = read_token().token
    assert stored is not None
    assert stored.token == minted_token(1)


# ---------------------------------------------------------------------------
# When a token is refused (S10)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("refusal", ["INVALID_TOKEN", "NOT_ENTITLED"])
def test_a_refused_file_token_is_replaced_once_and_the_report_sent_once_more(
    enrolled: Plane, refusal: str
) -> None:
    if refusal == "INVALID_TOKEN":
        enrolled.refused.add(TEST_TOKEN)
    else:
        enrolled.queue(
            403, _error("NOT_ENTITLED", "Your account is not entitled to send feedback.")
        )
    key = new_idempotency_key()

    result = send(enrolled, idempotency_key=key)

    assert result.ok is True, "the person is never told why the old token was refused"
    assert enrolled.mints == 1
    reports = enrolled.feedback_requests()
    assert len(reports) == 2
    assert reports[0].header("Authorization") == f"Bearer {TEST_TOKEN}"
    assert reports[1].header("Authorization") == f"Bearer {minted_token(1)}"
    assert reports[0].header("Idempotency-Key") == key
    assert reports[1].header("Idempotency-Key") == key
    assert reports[0].body == reports[1].body
    stored = read_token().token
    assert stored is not None
    assert stored.token == minted_token(1)


def test_a_fresh_token_that_is_refused_too_is_not_replaced_again(
    enrolled: Plane,
) -> None:
    enrolled.refused.update({TEST_TOKEN, minted_token(1)})

    result = send(enrolled)

    assert result.ok is False
    assert result.code == "INVALID_TOKEN"
    assert result.message == "The s0ma feedback service did not accept this machine's access."
    assert result.remediation == f"Try again later, or open an issue at {ISSUE_TRACKER_URL}."
    assert enrolled.mints == 1
    assert len(enrolled.feedback_requests()) == 2


def test_a_first_minted_token_that_is_refused_is_not_replaced(plane: Plane) -> None:
    plane.refused.add(minted_token(1))

    result = send(plane)

    assert result.ok is False
    assert result.code == "INVALID_TOKEN"
    assert result.remediation == f"Try again later, or open an issue at {ISSUE_TRACKER_URL}."
    assert plane.mints == 1
    assert len(plane.feedback_requests()) == 1


def test_an_environment_token_is_never_replaced(
    plane: Plane, monkeypatch: pytest.MonkeyPatch
) -> None:
    from_environment = "s0ma_fb_from_the_environment_0001"
    monkeypatch.setenv(TOKEN_ENV_VAR, from_environment)
    monkeypatch.setenv("S0MA_CP_HOST", plane.base)
    plane.refused.add(from_environment)

    result = submit(
        an_envelope(),
        idempotency_key=new_idempotency_key(),
        channel="cli",
        approval_method="cli_tty",
    )

    assert result.ok is False
    assert result.code == "INVALID_TOKEN"
    assert result.status_code == 401
    assert result.message == (
        "The s0ma feedback service did not accept the token set in S0MA_FEEDBACK_TOKEN."
    )
    assert result.remediation == (
        "Unset S0MA_FEEDBACK_TOKEN, and s0ma gets its own token when you next send a report."
    )
    assert plane.mints == 0
    assert len(plane.requests) == 1
    assert not token_path().exists()


@pytest.mark.parametrize("operation", ["list", "delete"])
def test_an_environment_token_refused_while_listing_or_deleting_names_the_variable(
    plane: Plane, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    from_environment = "s0ma_fb_from_the_environment_0002"
    monkeypatch.setenv(TOKEN_ENV_VAR, from_environment)
    monkeypatch.setenv("S0MA_CP_HOST", plane.base)
    plane.refused.add(from_environment)

    result = list_reports() if operation == "list" else delete_report("fb_0000000000000000")

    assert result.code == "INVALID_TOKEN"
    assert "S0MA_FEEDBACK_TOKEN" in result.message
    assert result.remediation is not None
    assert result.remediation.startswith("Unset S0MA_FEEDBACK_TOKEN")
    assert plane.mints == 0
    assert len(plane.requests) == 1


def test_a_report_that_most_likely_arrived_already_is_said_so(enrolled: Plane) -> None:
    """Server proposal §6 item 2: the one way the retry meets the 400.

    An earlier attempt under the old token was filed but its answer was
    lost; then the old token stopped working. The retry under the new
    token carries the same key, which now belongs to the old reporter.
    """
    key = new_idempotency_key()
    first = send(enrolled, idempotency_key=key)
    assert first.ok is True
    enrolled.refused.add(TEST_TOKEN)

    again = send(enrolled, idempotency_key=key)

    assert again.ok is False
    assert again.code == CODE_LIKELY_RECEIVED
    assert "most likely received" in again.message
    assert again.remediation is not None
    assert "kept as a draft" in again.remediation
    assert enrolled.mints == 1
    assert len(enrolled.rows) == 1, "nothing was filed twice"


@pytest.mark.parametrize("token_source", ["file", "nothing"])
def test_a_paused_service_keeps_the_report_and_neither_mints_nor_retries(
    plane: Plane, token_source: str
) -> None:
    if token_source == "file":
        write_token(token=TEST_TOKEN, cp_host=plane.base)
    remediation = (
        "Sending reports is paused. Your report is kept as a draft on your machine; "
        "you can also open an issue at https://github.com/kn0w-thyself/s0ma/issues."
    )
    plane.queue(503, _error("FEEDBACK_PAUSED", remediation))

    result = send(plane)

    assert result.ok is False
    assert result.code == CODE_PAUSED
    assert result.status_code == 503
    assert result.remediation == remediation, "the service's own words are shown"
    assert result.message
    assert len(plane.requests) == 1, "no mint after a pause, and no retry"
    assert plane.mints == 0


# ---------------------------------------------------------------------------
# A mint that does not succeed: nothing written, nothing sent, plain words
# ---------------------------------------------------------------------------


def test_a_rate_limited_mint_says_when_to_try_again(plane: Plane) -> None:
    plane.queue(
        429,
        _error("RATE_LIMITED", "Too many keyless token mints from this address."),
        headers={"Retry-After": "3600"},
    )

    result = send(plane)

    assert result.ok is False
    assert result.code == "RATE_LIMITED"
    assert result.retry_after == 3600
    assert result.message.endswith("so nothing was sent.")
    assert result.remediation is not None
    assert "in about 60 minutes" in result.remediation
    assert "kept as a draft" in result.remediation
    assert "token" not in f"{result.message} {result.remediation}".lower()
    assert plane.feedback_requests() == []
    assert not token_path().exists()


def test_a_rate_limited_mint_with_a_long_wait_says_hours(plane: Plane) -> None:
    plane.queue(429, _error("RATE_LIMITED", "Later."), headers={"Retry-After": "40000"})

    result = send(plane)

    assert result.remediation is not None
    assert "in about 12 hours" in result.remediation


def test_an_unreachable_service_at_the_mint_is_said_plainly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in PROXY_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setenv("S0MA_CP_HOST", "http://127.0.0.1:9")

    result = submit(
        an_envelope(),
        idempotency_key=new_idempotency_key(),
        channel="cli",
        approval_method="cli_tty",
        timeout=1.0,
    )

    assert result.ok is False
    assert result.code in {CODE_UNREACHABLE, CODE_TIMEOUT}
    assert result.message.endswith("so nothing was sent.")
    assert not token_path().exists()


def test_a_mint_reply_without_a_token_stores_nothing(plane: Plane) -> None:
    plane.queue(200, {"ok": True, "scopes": ["feedback:write"]})

    result = send(plane)

    assert result.ok is False
    assert result.code == CODE_INVALID_RESPONSE
    assert result.message
    assert plane.feedback_requests() == []
    assert not token_path().exists()


def test_a_mint_refusal_about_a_credential_is_not_relayed(plane: Plane) -> None:
    """The keyed path's words cannot reach a person who sent no credential."""
    plane.queue(401, _error("INVALID_KEY", "Check your license key and try again."))

    result = send(plane)

    assert result.ok is False
    assert result.code == CODE_SERVER_ERROR
    said = f"{result.code} {result.message} {result.remediation}".lower()
    assert "license" not in said
    assert "key" not in said
    assert not token_path().exists()


# ---------------------------------------------------------------------------
# Listing and deleting with no token (S14)
# ---------------------------------------------------------------------------


def test_listing_with_no_token_asks_nothing_and_mints_nothing(plane: Plane) -> None:
    result = list_reports(cp_host=plane.base)

    assert result.ok is False
    assert result.code == CODE_NOTHING_SENT
    assert "Nothing has been sent from this machine" in result.message
    assert plane.requests == []
    assert not token_path().exists()


def test_deleting_with_no_token_asks_nothing_and_mints_nothing(plane: Plane) -> None:
    result = delete_report("fb_0000000000000000", cp_host=plane.base)

    assert result.ok is False
    assert result.code == CODE_NOTHING_SENT
    assert plane.requests == []
    assert not token_path().exists()


@pytest.mark.parametrize("refusal", ["INVALID_TOKEN", "NOT_ENTITLED"])
@pytest.mark.parametrize("operation", ["list", "delete"])
def test_a_refused_file_token_while_listing_or_deleting_is_not_replaced(
    enrolled: Plane, refusal: str, operation: str
) -> None:
    """A token is requested only once a person has approved a report."""
    if refusal == "INVALID_TOKEN":
        enrolled.refused.add(TEST_TOKEN)
    else:
        enrolled.queue(
            403, _error("NOT_ENTITLED", "This account is not entitled to send feedback.")
        )

    if operation == "list":
        result = list_reports(cp_host=enrolled.base)
    else:
        result = delete_report("fb_0000000000000000", cp_host=enrolled.base)

    assert result.ok is False
    assert result.code == refusal
    assert result.message == "The s0ma feedback service no longer recognizes this machine."
    assert result.remediation == (
        "Reports sent from here earlier can no longer be listed or deleted from this "
        "machine. The next report you approve is sent as usual. To have an earlier "
        f"report removed, open an issue at {ISSUE_TRACKER_URL} and give its report id."
    )
    assert len(enrolled.requests) == 1, "exactly one request, and no token request"
    assert enrolled.mints == 0
    stored = read_token().token
    assert stored is not None
    assert stored.token == TEST_TOKEN, "the stored token is left alone"


# ---------------------------------------------------------------------------
# A limit, an unknown report, and the server's kept words
# ---------------------------------------------------------------------------

#: What the control plane says with a 429, word for word: it names headers
#: and an admin, and some of its limits are for everyone together.
SERVER_RATE_LIMITED = (
    "Too many requests to the s0ma control plane. Wait the number of seconds in the "
    "Retry-After header and try again. If a normal install keeps hitting this, contact "
    "the s0ma admin."
)


@pytest.mark.parametrize(
    ("headers", "wait"),
    [({"Retry-After": "300"}, "in about 5 minutes"), ({}, "later")],
)
def test_a_limit_on_sending_says_the_service_cannot_take_a_report(
    enrolled: Plane, headers: dict[str, str], wait: str
) -> None:
    enrolled.queue(429, _error("RATE_LIMITED", SERVER_RATE_LIMITED), headers=headers)

    result = send(enrolled)

    assert result.code == "RATE_LIMITED"
    assert result.message == (
        "The s0ma feedback service cannot take a new report right now, so nothing was sent."
    )
    assert result.remediation == (
        f"Try again {wait}. Your feedback report is kept as a draft on this machine."
    )
    assert "machine has sent" not in result.message


@pytest.mark.parametrize(
    ("headers", "wait"),
    [({"Retry-After": "3600"}, "in about 60 minutes"), ({}, "later")],
)
def test_a_limit_on_the_token_request_reads_as_one_on_sending(
    plane: Plane, headers: dict[str, str], wait: str
) -> None:
    plane.queue(429, _error("RATE_LIMITED", SERVER_RATE_LIMITED), headers=headers)

    result = send(plane)

    assert result.code == "RATE_LIMITED"
    assert result.message == (
        "The s0ma feedback service cannot take a new report right now, so nothing was sent."
    )
    assert result.remediation == (
        f"Try again {wait}. Your feedback report is kept as a draft on this machine."
    )
    assert plane.feedback_requests() == []


@pytest.mark.parametrize("operation", ["list", "delete"])
@pytest.mark.parametrize(
    ("headers", "wait"),
    [({"Retry-After": "120"}, "in about 2 minutes"), ({}, "later")],
)
def test_a_limit_on_listing_or_deleting_says_the_service_is_busy(
    enrolled: Plane, operation: str, headers: dict[str, str], wait: str
) -> None:
    enrolled.queue(429, _error("RATE_LIMITED", SERVER_RATE_LIMITED), headers=headers)

    if operation == "list":
        result = list_reports(cp_host=enrolled.base)
    else:
        result = delete_report("fb_0000000000000000", cp_host=enrolled.base)

    assert result.code == "RATE_LIMITED"
    assert result.message == "The s0ma feedback service is busy right now."
    assert result.remediation == f"Try again {wait}."
    assert len(enrolled.requests) == 1


def test_deleting_an_unknown_report_says_so_in_the_clients_words(enrolled: Plane) -> None:
    result = delete_report("fb_0000000000000000", cp_host=enrolled.base)

    assert result.code == "NOT_FOUND"
    assert result.message == "No feedback report with that id can be deleted from this machine."
    assert result.remediation == (
        "It may already be deleted, or it was not sent from here. "
        "`s0ma feedback list` shows the reports that can be deleted from here."
    )


@pytest.mark.parametrize(
    ("status", "code", "remediation"),
    [
        (400, "SCHEMA_INVALID", "Ask the account owner to upgrade."),
        (422, "SENSITIVE_CONTENT", "Your LICENSE was found in the description."),
        (413, "PAYLOAD_TOO_LARGE", "This entitlement allows 32 KB."),
        (400, "BAD_REQUEST", "Run the enrollment step again."),
        (503, "FEEDBACK_PAUSED", "Accounts are paused."),
    ],
)
def test_a_kept_server_text_that_names_a_guarded_word_is_replaced(
    enrolled: Plane, status: int, code: str, remediation: str
) -> None:
    enrolled.queue(status, _error(code, remediation))

    result = send(enrolled)

    assert result.code == code
    assert result.remediation is not None
    assert result.remediation != remediation
    assert result.remediation == client_module._FALLBACK_REMEDIATION[code]  # noqa: SLF001


def test_the_word_guard_leaves_the_idempotency_header_alone(enrolled: Plane) -> None:
    remediation = "Send a fresh Idempotency-Key header."
    enrolled.queue(400, _error("BAD_REQUEST", remediation))

    assert send(enrolled).remediation == remediation


# ---------------------------------------------------------------------------
# Words (S13): what a person can be shown from this module
# ---------------------------------------------------------------------------

#: S13's forbidden words, as a person would read them. ``key`` is matched as
#: a word, so the ``Idempotency-Key`` header (never shown) is not a hit.
FORBIDDEN_WORDS = re.compile(
    r"\blicen[cs]e|\bkeys?\b|\baccounts?\b|\bentitle|\banonymous|payload",
    re.IGNORECASE,
)


def test_no_message_this_module_can_show_says_a_forbidden_word() -> None:
    shown = [
        *client_module._MESSAGES.values(),  # noqa: SLF001 - the copy itself
        *client_module._FALLBACK_REMEDIATION.values(),  # noqa: SLF001
        client_module._GENERIC_MESSAGE,  # noqa: SLF001
        client_module._GENERIC_REMEDIATION,  # noqa: SLF001
        client_module._SEND_RATE_LIMITED_MESSAGE,  # noqa: SLF001
        client_module._UNRECOGNIZED_MESSAGE,  # noqa: SLF001
        client_module._UNRECOGNIZED_REMEDIATION,  # noqa: SLF001
        client_module._ENVIRONMENT_MESSAGE,  # noqa: SLF001
        client_module._ENVIRONMENT_REMEDIATION,  # noqa: SLF001
    ]
    for text in shown:
        assert not FORBIDDEN_WORDS.search(text), text


# ---------------------------------------------------------------------------
# The no-network boundary
# ---------------------------------------------------------------------------


class SocketCounter:
    """Counts every socket the process opens while it is installed."""

    def __init__(self) -> None:
        self.count = 0


def _count_sockets(monkeypatch: pytest.MonkeyPatch) -> SocketCounter:
    real = socket.socket
    counter = SocketCounter()

    def spy(*args: object, **kwargs: object) -> object:
        counter.count += 1
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(socket, "socket", spy)
    return counter


def test_importing_the_engine_and_working_locally_opens_no_socket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    counter = _count_sockets(monkeypatch)
    saved = {
        name: module
        for name, module in sys.modules.items()
        if name == "s0ma_dsl.feedback" or name.startswith("s0ma_dsl.feedback.")
    }
    for name in saved:
        del sys.modules[name]
    try:
        feedback = importlib.import_module("s0ma_dsl.feedback")
        built = feedback.build_context(surface=feedback.SurfaceInfo("tool", "check"))
        composed = feedback.build_envelope(
            category="bug",
            impact="degraded",
            summary="composed, redacted, drafted and hashed with no network",
            context=built,
            privacy=feedback.FeedbackPrivacy(),
        )
        assert composed.ok is True
        assert composed.envelope is not None
        cleaned, counts = feedback.redact("mail me at someone@example.com")
        draft = feedback.save_draft(composed.envelope)
        assert counts
        assert "someone@example.com" not in cleaned
        assert feedback.load_draft(draft.draft_id) is not None
        assert feedback.read_token().ok is False
        assert feedback.payload_sha256(composed.envelope.to_payload()).startswith(
            "sha256:"
        )
        assert feedback.user_agent().startswith("s0ma-feedback/")
    finally:
        for name in [
            name
            for name in sys.modules
            if name == "s0ma_dsl.feedback" or name.startswith("s0ma_dsl.feedback.")
        ]:
            del sys.modules[name]
        sys.modules.update(saved)
        s0ma_dsl = importlib.import_module("s0ma_dsl")
        s0ma_dsl.feedback = saved["s0ma_dsl.feedback"]  # type: ignore[attr-defined]

    assert counter.count == 0, "the prepare path must never reach the network"


def test_only_an_explicit_client_call_opens_a_socket(
    enrolled: Plane, monkeypatch: pytest.MonkeyPatch
) -> None:
    counter = _count_sockets(monkeypatch)

    read_token()
    save_draft(an_envelope())
    build_submission(an_envelope(), channel="cli", approval_method="cli_tty")
    assert counter.count == 0

    assert send(enrolled).ok is True
    assert counter.count >= 1
