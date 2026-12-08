"""Which ganglia the build wires to each part (ADR-018 §6 and §8).

A ``FUNCTION_BOUNDARY`` ganglion is called at each call of each part it
observes. The build wires that by writing ``@observed_by(...)`` from
``s0ma.ganglia`` on each observed part, naming each observing ganglion as
``"<module>:<name>"`` and marking with ``watching=`` those that also name the
part in ``watches:``.

A ganglion is wired to a part it observes when all of these hold:

- its ``scope:`` is ``FUNCTION_BOUNDARY``;
- it is not a stub, in ADR-017 §4's sense: its body is present and not
  ``pending(...)``, and it carries no ``deferred:`` line;
- its body is one the runtime can call as written: a plain ``def`` or a
  generator function, not ``async``, with exactly one positional
  parameter, not annotated as a ``list``, ``tuple``, ``Sequence`` or
  ``Iterable`` type;
- the part's body is a function, not a class.

:func:`ganglion_wired_to` is that one test. The emitter calls it to write
the wrapper, and ``s0ma check`` and ``s0ma build`` report the cases a
non-stub ``FUNCTION_BOUNDARY`` ganglion fails under one code,
``GANGLION_NOT_CALLABLE`` (:func:`ganglion_not_callable_findings`).
"""

from __future__ import annotations

import ast
import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from s0ma.decorators import component
from s0ma.types import ComponentKind
from s0ma.types import Layer as S0maLayer

from s0ma_dsl.ast_nodes.enums import EvaluatesAt
from s0ma_dsl.codegen.observes_resolver import ObservesResolver, ProjectContext
from s0ma_dsl.codegen.watches_resolver import resolve_watches
from s0ma_dsl.config import StrictnessMode, get_severity
from s0ma_dsl.errors import S0maResolutionError

if TYPE_CHECKING:
    from s0ma_dsl.ast_nodes.nodes import GanglionDecl, NerveDecl, S0maModule

__all__ = [
    "GANGLION_NOT_CALLABLE",
    "PartWiring",
    "ganglion_body_fault",
    "ganglion_is_stub",
    "ganglion_not_callable_findings",
    "ganglion_not_wired_reason",
    "ganglion_wired_to",
    "module_part_wiring",
    "wiring_cache_key",
]

GANGLION_NOT_CALLABLE = "GANGLION_NOT_CALLABLE"

# The outer names of a parameter annotation that say the body takes many
# signals at once, where the runtime hands it one. ``List`` and ``Tuple``
# are typing's spellings of ``list`` and ``tuple``.
_COLLECTION_ANNOTATIONS = frozenset(
    {"list", "tuple", "List", "Tuple", "Sequence", "Iterable"}
)


@component(
    name="S0maDSL_PartWiring",
    kind=ComponentKind.MODEL,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "The ganglia the build wires to one part: every observing ganglion "
        "as module:name, and those that also watch the part."
    ),
    idempotent=True,
    is_framework=True,
)
@dataclass(frozen=True)
class PartWiring:
    """The ganglia wired to one part, as ``observed_by`` names them."""

    observers: tuple[str, ...]
    """Every wired ganglion as ``"<module>:<name>"``, sorted by module, then name."""

    watchers: tuple[str, ...]
    """Those among ``observers`` that name the part in ``watches:``, same order."""


def _body_state(ganglion: GanglionDecl) -> str | None:
    state = dict(ganglion.semantic_states).get("body")
    return None if state is None else str(state.state)


@component(
    name="S0maDSL_ganglion_is_stub",
    kind=ComponentKind.FUNCTION,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "Says whether a ganglion is a stub: its body is absent or pending, or "
        "it carries a deferred line (ADR-017 §4)."
    ),
    idempotent=True,
    is_framework=True,
)
def ganglion_is_stub(ganglion: GanglionDecl) -> bool:
    """True when the ganglion has no real body in ADR-017 §4's sense."""
    if ganglion.deferred is not None:
        return True
    if _body_state(ganglion) == "pending":
        return True
    return not (ganglion.body or "").strip()


