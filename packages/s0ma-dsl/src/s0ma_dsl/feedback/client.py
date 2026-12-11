"""The feedback transport: mint, submit, list, delete (contract §2, §3, r3).

This is the one module in :mod:`s0ma_dsl.feedback` that opens a socket.
Everything else — composing, redacting, hashing, previewing, drafting,
reading the token store — is local and offline, and
``tests/test_feedback_context.py`` holds that boundary as an executable
rule. The transport is :mod:`urllib.request` from the standard library:
zero third-party dependencies, here as everywhere in this package (INV-6).

What goes on the wire (contract §13 r3): the request body is the
**submission wrapper** ``s0ma-feedback-submission@1`` —
``{schema, envelope, channel, created_ts, approval_method, contact_ok}`` —
carrying the closed ``s0ma-feedback@1`` envelope plus the per-request facts
the server needs and the envelope deliberately does not hold. Both layers
are closed schemas, the whole body is capped at 32 KB, and
``payload_sha256`` covers **the canonical envelope alone**: hash continuity
binds exactly what the user approved, never the transport metadata.

Getting a token is part of sending. When a person has approved a report
and this machine holds no token, :func:`submit` mints one first (one
``POST`` with no ``Authorization`` header and no body, through
:func:`s0ma_dsl.feedback.tokens.mint`) and then sends. When the service
refuses a token that came from the file (401 ``INVALID_TOKEN`` or 403
``NOT_ENTITLED``) while sending a report, the report is sent exactly once
more under one freshly minted token, keeping its ``Idempotency-Key``; the
person is never told why the old token was refused. Only sending replaces
a token, because a token is requested only once a person has approved a
report: a listing or a deletion that meets a refused token makes no
further request and says that the service no longer recognizes this
machine. A token from ``S0MA_FEEDBACK_TOKEN`` is never replaced, and its
refusal names that variable. Listing and deleting with no token at all
make no request and mint nothing: nothing can have been sent from a
machine with no token.

What does not happen here, beyond that one retry: **retries**. A failed
submission returns a structured result and the caller keeps its draft. That
is not timidity — after a timeout the client cannot know whether the server
filed the report, so retrying is the *caller's* decision, made explicitly,
reusing the draft's original ``Idempotency-Key`` so the server replays the
first receipt instead of filing a second report.

Every call returns a :class:`FeedbackResult`, and the ``code`` is always the
one the server (or the transport) gave. The words are not always the
server's. For a refused token (``INVALID_TOKEN``, ``NOT_ENTITLED``), a
limit (``RATE_LIMITED``) and an unknown report (``NOT_FOUND``) the client
says its own words and never shows the server's remediation, because those
texts were written for a credential and an account this client does not
have, and some name steps that do not exist here. For ``SCHEMA_INVALID``,
``SENSITIVE_CONTENT``, ``PAYLOAD_TOO_LARGE``, ``BAD_REQUEST`` and
``FEEDBACK_PAUSED``, and any code this version does not know, the server's
remediation is shown as it arrived (contract §2.1), since it carries
specifics the client does not have; but a remediation that names a
license, an account, an entitlement or enrollment is replaced by the
client's own text for that code. Failures that never reached the server
(timeout, unreachable host, unreadable reply) carry client-side codes and
copy written to contract §12's voice.
"""

from __future__ import annotations

import http.client
import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from importlib import metadata
from typing import TYPE_CHECKING, Any

