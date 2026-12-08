"""A ganglion's ``observes:`` patterns, parsed from source text and resolved.

The DSL spec (section 4.3.1) lists three pattern forms for ``observes:``:
an exact name (``nerve`` or ``module::nerve``), a module glob
(``module.*``), and a layer glob (``LAYER::*``). The resolver tests in
``test_privileged.py`` build the tree by hand, so they never exercise the
parse. These tests start from ``.s0ma`` text.
"""

from __future__ import annotations

import pytest

from s0ma_dsl.codegen.observes_resolver import ObservesResolver, ProjectContext
from s0ma_dsl.codegen.python_emitter import PythonEmitter
from s0ma_dsl.config import StrictnessMode
from s0ma_dsl.errors import S0maParseError
from s0ma_dsl.parser import parse_s0ma

_NERVE_FIELDS = """\
    kind: FUNCTION
    visibility: PUBLIC
    intent: "Test nerve."
    expects: "Anything."
    guarantees: "Returns zero."
    forbids: none
    evaluates_at: FUNCTION_BOUNDARY
    provides: none
    returns: none
    raises: none
    interface: none
    latency_ms: none
    depends_on: none
    internal: none
    expected_exceptions: none
    consumes_via_dict: none
    declares_attributes: none
    covered_by: none
"""


def _module_header(name: str, layer: str, exports: str) -> str:
    return f"""\
module {name}
    layer: {layer}
    version: 1.0.0
    intent: "Test module {name}."
    exports: {exports}
    requires: none
    uses: none
    soft_requires: none
    runtime_only_requires: none
    deferred_requires: none
    exports_helpers: none
"""


def _nerve(name: str, layer: str) -> str:
    return f"""
nerve {name} :: {layer}
{_NERVE_FIELDS}    ---
    def {name}(x):
        return 0
"""


def _source_a() -> str:
    """Module ``a`` (DOMAIN) with nerves ``foo`` and ``baz``."""
    return (
        _module_header("a", "DOMAIN", "[foo, baz]")
        + _nerve("foo", "DOMAIN")
        + _nerve("baz", "DOMAIN")
    )


def _source_c() -> str:
    """Module ``c`` (INFRASTRUCTURE) with nerve ``qux``."""
    return _module_header("c", "INFRASTRUCTURE", "[qux]") + _nerve("qux", "INFRASTRUCTURE")


def _source_b(observes: str) -> str:
    """Module ``b`` (DOMAIN) with nerve ``bar`` and a ganglion observing ``observes``."""
    return (
        _module_header("b", "DOMAIN", "[bar]")
        + _nerve("bar", "DOMAIN")
        + f"""
ganglion watch :: DOMAIN
    visibility: INTERNAL
    scope: SUBSYSTEM
    intent: "Test ganglion."
    observes: {observes}
    on_anomaly: "Logs it."
    forbids: none
    priors: "Nothing much."
    depends_on: none
    covered_by: none
    ---
    def watch(signal):
        return signal
"""
    )


def _resolve(observes: str, mode: StrictnessMode = StrictnessMode.DEV):
    """Parse three modules from text and resolve the ganglion's patterns."""
    mod_a = parse_s0ma(_source_a(), "a.s0ma")
    mod_b = parse_s0ma(_source_b(observes), "b.s0ma")
    mod_c = parse_s0ma(_source_c(), "c.s0ma")
    ctx = ProjectContext(modules=[mod_a, mod_b, mod_c])
    ganglion = mod_b.ganglia[0]
    resolver = ObservesResolver(mode=mode, filename="b.s0ma")
    resolved, errors = resolver.resolve_patterns(ganglion.observes, ctx)
    return ganglion, resolved, errors


class TestObservesFormsFromSource:
    """Each section 4.3.1 form parses from source and resolves."""

    def test_qualified_exact_name(self) -> None:
        ganglion, resolved, errors = _resolve("[a::foo]")
        assert ganglion.observes == ("a::foo",)
        assert [(r.pattern_type, r.resolved_targets) for r in resolved] == [
            ("exact", ("a::foo",)),
        ]
        assert errors == []

    def test_qualified_exact_name_in_own_module(self) -> None:
        ganglion, resolved, errors = _resolve("[b::bar]")
        assert ganglion.observes == ("b::bar",)
        assert resolved[0].resolved_targets == ("b::bar",)
        assert errors == []

    def test_bare_exact_name(self) -> None:
        ganglion, resolved, errors = _resolve("[foo]")
        assert ganglion.observes == ("foo",)
        assert resolved[0].resolved_targets == ("a::foo",)
        assert errors == []

    def test_module_glob(self) -> None:
        ganglion, resolved, errors = _resolve("[a.*]")
        assert ganglion.observes == ("a.*",)
        assert resolved[0].pattern_type == "module_glob"
        assert resolved[0].resolved_targets == ("a::baz", "a::foo")
        assert errors == []

    def test_layer_glob(self) -> None:
        ganglion, resolved, errors = _resolve("[INFRASTRUCTURE::*]")
        assert ganglion.observes == ("INFRASTRUCTURE::*",)
        assert resolved[0].pattern_type == "layer_glob"
        assert resolved[0].resolved_targets == ("c::qux",)
        assert errors == []

    def test_mixed_list(self) -> None:
        ganglion, resolved, errors = _resolve("[bar, a::foo, c.*, DOMAIN::*]")
        assert ganglion.observes == ("bar", "a::foo", "c.*", "DOMAIN::*")
        assert [r.resolved_targets for r in resolved] == [
            ("b::bar",),
            ("a::foo",),
            ("c::qux",),
            ("a::baz", "a::foo", "b::bar"),
        ]
        assert errors == []

    def test_block_list(self) -> None:
        ganglion, _, errors = _resolve("\n      - a::foo\n      - c.*\n      - DOMAIN::*")
        assert ganglion.observes == ("a::foo", "c.*", "DOMAIN::*")
        assert errors == []

    def test_empty_list_still_parses(self) -> None:
        ganglion, resolved, errors = _resolve("[]")
        assert ganglion.observes == ()
        assert resolved == []
        assert errors == []

    def test_dotted_name_parses_and_resolves_to_nothing(self) -> None:
        """``a.foo`` keeps today's behavior: it parses and matches no nerve."""
        ganglion, resolved, errors = _resolve("[a.foo]")
        assert ganglion.observes == ("a.foo",)
        assert resolved[0].pattern_type == "exact"
        assert resolved[0].resolved_targets == ()
        assert [e.code for e in errors] == ["EMPTY_OBSERVES"]