def _outer_annotation_name(annotation: ast.expr | None) -> str | None:
    """The outer name of an annotation, as written: ``list`` for ``list[X]``."""
    node = annotation
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            node = ast.parse(node.value, mode="eval").body
        except SyntaxError:
            return None
    if isinstance(node, ast.Subscript):
        node = node.value
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _body_definition(
    ganglion: GanglionDecl,
) -> ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | None:
    """The top-level definition the ganglion's name loads, or the first one."""
    try:
        tree = ast.parse(ganglion.body or "")
    except SyntaxError:
        return None
    definitions = [
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    ]
    for node in definitions:
        if node.name == ganglion.name:
            return node
    return definitions[0] if definitions else None


@component(
    name="S0maDSL_ganglion_body_fault",
    kind=ComponentKind.FUNCTION,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "Says why the runtime could not call a ganglion's body with one signal "
        "as written, or None when it could."
    ),
    idempotent=True,
    is_framework=True,
)
def ganglion_body_fault(ganglion: GanglionDecl) -> tuple[str, str] | None:
    """``(case, what is wrong)`` for a body the runtime cannot call, else None.

    The cases are ``not_a_function``, ``async``, ``parameters`` and
    ``collection_parameter``. The shape is read from the body's source; a
    body that does not parse is left to the checks that report that, and is
    not wired.
    """
    try:
        ast.parse(ganglion.body or "")
    except SyntaxError:
        return ("unparsed", "its body does not parse")
    node = _body_definition(ganglion)
    if node is None or isinstance(node, ast.ClassDef):
        return (
            "not_a_function",
            "its body is not a function; the runtime calls a plain def or a "
            "generator function with one signal",
        )
    if isinstance(node, ast.AsyncFunctionDef):
        return (
            "async",
            "its body is an async def; the runtime calls a plain def or a "
            "generator function on the caller's thread",
        )
    arguments = node.args
    positional = [*arguments.posonlyargs, *arguments.args]
    count = (
        len(positional)
        + len(arguments.kwonlyargs)
        + (arguments.vararg is not None)
        + (arguments.kwarg is not None)
    )
    if count != 1 or len(positional) != 1:
        return (
            "parameters",
            f"its body takes {_describe_parameters(arguments)}; the runtime "
            f"calls it with exactly one positional parameter, the signal",
        )
    outer = _outer_annotation_name(positional[0].annotation)
    if outer in _COLLECTION_ANNOTATIONS:
        return (
            "collection_parameter",
            f"its parameter '{positional[0].arg}' is annotated as a {outer}; "
            f"the runtime hands it one signal per call",
        )
    return None


def _describe_parameters(arguments: ast.arguments) -> str:
    names = [a.arg for a in (*arguments.posonlyargs, *arguments.args)]
    if arguments.vararg is not None:
        names.append(f"*{arguments.vararg.arg}")
    names.extend(a.arg for a in arguments.kwonlyargs)
    if arguments.kwarg is not None:
        names.append(f"**{arguments.kwarg.arg}")
    if not names:
        return "no parameter"
    if len(names) == 1:
        return f"only the parameter '{names[0]}', which is not positional"
    listed = ", ".join(f"'{name}'" for name in names)
    return f"{len(names)} parameters ({listed})"


def _part_body_is_class(nerve: NerveDecl) -> bool:
    from s0ma_dsl.codegen.python_emitter import _is_class_body

    return _is_class_body(nerve.body or "")


def _ganglion_can_be_wired(ganglion: GanglionDecl) -> bool:
    return (
        ganglion.scope == EvaluatesAt.FUNCTION_BOUNDARY
        and not ganglion_is_stub(ganglion)
        and ganglion_body_fault(ganglion) is None
    )


