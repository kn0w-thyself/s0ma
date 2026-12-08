"""Ganglion dispatch: ``s0ma.ganglia`` and the ``observed_by`` wrapper.

ADR-018: a ``FUNCTION_BOUNDARY`` ganglion is called at each call of each
part it observes, with that one call. These tests wire parts by hand,
with no DSL, and cover the two body shapes, the verdicts, what a breach
and a fault do for a watched and an observed part, a part that raises,
``async def`` parts, the order, and the two switches.
"""

from __future__ import annotations

import asyncio
import functools
import importlib
import itertools
import logging
import os
import subprocess
import sys
import textwrap
import threading
from typing import TYPE_CHECKING, Any

import pytest

from s0ma import ganglia as ganglia_module
from s0ma.anomaly_stream import (
    reset_runtime_anomaly_subscribers,
    subscribe_runtime_anomalies,
)
from s0ma.decorators import component
from s0ma.exceptions import ContractViolationError
from s0ma.ganglia import (
    EvaluationResult,
    Signal,
    is_ganglion_dispatch_enabled,
    observed_by,
    set_ganglion_dispatch,
)
from s0ma.registry import get_registry
from s0ma.types import AnomalyKind, AnomalySeverity, ComponentKind, Layer
from s0ma.verifiers.contracts import precondition, set_contract_verification

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator
    from pathlib import Path

    from s0ma.models import Anomaly


@pytest.fixture(autouse=True)
def _reset_switches() -> Iterator[None]:
    yield
    set_ganglion_dispatch(enabled=True)
    set_contract_verification(enabled=True)
    reset_runtime_anomaly_subscribers()


@pytest.fixture()
def anomalies() -> list[Anomaly]:
    heard: list[Anomaly] = []
    subscribe_runtime_anomalies(heard.append)
    return heard


_COUNTER = itertools.count()


@pytest.fixture()
def make_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[[str, str], str]]:
    """Write a module under a fresh name and return that name.

    The module is not imported; ``sys.path`` reaches it for the test,
    and it is dropped from ``sys.modules`` afterwards.
    """
    monkeypatch.syspath_prepend(str(tmp_path))
    made: list[str] = []

    def make(stem: str, source: str) -> str:
        name = f"{stem}_{os.getpid()}_{next(_COUNTER)}"
        (tmp_path / f"{name}.py").write_text(textwrap.dedent(source), encoding="utf-8")
        importlib.invalidate_caches()
        made.append(name)
        return name

    yield make
    for name in made:
        sys.modules.pop(name, None)


def _held(_signal: Signal) -> bool:
    return True


def _breach(reason: str) -> Callable[[Signal], EvaluationResult]:
    def body(_signal: Signal) -> EvaluationResult:
        return EvaluationResult(held=False, reason=reason)

    return body


# ---------------------------------------------------------------------------
# Body shapes
# ---------------------------------------------------------------------------


class TestPlainBody:
    def test_called_once_after_the_call_with_the_finished_signal(self) -> None:
        seen: list[Signal] = []
        calls: list[str] = []

        def watch(signal: Signal) -> None:
            calls.append("watcher")
            seen.append(signal)

        payload = {"key": "value"}

        @observed_by(watch)
        def part(data: dict[str, str], *, scale: int) -> int:
            calls.append("part")
            return len(data) * scale

        assert part(payload, scale=3) == 3
        assert calls == ["part", "watcher"]
        (signal,) = seen
        assert signal.part == part.__qualname__
        assert signal.args[0] is payload
        assert signal.kwargs == {"scale": 3}
        assert signal.result == 3
        assert signal.exception is None
        assert signal.ended_at is not None
        assert signal.started_at <= signal.ended_at
        assert isinstance(signal.duration_ns, int)
        assert signal.duration_ns >= 0

    def test_signal_and_result_are_frozen(self) -> None:
        signal = Signal(part="p", started_at=1.0)
        verdict = EvaluationResult(held=True)
        with pytest.raises(AttributeError):
            signal.part = "q"  # type: ignore[misc]
        with pytest.raises(AttributeError):
            verdict.held = False  # type: ignore[misc]
        assert verdict.reason == ""
        assert dict(verdict.details) == {}

    def test_wrapper_keeps_the_part_name_and_doc(self) -> None:
        @observed_by(_held)
        def part() -> None:
            """The part's own doc."""

        assert part.__name__ == "part"
        assert part.__doc__ == "The part's own doc."
        assert part.__wrapped__ is not None  # type: ignore[attr-defined]


