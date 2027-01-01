"""Which prohibitions a ganglion watches, as ``s0ma check`` reports them.

For every nerve or ganglion whose ``forbids:`` holds a sentence (not
``none``, not ``pending(...)``), the report gives one of three states
(ADR-017 §4, as ADR-018 §8 changes it):

- **watched**: a ganglion the build wires to the part names it in
  ``watches:``;
- **named only**: at least one ganglion names it in ``watches:``, and the
  build wires none of them to it;
- **unwatched**: no ganglion names it.

A ganglion's own prohibition is always unwatched, since ``watches:``
names nerves only (ADR-017 §2).

Nothing here decides what the build wires or what a ``watches:`` entry
names. "Wired and watching" is :func:`module_part_wiring`'s
``PartWiring.watchers``, which asks :func:`ganglion_wired_to`; "names" is
the targets :func:`resolve_watches` lets stand. The counts are of ganglion
watchers only: a ``prohibition`` check registered in code at run time is
not something ``s0ma check`` can see, so a prohibition backed that way
still counts as unwatched here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from s0ma.decorators import component
from s0ma.types import ComponentKind
from s0ma.types import Layer as S0maLayer

from s0ma_dsl.codegen.ganglion_wiring import (
    ganglion_not_wired_reason,
    module_part_wiring,
)
from s0ma_dsl.codegen.watches_resolver import resolve_watches

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from s0ma_dsl.ast_nodes.nodes import GanglionDecl, NerveDecl
    from s0ma_dsl.codegen.observes_resolver import ProjectContext
    from s0ma_dsl.codegen.watches_resolver import ResolvedWatches

__all__ = [
    "NAMED_ONLY",
    "UNWATCHED",
    "WATCHED",
    "WATCH_REPORT_CAVEAT",
    "WATCH_REPORT_NOT_MADE",
    "GanglionWatches",
    "NamingGanglion",
    "ProhibitionWatch",
    "ganglion_watches",
    "prohibition_watches",
    "watch_count_line",
    "watch_report_payload",
]

WATCHED = "watched"
NAMED_ONLY = "named only"
UNWATCHED = "unwatched"

WATCH_REPORT_CAVEAT = (
    "A prohibition check registered in code is not counted here."
)
"""What the counts leave out: they are of ganglion watchers only."""

WATCH_REPORT_NOT_MADE = "a file does not parse or a module name collides"
"""Why ``s0ma check`` made no report: a module is missing from what it read."""


@component(
    name="S0maDSL_NamingGanglion",
    kind=ComponentKind.MODEL,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "One ganglion that names a part in its watches line, as module:name, "
        "with the reason the build does not wire it to that part when it "
        "does not."
    ),
    idempotent=True,
    is_framework=True,
)
@dataclass(frozen=True)
class NamingGanglion:
    """A ganglion whose ``watches:`` names a part."""

    ganglion: str
    """The ganglion as ``"<module>:<name>"``, the form ``observed_by`` names it."""

    not_wired: str | None
    """Why the build does not wire it to the part, or None when it does."""


@component(
    name="S0maDSL_ProhibitionWatch",
    kind=ComponentKind.MODEL,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "One part whose forbids line holds a sentence, with its watch state "
        "(watched, named only or unwatched), the ganglia that name it, and "
        "where it is written."
    ),
    idempotent=True,
    is_framework=True,
)
@dataclass(frozen=True)
class ProhibitionWatch:
    """The watch state of one part's prohibition."""

    module: str
    name: str
    declaration_type: str
    """``"nerve"`` or ``"ganglion"``."""

    state: str
    """:data:`WATCHED`, :data:`NAMED_ONLY` or :data:`UNWATCHED`."""

    named_by: tuple[NamingGanglion, ...]
    """Every ganglion that names the part, sorted by module, then name."""

    file: str
    line: int

    @property
    def watched_by(self) -> tuple[str, ...]:
        """The naming ganglia the build wires to the part."""
        return tuple(g.ganglion for g in self.named_by if g.not_wired is None)

    def to_dict(self) -> dict[str, object]:
        """The JSON form ``s0ma check --report-unwatched`` prints.

        The state is written ``watched``, ``named_only`` or ``unwatched``.
        """
        return {
            "module": self.module,
            "name": self.name,
            "declaration_type": self.declaration_type,
            "state": self.state.replace(" ", "_"),
            "watched_by": list(self.watched_by),
            "named_only_by": [
                {"ganglion": g.ganglion, "not_wired": g.not_wired}
                for g in self.named_by
                if g.not_wired is not None
            ],
            "file": self.file,
            "line": self.line,
        }


