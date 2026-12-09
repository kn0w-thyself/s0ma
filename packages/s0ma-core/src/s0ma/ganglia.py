"""Ganglion dispatch: a ganglion judges each call of a part it observes.

A ``FUNCTION_BOUNDARY`` ganglion is called at each call of each part it
observes, with that one call (ADR-018). The build wires a part to its
ganglia with :func:`observed_by`, written directly under ``@component``;
hand-written code may use it the same way. A ganglion body receives a
:class:`Signal` and returns a verdict: an :class:`EvaluationResult`,
``True`` (held), ``False`` (not held), or ``None`` (nothing found, read as
held).

A plain body is called once, after the call, with the finished signal. A
generator body is started before the call with the opening signal and
runs to its first ``yield``. After the call it is sent the finished
signal, which that ``yield`` returns, and its return value is its
verdict. This is how a watcher of a side effect takes a baseline::

    def guard_settings_writes(signal):
        before = os.stat(signal.args[0]).st_mtime_ns
        signal = yield
        if os.stat(signal.args[0]).st_mtime_ns != before:
            return EvaluationResult(False, "the file changed during a read")

A breach is a verdict of not held. A fault is a body that raises,
returns a value that is not a verdict, raises before its first
``yield``, yields twice, or cannot be loaded.

- For a ganglion named in ``watching=``, a breach or a fault emits a
  ``NOCICEPTION`` anomaly of severity ``ERROR`` and raises
  ``ContractViolationError``. Every watcher runs first, and one error
  names every watched breach, one line each.
- For a ganglion that only observes the part, a breach or a fault emits
  a ``NOCICEPTION`` anomaly of severity ``WARNING`` and a warning on the
  logger ``s0ma.ganglia``, and the call returns normally.

Nothing is kept after the watchers return.

Two switches govern it. ``S0MA_DISPATCH_GANGLIA``, read once at import
and on unless exactly ``"0"``, stops every call to a ganglion; at run
time it is set with :func:`set_ganglion_dispatch`. Turning off contract
verification (``S0MA_VERIFY_CONTRACTS=0`` or
``set_contract_verification(False)``) keeps ganglia running and stops
only the raise: a watched breach is then reported and logged as an
error, and the call returns. ``s0ma score`` refuses to compute a pinned
gate while either variable is ``"0"``.
"""

from __future__ import annotations

import contextlib
import contextvars
import functools
import importlib
import inspect
import logging
import os
import sys
import time
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, TypeVar

from s0ma.anomaly_stream import emit_runtime_anomaly
from s0ma.exceptions import ContractViolationError
from s0ma.models import Anomaly
from s0ma.types import AnomalyKind, AnomalySeverity
from s0ma.verifiers.contracts import is_contract_verification_enabled

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence

__all__ = [
    "EvaluationResult",
    "Signal",
    "is_ganglion_dispatch_enabled",
    "observed_by",
    "set_ganglion_dispatch",
]

logger = logging.getLogger("s0ma.ganglia")

_F = TypeVar("_F", bound="Callable[..., Any]")


# ======================================================================
# The dispatch switch
# ======================================================================

_DISPATCH_GANGLIA = os.environ.get("S0MA_DISPATCH_GANGLIA", "1") != "0"


def is_ganglion_dispatch_enabled() -> bool:
    """Check whether ganglia are currently called at each observed call."""
    return _DISPATCH_GANGLIA


def set_ganglion_dispatch(enabled: bool) -> None:
    """Turn ganglion dispatch on or off at runtime.

    When off, a wired part is called and nothing else: no ganglion is
    loaded or called, and no signal is made.
    """
    global _DISPATCH_GANGLIA  # noqa: PLW0603
    _DISPATCH_GANGLIA = enabled


# Set while ganglion bodies run, so a wired part a watcher calls runs
# bare and is not watched again.
_IN_WATCHERS: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "s0ma_ganglia_in_watchers", default=False
)


# ======================================================================
# The signal and the verdict
# ======================================================================