class TestGeneratorBody:
    def test_baseline_catches_a_side_effect(self, tmp_path: Path) -> None:
        settings = tmp_path / "settings.txt"
        settings.write_text("a", encoding="utf-8")

        def guard_writes(signal: Signal) -> Generator[None, Signal, Any]:
            before = signal.args[0].read_text(encoding="utf-8")
            signal = yield
            if signal.args[0].read_text(encoding="utf-8") != before:
                return EvaluationResult(False, "the file changed during a read")
            return None

        @observed_by(guard_writes, watching=(guard_writes,))
        def read_settings(path: Path, *, touch: bool = False) -> str:
            text = path.read_text(encoding="utf-8")
            if touch:
                path.write_text(text + "b", encoding="utf-8")
            return text

        assert read_settings(settings) == "a"
        with pytest.raises(ContractViolationError) as caught:
            read_settings(settings, touch=True)
        assert str(caught.value).endswith("the file changed during a read")

    def test_opening_signal_has_no_outcome(self) -> None:
        opened: list[Signal] = []
        finished: list[Signal] = []

        def watch(signal: Signal) -> Generator[None, Signal, None]:
            opened.append(signal)
            finished.append((yield))

        @observed_by(watch)
        def part(value: int) -> int:
            return value + 1

        assert part(1) == 2
        (first,) = opened
        assert first.part == part.__qualname__
        assert first.args == (1,)
        assert first.result is None
        assert first.exception is None
        assert first.ended_at is None
        assert first.duration_ns is None
        assert first.started_at > 0
        (last,) = finished
        assert last.result == 2
        assert last.started_at == first.started_at
        assert last.ended_at is not None
        assert last.duration_ns is not None

    def test_returning_before_the_yield_gives_the_verdict_early(self) -> None:
        ran: list[str] = []

        def watch(_signal: Signal) -> Generator[None, Signal, EvaluationResult]:
            ran.append("watcher")
            return EvaluationResult(False, "decided before the call")
            yield  # makes this a generator function

        @observed_by(watch, watching=(watch,))
        def part() -> str:
            ran.append("part")
            return "done"

        with pytest.raises(ContractViolationError, match="decided before the call"):
            part()
        assert ran == ["watcher", "part"]

    def test_returning_held_before_the_yield_lets_the_call_return(self) -> None:
        def watch(_signal: Signal) -> Generator[None, Signal, bool]:
            return True
            yield  # makes this a generator function

        @observed_by(watch, watching=(watch,))
        def part() -> str:
            return "done"

        assert part() == "done"

    def test_raising_before_the_yield_is_a_fault(self) -> None:
        ran: list[str] = []

        def watch(_signal: Signal) -> Generator[None, Signal, None]:
            raise RuntimeError("no baseline")
            yield  # makes this a generator function

        @observed_by(watch, watching=(watch,))
        def part() -> str:
            ran.append("part")
            return "done"

        with pytest.raises(ContractViolationError) as caught:
            part()
        assert ran == ["part"]
        assert str(caught.value).endswith(
            "the ganglion raised before its first yield: RuntimeError: no baseline"
        )

    def test_yielding_twice_is_a_fault_and_the_body_is_closed(self) -> None:
        closed: list[bool] = []

        def watch(_signal: Signal) -> Generator[None, Signal, None]:
            try:
                yield
                yield
            finally:
                closed.append(True)

        @observed_by(watch, watching=(watch,))
        def part() -> str:
            return "done"

        with pytest.raises(ContractViolationError) as caught:
            part()
        assert str(caught.value).endswith("the ganglion yielded twice")
        assert closed == [True]

    def test_raising_after_the_yield_is_a_fault(self) -> None:
        def watch(_signal: Signal) -> Generator[None, Signal, None]:
            yield
            raise ValueError("lost the baseline")

        @observed_by(watch, watching=(watch,))
        def part() -> str:
            return "done"

        with pytest.raises(
            ContractViolationError,
            match="the ganglion raised: ValueError: lost the baseline",
        ):
            part()


# ---------------------------------------------------------------------------
# Verdicts and faults
# ---------------------------------------------------------------------------


class TestVerdicts:
    @pytest.mark.parametrize(
        "verdict",
        [True, None, EvaluationResult(True), EvaluationResult(True, "fine")],
        ids=["true", "none", "result-held", "result-held-with-reason"],
    )
    def test_held_verdicts_let_the_call_return(
        self, verdict: Any, anomalies: list[Anomaly]
    ) -> None:
        def watch(_signal: Signal) -> Any:
            return verdict

        @observed_by(watch, watching=(watch,))
        def part() -> int:
            return 7

        assert part() == 7
        assert anomalies == []

    @pytest.mark.parametrize(
        ("verdict", "reason"),
        [
            (False, "the ganglion returned False"),
            (EvaluationResult(False, "too many rows"), "too many rows"),
            (EvaluationResult(False), "no reason given"),
        ],
        ids=["false", "result-with-reason", "result-without-reason"],
    )
    def test_breach_verdicts(self, verdict: Any, reason: str) -> None:
        def watch(_signal: Signal) -> Any:
            return verdict

        @observed_by(watch, watching=(watch,))
        def part() -> int:
            return 7

        with pytest.raises(ContractViolationError) as caught:
            part()
        assert str(caught.value) == (
            f"Prohibition breached for {part.__qualname__}, watched by {__name__}:"
            f"TestVerdicts.test_breach_verdicts.<locals>.watch: {reason}"
        )

    @pytest.mark.parametrize(
        ("value", "type_name"),
        [(42, "int"), ("held", "str"), (Signal(part="p", started_at=0.0), "Signal")],
        ids=["int", "str", "signal"],
    )
    def test_a_bad_return_value_is_a_fault(self, value: Any, type_name: str) -> None:
        def watch(_signal: Signal) -> Any:
            return value

        @observed_by(watch, watching=(watch,))
        def part() -> int:
            return 7

        with pytest.raises(ContractViolationError) as caught:
            part()
        assert str(caught.value).endswith(
            f"the ganglion returned a {type_name}, not an EvaluationResult, "
            "True, False or None"
        )

    def test_a_body_that_raises_is_a_fault(self) -> None:
        def watch(_signal: Signal) -> bool:
            raise ValueError("boom")

        @observed_by(watch, watching=(watch,))
        def part() -> int:
            return 7

        with pytest.raises(ContractViolationError) as caught:
            part()
        assert str(caught.value).endswith("the ganglion raised: ValueError: boom")

    def test_an_async_body_is_a_fault(self) -> None:
        async def watch(_signal: Signal) -> bool:
            return True

        @observed_by(watch, watching=(watch,))
        def part() -> int:
            return 7

        with pytest.raises(ContractViolationError, match="is an async function"):
            part()