@component(
    name="S0maDSL_ganglion_not_wired_reason",
    kind=ComponentKind.FUNCTION,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "Says why the build wires a ganglion to none of the parts it "
        "observes, in the wiring's own words, or None when the ganglion "
        "itself can be wired."
    ),
    idempotent=True,
    is_framework=True,
)
def ganglion_not_wired_reason(ganglion: GanglionDecl) -> str | None:
    """Why *ganglion* is wired to no part, or None when it can be wired.

    The ganglion-level half of :func:`ganglion_wired_to`, which answers the
    same three questions in the same order: its scope, whether it is a
    stub, and whether the runtime can call its body. None means the build
    wires it to each part it observes whose body is a function.
    """
    if ganglion.scope != EvaluatesAt.FUNCTION_BOUNDARY:
        return "only a FUNCTION_BOUNDARY ganglion is called"
    if ganglion_is_stub(ganglion):
        return (
            "it is a stub: its body is absent or pending(...), or it carries "
            "a deferred: line"
        )
    fault = ganglion_body_fault(ganglion)
    if fault is not None:
        return fault[1]
    return None


@component(
    name="S0maDSL_ganglion_wired_to",
    kind=ComponentKind.FUNCTION,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "The one test of whether the build wires a ganglion to a part it "
        "observes: FUNCTION_BOUNDARY, not a stub, a body the runtime can call "
        "with one signal, and a part whose body is a function."
    ),
    idempotent=True,
    is_framework=True,
)
def ganglion_wired_to(ganglion: GanglionDecl, part: NerveDecl) -> bool:
    """Whether the build wires *ganglion* to *part*, a nerve it observes.

    The caller passes a part the ganglion's ``observes:`` resolves to; this
    decides the rest (ADR-018 §6). A prohibition is watched when a ganglion
    this answers yes for names its part in ``watches:`` (ADR-018 §8).
    """
    return _ganglion_can_be_wired(ganglion) and not _part_body_is_class(part)


def _observed_targets(ganglion: GanglionDecl, context: ProjectContext) -> set[str]:
    source_line = ganglion.location.start_line if ganglion.location else 0
    resolved, _errors = ObservesResolver(mode=StrictnessMode.DEV).resolve_patterns(
        ganglion.observes, context, source_line,
    )
    targets: set[str] = set()
    for each in resolved:
        targets.update(each.resolved_targets)
    return targets


def _nerves_by_canonical(context: ProjectContext) -> dict[str, NerveDecl]:
    return {canonical: nerve for _module, canonical, nerve in context.all_nerves()}


@component(
    name="S0maDSL_module_part_wiring",
    kind=ComponentKind.FUNCTION,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "Inverts the project's FUNCTION_BOUNDARY observations part by part: "
        "for each part of one module, the ganglia wired to it and those that "
        "also watch it."
    ),
    idempotent=True,
    is_framework=True,
)
def module_part_wiring(
    module_name: str, context: ProjectContext,
) -> dict[str, PartWiring]:
    """The wiring of each part of *module_name* that at least one ganglion is wired to.

    Keyed by the part's name. A part nothing is wired to has no entry.
    """
    nerves = _nerves_by_canonical(context)
    prefix = f"{module_name}::"
    observers: dict[str, set[tuple[str, str]]] = {}
    watchers: dict[str, set[tuple[str, str]]] = {}
    for source in context.modules:
        source_name = source.module.name
        for ganglion in source.ganglia:
            if not _ganglion_can_be_wired(ganglion):
                continue
            observed = sorted(
                target for target in _observed_targets(ganglion, context)
                if target.startswith(prefix)
            )
            if not observed:
                continue
            watched = set(resolve_watches(ganglion, source_name, context).targets)
            for target in observed:
                part = nerves.get(target)
                if part is None or not ganglion_wired_to(ganglion, part):
                    continue
                key = (source_name, ganglion.name)
                observers.setdefault(part.name, set()).add(key)
                if target in watched:
                    watchers.setdefault(part.name, set()).add(key)
    return {
        name: PartWiring(
            observers=tuple(f"{m}:{g}" for m, g in sorted(keys)),
            watchers=tuple(f"{m}:{g}" for m, g in sorted(watchers.get(name, ()))),
        )
        for name, keys in sorted(observers.items())
    }