@dataclass(frozen=True, kw_only=True)
class Signal:
    """One call of an observed part, as a ganglion sees it.

    An opening signal, the one a generator body is started with before
    the call, has no outcome: ``result`` and ``exception`` are ``None``
    and so are ``ended_at`` and ``duration_ns``.

    Attributes:
        part: The part's registered name.
        args: The positional arguments, as passed and not copied.
        kwargs: The keyword arguments, as passed and not copied.
        result: What the part returned; ``None`` until it returns, and
            when it raised.
        exception: What the part raised, or ``None``.
        started_at: Wall-clock seconds from ``time.time()`` when the
            call began, comparable with file times.
        ended_at: Wall-clock seconds from ``time.time()`` when the call
            ended.
        duration_ns: The part's own run time, from a monotonic clock.
    """

    part: str
    args: tuple[Any, ...] = ()
    kwargs: dict[str, Any] = field(default_factory=dict)
    result: Any = None
    exception: BaseException | None = None
    started_at: float
    ended_at: float | None = None
    duration_ns: int | None = None


@dataclass(frozen=True)
class EvaluationResult:
    """A ganglion's verdict on one call.

    Attributes:
        held: True when the call kept what the ganglion watches for.
        reason: Why, in a few words. It ends the error or the warning a
            breach produces.
        details: Anything else worth reporting. It is copied into the
            anomaly a breach emits.
    """

    held: bool
    reason: str = ""
    details: Mapping[str, Any] = field(default_factory=dict)


# ======================================================================
# Wiring
# ======================================================================


class _Watcher:
    """One ganglion on one wired part, loaded on the first call."""

    __slots__ = (
        "_loaded", "module", "name", "part_module", "ref", "shape", "target", "watched",
    )

    def __init__(
        self,
        target: str | Callable[..., Any],
        *,
        watched: bool,
        part_module: str = "",
    ) -> None:
        self.target = target
        self.watched = watched
        # The module of the part this ganglion watches; a name is looked
        # for beside it first.
        self.part_module = part_module
        if isinstance(target, str):
            module, sep, name = target.partition(":")
            if not sep or not module or not name:
                raise ValueError(
                    f"A ganglion is named as 'module:name', got {target!r}"
                )
            self._loaded: Callable[..., Any] | None = None
        elif callable(target):
            module = str(getattr(target, "__module__", "") or "")
            name = str(
                getattr(target, "__qualname__", None)
                or getattr(target, "__name__", None)
                or type(target).__name__
            )
            self._loaded = target
        else:
            raise TypeError(
                "A ganglion is a 'module:name' string or a callable, "
                f"got {type(target).__name__}"
            )
        self.module = module
        self.name = name
        self.ref = f"{module}:{name}"
        # "plain", "generator" or "async", read once on the first load.
        self.shape: str | None = None

    def load(self) -> tuple[Callable[..., Any], str]:
        """Return the ganglion's body and its shape, loading it the first time.

        The module is imported and the body's shape read on the first
        call only. A failure is not kept, so a later call tries again.
        When two threads make the first call at once, both import the
        module, and the import system makes that safe.
        """
        body = self._loaded
        if body is None:
            module = _import_beside(self.module, self.part_module)
            found: Any = module
            for attribute in self.name.split("."):
                found = getattr(found, attribute)
            if not callable(found):
                raise TypeError(f"{self.ref} is not callable")
            body = found
        shape = self.shape
        if shape is None:
            shape = _body_shape(body)
            self.shape = shape
        self._loaded = body
        return body, shape

    def bind(self, part_module: str) -> _Watcher:
        """A fresh copy of this ganglion for one part, in that part's module."""
        return _Watcher(self.target, watched=self.watched, part_module=part_module)


def _import_beside(module: str, part_module: str) -> Any:
    """Import a ganglion's module, looking beside the part's own package first.

    A build imported as a package (``from build import settings``) gives
    its parts a module such as ``build.settings``, while a ganglion is
    named by its bare module, ``guards``. So for a part in ``pkg.settings``
    the candidates are ``pkg.guards`` and then ``guards``; for a part in
    ``settings``, only ``guards``. A candidate already loaded is used, in
    that order, so a module is never loaded a second time under its other
    name. Otherwise the candidates are imported in order, going on to the
    next only when the candidate itself, or a package of it below the
    part's own package, does not exist.
    """
    package = part_module.rpartition(".")[0]
    candidates = [f"{package}.{module}", module] if package else [module]
    for candidate in candidates:
        loaded = sys.modules.get(candidate)
        if loaded is not None:
            return loaded
    *beside, bare = candidates
    for candidate in beside:
        try:
            return importlib.import_module(candidate)
        except ModuleNotFoundError as error:
            missing = error.name or ""
            absent = missing == candidate or (
                missing.startswith(f"{package}.")
                and candidate.startswith(f"{missing}.")
            )
            if not absent:
                raise
    return importlib.import_module(bare)