# ---------------------------------------------------------------------------
# Loading by name
# ---------------------------------------------------------------------------


class TestLoading:
    def test_a_module_that_cannot_be_loaded_is_a_fault(self) -> None:
        @observed_by(
            "s0ma_no_such_module_for_ganglia:watch",
            watching=("s0ma_no_such_module_for_ganglia:watch",),
        )
        def part() -> int:
            return 7

        with pytest.raises(ContractViolationError) as caught:
            part()
        assert str(caught.value) == (
            f"Prohibition breached for {part.__qualname__}, watched by "
            "s0ma_no_such_module_for_ganglia:watch: the ganglion could not "
            "be loaded: ModuleNotFoundError: No module named "
            "'s0ma_no_such_module_for_ganglia'"
        )

    def test_a_missing_name_is_a_fault(
        self, make_module: Callable[[str, str], str]
    ) -> None:
        module = make_module("watchers", "VALUE = 1\n")

        @observed_by(f"{module}:absent", watching=(f"{module}:absent",))
        def part() -> int:
            return 7

        with pytest.raises(ContractViolationError) as caught:
            part()
        assert str(caught.value).endswith(
            f"the ganglion could not be loaded: AttributeError: module '{module}' "
            "has no attribute 'absent'"
        )

    def test_not_callable_is_a_fault(
        self, make_module: Callable[[str, str], str]
    ) -> None:
        module = make_module("watchers", "NOT_CALLABLE = 2\n")

        @observed_by(f"{module}:NOT_CALLABLE", watching=(f"{module}:NOT_CALLABLE",))
        def part() -> int:
            return 7

        with pytest.raises(ContractViolationError, match="is not callable"):
            part()

    def test_loaded_on_the_first_call_and_not_before(
        self, make_module: Callable[[str, str], str]
    ) -> None:
        module = make_module(
            "watchers",
            """
            seen = []

            def watch(signal):
                seen.append(signal.result)
                return True
            """,
        )

        @observed_by(f"{module}:watch")
        def part(value: int) -> int:
            return value

        assert module not in sys.modules
        assert part(1) == 1
        assert module in sys.modules
        assert part(2) == 2
        assert sys.modules[module].seen == [1, 2]

    def test_a_failed_load_is_tried_again(
        self, make_module: Callable[[str, str], str], tmp_path: Path
    ) -> None:
        name = make_module("late", "")
        (tmp_path / f"{name}.py").unlink()
        sys.modules.pop(name, None)
        importlib.invalidate_caches()

        @observed_by(f"{name}:watch", watching=(f"{name}:watch",))
        def part() -> int:
            return 7

        with pytest.raises(ContractViolationError, match="could not be loaded"):
            part()
        (tmp_path / f"{name}.py").write_text(
            "def watch(signal):\n    return True\n", encoding="utf-8"
        )
        importlib.invalidate_caches()
        assert part() == 7

    @pytest.mark.parametrize("bad", ["no_colon", ":name", "module:", ""])
    def test_a_malformed_name_is_refused_at_decoration(self, bad: str) -> None:
        with pytest.raises(ValueError, match="'module:name'"):
            observed_by(bad)

    def test_no_ganglion_is_refused(self) -> None:
        with pytest.raises(ValueError, match="at least one ganglion"):
            observed_by()

    def test_watching_a_ganglion_not_given_is_refused(self) -> None:
        with pytest.raises(ValueError, match="not one of the ganglia"):
            observed_by("a:watch", watching=("b:watch",))

    def test_a_callable_is_named_by_module_and_qualified_name(self) -> None:
        @observed_by(_held, "a.module:watch", watching=("a.module:watch",))
        def part() -> None:
            pass

        assert part.__s0ma_observed_by__ == (  # type: ignore[attr-defined]
            "a.module:watch",
            f"{__name__}:_held",
        )
        assert part.__s0ma_watched_by__ == (  # type: ignore[attr-defined]
            "a.module:watch",
        )


# ---------------------------------------------------------------------------
# What a verdict does
# ---------------------------------------------------------------------------


def _named(module: str, name: str, body: Callable[..., Any]) -> Callable[..., Any]:
    body.__module__ = module
    body.__qualname__ = name
    return body


