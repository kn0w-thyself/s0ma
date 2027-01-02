"""Resolution of a ganglion's ``watches:`` line.

A ganglion names the nerves whose prohibitions it watches in ``watches:``
(ADR-017 §1 and its amendment). Each entry is a bare name, the dotted
``module.name`` form, or ``module::name`` as ``observes:`` writes it (spec
§4.3.1). A ``module::name`` entry is first read as ``module.name``, so all
three are canonicalised to ``module::name`` the way a ``tests:`` entry is
(spec §4.8), through
:func:`s0ma_dsl.resolver.namespaces.resolve_test_target_canonical`.

An entry holds only when it names a nerve that has a prohibition sentence,
that the ganglion observes, and whose body is a function, and only on a
``FUNCTION_BOUNDARY`` ganglion (ADR-017 §2 and §3, as ADR-018 §1 and §6
change them). Every other case is one ``WATCH_TARGET_INVALID`` finding,
with a message that says which case it is. ``s0ma build`` runs this through
the emitter and ``s0ma check`` runs it directly, so both report the same
findings.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from s0ma.decorators import component
from s0ma.types import ComponentKind
from s0ma.types import Layer as S0maLayer

from s0ma_dsl.ast_nodes.enums import EvaluatesAt
from s0ma_dsl.codegen.observes_resolver import ObservesResolver, ProjectContext
from s0ma_dsl.config import StrictnessMode, get_severity
from s0ma_dsl.errors import S0maResolutionError
from s0ma_dsl.resolver.namespaces import (
    AmbiguousTestTarget,
    canonicalize_qualified_target,
    resolve_test_target_canonical,
)

if TYPE_CHECKING:
    from s0ma_dsl.ast_nodes.nodes import GanglionDecl, NerveDecl, S0maModule

__all__ = [
    "ResolvedWatches",
    "resolve_watches",
    "watch_target_findings",
]

WATCH_TARGET_INVALID = "WATCH_TARGET_INVALID"


@component(
    name="S0maDSL_ResolvedWatches",
    kind=ComponentKind.MODEL,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "The nerves one ganglion's watches line names that hold, as "
        "module::name targets, with a finding for each entry that does not."
    ),
    idempotent=True,
    is_framework=True,
)
@dataclass(frozen=True)
class ResolvedWatches:
    """What one ganglion's ``watches:`` line resolves to."""

    targets: tuple[str, ...]
    """Canonical ``module::name`` of every entry that holds, sorted, unique."""

    errors: tuple[S0maResolutionError, ...]
    """One ``WATCH_TARGET_INVALID`` finding per case that does not hold."""

    entries: tuple[tuple[str, str | None], ...] = ()
    """Each entry as written, in the order written, with the ``module::name``
    target it stands for, or None when it does not stand. Empty without a
    project context, where nothing can be checked."""


def _as_dotted(entry: str) -> str:
    """Read a ``module::name`` entry as ``module.name``; leave others as written.

    The shared ``tests:`` helpers split on the last dot and know nothing of
    ``::``, so a ``module::name`` entry is handed to them in its dotted
    spelling. Both spellings name the same part.
    """
    if "::" in entry:
        module_name, name = entry.split("::", 1)
        return f"{module_name}.{name}"
    return entry


def _find_declaration(
    canonical_id: str, modules: dict[str, S0maModule],
) -> tuple[str, Any]:
    """Return ``(kind word, declaration)`` for a resolved canonical id."""
    module_name, name = canonical_id.split("::", 1)
    module = modules.get(module_name)
    if module is None:
        return "part", None
    for nerve in module.nerves:
        if nerve.name == name:
            return "nerve", nerve
    for ganglion in module.ganglia:
        if ganglion.name == name:
            return "ganglion", ganglion
    for cell in module.cells:
        if cell.name == name:
            return "cell", cell
    for test in module.tests:
        if test.name == name:
            return "test", test
    return "declaration", None


def _forbids_without_sentence(nerve: NerveDecl) -> str | None:
    """``"none"`` or ``"pending"`` when the nerve has no sentence to watch."""
    state = dict(nerve.semantic_states).get("forbids")
    if state is not None and state.state in {"none", "pending"}:
        return str(state.state)
    if not nerve.forbids.strip():
        return "none"
    return None


def _body_is_class(nerve: NerveDecl) -> bool:
    """Whether the nerve's body is emitted as a class factory, not a function."""
    from s0ma_dsl.codegen.python_emitter import _is_class_body

    return _is_class_body(nerve.body or "")