def _same_ganglion(entry: str | Callable[..., Any], watcher: _Watcher) -> bool:
    """Whether a ``watching=`` entry names this ganglion.

    A string matches by its ``module:name``; a callable matches only
    itself.
    """
    if isinstance(entry, str):
        return entry == watcher.ref
    return entry is watcher.target


def _prepare(
    ganglia: Sequence[str | Callable[..., Any]],
    watching: Sequence[str | Callable[..., Any]],
) -> tuple[_Watcher, ...]:
    if not ganglia:
        raise ValueError("observed_by needs at least one ganglion")
    if isinstance(watching, str):
        watching = (watching,)
    by_ref: dict[str, _Watcher] = {}
    for target in ganglia:
        watcher = _Watcher(target, watched=False)
        known = by_ref.get(watcher.ref)
        if known is None:
            by_ref[watcher.ref] = watcher
            continue
        # The same callable, or the same name, given twice counts once.
        same = (
            known.target == target
            if isinstance(target, str)
            else known.target is target
        )
        if not same:
            raise ValueError(
                f"Two different ganglia are named {watcher.ref!r}; each "
                "ganglion needs a name of its own, for example a distinct "
                "__qualname__"
            )
    watchers = sorted(by_ref.values(), key=lambda w: (w.module, w.name))
    for entry in watching:
        matched = [w for w in watchers if _same_ganglion(entry, w)]
        if not matched:
            raise ValueError(
                f"watching= names {entry!r}, which is not one of the "
                "ganglia observed_by was given"
            )
        for watcher in matched:
            watcher.watched = True
    return tuple(watchers)


def _body_shape(body: Callable[..., Any]) -> str:
    """Whether a body is ``"async"``, a ``"generator"`` or ``"plain"``.

    Read from the body and from what it wraps, so a decorator written
    with ``functools.wraps`` does not hide the shape.
    """
    try:
        inner = inspect.unwrap(body)
    except ValueError:
        inner = body
    candidates = (body, inner)
    if any(
        inspect.iscoroutinefunction(each) or inspect.isasyncgenfunction(each)
        for each in candidates
    ):
        return "async"
    if any(inspect.isgeneratorfunction(each) for each in candidates):
        return "generator"
    return "plain"


def _describe_error(error: BaseException) -> str:
    text = str(error)
    return f"{type(error).__name__}: {text}" if text else type(error).__name__


# ======================================================================
# One call
# ======================================================================


@dataclass
class _Finding:
    """A verdict of not held, or a fault, from one ganglion."""

    watcher: _Watcher
    fault: bool
    reason: str
    details: Mapping[str, Any] = field(default_factory=dict)


def _read_verdict(watcher: _Watcher, value: Any) -> _Finding | None:
    """Turn what a body returned into a finding, or None when it held."""
    if value is None or value is True:
        return None
    if value is False:
        return _Finding(watcher, fault=False, reason="the ganglion returned False")
    if isinstance(value, EvaluationResult):
        if value.held:
            return None
        return _Finding(
            watcher,
            fault=False,
            reason=value.reason or "no reason given",
            details=dict(value.details),
        )
    return _Finding(
        watcher,
        fault=True,
        reason=(
            f"the ganglion returned a {type(value).__name__}, not an "
            "EvaluationResult, True, False or None"
        ),
    )


