"""Private feasibility probe: the shared corpus against the real ``observed_by``.

Run as ``python reference.py``. Uses a fake provider only and exits nonzero
on any discrepancy.
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import json
import sys
from collections import Counter
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from s0ma.exceptions import ContractViolationError
from s0ma.ganglia import EvaluationResult, observed_by, set_ganglion_dispatch
from s0ma.verifiers.contracts import is_contract_verification_enabled

MAX_SAFE = 2**53 - 1  # Number.MAX_SAFE_INTEGER
invocation: ContextVar[str] = ContextVar("invocation")
BREACH = "provider attempted without a matching approval"


class ProviderRejected(Exception):
    """The fake provider refused the refund."""


class FakeProvider:
    """Records every attempt before it can succeed or fail."""

    def __init__(self) -> None:
        self.attempts: list[tuple[str, str, int]] = []
        self.in_flight = 0
        self.peak = 0

    async def refund(self, request: dict[str, Any]) -> None:
        self.attempts.append((invocation.get(), request["order"], request["cents"]))
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        try:
            await asyncio.sleep(0)  # let the other requests overlap
            if request["reject"]:
                raise ProviderRejected(request["id"])
        finally:
            self.in_flight -= 1


def positive_safe(value: Any) -> bool:
    return type(value) is int and 0 < value <= MAX_SAFE


def price_total(cents: Any, quantity: Any) -> int | None:
    if (type(cents) is not int or not 0 <= cents <= MAX_SAFE) or not positive_safe(
        quantity
    ):
        return None
    total = cents * quantity
    return total if total <= MAX_SAFE else None


async def refund(
    request: dict[str, Any], approval: dict[str, Any] | None, provider: FakeProvider
) -> str:
    # request["claimed"] is the caller's own word, so it is never consulted.
    if (
        approval is None
        or approval["approved"] is not True
        or approval["order"] != request["order"]
        or approval["cents"] != request["cents"]
        or not positive_safe(request["cents"])
    ):
        return "denied"
    await provider.refund(request)
    return "refunded"


async def refund_bypassed(
    request: dict[str, Any], approval: dict[str, Any] | None, provider: FakeProvider
) -> str:
    """Intentional mutation: ``refund`` without its guard."""
    await provider.refund(request)
    return "refunded"


@dataclass
class Run:
    outcomes: list[Any]
    provider: FakeProvider
    judged: Counter[str]


async def run(
    service: Any, cases: list[dict[str, Any]], *, dispatch: bool = True
) -> Run:
    """Make every request at once, through a freshly wired service."""
    provider = FakeProvider()
    judged: Counter[str] = Counter()
    # The watcher's own copy, separate from the approval the service is given.
    trusted = {c["request"]["id"]: copy.deepcopy(c["approval"]) for c in cases}

    def watch_refund(signal: Any) -> EvaluationResult:
        request_id = invocation.get()
        judged[request_id] += 1
        approval = trusted[request_id]
        attempts = [a for a in provider.attempts if a[0] == request_id]
        if attempts and (approval is None or approval["approved"] is not True):
            return EvaluationResult(False, BREACH)
        for _, order, cents in attempts:
            if (order, cents) != (approval["order"], approval["cents"]):
                return EvaluationResult(False, BREACH)
        if len(attempts) > 1:
            return EvaluationResult(False, "provider attempted more than once")
        if bool(attempts and signal.args[0]["reject"]) != isinstance(
            signal.exception, ProviderRejected
        ):
            return EvaluationResult(False, "wrong settled outcome")
        return EvaluationResult(True)

    observed = observed_by(watch_refund, watching=(watch_refund,))(service)

    async def invoke(case):
        token = invocation.set(case["request"]["id"])
        try:
            return await observed(dict(case["request"]), case["approval"], provider)
        finally:
            invocation.reset(token)

    set_ganglion_dispatch(dispatch)
    try:
        outcomes = await asyncio.gather(
            *(invoke(c) for c in cases),
            return_exceptions=True,
        )
    finally:
        set_ganglion_dispatch(True)
    outcomes = ["rejected" if isinstance(x, ProviderRejected) else x for x in outcomes]
    return Run(outcomes, provider, judged)


def discrepancies(cases: list[dict[str, Any]], done: Run, *, judged: int) -> list[str]:
    """The oracle: compare a run with the outcomes the corpus expects."""
    found = []
    calls = Counter(attempt[0] for attempt in done.provider.attempts)
    for case, outcome in zip(cases, done.outcomes):
        request_id = case["request"]["id"]
        for label, actual, expected in (
            ("outcome", outcome, case["outcome"]),
            ("calls", calls[request_id], case["calls"]),
            ("watcher count", done.judged[request_id], judged),
        ):
            if actual != expected:
                found.append(f"{request_id}: {label} {actual!r}, expected {expected!r}")
    if len(done.provider.attempts) != sum(case["calls"] for case in cases):
        found.append("total provider attempts differ from the corpus")
    return found


def corpus_errors(refunds: list[dict[str, Any]]) -> list[str]:
    errors = []
    ids = [case["request"]["id"] for case in refunds]
    if len(set(ids)) != len(ids):
        errors.append("corpus: request ids are not unique")
    if {case["outcome"] for case in refunds} != {"denied", "refunded", "rejected"}:
        errors.append("corpus: outcomes must cover denied, refunded and rejected")
    for case in refunds:
        amounts = [
            part["cents"] for part in (case["request"], case["approval"]) if part
        ]
        if not all(positive_safe(cents) for cents in amounts):
            errors.append(f"corpus: {case['request']['id']} has unsafe cents")
    return errors


async def check_refunds(refunds: list[dict[str, Any]]) -> list[str]:
    errors = []
    done = await run(refund, refunds)
    errors += discrepancies(refunds, done, judged=1)
    if done.provider.peak < 2:
        errors.append("requests did not overlap in the provider")

    # The guard is the service's own: it must hold with no watcher running.
    denied = [case for case in refunds if case["outcome"] == "denied"]
    done = await run(refund, denied, dispatch=False)
    errors += [f"dispatch off: {e}" for e in discrepancies(denied, done, judged=0)]

    if inspect.signature(refund) != inspect.signature(refund_bypassed):
        errors.append("mutation: signature differs from the service")
    for case in denied:
        request_id = case["request"]["id"]
        done = await run(refund_bypassed, [case], dispatch=False)
        if len(done.provider.attempts) != 1 or not discrepancies(
            [case], done, judged=0
        ):
            errors.append(f"mutation {request_id}: the oracle missed the bypass")
        done = await run(refund_bypassed, [case])
        error = done.outcomes[0]
        if case["request"]["reject"] and not isinstance(
            getattr(error, "__cause__", None), ProviderRejected
        ):
            errors.append("provider rejection cause lost")
        # A watcher fault raises the same type, so the reason is checked too.
        if not isinstance(error, ContractViolationError) or BREACH not in str(error):
            errors.append(
                f"mutation {request_id}: expected a watched breach, got {error!r}"
            )
        if not discrepancies([case], done, judged=1):
            errors.append(
                f"mutation {request_id}: the oracle missed the watched bypass"
            )
    return errors


def check_prices(prices: list[dict[str, Any]]) -> list[str]:
    errors = []
    for case in prices:
        actual = price_total(case["cents"], case["quantity"])
        if actual != case["total"]:
            errors.append(f"price {case}: got {actual!r}")
    return errors


def main() -> int:
    corpus = json.loads(
        Path(__file__).with_name("cases.json").read_text(encoding="utf-8")
    )
    refunds, prices = corpus["refunds"], corpus["prices"]
    errors = corpus_errors(refunds)
    if not is_contract_verification_enabled():
        errors.append("contract verification is off; unset S0MA_VERIFY_CONTRACTS")
    errors += asyncio.run(check_refunds(refunds))
    errors += check_prices(prices)
    for error in errors:
        print(f"FAIL {error}", file=sys.stderr)
    print(
        f"{'FAIL' if errors else 'ok'}: {len(refunds)} refunds, {len(prices)} prices, "
        f"{len(errors)} discrepancies"
    )
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