@component(
    name="S0maDSL_resolve_watches",
    kind=ComponentKind.FUNCTION,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "Resolves a ganglion's watches entries to module::name nerves and "
        "reports each entry that names no part, a ganglion or other non-nerve, "
        "a nerve with no prohibition sentence, a nerve the ganglion does not "
        "observe or a nerve whose body is a class, and a ganglion whose scope "
        "is not FUNCTION_BOUNDARY."
    ),
    idempotent=True,
    is_framework=True,
)
def resolve_watches(
    ganglion: GanglionDecl,
    current_module_name: str,
    context: ProjectContext | None,
    *,
    mode: StrictnessMode = StrictnessMode.DEV,
    filename: str = "",
    function_targets: frozenset[str] | None = None,
) -> ResolvedWatches:
    """Resolve and check one ganglion's ``watches:`` entries.

    A ganglion without the line resolves to no targets and no findings.
    Without a project context nothing can be checked, so each entry is
    canonicalised by its spelling alone, as the IR builder does for a
    ``tests:`` entry.
    """
    if not ganglion.watches:
        return ResolvedWatches(targets=(), errors=())
    if context is None:
        return ResolvedWatches(
            targets=tuple(sorted({
                canonicalize_qualified_target(
                    _as_dotted(entry), current_module_name,
                )
                for entry in ganglion.watches
            })),
            errors=(),
        )

    severity = get_severity(WATCH_TARGET_INVALID, mode)
    line = ganglion.location.start_line if ganglion.location else 0
    errors: list[S0maResolutionError] = []

    def report(case: str, message: str, remediation: str, **extra: Any) -> None:
        if severity is None:
            return
        errors.append(S0maResolutionError(
            code=WATCH_TARGET_INVALID,
            message=message,
            file=filename,
            line=line,
            column=0,
            severity=severity,
            remediation=remediation,
            context={"ganglion": ganglion.name, "case": case, **extra},
        ))

    scope_holds = ganglion.scope == EvaluatesAt.FUNCTION_BOUNDARY
    if not scope_holds:
        report(
            "scope",
            (
                f"Ganglion '{ganglion.name}' has a watches: line, and its "
                f"scope is {ganglion.scope.value}; watches: is accepted only "
                f"on a FUNCTION_BOUNDARY ganglion."
            ),
            (
                "Set scope: FUNCTION_BOUNDARY if this ganglion judges one call "
                "of one part, or remove the watches: line."
            ),
            scope=ganglion.scope.value,
        )

    modules = {module.module.name: module for module in context.modules}
    observed: set[str] = set()
    resolved_observes, _observes_errors = ObservesResolver(
        mode=mode, filename=filename,
    ).resolve_patterns(ganglion.observes, context, line)
    for resolved in resolved_observes:
        observed.update(resolved.resolved_targets)

    targets: set[str] = set()
    stands: dict[str, str] = {}
    for entry in ganglion.watches:
        where = f"watches: entry '{entry}' on ganglion '{ganglion.name}'"
        canonical = resolve_test_target_canonical(
            _as_dotted(entry), current_module_name, modules,
        )
        if isinstance(canonical, AmbiguousTestTarget):
            candidates = ", ".join(canonical.candidates)
            report(
                "no_part",
                (
                    f"The {where} resolves to no single part: it matches "
                    f"{candidates}."
                ),
                (
                    "Write the entry as module.name or module::name to say "
                    "which part it names."
                ),
                entry=entry,
            )
            continue
        if canonical is None:
            report(
                "no_part",
                f"The {where} resolves to no part in the project.",
                (
                    "Name a nerve that exists, as a bare name, as "
                    "module.name, or as module::name, or remove the entry."
                ),
                entry=entry,
            )
            continue
        kind, declaration = _find_declaration(canonical, modules)
        if kind != "nerve" or declaration is None:
            report(
                "ganglion" if kind == "ganglion" else "not_a_nerve",
                (
                    f"The {where} names a {kind}, {canonical}; watches: names "
                    f"nerves only."
                ),
                (
                    "Name a nerve. A ganglion's own prohibition cannot be "
                    "watched by another ganglion."
                    if kind == "ganglion"
                    else "Name a nerve, or remove the entry."
                ),
                entry=entry,
                target=canonical,
            )
            continue
        nerve = declaration
        missing = _forbids_without_sentence(nerve)
        if missing is not None:
            shown = "none" if missing == "none" else "pending(...)"
            report(
                "no_prohibition",
                (
                    f"The {where} names nerve {canonical}, whose forbids: is "
                    f"{shown}; there is no prohibition to watch."
                ),
                (
                    f"Write the sentence on {canonical}'s forbids: line, or "
                    f"remove the entry."
                ),
                entry=entry,
                target=canonical,
                forbids=missing,
            )
            continue
        if canonical not in observed:
            report(
                "not_observed",
                (
                    f"The {where} names nerve {canonical}, which the ganglion "
                    f"does not observe."
                ),
                (
                    f"Add {canonical.split('::', 1)[1]} to the ganglion's "
                    f"observes: line, or remove the entry. A ganglion watches "
                    f"only what it observes."
                ),
                entry=entry,
                target=canonical,
            )
            continue
        # Non-Python bindings supply the exact targets that they type-check
        # as functions. The default remains the Python emitter's classifier.
        if (
            _body_is_class(nerve) if function_targets is None
            else canonical not in function_targets
        ):
            report(
                "class_body",
                (
                    f"The {where} names nerve {canonical}, whose body is a "
                    f"class; watches: names a nerve whose body is a function."
                ),
                "Remove the entry, or write the nerve's body as a function.",
                entry=entry,
                target=canonical,
            )
            continue
        targets.add(canonical)
        stands[entry] = canonical

    return ResolvedWatches(
        targets=tuple(sorted(targets)) if scope_holds else (),
        errors=tuple(errors),
        entries=tuple(
            (entry, stands.get(entry) if scope_holds else None)
            for entry in ganglion.watches
        ),
    )


@component(
    name="S0maDSL_watch_target_findings",
    kind=ComponentKind.FUNCTION,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "Collects the watches findings of every ganglion in one module, the "
        "same findings the build reports when it emits that module."
    ),
    idempotent=True,
    is_framework=True,
)
def watch_target_findings(
    module: S0maModule,
    context: ProjectContext,
    *,
    mode: StrictnessMode = StrictnessMode.DEV,
    filename: str = "",
) -> list[S0maResolutionError]:
    """Every ``WATCH_TARGET_INVALID`` finding for the ganglia of *module*."""
    findings: list[S0maResolutionError] = []
    for ganglion in module.ganglia:
        findings.extend(resolve_watches(
            ganglion, module.module.name, context, mode=mode, filename=filename,
        ).errors)
    return findings