@component(
    name="S0maDSL_wiring_cache_key",
    kind=ComponentKind.FUNCTION,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "The part of a module's build cache key its parts' wiring makes, so a "
        "change to a ganglion in another module rebuilds it."
    ),
    idempotent=True,
    is_framework=True,
)
def wiring_cache_key(module_name: str, context: ProjectContext) -> str | None:
    """A key that changes whenever the wiring of *module_name*'s parts does.

    ``None`` when no part of the module is wired, so a project without
    wired parts keeps the cache keys it had.
    """
    wiring = module_part_wiring(module_name, context)
    if not wiring:
        return None
    lines = [
        f"{part}|{','.join(each.observers)}|{','.join(each.watchers)}"
        for part, each in sorted(wiring.items())
    ]
    digest = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()
    return f"ganglion-wiring:sha256:{digest}"


@component(
    name="S0maDSL_ganglion_not_callable_findings",
    kind=ComponentKind.FUNCTION,
    layer=S0maLayer.FRAMEWORK,
    intent=(
        "Reports each FUNCTION_BOUNDARY ganglion of one module that is not a "
        "stub and that the runtime could not call as written, and each "
        "observed part whose body is a class, as GANGLION_NOT_CALLABLE."
    ),
    idempotent=True,
    is_framework=True,
)
def ganglion_not_callable_findings(
    module: S0maModule,
    context: ProjectContext,
    *,
    mode: StrictnessMode = StrictnessMode.DEV,
    filename: str = "",
) -> list[S0maResolutionError]:
    """Every ``GANGLION_NOT_CALLABLE`` finding for the ganglia of *module*.

    One finding for a body the runtime could not call, and one for each
    observed part whose body is a class; the ganglion stays wired to its
    other parts. ``SUBSYSTEM`` and ``SYSTEM`` ganglia and stubs are never
    wired and never reported.
    """
    severity = get_severity(GANGLION_NOT_CALLABLE, mode)
    if severity is None:
        return []
    findings: list[S0maResolutionError] = []
    nerves = _nerves_by_canonical(context)
    for ganglion in module.ganglia:
        if ganglion.scope != EvaluatesAt.FUNCTION_BOUNDARY:
            continue
        if ganglion_is_stub(ganglion):
            continue
        line = ganglion.location.start_line if ganglion.location else 0

        def report(
            case: str,
            message: str,
            remediation: str,
            _ganglion: GanglionDecl = ganglion,
            _line: int = line,
            **extra: Any,
        ) -> None:
            findings.append(S0maResolutionError(
                code=GANGLION_NOT_CALLABLE,
                message=message,
                file=filename,
                line=_line,
                column=0,
                severity=severity,
                remediation=remediation,
                context={"ganglion": _ganglion.name, "case": case, **extra},
            ))

        fault = ganglion_body_fault(ganglion)
        if fault is not None and fault[0] != "unparsed":
            case, what = fault
            report(
                case,
                (
                    f"Ganglion '{ganglion.name}' is FUNCTION_BOUNDARY and is not "
                    f"wired to the parts it observes: {what}."
                ),
                (
                    "Write the body as def <name>(signal): returning a verdict, "
                    "or as a generator that yields once to take a baseline "
                    "before the call. Mark it pending(...) or deferred: while "
                    "it is a placeholder."
                ),
            )
        for target in sorted(_observed_targets(ganglion, context)):
            part = nerves.get(target)
            if part is None or not _part_body_is_class(part):
                continue
            report(
                "class_part",
                (
                    f"Ganglion '{ganglion.name}' observes {target}, whose body "
                    f"is a class; it is not wired to that part, which is built "
                    f"as a factory, and stays wired to its other parts."
                ),
                (
                    f"Remove {target.split('::', 1)[1]} from the ganglion's "
                    f"observes: line, or write the nerve's body as a function."
                ),
                part=target,
            )
    return findings