def _has_sentence(declaration: NerveDecl | GanglionDecl) -> bool:
    """Whether the ``forbids:`` line holds a sentence, not ``none`` or ``pending``."""
    state = dict(declaration.semantic_states).get("forbids")
    if state is not None and state.state in {"none", "pending"}:
        return False
    return bool(declaration.forbids.strip())


def _not_wired_reason(ganglion: GanglionDecl) -> str:
    """Why a ganglion that names a part is not wired to it, in the wiring's words.

    :func:`resolve_watches` lets an entry stand only on a
    ``FUNCTION_BOUNDARY`` ganglion and for a part whose body is a function,
    so the reasons left are the two :func:`ganglion_wired_to` reads from the
    ganglion itself, which :func:`ganglion_not_wired_reason` gives.
    """
    reason = ganglion_not_wired_reason(ganglion)
    if reason is not None:
        return reason
    return "the build does not wire it to this part"


def _line_of(declaration: NerveDecl | GanglionDecl) -> int:
    return declaration.location.start_line if declaration.location else 0


@component(
    name="S0maDSL_prohibition_watches",
    kind=ComponentKind.FUNCTION,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "Gives every nerve and ganglion of the checked modules whose forbids "
        "line holds a sentence its watch state: watched when a ganglion the "
        "build wires to it names it in watches, named only when ganglia name "
        "it and none is wired to it, unwatched when none names it."
    ),
    idempotent=True,
    is_framework=True,
)
def prohibition_watches(
    module_names: Iterable[str],
    context: ProjectContext,
    module_filenames: Mapping[str, str],
    *,
    bound: Mapping[str, ResolvedWatches] | None = None,
) -> list[ProhibitionWatch]:
    """The watch state of each prohibition in *module_names*.

    *context* holds every module of the project, so a ganglion in a module
    that is not reported can still name and watch a reported part. Sorted
    by module; within a module, nerves first and then ganglia, each in the
    order written.
    """
    namers: dict[str, list[GanglionDecl]] = {}
    origin: dict[int, str] = {}
    for source in context.modules:
        source_name = source.module.name
        for ganglion in source.ganglia:
            # A binding can supply its verified, emitted wiring. Never send
            # those function bodies through the Python AST classifier.
            targets = (
                bound[f"{source_name}:{ganglion.name}"].targets
                if bound is not None else resolve_watches(ganglion, source_name, context).targets
            )
            if not targets:
                continue
            origin[id(ganglion)] = f"{source_name}:{ganglion.name}"
            for target in targets:
                namers.setdefault(target, []).append(ganglion)

    modules = {each.module.name: each for each in context.modules}
    report: list[ProhibitionWatch] = []
    for module_name in sorted(set(module_names)):
        module = modules.get(module_name)
        if module is None:
            continue
        filename = module_filenames.get(module_name, "<unknown>")
        wiring = module_part_wiring(module_name, context) if bound is None else {}
        for nerve in module.nerves:
            if not _has_sentence(nerve):
                continue
            wired = wiring.get(nerve.name)
            watchers = set(wired.watchers) if wired is not None else set()
            if bound is not None:
                watchers = {
                    origin[id(g)] for g in namers.get(f"{module_name}::{nerve.name}", ())
                }
            named_by = tuple(sorted(
                (
                    NamingGanglion(
                        ganglion=origin[id(ganglion)],
                        not_wired=(
                            None if origin[id(ganglion)] in watchers
                            else _not_wired_reason(ganglion)
                        ),
                    )
                    for ganglion in namers.get(f"{module_name}::{nerve.name}", ())
                ),
                key=lambda g: tuple(g.ganglion.split(":", 1)),
            ))
            if watchers:
                state = WATCHED
            elif named_by:
                state = NAMED_ONLY
            else:
                state = UNWATCHED
            report.append(ProhibitionWatch(
                module=module_name,
                name=nerve.name,
                declaration_type="nerve",
                state=state,
                named_by=named_by,
                file=filename,
                line=_line_of(nerve),
            ))
        for ganglion in module.ganglia:
            if not _has_sentence(ganglion):
                continue
            report.append(ProhibitionWatch(
                module=module_name,
                name=ganglion.name,
                declaration_type="ganglion",
                state=UNWATCHED,
                named_by=(),
                file=filename,
                line=_line_of(ganglion),
            ))
    return report