class _Run:
    """The watchers' work for one call of a wired part."""

    def __init__(
        self,
        watchers: tuple[_Watcher, ...],
        part: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> None:
        self.watchers = watchers
        self.part = part
        self.args = args
        self.kwargs = kwargs
        self.signal = Signal(part=part, args=args, kwargs=kwargs, started_at=0.0)
        self.findings: dict[int, _Finding | None] = {}
        self.plain: dict[int, Callable[..., Any]] = {}
        self.started: dict[int, Generator[Any, Signal, Any]] = {}
        self.clock = 0

    def _fault(self, index: int, reason: str) -> None:
        self.findings[index] = _Finding(self.watchers[index], fault=True, reason=reason)

    def open(self) -> None:
        """Load the ganglia and start every generator body."""
        self.signal = Signal(
            part=self.part,
            args=self.args,
            kwargs=self.kwargs,
            started_at=time.time(),
        )
        token = _IN_WATCHERS.set(True)
        try:
            for index, watcher in enumerate(self.watchers):
                self._open_one(index, watcher)
        except BaseException:
            self.close()
            raise
        finally:
            _IN_WATCHERS.reset(token)
        self.clock = time.monotonic_ns()

    def _open_one(self, index: int, watcher: _Watcher) -> None:
        try:
            body, shape = watcher.load()
        except Exception as error:  # noqa: BLE001 - a fault, reported below
            self._fault(index, f"the ganglion could not be loaded: {_describe_error(error)}")
            return
        if shape == "async":
            self._fault(
                index,
                "the ganglion is an async function; a ganglion body is a "
                "plain function or a generator function",
            )
            return
        if shape == "plain":
            self.plain[index] = body
            return
        try:
            generator = body(self.signal)
            next(generator)
        except StopIteration as stop:
            # Returned before its first yield: the verdict comes early,
            # and the call still runs.
            self.findings[index] = _read_verdict(watcher, stop.value)
        except Exception as error:  # noqa: BLE001 - a fault, reported below
            self._fault(
                index,
                f"the ganglion raised before its first yield: {_describe_error(error)}",
            )
        else:
            self.started[index] = generator

    def finish(self, result: Any, exception: Exception | None) -> None:
        """Run the watchers on the finished call and act on their verdicts.

        Raises ``ContractViolationError`` when a watched prohibition was
        breached and contract verification is on, chained from the
        part's own exception when there is one.
        """
        duration = time.monotonic_ns() - self.clock
        finished = replace(
            self.signal,
            result=result,
            exception=exception,
            ended_at=time.time(),
            duration_ns=duration,
        )
        token = _IN_WATCHERS.set(True)
        try:
            for index, watcher in enumerate(self.watchers):
                if index in self.findings:
                    continue
                if index in self.started:
                    self.findings[index] = self._send(index, watcher, finished)
                elif index in self.plain:
                    self.findings[index] = self._call(watcher, self.plain[index], finished)
        except BaseException:
            self.close()
            raise
        finally:
            _IN_WATCHERS.reset(token)
        self._act(exception)

    def _send(self, index: int, watcher: _Watcher, finished: Signal) -> _Finding | None:
        generator = self.started.pop(index)
        try:
            generator.send(finished)
        except StopIteration as stop:
            return _read_verdict(watcher, stop.value)
        except Exception as error:  # noqa: BLE001 - a fault
            return _Finding(
                watcher, fault=True, reason=f"the ganglion raised: {_describe_error(error)}"
            )
        with contextlib.suppress(Exception):
            generator.close()
        return _Finding(watcher, fault=True, reason="the ganglion yielded twice")

    @staticmethod
    def _call(
        watcher: _Watcher, body: Callable[..., Any], finished: Signal
    ) -> _Finding | None:
        try:
            value = body(finished)
        except Exception as error:  # noqa: BLE001 - a fault
            return _Finding(
                watcher, fault=True, reason=f"the ganglion raised: {_describe_error(error)}"
            )
        return _read_verdict(watcher, value)

    def close(self) -> None:
        """Close every started generator body without a verdict."""
        started, self.started = self.started, {}
        for generator in started.values():
            with contextlib.suppress(Exception):
                generator.close()

    def _act(self, exception: Exception | None) -> None:
        lines: list[str] = []
        for index in range(len(self.watchers)):
            finding = self.findings.get(index)
            if finding is None:
                continue
            if finding.watcher.watched:
                line = (
                    f"Prohibition breached for {self.part}, watched by "
                    f"{finding.watcher.ref}: {finding.reason}"
                )
                self._emit(finding, AnomalySeverity.ERROR, line)
                lines.append(line)
            else:
                if finding.fault:
                    message = (
                        f"Ganglion {finding.watcher.ref} could not judge a call "
                        f"of {self.part}: {finding.reason}"
                    )
                else:
                    message = (
                        f"Ganglion {finding.watcher.ref} found a breach in a call "
                        f"of {self.part}: {finding.reason}"
                    )
                self._emit(finding, AnomalySeverity.WARNING, message)
                logger.warning("%s", message)
        if not lines:
            return
        if not is_contract_verification_enabled():
            for line in lines:
                logger.error("%s", line)
            return
        raise ContractViolationError("\n".join(lines)) from exception

    def _emit(self, finding: _Finding, severity: AnomalySeverity, message: str) -> None:
        emit_runtime_anomaly(
            Anomaly(
                kind=AnomalyKind.NOCICEPTION,
                severity=severity,
                component_name=self.part,
                message=message,
                details={
                    "source": "ganglion",
                    "ganglion": finding.watcher.ref,
                    "watched": finding.watcher.watched,
                    "finding": "fault" if finding.fault else "breach",
                    "reason": finding.reason,
                    "verdict_details": dict(finding.details),
                },
            )
        )


# ======================================================================
# The wrapper
# ======================================================================


def _part_name(wrapper: Callable[..., Any], func: Callable[..., Any]) -> str:
    """The part's registered name, read at call time.

    ``@component`` runs after this wrapper is made and attaches its spec
    to it, so the name is read from the wrapper when the call comes. A
    part that was never registered is named by its qualified name.
    """
    spec = getattr(wrapper, "__component__", None)
    name = getattr(spec, "name", None)
    if isinstance(name, str) and name:
        return name
    return str(getattr(func, "__qualname__", None) or getattr(func, "__name__", repr(func)))


def observed_by(
    *ganglia: str | Callable[..., Any],
    watching: Sequence[str | Callable[..., Any]] = (),
) -> Callable[[_F], _F]:
    """Call each ganglion at each call of the decorated part.

    Written directly under ``@component``. Each ganglion is named as
    ``"module:name"``, and its module is imported on the part's first
    call, not when the part is defined, looked for beside the part's own
    package first; hand-written code may pass the ganglion itself.
    Ganglia run in order by module and then name. ``watching=`` names
    those that also watch the part's prohibition: their breaches and
    faults fail the call.

    An ``async def`` part, found through ``inspect.unwrap`` so a contract
    decorator in between does not hide it, gets an async wrapper that
    awaits the part before the watchers finish. Watcher bodies run on
    the caller's thread or event loop.

    Args:
        *ganglia: The ganglia that observe the part.
        watching: The ganglia, among those, that watch the part.

    Raises:
        ValueError: When no ganglion is given, a name is not of the form
            ``"module:name"``, or ``watching=`` names a ganglion not
            among them.
    """
    watchers = _prepare(ganglia, watching)
    refs = tuple(w.ref for w in watchers)
    watched_refs = tuple(w.ref for w in watchers if w.watched)

    def decorator(func: _F) -> _F:
        try:
            target = inspect.unwrap(func)
        except ValueError:
            target = func
        part_module = str(getattr(target, "__module__", "") or "")
        bound = tuple(w.bind(part_module) for w in watchers)

        if inspect.iscoroutinefunction(target):

            @functools.wraps(func)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                if not _DISPATCH_GANGLIA or _IN_WATCHERS.get():
                    return await func(*args, **kwargs)
                run = _Run(bound, _part_name(async_wrapper, func), args, kwargs)
                run.open()
                try:
                    result = await func(*args, **kwargs)
                except Exception as error:
                    run.finish(None, error)
                    raise
                except BaseException:
                    run.close()
                    raise
                run.finish(result, None)
                return result

            wrapper: Callable[..., Any] = async_wrapper
        else:

            @functools.wraps(func)
            def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
                if not _DISPATCH_GANGLIA or _IN_WATCHERS.get():
                    return func(*args, **kwargs)
                run = _Run(bound, _part_name(sync_wrapper, func), args, kwargs)
                run.open()
                try:
                    result = func(*args, **kwargs)
                except Exception as error:
                    run.finish(None, error)
                    raise
                except BaseException:
                    run.close()
                    raise
                run.finish(result, None)
                return result

            wrapper = sync_wrapper

        wrapper.__s0ma_observed_by__ = refs  # type: ignore[attr-defined]
        wrapper.__s0ma_watched_by__ = watched_refs  # type: ignore[attr-defined]
        return wrapper  # type: ignore[return-value]

    return decorator