from s0ma_dsl.feedback import tokens
from s0ma_dsl.feedback.context import S0MA_VERSION_DISTRIBUTION
from s0ma_dsl.feedback.model import (
    BODY_MAX_BYTES,
    RECEIPT_SCHEMA,
    FeedbackEnvelope,
    canonical_bytes,
    payload_sha256,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from email.message import Message
    from pathlib import Path

__all__ = [
    "APPROVAL_METHODS",
    "CLIENT_CODES",
    "CODE_BAD_REQUEST",
    "CODE_HASH_MISMATCH",
    "CODE_INVALID_RESPONSE",
    "CODE_INVALID_TOKEN",
    "CODE_LIKELY_RECEIVED",
    "CODE_NOTHING_SENT",
    "CODE_PAUSED",
    "CODE_SERVER_ERROR",
    "CODE_TIMEOUT",
    "CODE_TOO_LARGE",
    "CODE_UNREACHABLE",
    "DEFAULT_TIMEOUT_SECONDS",
    "FEEDBACK_PATH",
    "SUBMISSION_SCHEMA",
    "SUBMIT_CHANNELS",
    "TOKEN_REFUSAL_CODES",
    "WRAPPER_FIELDS",
    "FeedbackReceipt",
    "FeedbackReportRow",
    "FeedbackResult",
    "build_submission",
    "delete_report",
    "list_reports",
    "mint_token",
    "request_json",
    "submit",
    "user_agent",
]

#: The submission wrapper's schema tag (contract §13 r3).
SUBMISSION_SCHEMA = "s0ma-feedback-submission@1"

#: The wrapper's closed key set. An unknown key is ``SCHEMA_INVALID``.
#: ``contact_ok`` is always sent as ``false``: no client surface asks the
#: contact question any more.
WRAPPER_FIELDS: tuple[str, ...] = (
    "schema",
    "envelope",
    "channel",
    "created_ts",
    "approval_method",
    "contact_ok",
)

#: Channels a client may submit under. ``web`` is reserved in the §4
#: vocabulary but has no client, so it cannot be submitted from here.
SUBMIT_CHANNELS: tuple[str, ...] = ("mcp", "cli")

#: How the user approved this report (contract §1.5). One consent row is
#: written per submission, and this says which interaction produced it.
APPROVAL_METHODS: tuple[str, ...] = ("mcp_elicitation", "cli_tty")

#: The submit/list endpoint; deletion appends ``/<feedback-id>``.
FEEDBACK_PATH = "/api/feedback"

#: Seconds before a request is abandoned. One coherent wait, then a
#: structured answer — never a silent hang in front of a user.
DEFAULT_TIMEOUT_SECONDS = 10.0

# --- client-side codes -----------------------------------------------------
# These name failures that never reached the server, so they can never
# collide with the §2.1 server codes a response carries.

#: The service did not answer within the timeout.
CODE_TIMEOUT = "TIMEOUT"

#: The service could not be reached at all (DNS, refused, offline).
CODE_UNREACHABLE = "NETWORK_UNREACHABLE"

#: A reply arrived but this version could not read it.
CODE_INVALID_RESPONSE = "INVALID_RESPONSE"

#: The service answered 5xx without a usable error body.
CODE_SERVER_ERROR = "SERVER_ERROR"

#: The receipt's hash is not the hash of the report the user approved.
CODE_HASH_MISMATCH = "HASH_MISMATCH"

#: A request under a freshly minted token met the cross-reporter refusal
#: for its ``Idempotency-Key``: an earlier attempt under the old token was
#: filed and its answer lost, so the report most likely arrived already.
CODE_LIKELY_RECEIVED = "LIKELY_RECEIVED"

#: Listing or deleting on a machine with no token: nothing was asked of the
#: service, because nothing can have been sent from here.
CODE_NOTHING_SENT = "NOTHING_SENT"

CLIENT_CODES: tuple[str, ...] = (
    CODE_TIMEOUT,
    CODE_UNREACHABLE,
    CODE_INVALID_RESPONSE,
    CODE_SERVER_ERROR,
    CODE_HASH_MISMATCH,
    CODE_LIKELY_RECEIVED,
    CODE_NOTHING_SENT,
)

# --- §2.1 codes this client also raises on its own -------------------------
# A pre-flight refusal predicts the exact code the server would have given,
# so "the request never left" and "the service said no" read alike. Only the
# three the client raises are named; the tables below stay keyed by the wire
# string, because that is what they are — a lookup on whatever a response
# said, including codes this client never raises.

#: A request this client will not make as asked.
CODE_BAD_REQUEST = "BAD_REQUEST"

#: A token the service rejected.
CODE_INVALID_TOKEN = "INVALID_TOKEN"

#: Sending is paused at the service (503). The draft is kept, the service's
#: remediation is shown, and nothing is minted or retried.
CODE_PAUSED = "FEEDBACK_PAUSED"

#: Codes that mean the service did not accept the token it was shown. A
#: file token refused with one of these is replaced once (module docstring).
TOKEN_REFUSAL_CODES = frozenset({"INVALID_TOKEN", "NOT_ENTITLED"})

#: The whole body exceeds the 32 KB cap (contract §3.1, r3).
CODE_TOO_LARGE = "PAYLOAD_TOO_LARGE"

# Contract §12 A-2 voice: "feedback report" / "feedback data", never the
# word this codebase uses for the same thing in field names.
_MESSAGES = {
    CODE_TIMEOUT: "The s0ma feedback service did not answer in time, so nothing was sent.",
    CODE_UNREACHABLE: "The s0ma feedback service could not be reached, so nothing was sent.",
    CODE_INVALID_RESPONSE: "The s0ma feedback service sent a reply s0ma could not read.",
    CODE_SERVER_ERROR: "The s0ma feedback service had a problem at its end, so nothing was sent.",
    CODE_HASH_MISMATCH: (
        "The s0ma feedback service confirmed something other than the feedback report "
        "you approved, so this is not counted as sent."
    ),
    CODE_LIKELY_RECEIVED: (
        "The s0ma feedback service most likely received this feedback report already, "
        "on an earlier try whose answer did not arrive."
    ),
    CODE_NOTHING_SENT: "Nothing has been sent from this machine, so there are no reports to show.",
    CODE_PAUSED: "The s0ma feedback service is not taking new reports at the moment.",
    "INVALID_TOKEN": "The s0ma feedback service did not accept this machine's access.",
    "NOT_ENTITLED": "The s0ma feedback service cannot take a report from this machine.",
    "SCHEMA_INVALID": "The s0ma feedback service could not accept this feedback report as written.",
    "PAYLOAD_TOO_LARGE": "This feedback report is too large to send.",
    "SENSITIVE_CONTENT": (
        "The s0ma feedback service found something sensitive in this feedback report "
        "and did not store it."
    ),
    "RATE_LIMITED": "The s0ma feedback service is busy right now.",
    "NOT_FOUND": "No feedback report with that id can be deleted from this machine.",
    "BAD_REQUEST": "The s0ma feedback service could not accept this request.",
}

_GENERIC_MESSAGE = "The s0ma feedback service could not complete this request."

# Used when a response omits its own remediation, for a code whose words are
# always the client's own, and in place of a kept server text that fails the
# word guard (module docstring).
_RETRY_SAFELY = (
    "Your feedback report is kept as a draft. Sending the same draft again is safe: "
    "the service files it only once."
)
_FALLBACK_REMEDIATION = {
    CODE_TIMEOUT: f"Check your connection and try again. {_RETRY_SAFELY}",
    CODE_UNREACHABLE: f"Check your connection and try again. {_RETRY_SAFELY}",
    CODE_INVALID_RESPONSE: (
        "Try again in a few minutes. If it keeps happening, update s0ma to the latest version."
    ),
    CODE_SERVER_ERROR: f"Try again in a few minutes. {_RETRY_SAFELY}",
    CODE_HASH_MISMATCH: (
        "Nothing you wrote was lost. Try sending the report again, and tell the s0ma "
        "team if it happens a second time."
    ),
    CODE_LIKELY_RECEIVED: (
        "You do not need to send it again. Your feedback report is kept as a draft "
        "on this machine all the same."
    ),
    CODE_NOTHING_SENT: (
        "A report you approve with `s0ma feedback` is sent from here, and shows up "
        "here after that."
    ),
    CODE_PAUSED: (
        "Your feedback report is kept as a draft on this machine. You can also open "
        f"an issue on the public issue tracker, {tokens.ISSUE_TRACKER_URL}."
    ),
    "INVALID_TOKEN": f"Try again later, or open an issue at {tokens.ISSUE_TRACKER_URL}.",
    "NOT_ENTITLED": f"Try again later, or open an issue at {tokens.ISSUE_TRACKER_URL}.",
    "PAYLOAD_TOO_LARGE": (
        "Shorten the description, or remove a few reproduction steps, then try again."
    ),
    "SCHEMA_INVALID": (
        "Update s0ma to the latest version, then send the report again. Your feedback "
        "report is kept as a draft on this machine."
    ),
    "SENSITIVE_CONTENT": (
        "Remove the sensitive part from what you wrote, then send the report again."
    ),
    "BAD_REQUEST": (
        "Update s0ma to the latest version, then try again. If it keeps happening, "
        f"open an issue at {tokens.ISSUE_TRACKER_URL}."
    ),
    "RATE_LIMITED": "Try again later.",
    "NOT_FOUND": (
        "It may already be deleted, or it was not sent from here. "
        "`s0ma feedback list` shows the reports that can be deleted from here."
    ),
}
_GENERIC_REMEDIATION = "Try again in a few minutes."

#: Codes whose words are always the client's own: the server's remediation
#: for them is never shown (module docstring).
_OWN_WORDS_CODES = frozenset({"INVALID_TOKEN", "NOT_ENTITLED", "RATE_LIMITED", "NOT_FOUND"})

#: Words a kept server remediation may not carry to a person. ``key`` is not
#: here: the server's texts name the ``Idempotency-Key`` header.
_GUARDED_WORDS = re.compile(
    r"\b(?:licen[cs]es?|accounts?|entitlements?|enroll?ments?)\b", re.IGNORECASE
)

# What a refused token says, in the client's own words (module docstring).
_UNRECOGNIZED_MESSAGE = "The s0ma feedback service no longer recognizes this machine."
_UNRECOGNIZED_REMEDIATION = (
    "Reports sent from here earlier can no longer be listed or deleted from this "
    "machine. The next report you approve is sent as usual. To have an earlier report "
    f"removed, open an issue at {tokens.ISSUE_TRACKER_URL} and give its report id."
)
_ENVIRONMENT_MESSAGE = (
    f"The s0ma feedback service did not accept the token set in {tokens.TOKEN_ENV_VAR}."
)
_ENVIRONMENT_REMEDIATION = (
    f"Unset {tokens.TOKEN_ENV_VAR}, and s0ma gets its own token when you next send "
    "a report."
)

# A limit, in the client's own words. Some limits are for everyone together,
# so none of these says this machine sent too much.
_SEND_RATE_LIMITED_MESSAGE = (
    "The s0ma feedback service cannot take a new report right now, so nothing was sent."
)

# A response with no readable body still has a status. These are the §2.1
# rows a bare status determines on its own.
_CODE_BY_STATUS = {
    400: "BAD_REQUEST",
    401: "INVALID_TOKEN",
    403: "NOT_ENTITLED",
    404: "NOT_FOUND",
    413: "PAYLOAD_TOO_LARGE",
    422: "SENSITIVE_CONTENT",
    429: "RATE_LIMITED",
}


def user_agent() -> str:
    """Return the ``s0ma-feedback/<version>`` User-Agent (contract §3.1)."""
    try:
        version = metadata.version(S0MA_VERSION_DISTRIBUTION)
    except metadata.PackageNotFoundError:
        version = "unknown"
    return f"s0ma-feedback/{version}"


# ---------------------------------------------------------------------------
# Typed responses
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FeedbackReceipt:
    """A ``s0ma-feedback-receipt@1`` receipt (contract §3.4)."""

    feedback_id: str
    received_ts: int
    payload_sha256: str
    status: str = "received"
    """The row's status. On a replay this is its **current** status
    (contract r4 item 4) — a deleted report is never announced as newly
    received."""

    replayed: bool = False
    """True when this receipt is the original one, replayed for a repeated
    ``Idempotency-Key``. Nothing new was filed."""

    schema: str = RECEIPT_SCHEMA

    @classmethod
    def from_dict(cls, document: Mapping[str, Any]) -> FeedbackReceipt:
        """Build a receipt from a response body, or raise :class:`ValueError`."""
        feedback_id = document.get("feedback_id")
        digest = document.get("payload_sha256")
        received_ts = document.get("received_ts")
        if not isinstance(feedback_id, str) or not feedback_id:
            raise ValueError("the receipt carries no feedback id")
        if not isinstance(digest, str) or not digest:
            raise ValueError("the receipt carries no payload_sha256")
        if not isinstance(received_ts, int) or isinstance(received_ts, bool):
            raise ValueError("the receipt carries no received timestamp")
        status = document.get("status")
        return cls(
            feedback_id=feedback_id,
            received_ts=received_ts,
            payload_sha256=digest,
            status=status if isinstance(status, str) and status else "received",
            replayed=bool(document.get("replayed", False)),
            schema=str(document.get("schema", RECEIPT_SCHEMA)),
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "schema": self.schema,
            "feedback_id": self.feedback_id,
            "received_ts": self.received_ts,
            "payload_sha256": self.payload_sha256,
            "status": self.status,
            "replayed": self.replayed,
        }


@dataclass(frozen=True)
class FeedbackReportRow:
    """One row of the caller's own reports (contract §2, ``GET /api/feedback``).

    Deleted reports are simply absent from the listing (r4 item 3):
    deletion is visible as absence, never as a tombstone row.
    """

    feedback_id: str
    received_ts: int = 0
    category: str = ""
    impact: str = ""
    summary: str = ""
    status: str = ""

    @classmethod
    def from_dict(cls, document: Mapping[str, Any]) -> FeedbackReportRow:
        """Build a row from a response entry, or raise :class:`ValueError`."""
        feedback_id = document.get("feedback_id")
        if not isinstance(feedback_id, str) or not feedback_id:
            raise ValueError("a listed report carries no feedback id")
        received_ts = document.get("received_ts")
        return cls(
            feedback_id=feedback_id,
            received_ts=(
                received_ts
                if isinstance(received_ts, int) and not isinstance(received_ts, bool)
                else 0
            ),
            category=str(document.get("category", "")),
            impact=str(document.get("impact", "")),
            summary=str(document.get("summary", "")),
            status=str(document.get("status", "")),
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "feedback_id": self.feedback_id,
            "received_ts": self.received_ts,
            "category": self.category,
            "impact": self.impact,
            "summary": self.summary,
            "status": self.status,
        }


@dataclass(frozen=True)
class FeedbackResult:
    """The outcome of one call to the feedback service.

    One type for every call, so callers have one shape to handle:
    ``ok`` with the typed payload for that call (``receipt`` for a
    submission, ``reports`` for a listing, ``feedback_id`` for a deletion,
    ``token`` for an enrollment), or ``ok=False`` with ``code`` +
    ``remediation`` — the server's own words when the server spoke, and
    contract §12 voice when the failure never reached it.
    """

    ok: bool
    code: str | None = None
    message: str = ""
    remediation: str | None = None
    status_code: int | None = None
    """HTTP status, or ``None`` when no response arrived."""

    retry_after: int | None = None
    """Seconds from a ``Retry-After`` header, when the service sent one."""

    receipt: FeedbackReceipt | None = None
    reports: tuple[FeedbackReportRow, ...] = ()
    feedback_id: str | None = None
    token: tokens.StoredToken | None = None
    data: dict[str, Any] | None = field(default=None, repr=False)
    """The decoded response body, for diagnosis. Never carries a token: the
    one response that holds a plaintext token does not keep its body."""

    @property
    def replayed(self) -> bool:
        """Whether this submission replayed an already-filed report."""
        return self.receipt is not None and self.receipt.replayed

    def to_dict(self) -> dict[str, Any]:
        """Serialize for a JSON surface (an MCP tool result, a log line).

        ``token`` and ``data`` are deliberately excluded: one is a secret,
        the other is raw transport detail no surface should relay.
        """
        document: dict[str, Any] = {"ok": self.ok}
        if self.code is not None:
            document["code"] = self.code
        if self.message:
            document["message"] = self.message
        if self.remediation is not None:
            document["remediation"] = self.remediation
        if self.status_code is not None:
            document["status_code"] = self.status_code
        if self.retry_after is not None:
            document["retry_after"] = self.retry_after
        if self.receipt is not None:
            document["receipt"] = self.receipt.to_dict()
        if self.reports:
            document["reports"] = [row.to_dict() for row in self.reports]
        if self.feedback_id is not None:
            document["feedback_id"] = self.feedback_id
        return document


def _failure(
    code: str,
    *,
    remediation: str | None = None,
    message: str | None = None,
    status_code: int | None = None,
    retry_after: int | None = None,
    data: dict[str, Any] | None = None,
    receipt: FeedbackReceipt | None = None,
) -> FeedbackResult:
    """Build a failure result, filling message/remediation from the tables."""
    return FeedbackResult(
        ok=False,
        code=code,
        message=message if message is not None else _MESSAGES.get(code, _GENERIC_MESSAGE),
        remediation=(
            remediation
            if remediation is not None
            else _FALLBACK_REMEDIATION.get(code, _GENERIC_REMEDIATION)
        ),
        status_code=status_code,
        retry_after=retry_after,
        data=data,
        receipt=receipt,
    )


# ---------------------------------------------------------------------------
# The submission wrapper (contract §13 r3)
# ---------------------------------------------------------------------------


def build_submission(
    envelope: FeedbackEnvelope | Mapping[str, Any],
    *,
    channel: str,
    approval_method: str,
    created_ts: int | None = None,
) -> dict[str, Any]:
    """Build the ``s0ma-feedback-submission@1`` body around *envelope*.

    The envelope goes in untouched — it is a closed schema and its bytes are
    what the hash covers. The other keys are the per-request facts the
    server needs and the envelope deliberately does not carry. ``contact_ok``
    is always ``false``: no surface asks the contact question.

    Raises :class:`ValueError` for a channel or approval method outside the
    frozen vocabulary. Those values come from s0ma's own surfaces, never
    from user text, so a wrong one is a bug to fix here rather than
    something to report to a user.
    """
    if channel not in SUBMIT_CHANNELS:
        raise ValueError(f"channel must be one of {SUBMIT_CHANNELS}; got {channel!r}")
    if approval_method not in APPROVAL_METHODS:
        raise ValueError(
            f"approval_method must be one of {APPROVAL_METHODS}; got {approval_method!r}"
        )
    payload = (
        envelope.to_payload() if isinstance(envelope, FeedbackEnvelope) else dict(envelope)
    )
    return {
        "schema": SUBMISSION_SCHEMA,
        "envelope": payload,
        "channel": channel,
        "created_ts": _now_ms() if created_ts is None else created_ts,
        "approval_method": approval_method,
        "contact_ok": False,
    }


def _now_ms() -> int:
    """Epoch milliseconds from the client clock (the contract's ts unit)."""
    return int(time.time() * 1000)


# ---------------------------------------------------------------------------
# Transport
# ---------------------------------------------------------------------------


def _retry_after(headers: Message) -> int | None:
    """Seconds from a ``Retry-After`` header, when it is a plain count.

    The control plane's limiter emits seconds; an HTTP-date form is read as
    "no usable number" rather than guessed at.
    """
    raw = headers.get("Retry-After")
    if raw is None:
        return None
    try:
        seconds = int(str(raw).strip())
    except ValueError:
        return None
    return max(seconds, 0)


def _transport_failure(error: Exception) -> FeedbackResult:
    """Classify an exception that stopped a request from being answered."""
    reason: Any = error.reason if isinstance(error, urllib.error.URLError) else error
    if isinstance(error, TimeoutError) or isinstance(reason, TimeoutError):
        code = CODE_TIMEOUT
    elif isinstance(error, http.client.HTTPException):
        code = CODE_INVALID_RESPONSE
    else:
        code = CODE_UNREACHABLE
    return _failure(code, data={"reason": str(reason)})


def _server_failure(
    document: dict[str, Any], status: int, retry_after: int | None
) -> FeedbackResult:
    """Turn a D-5 error body into a result, surfacing its words verbatim."""
    code = document.get("code")
    if not isinstance(code, str) or not code:
        code = _CODE_BY_STATUS.get(status)
        if code is None:
            code = CODE_SERVER_ERROR if status >= 500 else CODE_INVALID_RESPONSE
    remediation = document.get("remediation")
    if (
        not isinstance(remediation, str)
        or not remediation
        or code in _OWN_WORDS_CODES
        or _GUARDED_WORDS.search(remediation)
    ):
        remediation = None
    return _failure(
        code,
        remediation=remediation,
        status_code=status,
        retry_after=retry_after,
        data=document,
    )


def request_json(
    method: str,
    url: str,
    *,
    bearer: str | None,
    body: Mapping[str, Any] | None = None,
    extra_headers: Mapping[str, str] | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> FeedbackResult:
    """Make one JSON request and return it as a :class:`FeedbackResult`.

    Success is ``ok`` with the decoded body in ``data``; everything else —
    an HTTP error, an unreadable reply, a dead connection — comes back as a
    structured failure. There are no retries at any level: see the module
    docstring.

    *bearer* is a secret (a feedback token). It is placed in the
    ``Authorization`` header and nowhere else; no message, result, or
    exception built here contains it. ``None`` sends no ``Authorization``
    header at all, which is how the token endpoint is asked for a new
    device's token.
    """
    headers: dict[str, str] = {
        "Accept": "application/json",
        "User-Agent": user_agent(),
    }
    if bearer is not None:
        headers["Authorization"] = f"Bearer {bearer}"
    data: bytes | None = None
    if body is not None:
        data = canonical_bytes(body)
        headers["Content-Type"] = "application/json"
    headers.update(extra_headers or {})
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(response.status)
            raw = bytes(response.read())
            retry_after = _retry_after(response.headers)
    except urllib.error.HTTPError as error:
        # An error status is an answer, not a transport failure: the D-5
        # body is exactly what the user needs to see.
        status = int(error.code)
        raw = bytes(error.read())
        retry_after = _retry_after(error.headers)
        error.close()
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as error:
        return _transport_failure(error)

    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        if status >= 400:
            return _server_failure({}, status, retry_after)
        return _failure(CODE_INVALID_RESPONSE, status_code=status, retry_after=retry_after)
    if not isinstance(document, dict):
        return _failure(CODE_INVALID_RESPONSE, status_code=status, retry_after=retry_after)
    if status >= 400 or document.get("ok") is False:
        return _server_failure(document, status, retry_after)
    return FeedbackResult(
        ok=True, status_code=status, retry_after=retry_after, data=document
    )


#: What a failed mint keeps as it arrived. The token endpoint has no other
#: answer for a request that carries no credential, and the words of any
#: other refusal may be about a credential this client never sent, so
#: anything else is reported as a problem at the service's end.
_MINT_KEPT_CODES = frozenset(
    {
        CODE_PAUSED,
        "RATE_LIMITED",
        CODE_TIMEOUT,
        CODE_UNREACHABLE,
        CODE_INVALID_RESPONSE,
        CODE_SERVER_ERROR,
    }
)

def _wait_phrase(seconds: int | None) -> str:
    """When to try again, in words, from a ``Retry-After`` count."""
    if seconds is None or seconds <= 0:
        return "later"
    minutes = max(1, math.ceil(seconds / 60))
    if minutes >= 120:
        return f"in about {math.ceil(minutes / 60)} hours"
    return f"in about {minutes} minute{'' if minutes == 1 else 's'}"


def _mint_failure(result: FeedbackResult) -> FeedbackResult:
    """Say why this machine could not get a token, in the client's words.

    A pause is the service's own news, so its remediation is shown as it
    arrived. Everything else is said here: what a person needs is that
    nothing was sent, that the report is kept, and when to try again.
    """
    code = result.code if result.code in _MINT_KEPT_CODES else CODE_SERVER_ERROR
    if code == CODE_PAUSED:
        return _failure(
            code,
            remediation=result.remediation,
            status_code=result.status_code,
            data=result.data,
        )
    if code == "RATE_LIMITED":
        return _rate_limited(result, sending=True)
    return _failure(code, status_code=result.status_code, retry_after=result.retry_after)


def _rate_limited(result: FeedbackResult, *, sending: bool) -> FeedbackResult:
    """Say that a limit was reached, and when to try again, in the client's words."""
    wait = _wait_phrase(result.retry_after)
    if sending:
        message = _SEND_RATE_LIMITED_MESSAGE
        remediation = f"Try again {wait}. Your feedback report is kept as a draft on this machine."
    else:
        message = _MESSAGES["RATE_LIMITED"]
        remediation = f"Try again {wait}."
    return _failure(
        "RATE_LIMITED",
        message=message,
        remediation=remediation,
        status_code=result.status_code,
        retry_after=result.retry_after,
        data=result.data,
    )


def _token_refused(result: FeedbackResult, *, source: str, sending: bool) -> FeedbackResult:
    """Say that a token was refused, in the client's words, keeping the code."""
    code = result.code or CODE_INVALID_TOKEN
    if source != "file":
        message, remediation = _ENVIRONMENT_MESSAGE, _ENVIRONMENT_REMEDIATION
    elif not sending:
        message, remediation = _UNRECOGNIZED_MESSAGE, _UNRECOGNIZED_REMEDIATION
    else:
        message = _MESSAGES.get(code, _GENERIC_MESSAGE)
        remediation = _FALLBACK_REMEDIATION.get(code, _GENERIC_REMEDIATION)
    return _failure(
        code,
        message=message,
        remediation=remediation,
        status_code=result.status_code,
        data=result.data,
    )


def _mint(
    cp_host: str | None, home: Path | None, timeout: float
) -> tokens.StoredToken | FeedbackResult:
    """Mint and store a token for this device, or say why it could not be."""
    minted = tokens.mint(cp_host=cp_host, home=home, timeout=timeout)
    if minted.ok and minted.token is not None:
        return minted.token
    return _mint_failure(minted)


def _authorized_call(
    call: Callable[[tokens.StoredToken, str], FeedbackResult],
    *,
    cp_host: str | None,
    home: Path | None,
    timeout: float,
    sending: bool,
) -> tuple[FeedbackResult, bool]:
    """Run *call* under this machine's token, minting one only when sending.

    *call* receives the token and the base URL. The answer is the result
    plus whether the request that produced it carried a token minted
    during this call. The rules are the module docstring's: with no token,
    a submission mints one and a listing or a deletion asks nothing; a file
    token refused while sending is replaced once and the report is sent
    once more; a refused token while listing or deleting gets no further
    request; an environment token is never replaced. A refusal that comes
    back is always in the client's own words.
    """
    token = tokens.read_token(home=home).token
    fresh = False
    if token is None:
        if not sending:
            return _failure(CODE_NOTHING_SENT), False
        minted = _mint(cp_host, home, timeout)
        if isinstance(minted, FeedbackResult):
            return minted, False
        token, fresh = minted, True
    result = call(token, tokens.base_url(cp_host or token.cp_host))
    if result.ok or result.code not in TOKEN_REFUSAL_CODES:
        return result, fresh
    if fresh or not sending or token.source != "file":
        return _token_refused(result, source=token.source, sending=sending), fresh
    minted = _mint(cp_host or token.cp_host, home, timeout)
    if isinstance(minted, FeedbackResult):
        return minted, False
    retried = call(minted, tokens.base_url(cp_host or minted.cp_host))
    if not retried.ok and retried.code in TOKEN_REFUSAL_CODES:
        return _token_refused(retried, source=minted.source, sending=True), True
    return retried, True


# ---------------------------------------------------------------------------
# The calls
# ---------------------------------------------------------------------------


def mint_token(
    *,
    cp_host: str | None = None,
    home: Path | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> FeedbackResult:
    """Mint and store a token for this device now (``s0ma feedback enroll``).

    Sending never needs this: :func:`submit` mints on its own. It is here
    for the unlisted ``enroll`` command, and replaces any stored token.
    """
    minted = _mint(cp_host, home, timeout)
    if isinstance(minted, FeedbackResult):
        return minted
    return FeedbackResult(ok=True, token=minted)


def submit(
    envelope: FeedbackEnvelope,
    *,
    idempotency_key: str,
    channel: str,
    approval_method: str,
    created_ts: int | None = None,
    cp_host: str | None = None,
    home: Path | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> FeedbackResult:
    """Send one approved feedback report and return its receipt.

    Call this only after the person approved the report: with no token on
    this machine it mints one first (module docstring). *idempotency_key*
    is the draft's key, reused by every retry of this report, including the
    one retry under a replacement token: the server replays the original
    receipt rather than filing a second report (contract §2).

    The returned receipt is checked against the hash of the report that was
    sent. A receipt that confirms a different hash is a failure, not a
    success — contract §3.4 forbids telling a user their feedback was
    received on a receipt that does not match.
    """
    wrapper = build_submission(
        envelope,
        channel=channel,
        approval_method=approval_method,
        created_ts=created_ts,
    )
    size = len(canonical_bytes(wrapper))
    if size > BODY_MAX_BYTES:
        return _failure(
            CODE_TOO_LARGE,
            message=(
                f"This feedback report is too large to send: {size:,} bytes, "
                f"and the limit is {BODY_MAX_BYTES:,}."
            ),
        )
    expected = payload_sha256(wrapper["envelope"])

    def post(token: tokens.StoredToken, base: str) -> FeedbackResult:
        return request_json(
            "POST",
            f"{base}{FEEDBACK_PATH}",
            bearer=token.token,
            body=wrapper,
            extra_headers={"Idempotency-Key": idempotency_key},
            timeout=timeout,
        )

    result, fresh = _authorized_call(
        post, cp_host=cp_host, home=home, timeout=timeout, sending=True
    )
    if not result.ok:
        if result.code == "RATE_LIMITED":
            return _rate_limited(result, sending=True)
        if fresh and result.code == CODE_BAD_REQUEST and result.status_code == 400:
            # A new device has filed nothing, so a 400 for this key is the
            # contract's cross-reporter refusal: an earlier attempt under
            # the old token was filed and its answer was lost.
            return _failure(CODE_LIKELY_RECEIVED, status_code=400, data=result.data)
        return result
    try:
        receipt = FeedbackReceipt.from_dict(result.data or {})
    except ValueError:
        return _failure(
            CODE_INVALID_RESPONSE, status_code=result.status_code, data=result.data
        )
    if receipt.payload_sha256 != expected:
        return _failure(
            CODE_HASH_MISMATCH,
            status_code=result.status_code,
            data=result.data,
            receipt=receipt,
        )
    return FeedbackResult(
        ok=True,
        status_code=result.status_code,
        receipt=receipt,
        feedback_id=receipt.feedback_id,
        data=result.data,
    )


def list_reports(
    *,
    cp_host: str | None = None,
    home: Path | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> FeedbackResult:
    """List your own feedback reports, newest first.

    The service answers ``{ok, count, reports}`` and omits deleted reports
    entirely (contract r4 item 3), so an absent report is a deleted one.
    With no token on this machine nothing is asked and ``NOTHING_SENT``
    comes back.
    """

    def get(token: tokens.StoredToken, base: str) -> FeedbackResult:
        return request_json(
            "GET", f"{base}{FEEDBACK_PATH}", bearer=token.token, timeout=timeout
        )

    result, _ = _authorized_call(
        get, cp_host=cp_host, home=home, timeout=timeout, sending=False
    )
    if not result.ok:
        if result.code == "RATE_LIMITED":
            return _rate_limited(result, sending=False)
        return result
    listed = (result.data or {}).get("reports")
    if not isinstance(listed, list):
        return _failure(
            CODE_INVALID_RESPONSE, status_code=result.status_code, data=result.data
        )
    rows: list[FeedbackReportRow] = []
    for entry in listed:
        if not isinstance(entry, dict):
            return _failure(
                CODE_INVALID_RESPONSE, status_code=result.status_code, data=result.data
            )
        try:
            rows.append(FeedbackReportRow.from_dict(entry))
        except ValueError:
            return _failure(
                CODE_INVALID_RESPONSE, status_code=result.status_code, data=result.data
            )
    return FeedbackResult(
        ok=True, status_code=result.status_code, reports=tuple(rows), data=result.data
    )


def delete_report(
    feedback_id: str,
    *,
    cp_host: str | None = None,
    home: Path | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> FeedbackResult:
    """Delete exactly one of your own feedback reports.

    An id that belongs to someone else is answered ``NOT_FOUND``, exactly
    as an unknown id is: ownership failure and non-existence are
    indistinguishable by design (contract §2.1). With no token on this
    machine nothing is asked and ``NOTHING_SENT`` comes back.
    """
    identifier = feedback_id.strip()
    if not identifier:
        return _failure(
            CODE_BAD_REQUEST,
            message="No feedback report id was given, so nothing was deleted.",
            remediation=(
                "Run `s0ma feedback list` to see your reports, then pass the id of the "
                "one to delete."
            ),
        )
    quoted = urllib.parse.quote(identifier, safe="")

    def delete(token: tokens.StoredToken, base: str) -> FeedbackResult:
        return request_json(
            "DELETE", f"{base}{FEEDBACK_PATH}/{quoted}", bearer=token.token, timeout=timeout
        )

    result, _ = _authorized_call(
        delete, cp_host=cp_host, home=home, timeout=timeout, sending=False
    )
    if not result.ok:
        if result.code == "RATE_LIMITED":
            return _rate_limited(result, sending=False)
        return result
    return FeedbackResult(
        ok=True,
        status_code=result.status_code,
        feedback_id=str((result.data or {}).get("feedback_id", identifier)),
        data=result.data,
    )


#: The plan's name for :func:`delete_report`. The longer name is what the
#: package exports, because a bare ``delete`` in a shared namespace reads
#: as "delete what?".
delete = delete_report
