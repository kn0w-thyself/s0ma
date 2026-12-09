"""Prohibition validators and the contract verifier's prohibitions block.

ADR-016: a check can back a ``forbids`` line. ``register_prohibition``
records it, the ``prohibition`` decorator runs it after the call, and
the contract verifier reports how many prohibitions are declared and
how many are backed, beside ``contract_coverage`` and outside it.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from datetime import UTC, datetime
from typing import Any

import pytest

from s0ma.anomaly_stream import (
    reset_runtime_anomaly_subscribers,
    subscribe_runtime_anomalies,
)
from s0ma.exceptions import ContractViolationError
from s0ma.models import (
    Anomaly,
    ComponentSpec,
    Contract,
    VerificationReport,
    VerificationResult,
)
from s0ma.registry import ComponentRegistry
from s0ma.types import (
    AnomalyKind,
    AnomalySeverity,
    ComponentKind,
    Layer,
    VerificationScope,
)
from s0ma.verifiers import contracts as contracts_module
from s0ma.verifiers.contracts import (
    ContractRegistry,
    ContractVerifier,
    get_contract_registry,
    prohibition,
    reset_contract_registry,
    set_contract_verification,
)


@pytest.fixture(autouse=True)
def _reset_state() -> None:
    """Reset the contract registry, the flag and the anomaly stream."""
    yield  # type: ignore[misc]
    reset_contract_registry()
    set_contract_verification(enabled=True)
    reset_runtime_anomaly_subscribers()


def _spec(
    name: str,
    *,
    forbids: list[str] | None = None,
    postconditions: list[str] | None = None,
) -> ComponentSpec:
    return ComponentSpec(
        name=name,
        kind=ComponentKind.SERVICE,
        layer=Layer.DOMAIN,
        intent="Test component for prohibition validators",
        contracts=Contract(
            postconditions=list(postconditions or []),
            forbids=list(forbids or []),
        ),
        module_path=f"tests.prohibitions.{name.lower()}",
        qualified_name=f"tests.prohibitions.{name.lower()}.{name}",
    )


def _registry(*specs: ComponentSpec) -> ComponentRegistry:
    registry = ComponentRegistry(persist=False)
    for spec in specs:
        registry.register(spec)
    return registry


def _always(_result: Any) -> bool:
    return True


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


class TestRegisterProhibition:
    """``ContractRegistry.register_prohibition`` and the fourth list."""

    def test_register_prohibition_records_an_entry(self) -> None:
        registry = ContractRegistry()
        registry.register_prohibition("Orders", "Never charges twice.", _always)

        validators = registry.get_validators("Orders")
        assert validators is not None
        assert len(validators.prohibitions) == 1
        entry = validators.prohibitions[0]
        assert entry.kind == "prohibition"
        assert entry.description == "Never charges twice."
        assert entry.validator is _always

    def test_prohibitions_stay_out_of_total_count(self) -> None:
        registry = ContractRegistry()
        registry.register_postcondition("Orders", "Returns a total.", _always)
        registry.register_prohibition("Orders", "Never charges twice.", _always)
        registry.register_prohibition("Orders", "Never writes files.", _always)

        validators = registry.get_validators("Orders")
        assert validators is not None
        assert validators.total_count == 1
        assert len(validators.prohibitions) == 2

    def test_reset_clears_prohibitions(self) -> None:
        registry = ContractRegistry()
        registry.register_prohibition("Orders", "Never charges twice.", _always)
        registry.reset()
        assert registry.get_validators("Orders") is None

    def test_prohibition_is_exported(self) -> None:
        assert "prohibition" in contracts_module.__all__


# ---------------------------------------------------------------------------
# The decorator
# ---------------------------------------------------------------------------


class TestProhibitionDecorator:
    """``@prohibition`` follows the postcondition convention."""

    def test_passes_when_the_prohibition_held(self) -> None:
        @prohibition(lambda result: result >= 0, "Never returns a negative total.")
        def total(x: int) -> int:
            return x

        assert total(3) == 3

    def test_records_its_entry_on_the_function(self) -> None:
        @prohibition(_always, "Never charges twice.")
        def charge() -> None:
            return None

        entries = charge.__contract_prohibitions__  # type: ignore[attr-defined]
        assert len(entries) == 1
        assert entries[0].kind == "prohibition"
        assert entries[0].description == "Never charges twice."

    def test_breach_raises_with_the_message(self) -> None:
        @prohibition(lambda result: result >= 0, "Never returns a negative total.")
        def total(x: int) -> int:
            return x

        with pytest.raises(ContractViolationError) as excinfo:
            total(-1)
        qualname = total.__qualname__
        assert str(excinfo.value) == (
            f"Prohibition breached for {qualname}: Never returns a negative total."
        )

    def test_breach_without_description_names_it_unnamed(self) -> None:
        @prohibition(lambda result: False)
        def anything() -> int:
            return 0

        with pytest.raises(ContractViolationError, match="unnamed prohibition"):
            anything()

    def test_breach_emits_a_nociception_anomaly(self) -> None:
        received: list[Anomaly] = []
        subscribe_runtime_anomalies(received.append)

        @prohibition(lambda result: False, "Never deletes a row.")
        def delete_rows() -> int:
            return 1

        with pytest.raises(ContractViolationError):
            delete_rows()

        assert len(received) == 1
        anomaly = received[0]
        assert anomaly.kind is AnomalyKind.NOCICEPTION
        assert anomaly.severity is AnomalySeverity.ERROR
        assert anomaly.component_name == delete_rows.__qualname__
        assert anomaly.details["contract_kind"] == "prohibition"
        assert anomaly.details["description"] == "Never deletes a row."
        assert anomaly.details["source"] == "contract_decorator"
        assert anomaly.message.startswith("Prohibition breached for ")

    def test_passing_call_emits_nothing(self) -> None:
        received: list[Anomaly] = []
        subscribe_runtime_anomalies(received.append)

        @prohibition(_always, "Never deletes a row.")
        def delete_rows() -> int:
            return 0

        assert delete_rows() == 0
        assert received == []

    def test_pass_args_hands_the_validator_the_call(self) -> None:
        seen: list[tuple[Any, ...]] = []

        def check(result: int, quantity: int, *, unit: int) -> bool:
            seen.append((result, quantity, unit))
            return result == quantity * unit

        @prohibition(check, "Never prices off the unit price.", pass_args=True)
        def price(quantity: int, *, unit: int) -> int:
            return quantity * unit

        assert price(3, unit=5) == 15
        assert seen == [(15, 3, 5)]

    def test_pass_args_breach_raises(self) -> None:
        @prohibition(
            lambda result, quantity: result <= quantity,
            "Never returns more than it was given.",
            pass_args=True,
        )
        def grow(quantity: int) -> int:
            return quantity + 1

        with pytest.raises(ContractViolationError, match="Prohibition breached"):
            grow(2)

    def test_default_receives_the_result_only(self) -> None:
        seen: list[tuple[Any, ...]] = []

        def check(*args: Any) -> bool:
            seen.append(args)
            return True

        @prohibition(check, "Never fails.")
        def add(a: int, b: int) -> int:
            return a + b

        assert add(1, 2) == 3
        assert seen == [(3,)]

    def test_switched_off_by_set_contract_verification(self) -> None:
        received: list[Anomaly] = []
        subscribe_runtime_anomalies(received.append)
        set_contract_verification(enabled=False)

        @prohibition(lambda result: False, "Never returns anything.")
        def anything() -> int:
            return 7

        assert anything() == 7
        assert received == []

    def test_switched_off_by_the_environment_variable(self) -> None:
        script = textwrap.dedent(
            """
            from s0ma.verifiers.contracts import prohibition

            @prohibition(lambda result: False, "Never returns anything.")
            def anything():
                return 7

            print(anything())
            """
        )
        env = dict(os.environ, S0MA_VERIFY_CONTRACTS="0")
        completed = subprocess.run(
            [sys.executable, "-c", script],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr
        assert completed.stdout.strip() == "7"

    def test_not_run_when_the_function_raises(self) -> None:
        calls: list[Any] = []

        def check(result: Any) -> bool:
            calls.append(result)
            return False

        @prohibition(check, "Never prices below one.")
        def price(quantity: int) -> int:
            if quantity < 1:
                raise ValueError("quantity must be at least 1")
            return quantity

        with pytest.raises(ValueError, match="at least 1"):
            price(0)
        assert calls == []


# ---------------------------------------------------------------------------
# The verifier's block
# ---------------------------------------------------------------------------


class TestProhibitionsBlock:
    """``details["prohibitions"]`` in ``verify()`` and ``verify_incremental()``."""

    def test_empty_registry_reports_zeros(self) -> None:
        result = ContractVerifier().verify(ComponentRegistry(persist=False))
        assert result.details["prohibitions"] == {
            "declared": 0,
            "backed": 0,
            "unbacked": 0,
            "unbacked_components": [],
            "named_by_watcher": 0,
            "unbacked_unnamed": 0,
        }

    def test_counts_declared_and_backed(self) -> None:
        registry = _registry(
            _spec("Orders", forbids=["Never charges twice.", "Never writes files."]),
            _spec("Billing", forbids=["Never refunds twice."]),
            _spec("Quiet"),
        )
        get_contract_registry().register_prohibition(
            "Orders", "Never charges twice.", _always
        )
        get_contract_registry().register_prohibition(
            "Billing", "Never refunds twice.", _always
        )

        block = ContractVerifier().verify(registry).details["prohibitions"]
        assert block == {
            "declared": 3,
            "backed": 2,
            "unbacked": 1,
            "unbacked_components": ["Orders"],
            "named_by_watcher": 0,
            "unbacked_unnamed": 1,
        }

    def test_backed_is_capped_at_declared(self) -> None:
        registry = _registry(_spec("Orders", forbids=["Never charges twice."]))
        for _ in range(3):
            get_contract_registry().register_prohibition(
                "Orders", "Never charges twice.", _always
            )

        block = ContractVerifier().verify(registry).details["prohibitions"]
        assert block["declared"] == 1
        assert block["backed"] == 1
        assert block["unbacked"] == 0
        assert block["unbacked_components"] == []

    def test_a_validator_without_a_declared_line_counts_nothing(self) -> None:
        registry = _registry(_spec("Orders"))
        get_contract_registry().register_prohibition(
            "Orders", "Never charges twice.", _always
        )

        block = ContractVerifier().verify(registry).details["prohibitions"]
        assert block == {
            "declared": 0,
            "backed": 0,
            "unbacked": 0,
            "unbacked_components": [],
            "named_by_watcher": 0,
            "unbacked_unnamed": 0,
        }

    def test_unbacked_components_are_sorted(self) -> None:
        registry = _registry(
            _spec("Zeta", forbids=["Never a."]),
            _spec("Alpha", forbids=["Never b."]),
            _spec("Mid", forbids=["Never c."]),
        )
        block = ContractVerifier().verify(registry).details["prohibitions"]
        assert block["unbacked_components"] == ["Alpha", "Mid", "Zeta"]

    def test_block_sits_beside_contract_coverage(self) -> None:
        registry = _registry(_spec("Orders", forbids=["Never charges twice."]))
        details = ContractVerifier().verify(registry).details
        assert "prohibitions" in details
        assert "prohibitions" not in details["contract_coverage"]

    def test_no_anomaly_and_no_change_to_counts(self) -> None:
        bare = _registry(_spec("Orders"))
        declaring = _registry(
            _spec("Orders", forbids=["Never charges twice.", "Never writes."])
        )
        before = ContractVerifier().verify(bare)
        after = ContractVerifier().verify(declaring)
        assert after.anomalies == []
        assert after.passed
        assert after.checks_performed == before.checks_performed
        assert after.components_checked == before.components_checked

    def test_verify_incremental_reports_the_block(self) -> None:
        registry = _registry(
            _spec("Orders", forbids=["Never charges twice.", "Never writes files."]),
        )
        for _ in range(3):
            get_contract_registry().register_prohibition(
                "Orders", "Never charges twice.", _always
            )
        result = ContractVerifier().verify_incremental(registry, "Orders")
        assert result.details["prohibitions"] == {
            "declared": 2,
            "backed": 2,
            "unbacked": 0,
            "unbacked_components": [],
            "named_by_watcher": 0,
            "unbacked_unnamed": 0,
        }
        assert result.checks_performed == 1
        assert result.anomalies == []

    def test_verify_incremental_names_an_unbacked_component(self) -> None:
        registry = _registry(
            _spec("Orders", forbids=["Never charges twice.", "Never writes files."]),
        )
        get_contract_registry().register_prohibition(
            "Orders", "Never charges twice.", _always
        )
        result = ContractVerifier().verify_incremental(registry, "Orders")
        assert result.details["prohibitions"] == {
            "declared": 2,
            "backed": 1,
            "unbacked": 1,
            "unbacked_components": ["Orders"],
            "named_by_watcher": 0,
            "unbacked_unnamed": 1,
        }


def _watcher(name: str, watches: list[str] | str) -> ComponentSpec:
    return ComponentSpec(
        name=name,
        kind=ComponentKind.SERVICE,
        layer=Layer.DOMAIN,
        intent="Test ganglion that watches a prohibition",
        metadata={"scope": "FUNCTION_BOUNDARY", "watches": watches},
        module_path=f"tests.prohibitions.{name.lower()}",
        qualified_name=f"tests.prohibitions.{name.lower()}.{name}",
    )


class TestNamedByWatcher:
    """``named_by_watcher`` and ``unbacked_unnamed`` (ADR-017 section 6)."""

    def test_a_bare_name_in_watches_names_the_part(self) -> None:
        registry = _registry(
            _spec("Orders", forbids=["Never charges twice.", "Never writes files."]),
            _spec("Billing", forbids=["Never refunds twice."]),
            _watcher("guard_orders", ["Orders"]),
        )
        block = ContractVerifier().verify(registry).details["prohibitions"]
        assert block == {
            "declared": 3,
            "backed": 0,
            "unbacked": 3,
            "unbacked_components": ["Billing", "Orders"],
            "named_by_watcher": 1,
            "unbacked_unnamed": 2,
        }

    def test_a_canonical_id_in_watches_names_the_part(self) -> None:
        registry = _registry(
            _spec("Orders", forbids=["Never charges twice."]),
            _watcher("guard_orders", ["orders::Orders"]),
        )
        block = ContractVerifier().verify(registry).details["prohibitions"]
        assert block["named_by_watcher"] == 1
        assert block["unbacked_unnamed"] == 0

    def test_a_canonical_id_for_another_module_names_nothing(self) -> None:
        registry = _registry(
            _spec("Orders", forbids=["Never charges twice."]),
            _watcher("guard_orders", ["billing::Orders"]),
        )
        block = ContractVerifier().verify(registry).details["prohibitions"]
        assert block["named_by_watcher"] == 0
        assert block["unbacked_unnamed"] == 1

    @pytest.mark.parametrize(
        "watches",
        [["Nobody"], [""], "Orders", [3], {"Orders": True}],
        ids=["unknown", "empty", "a-string", "not-a-string", "a-mapping"],
    )
    def test_entries_that_name_no_part(self, watches: Any) -> None:
        registry = _registry(
            _spec("Orders", forbids=["Never charges twice."]),
            _watcher("guard_orders", watches),
        )
        block = ContractVerifier().verify(registry).details["prohibitions"]
        expected = 1 if watches == "Orders" else 0
        assert block["named_by_watcher"] == expected
        assert block["unbacked_unnamed"] == 1 - expected

    def test_backed_and_named_counts_in_both_and_unnamed_in_neither(self) -> None:
        registry = _registry(
            _spec("Orders", forbids=["Never charges twice.", "Never writes files."]),
            _spec("Billing", forbids=["Never refunds twice.", "Never rounds."]),
            _watcher("guard_orders", ["Orders"]),
        )
        get_contract_registry().register_prohibition(
            "Orders", "Never charges twice.", _always
        )
        get_contract_registry().register_prohibition(
            "Billing", "Never refunds twice.", _always
        )
        block = ContractVerifier().verify(registry).details["prohibitions"]
        assert block == {
            "declared": 4,
            "backed": 2,
            "unbacked": 2,
            "unbacked_components": ["Billing", "Orders"],
            "named_by_watcher": 1,
            "unbacked_unnamed": 2,
        }

    def test_naming_a_part_with_nothing_declared_counts_nothing(self) -> None:
        registry = _registry(_spec("Orders"), _watcher("guard_orders", ["Orders"]))
        block = ContractVerifier().verify(registry).details["prohibitions"]
        assert block["named_by_watcher"] == 0
        assert block["unbacked_unnamed"] == 0

    def test_two_watchers_on_one_part_count_it_once(self) -> None:
        registry = _registry(
            _spec("Orders", forbids=["Never charges twice."]),
            _watcher("guard_orders", ["Orders"]),
            _watcher("audit_orders", ["tests.prohibitions.orders::Orders"]),
        )
        block = ContractVerifier().verify(registry).details["prohibitions"]
        assert block["named_by_watcher"] == 1

    def test_a_watcher_moves_neither_backed_nor_coverage(self) -> None:
        part = _spec(
            "Orders",
            forbids=["Never charges twice."],
            postconditions=["Returns an order id."],
        )
        bare = ContractVerifier().verify(_registry(part)).details
        watched = ContractVerifier().verify(
            _registry(part, _watcher("guard_orders", ["Orders"]))
        ).details
        assert watched["contract_coverage"] == bare["contract_coverage"]
        for key in ("declared", "backed", "unbacked", "unbacked_components"):
            assert watched["prohibitions"][key] == bare["prohibitions"][key]

    def test_verify_incremental_reads_the_watchers(self) -> None:
        registry = _registry(
            _spec("Orders", forbids=["Never charges twice.", "Never writes files."]),
            _spec("Billing", forbids=["Never refunds twice."]),
            _watcher("guard_orders", ["orders::Orders"]),
        )
        orders = ContractVerifier().verify_incremental(registry, "Orders")
        billing = ContractVerifier().verify_incremental(registry, "Billing")
        assert orders.details["prohibitions"]["named_by_watcher"] == 1
        assert orders.details["prohibitions"]["unbacked_unnamed"] == 1
        assert billing.details["prohibitions"]["named_by_watcher"] == 0
        assert billing.details["prohibitions"]["unbacked_unnamed"] == 1


THREE = ["Never charges twice.", "Never writes files.", "Never rounds."]


class TestOneWatcherNamesAtMostOneProhibition:
    """A naming watcher counts like a check: at most one prohibition each.

    ``named_by_watcher`` is the smaller of the watchers and the declared
    prohibitions, and ``unbacked_unnamed`` is what is left after the
    larger of ``backed`` and ``named`` (ADR-017, the amendment on how a
    naming watcher is counted).
    """

    def _block(self, watchers: int, checks: int = 0) -> dict[str, Any]:
        specs = [_spec("Orders", forbids=list(THREE))]
        specs += [_watcher(f"guard_{i}", ["Orders"]) for i in range(watchers)]
        registry = _registry(*specs)
        for text in THREE[:checks]:
            get_contract_registry().register_prohibition("Orders", text, _always)
        return dict(ContractVerifier().verify(registry).details["prohibitions"])

    @pytest.mark.parametrize(
        ("watchers", "named", "unnamed"),
        [(1, 1, 2), (2, 2, 1), (4, 3, 0)],
        ids=["one-watcher", "two-watchers", "four-watchers"],
    )
    def test_three_prohibitions_and_some_watchers(
        self, watchers: int, named: int, unnamed: int
    ) -> None:
        block = self._block(watchers)
        assert block["declared"] == 3
        assert block["backed"] == 0
        assert block["named_by_watcher"] == named
        assert block["unbacked_unnamed"] == unnamed

    @pytest.mark.parametrize(
        ("checks", "unnamed"),
        [(1, 2), (2, 1)],
        ids=["one-check", "two-checks"],
    )
    def test_checks_and_a_watcher_are_not_assumed_to_cover_different_entries(
        self, checks: int, unnamed: int
    ) -> None:
        block = self._block(1, checks=checks)
        assert block["backed"] == checks
        assert block["unbacked"] == 3 - checks
        assert block["named_by_watcher"] == 1
        assert block["unbacked_unnamed"] == unnamed

    def test_a_watcher_naming_a_part_twice_counts_once(self) -> None:
        registry = _registry(
            _spec("Orders", forbids=list(THREE)),
            _watcher(
                "guard_orders", ["Orders", "tests.prohibitions.orders::Orders"]
            ),
        )
        block = ContractVerifier().verify(registry).details["prohibitions"]
        assert block["named_by_watcher"] == 1
        assert block["unbacked_unnamed"] == 2

    def test_one_prohibition_and_one_watcher_as_before(self) -> None:
        registry = _registry(
            _spec("Orders", forbids=["Never charges twice."]),
            _watcher("guard_orders", ["Orders"]),
        )
        block = ContractVerifier().verify(registry).details["prohibitions"]
        assert block["named_by_watcher"] == 1
        assert block["unbacked_unnamed"] == 0

    def test_no_prohibition_and_one_watcher_in_both_paths(self) -> None:
        """A `forbids: none` or `pending(...)` part emits no entry."""
        registry = _registry(_spec("Orders"), _watcher("guard_orders", ["Orders"]))
        full = ContractVerifier().verify(registry).details["prohibitions"]
        incremental = ContractVerifier().verify_incremental(
            registry, "Orders"
        ).details["prohibitions"]
        for block in (full, incremental):
            assert block["declared"] == 0
            assert block["named_by_watcher"] == 0
            assert block["unbacked_unnamed"] == 0

    def test_full_and_incremental_results_agree(self) -> None:
        registry = _registry(
            _spec("Orders", forbids=list(THREE)),
            _watcher("guard_orders", ["Orders"]),
            _watcher("audit_orders", ["tests.prohibitions.orders::Orders"]),
        )
        get_contract_registry().register_prohibition("Orders", THREE[0], _always)
        full = ContractVerifier().verify(registry).details["prohibitions"]
        incremental = ContractVerifier().verify_incremental(
            registry, "Orders"
        ).details["prohibitions"]
        assert full["named_by_watcher"] == 2
        assert full["unbacked_unnamed"] == 1
        assert incremental == full


class TestContractCoverageUnchanged:
    """A prohibition validator never moves ``contract_coverage``."""

    def _coverage(self, registry: ComponentRegistry) -> dict[str, Any]:
        return dict(ContractVerifier().verify(registry).details["contract_coverage"])

    def test_verify_coverage_ignores_prohibition_validators(self) -> None:
        registry = _registry(
            _spec(
                "Orders",
                postconditions=["Returns a total."],
                forbids=["Never charges twice."],
            )
        )
        get_contract_registry().register_postcondition(
            "Orders", "Returns a total.", _always
        )
        before = self._coverage(registry)
        get_contract_registry().register_prohibition(
            "Orders", "Never charges twice.", _always
        )
        after = self._coverage(registry)
        assert after == before
        assert after == {
            "total_string_contracts": 1,
            "total_executable_contracts": 1,
            "coverage_percentage": 1.0,
            "documentation_only": 0,
        }

    def test_prohibition_validator_alone_adds_no_coverage(self) -> None:
        registry = _registry(
            _spec(
                "Orders",
                postconditions=["Returns a total."],
                forbids=["Never charges twice."],
            )
        )
        get_contract_registry().register_prohibition(
            "Orders", "Never charges twice.", _always
        )
        coverage = self._coverage(registry)
        assert coverage["total_executable_contracts"] == 0
        assert coverage["documentation_only"] == 1

    def test_verify_incremental_coverage_ignores_prohibition_validators(
        self,
    ) -> None:
        registry = _registry(
            _spec(
                "Orders",
                postconditions=["Returns a total."],
                forbids=["Never charges twice."],
            )
        )
        verifier = ContractVerifier()
        before = verifier.verify_incremental(registry, "Orders").details[
            "contract_coverage"
        ]
        get_contract_registry().register_prohibition(
            "Orders", "Never charges twice.", _always
        )
        after = verifier.verify_incremental(registry, "Orders").details[
            "contract_coverage"
        ]
        assert after == before


# ---------------------------------------------------------------------------
# The rendered line
# ---------------------------------------------------------------------------


def _block(
    declared: int, backed: int, names: list[str]
) -> dict[str, Any]:
    return {
        "declared": declared,
        "backed": backed,
        "unbacked": declared - backed,
        "unbacked_components": names,
    }


REPORT_AT = datetime(2026, 12, 7, tzinfo=UTC)
VERIFIED_AT = datetime(2026, 12, 7, tzinfo=UTC)


def _result(
    details: dict[str, Any] | None = None, *, failed: bool = False
) -> VerificationResult:
    anomalies = (
        [
            Anomaly(
                kind=AnomalyKind.PHANTOM_LIMB,
                severity=AnomalySeverity.ERROR,
                component_name="missing",
                message="Component 'missing' is not registered",
            )
        ]
        if failed
        else []
    )
    return VerificationResult(
        verifier_name="Contract Verifier",
        scope=VerificationScope.CONTRACT,
        anomalies=anomalies,
        components_checked=2,
        checks_performed=2,
        duration_ms=1.0,
        verified_at=VERIFIED_AT,
        details=dict(details or {}),
    )


def _report(result: VerificationResult) -> VerificationReport:
    return VerificationReport(
        results=[result], total_duration_ms=1.0, report_at=REPORT_AT
    )


EXPECTED = (
    "Prohibitions: 4 declared, 1 backed by a check, 3 not checked "
    "(price_of, submit_order)"
)
DETAILS = {"prohibitions": _block(4, 1, ["price_of", "submit_order"])}


def _lines_with(text: str, line: str) -> list[str]:
    return [each for each in text.splitlines() if each.strip() == line]


class TestRenderedLine:
    """The line shows once per rendering, only when something is declared."""

    def test_result_describe_shows_the_line_once(self) -> None:
        text = _result(DETAILS).describe()
        assert _lines_with(text, EXPECTED) == [f"  {EXPECTED}"]

    def test_result_explain_for_llm_shows_the_line_once(self) -> None:
        text = _result(DETAILS).explain_for_llm()
        assert _lines_with(text, EXPECTED) == [EXPECTED]

    @pytest.mark.parametrize("failed", [False, True], ids=["passing", "failing"])
    def test_report_describe_shows_the_line_once(self, failed: bool) -> None:
        text = _report(_result(DETAILS, failed=failed)).describe()
        # It comes from the result's own describe(), which the report
        # includes; the report adds no line of its own.
        assert _lines_with(text, EXPECTED) == [f"  {EXPECTED}"]

    def test_report_explain_for_llm_passing_shows_it_under_the_entry(
        self,
    ) -> None:
        lines = _report(_result(DETAILS)).explain_for_llm().splitlines()
        assert _lines_with("\n".join(lines), EXPECTED) == [f"  {EXPECTED}"]
        entry = lines.index("- Contract Verifier: 2 components OK")
        assert lines[entry + 1] == f"  {EXPECTED}"

    def test_report_explain_for_llm_failing_shows_it_once(self) -> None:
        text = _report(_result(DETAILS, failed=True)).explain_for_llm()
        # A failing verifier is rendered in full, through its own
        # explain_for_llm(), which carries the line.
        assert "Passed Verifiers" not in text
        assert _lines_with(text, EXPECTED) == [EXPECTED]

    def test_all_backed_has_no_names(self) -> None:
        details = {"prohibitions": _block(2, 2, [])}
        text = _result(details).describe()
        assert "  Prohibitions: 2 declared, 2 backed by a check, 0 not checked" in (
            text.splitlines()
        )

    def test_names_are_cut_at_ten(self) -> None:
        names = [f"part_{i:02d}" for i in range(13)]
        details = {"prohibitions": _block(13, 0, names)}
        expected = (
            "Prohibitions: 13 declared, 0 backed by a check, 13 not checked ("
            + ", ".join(names[:10])
            + ", and 3 more)"
        )
        for text in (
            _result(details).describe(),
            _result(details).explain_for_llm(),
            _report(_result(details)).describe(),
            _report(_result(details)).explain_for_llm(),
            _report(_result(details, failed=True)).explain_for_llm(),
        ):
            assert len(_lines_with(text, expected)) == 1

    def test_exactly_ten_names_has_no_rest(self) -> None:
        names = [f"part_{i:02d}" for i in range(10)]
        details = {"prohibitions": _block(10, 0, names)}
        line = _result(details).explain_for_llm().splitlines()[3]
        assert line.endswith("part_09)")
        assert "more" not in line

    @pytest.mark.parametrize(
        "details",
        [
            {},
            {"prohibitions": _block(0, 0, [])},
            {"contract_coverage": {"total_string_contracts": 0}},
        ],
        ids=["no-block", "zero-declared", "other-details"],
    )
    def test_nothing_declared_renders_as_before(
        self, details: dict[str, Any]
    ) -> None:
        with_block = _result(details)
        without = _result({k: v for k, v in details.items() if k != "prohibitions"})
        assert with_block.describe() == without.describe()
        assert with_block.explain_for_llm() == without.explain_for_llm()
        assert _report(with_block).describe() == _report(without).describe()
        assert (
            _report(with_block).explain_for_llm()
            == _report(without).explain_for_llm()
        )
        assert "Prohibitions" not in with_block.describe()
        assert "Prohibitions" not in _report(with_block).explain_for_llm()

    def test_result_without_block_matches_the_old_layout(self) -> None:
        result = _result()
        assert result.describe().splitlines() == [
            "[PASSED] Contract Verifier (CONTRACT)",
            "  Components checked: 2, Checks performed: 2, Duration: 1.0ms",
            "  Errors: 0, Warnings: 0, Info: 0",
        ]
        assert result.explain_for_llm().splitlines() == [
            "## Verification Result: Contract Verifier — PASSED",
            "Scope: CONTRACT",
            "Checked 2 components, performed 2 checks in 1.0ms.",
            "",
            "No anomalies found. All checks passed.",
        ]

    def test_named_by_a_watcher_extends_the_line(self) -> None:
        block = _block(4, 1, ["price_of", "submit_order"])
        block.update(named_by_watcher=2, unbacked_unnamed=1)
        details = {"prohibitions": block}
        expected = (
            f"{EXPECTED}; 2 named by a watcher, 1 neither backed nor named"
        )
        for text in (
            _result(details).describe(),
            _result(details).explain_for_llm(),
            _report(_result(details)).describe(),
            _report(_result(details)).explain_for_llm(),
            _report(_result(details, failed=True)).explain_for_llm(),
        ):
            assert len(_lines_with(text, expected)) == 1
            assert len(_lines_with(text, EXPECTED)) == 0

    def test_none_named_keeps_the_line_as_before(self) -> None:
        block = _block(4, 1, ["price_of", "submit_order"])
        block.update(named_by_watcher=0, unbacked_unnamed=3)
        with_keys = _result({"prohibitions": block})
        without = _result(DETAILS)
        assert with_keys.describe() == without.describe()
        assert with_keys.explain_for_llm() == without.explain_for_llm()
        assert "named by a watcher" not in with_keys.describe()

    def test_real_verifier_result_renders_the_watcher_numbers(self) -> None:
        registry = _registry(
            _spec("submit_order", forbids=["Never submits twice."]),
            _spec("price_of", forbids=["Never prices below one.", "Never rounds."]),
            _spec("ship", forbids=["Never ships empty."]),
            _watcher("guard_prices", ["price_of::price_of"]),
        )
        get_contract_registry().register_prohibition(
            "ship", "Never ships empty.", _always
        )
        result = ContractVerifier().verify(registry)
        expected = (
            f"{EXPECTED}; 1 named by a watcher, 2 neither backed nor named"
        )
        assert expected in result.explain_for_llm().splitlines()
        assert f"  {expected}" in result.describe().splitlines()

    def test_real_verifier_result_renders_the_line(self) -> None:
        registry = _registry(
            _spec("submit_order", forbids=["Never submits twice."]),
            _spec("price_of", forbids=["Never prices below one.", "Never rounds."]),
            _spec("ship", forbids=["Never ships empty."]),
        )
        get_contract_registry().register_prohibition(
            "ship", "Never ships empty.", _always
        )
        result = ContractVerifier().verify(registry)
        assert EXPECTED in result.explain_for_llm().splitlines()