class TestWatchedAndObserved:
    def test_one_error_names_every_watched_breach_and_every_watcher_runs(
        self, anomalies: list[Anomaly]
    ) -> None:
        ran: list[str] = []

        def make(name: str, verdict: Any) -> Callable[[Signal], Any]:
            def body(_signal: Signal) -> Any:
                ran.append(name)
                return verdict

            return _named("watchers", name, body)

        first = make("first", EvaluationResult(False, "first reason"))
        second = make("second", True)
        third = make("third", False)
        fourth = make("fourth", EvaluationResult(False, "only observed"))

        @observed_by(first, second, third, fourth, watching=(first, second, third))
        def part() -> int:
            return 7

        with pytest.raises(ContractViolationError) as caught:
            part()
        assert sorted(ran) == ["first", "fourth", "second", "third"]
        assert str(caught.value).splitlines() == [
            f"Prohibition breached for {part.__qualname__}, watched by "
            "watchers:first: first reason",
            f"Prohibition breached for {part.__qualname__}, watched by "
            "watchers:third: the ganglion returned False",
        ]
        assert [(a.severity, a.details["ganglion"]) for a in anomalies] == [
            (AnomalySeverity.ERROR, "watchers:first"),
            (AnomalySeverity.WARNING, "watchers:fourth"),
            (AnomalySeverity.ERROR, "watchers:third"),
        ]

    def test_observed_only_breach_warns_and_the_call_returns(
        self, anomalies: list[Anomaly], caplog: pytest.LogCaptureFixture
    ) -> None:
        watch = _named("watchers", "watch", _breach("a slow call"))

        @observed_by(watch)
        def part() -> int:
            return 7

        with caplog.at_level(logging.WARNING, logger="s0ma.ganglia"):
            assert part() == 7
        message = (
            "Ganglion watchers:watch found a breach in a call of "
            f"{part.__qualname__}: a slow call"
        )
        (anomaly,) = anomalies
        assert anomaly.kind is AnomalyKind.NOCICEPTION
        assert anomaly.severity is AnomalySeverity.WARNING
        assert anomaly.message == message
        assert [(r.name, r.levelno, r.getMessage()) for r in caplog.records] == [
            ("s0ma.ganglia", logging.WARNING, message)
        ]

    def test_observed_only_fault_warns_and_the_call_returns(
        self, anomalies: list[Anomaly], caplog: pytest.LogCaptureFixture
    ) -> None:
        def watch(_signal: Signal) -> bool:
            raise KeyError("missing")

        _named("watchers", "watch", watch)

        @observed_by(watch)
        def part() -> int:
            return 7

        with caplog.at_level(logging.WARNING, logger="s0ma.ganglia"):
            assert part() == 7
        message = (
            f"Ganglion watchers:watch could not judge a call of {part.__qualname__}: "
            "the ganglion raised: KeyError: 'missing'"
        )
        (anomaly,) = anomalies
        assert anomaly.severity is AnomalySeverity.WARNING
        assert anomaly.message == message
        assert anomaly.details["finding"] == "fault"
        assert [r.getMessage() for r in caplog.records] == [message]

    def test_watched_breach_emits_an_error_anomaly_before_the_raise(
        self, anomalies: list[Anomaly]
    ) -> None:
        watch = _named("watchers", "watch", _breach("wrote a file"))

        @observed_by(watch, watching=(watch,))
        def part() -> int:
            return 7

        with pytest.raises(ContractViolationError):
            part()
        (anomaly,) = anomalies
        assert anomaly.kind is AnomalyKind.NOCICEPTION
        assert anomaly.severity is AnomalySeverity.ERROR
        assert anomaly.message == (
            f"Prohibition breached for {part.__qualname__}, watched by watchers:watch: "
            "wrote a file"
        )

    def test_anomaly_details_and_the_registered_name(
        self, anomalies: list[Anomaly]
    ) -> None:
        def watch(_signal: Signal) -> EvaluationResult:
            return EvaluationResult(False, "wrote a file", {"path": "/tmp/x", "count": 2})

        _named("watchers", "watch", watch)

        @component(
            name="registered_part_name",
            kind=ComponentKind.FUNCTION,
            layer=Layer.DOMAIN,
            intent="A part registered under a name of its own",
        )
        @observed_by(watch, watching=(watch,))
        def part() -> int:
            return 7

        with pytest.raises(ContractViolationError) as caught:
            part()
        assert str(caught.value).startswith(
            "Prohibition breached for registered_part_name, watched by"
        )
        (anomaly,) = anomalies
        assert anomaly.component_name == "registered_part_name"
        assert anomaly.details == {
            "source": "ganglion",
            "ganglion": "watchers:watch",
            "watched": True,
            "finding": "breach",
            "reason": "wrote a file",
            "verdict_details": {"path": "/tmp/x", "count": 2},
        }

    def test_the_signal_names_the_part_by_its_registered_name(self) -> None:
        seen: list[str] = []

        def watch(signal: Signal) -> None:
            seen.append(signal.part)

        @component(
            name="another_registered_name",
            kind=ComponentKind.FUNCTION,
            layer=Layer.DOMAIN,
            intent="A part registered under a name of its own",
        )
        @observed_by(watch)
        def part() -> int:
            return 7

        part()
        assert seen == ["another_registered_name"]
        assert get_registry(persist=False).get("another_registered_name") is not None

    def test_watchers_run_on_the_callers_thread(self) -> None:
        threads: list[int] = []

        def watch(_signal: Signal) -> Generator[None, Signal, None]:
            threads.append(threading.get_ident())
            yield
            threads.append(threading.get_ident())

        @observed_by(watch)
        def part() -> None:
            threads.append(threading.get_ident())

        part()
        assert threads == [threading.get_ident()] * 3


# ---------------------------------------------------------------------------
# A part that raises
# ---------------------------------------------------------------------------