class TestQualifiedNameWithNoNerve:
    """A qualified entry naming a nerve that does not exist resolves to nothing."""

    @pytest.mark.parametrize("pattern", ["a::nope", "b::foo", "zzz::foo"])
    def test_resolves_to_nothing(self, pattern: str) -> None:
        _, resolved, errors = _resolve(f"[{pattern}]")
        assert resolved[0].resolved_targets == ()
        assert [e.code for e in errors] == ["EMPTY_OBSERVES"]

    @pytest.mark.parametrize(
        ("mode", "severity"),
        [
            (StrictnessMode.DEV, "warning"),
            (StrictnessMode.STRICT, "error"),
        ],
    )
    def test_build_reports_empty_observes(
        self, mode: StrictnessMode, severity: str
    ) -> None:
        mod_a = parse_s0ma(_source_a(), "a.s0ma")
        mod_b = parse_s0ma(_source_b("[a::nope]"), "b.s0ma")
        ctx = ProjectContext(modules=[mod_a, mod_b])
        emitter = PythonEmitter(project_context=ctx, mode=mode, filename="b.s0ma")
        emitter.emit(mod_b)
        assert [(e.code, e.severity) for e in emitter.errors] == [
            ("EMPTY_OBSERVES", severity),
        ]

    def test_build_emits_resolved_target(self) -> None:
        mod_a = parse_s0ma(_source_a(), "a.s0ma")
        mod_b = parse_s0ma(_source_b("[a::foo]"), "b.s0ma")
        ctx = ProjectContext(modules=[mod_a, mod_b])
        emitter = PythonEmitter(
            project_context=ctx, mode=StrictnessMode.STRICT, filename="b.s0ma"
        )
        out = emitter.emit(mod_b)
        assert emitter.errors == []
        assert '"resolved_observes": ["a::foo"]' in out


class TestMalformedObservesEntry:
    """A malformed entry is a parse error that names the accepted forms."""

    @pytest.mark.parametrize(
        "observes",
        [
            "[a::]",
            "[::foo]",
            "[a::b::c]",
            "[*]",
            "[a.*.b]",
            "[a:foo]",
            "[a::foo,]",
            "[a b]",
            "a::foo",
            "[1abc]",
        ],
    )
    def test_parse_error(self, observes: str) -> None:
        with pytest.raises(S0maParseError) as exc_info:
            parse_s0ma(_source_b(observes), "b.s0ma")
        err = exc_info.value
        assert err.code == "PARSE_ERROR"
        assert "observes" in err.message
        assert err.remediation is not None
        for form in ("nerve_name", "module::nerve", "module.*", "LAYER::*"):
            assert form in err.remediation
        assert "qualified.name" not in err.remediation


class TestOtherNameListFieldsUnchanged:
    """Fields that share the ``name_list`` rule keep their old grammar."""

    def test_exports_rejects_double_colon(self) -> None:
        source = _module_header("a", "DOMAIN", "[a::foo]") + _nerve("foo", "DOMAIN")
        with pytest.raises(S0maParseError) as exc_info:
            parse_s0ma(source, "a.s0ma")
        assert exc_info.value.message == "Invalid name list: '[a::foo]'"
        assert exc_info.value.remediation == (
            "Name lists must use the format: [name1, name2, qualified.name]"
        )

    def test_exports_rejects_glob(self) -> None:
        source = _module_header("a", "DOMAIN", "[a.*]") + _nerve("foo", "DOMAIN")
        with pytest.raises(S0maParseError, match="Invalid name list"):
            parse_s0ma(source, "a.s0ma")

    def test_exports_accepts_names_and_dotted_names(self) -> None:
        source = _module_header("a", "DOMAIN", "[foo, x.y]") + _nerve("foo", "DOMAIN")
        mod = parse_s0ma(source, "a.s0ma")
        assert mod.module.exports == ("foo", "x.y")