@component(
    name="S0maDSL_GanglionWatches",
    kind=ComponentKind.MODEL,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "One ganglion that writes a watches line, as module:name, with its "
        "scope, why the build wires it to no part when it does not, and each "
        "entry as written with the part it stands for."
    ),
    idempotent=True,
    is_framework=True,
)
@dataclass(frozen=True)
class GanglionWatches:
    """A ganglion's ``watches:`` line, resolved."""

    ganglion: str
    """The ganglion as ``"<module>:<name>"``."""

    scope: str
    """Its ``scope:``, such as ``FUNCTION_BOUNDARY`` or ``SUBSYSTEM``."""

    not_wired: str | None
    """Why the build wires it to no part, or None when it can be wired."""

    entries: tuple[tuple[str, str | None], ...]
    """Each entry as written, with its ``module::name`` or None when it does not stand."""

    def to_dict(self) -> dict[str, object]:
        """The JSON form: ``wired`` is true exactly when ``not_wired`` is null."""
        return {
            "ganglion": self.ganglion,
            "scope": self.scope,
            "wired": self.not_wired is None,
            "not_wired": self.not_wired,
            "watches": [
                {"entry": entry, "target": target}
                for entry, target in self.entries
            ],
        }


@component(
    name="S0maDSL_ganglion_watches",
    kind=ComponentKind.FUNCTION,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "Gives every ganglion of the named modules that writes a watches line "
        "its scope, whether the build can wire it and why not, and each entry "
        "with the part it stands for, by the rules the build uses."
    ),
    idempotent=True,
    is_framework=True,
)
def ganglion_watches(
    module_names: Iterable[str],
    context: ProjectContext,
    *,
    bound: Mapping[str, ResolvedWatches] | None = None,
) -> list[GanglionWatches]:
    """The resolved ``watches:`` line of each ganglion in *module_names*.

    Sorted by module; within a module, in the order written. An entry
    stands when :func:`resolve_watches` lets it, so on a ganglion whose
    scope is not ``FUNCTION_BOUNDARY`` no entry stands. Whether the ganglion
    is wired is :func:`ganglion_not_wired_reason`'s answer.
    """
    modules = {each.module.name: each for each in context.modules}
    found: list[GanglionWatches] = []
    for module_name in sorted(set(module_names)):
        module = modules.get(module_name)
        if module is None:
            continue
        for ganglion in module.ganglia:
            if not ganglion.watches:
                continue
            resolved = (
                bound[f"{module_name}:{ganglion.name}"] if bound is not None
                else resolve_watches(ganglion, module_name, context)
            )
            found.append(GanglionWatches(
                ganglion=f"{module_name}:{ganglion.name}",
                scope=ganglion.scope.value,
                not_wired=ganglion_not_wired_reason(ganglion) if bound is None else None,
                entries=resolved.entries,
            ))
    return found


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


@component(
    name="S0maDSL_watch_count_line",
    kind=ComponentKind.FUNCTION,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "Writes the one line s0ma check prints after its diagnostics: how "
        "many prohibitions are watched, named only and unwatched, said to be "
        "counts of ganglion watchers only."
    ),
    idempotent=True,
    is_framework=True,
)
def watch_count_line(report: list[ProhibitionWatch]) -> str:
    """The count line, for a report that holds at least one prohibition."""
    counts = {WATCHED: 0, NAMED_ONLY: 0, UNWATCHED: 0}
    for each in report:
        counts[each.state] += 1
    return (
        f"Ganglion watchers: {counts[WATCHED]} watched, "
        f"{counts[NAMED_ONLY]} named only, {counts[UNWATCHED]} unwatched, "
        f"of {_plural(len(report), 'prohibition')}. {WATCH_REPORT_CAVEAT}"
    )


@component(
    name="S0maDSL_watch_report_payload",
    kind=ComponentKind.FUNCTION,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "Shapes the ganglion-watcher report as the ganglion_watchers block of "
        "the check JSON document: whether it was made, the caveat, the counts "
        "and one entry per part."
    ),
    idempotent=True,
    is_framework=True,
)
def watch_report_payload(report: list[ProhibitionWatch] | None) -> dict[str, Any]:
    """The ``ganglion_watchers`` block; *report* is None when it was not made."""
    if report is None:
        return {
            "reported": False,
            "reason": WATCH_REPORT_NOT_MADE,
            "note": WATCH_REPORT_CAVEAT,
            "counts": None,
            "parts": [],
        }
    counts = {WATCHED: 0, NAMED_ONLY: 0, UNWATCHED: 0}
    for each in report:
        counts[each.state] += 1
    return {
        "reported": True,
        "reason": None,
        "note": WATCH_REPORT_CAVEAT,
        "counts": {
            "watched": counts[WATCHED],
            "named_only": counts[NAMED_ONLY],
            "unwatched": counts[UNWATCHED],
            "prohibitions": len(report),
        },
        "parts": [each.to_dict() for each in report],
    }