class TestPartRaises:
    def test_watchers_see_the_exception_and_it_reaches_the_caller(self) -> None:
        seen: list[Signal] = []

        def watch(signal: Signal) -> bool:
            seen.append(signal)
            return True

        @observed_by(watch, watching=(watch,))
        def part() -> int:
            raise ValueError("refused")

        with pytest.raises(ValueError, match="refused"):
            part()
        (signal,) = seen
        assert isinstance(signal.exception, ValueError)
        assert signal.result is None
        assert signal.ended_at is not None

    def test_a_watched_breach_raises_from_the_parts_exception(self) -> None:
        def watch(signal: Signal) -> EvaluationResult:
            return EvaluationResult(False, f"raised {type(signal.exception).__name__}")

        @observed_by(watch, watching=(watch,))
        def part() -> int:
            raise ValueError("refused")

        with pytest.raises(ContractViolationError) as caught:
            part()
        assert str(caught.value).endswith("raised ValueError")
        assert isinstance(caught.value.__cause__, ValueError)

    def test_an_observed_breach_lets_the_parts_exception_through(self) -> None:
        watch = _breach("raised")

        @observed_by(watch)
        def part() -> int:
            raise ValueError("refused")

        with pytest.raises(ValueError, match="refused"):
            part()

    def test_keyboard_interrupt_skips_the_watchers_and_closes_generators(
        self,
    ) -> None:
        events: list[str] = []

        def plain(_signal: Signal) -> bool:
            events.append("plain ran")
            return False

        def gen(_signal: Signal) -> Generator[None, Signal, bool]:
            events.append("gen started")
            try:
                yield
                events.append("gen finished")
            finally:
                events.append("gen closed")
            return False

        @observed_by(plain, gen, watching=(plain, gen))
        def part() -> None:
            raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            part()
        assert events == ["gen started", "gen closed"]


# ---------------------------------------------------------------------------
# async parts
# ---------------------------------------------------------------------------


class TestAsyncPart:
    def test_the_wrapper_awaits_the_part_before_the_watchers_finish(self) -> None:
        events: list[str] = []

        def watch(signal: Signal) -> Generator[None, Signal, bool]:
            events.append("watcher opened")
            signal = yield
            events.append(f"watcher saw {signal.result!r}")
            return True

        @observed_by(watch, watching=(watch,))
        async def part(value: int) -> int:
            events.append("part ran")
            await asyncio.sleep(0)
            return value * 2

        assert asyncio.iscoroutinefunction(part)
        assert asyncio.run(part(4)) == 8
        assert events == ["watcher opened", "part ran", "watcher saw 8"]

    def test_a_watched_breach_raises_from_the_awaited_call(self) -> None:
        watch = _breach("too slow")

        @observed_by(watch, watching=(watch,))
        async def part() -> int:
            return 1

        with pytest.raises(ContractViolationError, match="too slow"):
            asyncio.run(part())

    def test_an_async_part_under_a_contract_decorator(self) -> None:
        seen: list[Any] = []

        def watch(signal: Signal) -> bool:
            seen.append(signal.result)
            return True

        @observed_by(watch)
        @precondition(lambda value: value > 0, "value is positive")
        async def part(value: int) -> int:
            return value + 1

        assert asyncio.iscoroutinefunction(part)
        assert asyncio.run(part(1)) == 2
        assert seen == [2]

    def test_an_async_part_that_raises(self) -> None:
        seen: list[Any] = []

        def watch(signal: Signal) -> bool:
            seen.append(type(signal.exception).__name__)
            return True

        @observed_by(watch)
        async def part() -> int:
            raise LookupError("none")

        with pytest.raises(LookupError):
            asyncio.run(part())
        assert seen == ["LookupError"]


# ---------------------------------------------------------------------------
# Re-entry and order
# ---------------------------------------------------------------------------


class TestReentryAndOrder:
    def test_a_wired_part_called_by_a_watcher_runs_bare(self) -> None:
        watcher_calls: list[int] = []
        other_calls: list[int] = []

        def other_watch(_signal: Signal) -> bool:
            other_calls.append(1)
            return True

        @observed_by(other_watch)
        def other() -> int:
            return 2

        def watch(signal: Signal) -> bool:
            watcher_calls.append(1)
            # Both calls run bare: no watcher sees them.
            return part(signal.args[0] - 1) >= 0 and other() == 2

        @observed_by(watch)
        def part(value: int) -> int:
            return value

        assert part(5) == 5
        assert watcher_calls == [1]
        assert other_calls == []
        assert other() == 2
        assert other_calls == [1]

    def test_watchers_run_by_module_then_name(self) -> None:
        events: list[str] = []

        def make(module: str, name: str) -> Callable[[Signal], Any]:
            def body(_signal: Signal) -> Generator[None, Signal, bool]:
                events.append(f"open {module}:{name}")
                yield
                events.append(f"finish {module}:{name}")
                return True

            return _named(module, name, body)

        def plain_body(_signal: Signal) -> bool:
            events.append("plain mod_a:b_plain")
            return True

        late = make("mod_b", "a_watch")
        second = make("mod_a", "c_watch")
        plain = _named("mod_a", "b_plain", plain_body)
        first = make("mod_a", "a_watch")

        @observed_by(late, second, plain, first)
        def part() -> None:
            events.append("part")

        assert part.__s0ma_observed_by__ == (  # type: ignore[attr-defined]
            "mod_a:a_watch",
            "mod_a:b_plain",
            "mod_a:c_watch",
            "mod_b:a_watch",
        )
        part()
        assert events == [
            "open mod_a:a_watch",
            "open mod_a:c_watch",
            "open mod_b:a_watch",
            "part",
            "finish mod_a:a_watch",
            "plain mod_a:b_plain",
            "finish mod_a:c_watch",
            "finish mod_b:a_watch",
        ]

    def test_a_ganglion_named_twice_runs_once(self) -> None:
        calls: list[int] = []

        def watch(_signal: Signal) -> bool:
            calls.append(1)
            return True

        @observed_by(watch, watch)
        def part() -> None:
            pass

        part()
        assert calls == [1]

    def test_the_same_callable_passed_twice_runs_once_and_is_watched(
        self,
    ) -> None:
        calls: list[int] = []

        def watch(_signal: Signal) -> bool:
            calls.append(1)
            return False

        @observed_by(watch, watch, watching=(watch,))
        def part() -> None:
            pass

        with pytest.raises(ContractViolationError) as caught:
            part()
        assert calls == [1]
        assert len(str(caught.value).splitlines()) == 1

    def test_a_name_passed_twice_counts_once(self) -> None:
        wrapped = observed_by("a.module:watch", "a.module:watch")(lambda: None)
        assert wrapped.__s0ma_observed_by__ == (  # type: ignore[attr-defined]
            "a.module:watch",
        )


def _factory(verdict: bool, calls: list[str], label: str) -> Callable[[Signal], bool]:
    def guard(_signal: Signal) -> bool:
        calls.append(label)
        return verdict

    return guard


class TestDistinctGanglia:
    """Callables are told apart by identity; one name cannot stand for two."""

    def test_two_callables_from_one_factory_are_refused(self) -> None:
        calls: list[str] = []
        g_a = _factory(True, calls, "a")
        g_b = _factory(False, calls, "b")
        assert g_a.__qualname__ == g_b.__qualname__

        with pytest.raises(ValueError) as caught:

            @observed_by(g_a, g_b, watching=(g_b,))
            def part() -> None:
                pass

        message = str(caught.value)
        assert f"{__name__}:_factory.<locals>.guard" in message
        assert "each ganglion needs a name of its own" in message
        assert "__qualname__" in message
        assert calls == []

    def test_two_lambdas_are_refused(self) -> None:
        first = lambda _signal: True  # noqa: E731
        second = lambda _signal: False  # noqa: E731

        with pytest.raises(ValueError, match="needs a name of its own") as caught:

            @observed_by(first, second, watching=(second,))
            def part() -> None:
                pass

        assert "<lambda>" in str(caught.value)

    def test_a_callable_and_a_name_for_the_same_ref_are_refused(self) -> None:
        with pytest.raises(ValueError, match="needs a name of its own"):
            observed_by(_held, f"{__name__}:_held")

    def test_a_callable_in_watching_matches_only_itself(self) -> None:
        calls: list[str] = []
        held = _named("watchers", "held", _factory(True, calls, "held"))
        breached = _named("watchers", "breached", _factory(False, calls, "breached"))
        stranger = _named("watchers", "breached", _factory(False, calls, "stranger"))

        with pytest.raises(ValueError, match="not one of the ganglia"):
            observed_by(held, breached, watching=(stranger,))

        @observed_by(held, breached, watching=(breached,))
        def part() -> None:
            pass

        assert part.__s0ma_watched_by__ == (  # type: ignore[attr-defined]
            "watchers:breached",
        )
        with pytest.raises(ContractViolationError, match="watchers:breached"):
            part()
        assert sorted(calls) == ["breached", "held"]


class TestShapeKept:
    """A ganglion's body shape is read once, on its first load."""

    def test_the_shape_is_read_once_across_calls(
        self,
        monkeypatch: pytest.MonkeyPatch,
        make_module: Callable[[str, str], str],
    ) -> None:
        module = make_module(
            "watchers",
            """
            def plain(signal):
                return True

            def gen(signal):
                yield
                return True
            """,
        )
        read: list[str] = []
        original = ganglia_module._body_shape

        def counting(body: Callable[..., Any]) -> str:
            read.append(body.__name__)
            return original(body)

        monkeypatch.setattr(ganglia_module, "_body_shape", counting)

        async def async_watch(_signal: Signal) -> bool:
            return True

        @observed_by(f"{module}:plain", f"{module}:gen", async_watch)
        def part() -> int:
            return 7

        for _ in range(3):
            assert part() == 7
        assert sorted(read) == ["async_watch", "gen", "plain"]

    @pytest.mark.parametrize(
        ("body", "shape"),
        [
            (_held, "plain"),
            (lambda _signal: True, "plain"),
        ],
        ids=["function", "lambda"],
    )
    def test_plain_shapes(self, body: Callable[..., Any], shape: str) -> None:
        assert ganglia_module._body_shape(body) == shape

    def test_generator_and_async_shapes(self) -> None:
        def gen(_signal: Signal) -> Generator[None, Signal, bool]:
            yield
            return True

        async def coro(_signal: Signal) -> bool:
            return True

        @functools.wraps(gen)
        def wrapped(signal: Signal) -> Any:
            return gen(signal)

        assert ganglia_module._body_shape(gen) == "generator"
        assert ganglia_module._body_shape(wrapped) == "generator"
        assert ganglia_module._body_shape(coro) == "async"


# ---------------------------------------------------------------------------
# The switches
# ---------------------------------------------------------------------------


class TestSwitches:
    def test_dispatch_is_on_by_default(self) -> None:
        assert is_ganglion_dispatch_enabled() is True

    def test_dispatch_off_calls_the_part_and_nothing_else(
        self, anomalies: list[Anomaly]
    ) -> None:
        calls: list[int] = []

        def watch(_signal: Signal) -> bool:
            calls.append(1)
            return False

        @observed_by(watch, "s0ma_no_such_module_for_ganglia:watch", watching=(watch,))
        def part() -> int:
            return 7

        set_ganglion_dispatch(enabled=False)
        assert is_ganglion_dispatch_enabled() is False
        assert part() == 7
        assert calls == []
        assert anomalies == []
        assert "s0ma_no_such_module_for_ganglia" not in sys.modules
        set_ganglion_dispatch(enabled=True)
        with pytest.raises(ContractViolationError):
            part()
        assert calls == [1]

    def test_dispatch_off_for_an_async_part(self) -> None:
        calls: list[int] = []

        def watch(_signal: Signal) -> bool:
            calls.append(1)
            return False

        @observed_by(watch, watching=(watch,))
        async def part() -> int:
            return 7

        set_ganglion_dispatch(enabled=False)
        assert asyncio.run(part()) == 7
        assert calls == []

    def test_contract_verification_off_reports_but_does_not_raise(
        self, anomalies: list[Anomaly], caplog: pytest.LogCaptureFixture
    ) -> None:
        calls: list[int] = []

        def watch(_signal: Signal) -> EvaluationResult:
            calls.append(1)
            return EvaluationResult(False, "wrote a file")

        _named("watchers", "watch", watch)

        @observed_by(watch, watching=(watch,))
        def part() -> int:
            return 7

        set_contract_verification(enabled=False)
        with caplog.at_level(logging.WARNING, logger="s0ma.ganglia"):
            assert part() == 7
        line = (
            f"Prohibition breached for {part.__qualname__}, watched by "
            "watchers:watch: wrote a file"
        )
        assert calls == [1]
        (anomaly,) = anomalies
        assert anomaly.severity is AnomalySeverity.ERROR
        assert anomaly.message == line
        assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
            (logging.ERROR, line)
        ]

    def test_contract_verification_off_lets_the_parts_exception_through(self) -> None:
        watch = _breach("raised")

        @observed_by(watch, watching=(watch,))
        def part() -> int:
            raise ValueError("refused")

        set_contract_verification(enabled=False)
        with pytest.raises(ValueError, match="refused"):
            part()

    def test_both_off_calls_nothing(self, anomalies: list[Anomaly]) -> None:
        calls: list[int] = []

        def watch(_signal: Signal) -> bool:
            calls.append(1)
            return False

        @observed_by(watch, watching=(watch,))
        def part() -> int:
            return 7

        set_ganglion_dispatch(enabled=False)
        set_contract_verification(enabled=False)
        assert part() == 7
        assert calls == []
        assert anomalies == []

    def test_the_module_flag_mirrors_the_functions(self) -> None:
        set_ganglion_dispatch(enabled=False)
        assert ganglia_module._DISPATCH_GANGLIA is False
        set_ganglion_dispatch(enabled=True)
        assert ganglia_module._DISPATCH_GANGLIA is True

    @pytest.mark.parametrize(
        ("value", "enabled", "output"),
        [("0", False, "7 []"), ("1", True, "7 [1]"), ("false", True, "7 [1]")],
        ids=["zero-is-off", "one-is-on", "anything-else-is-on"],
    )
    def test_the_environment_variable_is_read_at_import(
        self, value: str, enabled: bool, output: str
    ) -> None:
        script = textwrap.dedent(
            """
            import os
            from s0ma.ganglia import is_ganglion_dispatch_enabled, observed_by

            calls = []

            def watch(signal):
                calls.append(1)
                return True

            @observed_by(watch)
            def part():
                return 7

            # A change after import does not reach the switch.
            os.environ["S0MA_DISPATCH_GANGLIA"] = "1" if os.environ[
                "S0MA_DISPATCH_GANGLIA"
            ] == "0" else "0"
            print(is_ganglion_dispatch_enabled())
            print(part(), calls)
            """
        )
        env = dict(os.environ, S0MA_DISPATCH_GANGLIA=value)
        completed = subprocess.run(
            [sys.executable, "-c", script],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr
        assert completed.stdout.splitlines() == [str(enabled), output]


# ---------------------------------------------------------------------------
# Where a named ganglion is looked for
# ---------------------------------------------------------------------------


@pytest.fixture()
def tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[[str, dict[str, str]], Path]]:
    """Write files under a fresh folder on ``sys.path``.

    Every module loaded from those folders is dropped from
    ``sys.modules`` afterwards, and ``sys.path`` is restored.
    """
    roots: list[Path] = []

    def make(folder: str, files: dict[str, str]) -> Path:
        root = tmp_path / folder
        for relative, source in files.items():
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(textwrap.dedent(source), encoding="utf-8")
        monkeypatch.syspath_prepend(str(root))
        importlib.invalidate_caches()
        roots.append(root)
        return root

    yield make
    for name, module in list(sys.modules.items()):
        origin = getattr(module, "__file__", None) or ""
        if any(origin.startswith(str(root)) for root in roots):
            del sys.modules[name]


def _unique(stem: str) -> str:
    return f"{stem}_{os.getpid()}_{next(_COUNTER)}"


_GUARDS = """
seen = []

def watch(signal):
    seen.append(__name__)
    return True
"""


def _settings(ref: str) -> str:
    return f"""
from s0ma.ganglia import observed_by

@observed_by({ref!r}, watching=({ref!r},))
def read_settings():
    return 7
"""


class TestLoadingBesideThePart:
    def test_a_part_in_a_package_loads_its_sibling(
        self, tree: Callable[[str, dict[str, str]], Path]
    ) -> None:
        pkg, guards = _unique("pkg"), _unique("guards")
        tree(
            "root",
            {
                f"{pkg}/__init__.py": "",
                f"{pkg}/settings.py": _settings(f"{guards}:watch"),
                f"{pkg}/{guards}.py": _GUARDS,
            },
        )
        settings = importlib.import_module(f"{pkg}.settings")
        assert settings.read_settings.__module__ == f"{pkg}.settings"
        assert settings.read_settings() == 7
        assert sys.modules[f"{pkg}.{guards}"].seen == [f"{pkg}.{guards}"]
        assert guards not in sys.modules
        assert settings.read_settings.__s0ma_observed_by__ == (f"{guards}:watch",)

    def test_a_part_imported_bare_loads_the_bare_module(
        self, tree: Callable[[str, dict[str, str]], Path]
    ) -> None:
        settings_name, guards = _unique("settings"), _unique("guards")
        tree(
            "root",
            {
                f"{settings_name}.py": _settings(f"{guards}:watch"),
                f"{guards}.py": _GUARDS,
            },
        )
        settings = importlib.import_module(settings_name)
        assert settings.read_settings() == 7
        assert sys.modules[guards].seen == [guards]

    def test_a_module_loaded_bare_is_used_and_not_loaded_twice(
        self, tree: Callable[[str, dict[str, str]], Path]
    ) -> None:
        pkg, guards = _unique("pkg"), _unique("guards")
        tree(
            "root",
            {
                f"{pkg}/__init__.py": "",
                f"{pkg}/settings.py": _settings(f"{guards}:watch"),
                f"{pkg}/{guards}.py": _GUARDS,
            },
        )
        tree("bare", {f"{guards}.py": _GUARDS})
        bare = importlib.import_module(guards)
        settings = importlib.import_module(f"{pkg}.settings")
        assert settings.read_settings() == 7
        assert bare.seen == [guards]
        assert f"{pkg}.{guards}" not in sys.modules

    def test_a_missing_import_inside_the_module_is_a_load_fault(
        self, tree: Callable[[str, dict[str, str]], Path]
    ) -> None:
        pkg, guards = _unique("pkg"), _unique("guards")
        missing = _unique("s0ma_missing_dependency")
        tree(
            "root",
            {
                f"{pkg}/__init__.py": "",
                f"{pkg}/settings.py": _settings(f"{guards}:watch"),
                f"{pkg}/{guards}.py": f"import {missing}\n" + _GUARDS,
            },
        )
        # A bare module of the same name would hold; it must not be tried.
        tree("bare", {f"{guards}.py": _GUARDS})
        settings = importlib.import_module(f"{pkg}.settings")
        with pytest.raises(ContractViolationError) as caught:
            settings.read_settings()
        assert str(caught.value) == (
            f"Prohibition breached for read_settings, watched by {guards}:watch: "
            "the ganglion could not be loaded: ModuleNotFoundError: "
            f"No module named '{missing}'"
        )
        assert guards not in sys.modules

    def test_a_dotted_name_under_the_package(
        self, tree: Callable[[str, dict[str, str]], Path]
    ) -> None:
        pkg, sub = _unique("pkg"), _unique("sub")
        tree(
            "root",
            {
                f"{pkg}/__init__.py": "",
                f"{pkg}/settings.py": _settings(f"{sub}.guards:watch"),
                f"{pkg}/{sub}/__init__.py": "",
                f"{pkg}/{sub}/guards.py": _GUARDS,
            },
        )
        settings = importlib.import_module(f"{pkg}.settings")
        assert settings.read_settings() == 7
        assert sys.modules[f"{pkg}.{sub}.guards"].seen == [f"{pkg}.{sub}.guards"]
        assert sub not in sys.modules

    def test_a_missing_subpackage_under_the_package_falls_back_to_bare(
        self, tree: Callable[[str, dict[str, str]], Path]
    ) -> None:
        pkg, sub = _unique("pkg"), _unique("sub")
        tree(
            "root",
            {
                f"{pkg}/__init__.py": "",
                f"{pkg}/settings.py": _settings(f"{sub}.guards:watch"),
            },
        )
        tree("bare", {f"{sub}/__init__.py": "", f"{sub}/guards.py": _GUARDS})
        settings = importlib.import_module(f"{pkg}.settings")
        assert settings.read_settings() == 7
        assert sys.modules[f"{sub}.guards"].seen == [f"{sub}.guards"]

    def test_a_failed_load_beside_the_part_is_tried_again(
        self, tree: Callable[[str, dict[str, str]], Path]
    ) -> None:
        pkg, guards = _unique("pkg"), _unique("guards")
        root = tree(
            "root",
            {
                f"{pkg}/__init__.py": "",
                f"{pkg}/settings.py": _settings(f"{guards}:watch"),
            },
        )
        settings = importlib.import_module(f"{pkg}.settings")
        with pytest.raises(ContractViolationError, match="could not be loaded"):
            settings.read_settings()
        (root / pkg / f"{guards}.py").write_text(textwrap.dedent(_GUARDS), encoding="utf-8")
        importlib.invalidate_caches()
        assert settings.read_settings() == 7
        assert sys.modules[f"{pkg}.{guards}"].seen == [f"{pkg}.{guards}"]
