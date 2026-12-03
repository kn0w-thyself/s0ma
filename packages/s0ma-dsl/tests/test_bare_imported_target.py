"""A bare ``depends_on:`` target imported through ``uses:`` (R-26).

The validator accepts a bare inline target when it is in the module's
component-reference namespace: a local declaration first, then a
``uses:`` import. The IR authored edge used to qualify every bare target
with the declaring module, so ``price_of`` imported from
``catalog_domain`` was recorded as ``ordering_application::price_of``, a
component that does not exist, and the self-context dependency list
repeated it.

Pinned here:

- A bare target imported through ``uses:`` (plain or aliased) names the
  imported module's component in the IR edge and in the self-context
  dependencies.
- A bare local target still names the declaring module.
- A qualified target (``module.declaration``) is unchanged.
- The emitted ``dependencies=[...]`` keeps the bare name.
- A name that is both a local declaration and a ``uses:`` import is a
  ``NAMESPACE_COLLISION``; the namespace resolves it to the local
  declaration and the IR edge does the same.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from s0ma_dsl.codegen.build_manifest import ModuleManifestEntry
from s0ma_dsl.codegen.python_emitter import PythonEmitter
from s0ma_dsl.codegen.self_context import build_self_context_document
from s0ma_dsl.config import StrictnessMode
from s0ma_dsl.ir.builder import build_ir
from s0ma_dsl.parser.s0ma_parser import parse_s0ma
from s0ma_dsl.resolver.namespaces import build_namespaces
from s0ma_dsl.semantic.validator import validate_module

if TYPE_CHECKING:
    from pathlib import Path

    from s0ma_dsl.ast_nodes.nodes import S0maModule

_MODULE = "ordering_application"
_SOURCE_ID = f"{_MODULE}::submit_order"

_BARE_IMPORTED_LINE = (
    '        price_of: {relation: CALLS, carries: "product + quantity to price", '
    "coupling: TIGHT}\n"
)

_DISCOUNT_LINE = (
    '        DISCOUNT_CENTS: {relation: READS, carries: "flat discount", coupling: TIGHT}\n'
)

_SOURCE_TEMPLATE = '''\
module ordering_application
    layer: APPLICATION
    version: 0.1.0
    intent: "Ordering application service for the bare imported target fixture."
    uses: [catalog_domain.Product, catalog_domain.price_of]
    exports: [submit_order]
    requires: none
    soft_requires: none
    runtime_only_requires: none
    deferred_requires: none
    exports_helpers: none

nerve submit_order :: APPLICATION
    kind: SERVICE
    visibility: PUBLIC
    intent: "Place an order for a quantity of a product and return the priced result."
    expects: "A Product and a positive integer quantity."
    guarantees: "Returns a dict with the sku, quantity, and total_cents."
    forbids: none
    evaluates_at: FUNCTION_BOUNDARY
    depends_on:
__DEPENDS_ON__    provides: none
    returns: none
    raises: none
    interface: none
    latency_ms: none
    internal: none
    expected_exceptions: none
    consumes_via_dict: none
    declares_attributes: none
    covered_by: none
    ---
    def submit_order(product: Product, quantity: int) -> dict[str, object]:
        total = price_of(product, quantity) - DISCOUNT_CENTS
        return {"sku": product.sku, "quantity": quantity, "total_cents": total}

cell DISCOUNT_CENTS :: APPLICATION
    kind: CONSTANT
    visibility: INTERNAL
    intent: "A flat discount taken off every order, in whole cents."
    schema: "int"
    invariants: none
    covered_by: none
    ---
    DISCOUNT_CENTS = 0
'''

_SOURCE = _SOURCE_TEMPLATE.replace("__DEPENDS_ON__", _BARE_IMPORTED_LINE + _DISCOUNT_LINE)

_LOCAL_PRICE_OF = '''
nerve price_of :: APPLICATION
    kind: FUNCTION
    visibility: INTERNAL
    intent: "A local price rule that shares its name with the import."
    expects: "A Product and a quantity."
    guarantees: "Returns zero."
    forbids: none
    evaluates_at: FUNCTION_BOUNDARY
    depends_on: none
    provides: none
    returns: none
    raises: none
    interface: none
    latency_ms: none
    internal: none
    expected_exceptions: none
    consumes_via_dict: none
    declares_attributes: none
    covered_by: none
    ---
    def price_of(product: Product, quantity: int) -> int:
        return 0
'''


def _parse(source: str) -> S0maModule:
    return parse_s0ma(source, filename=f"{_MODULE}.s0ma")


def _authored_targets(source: str) -> dict[str, str]:
    """Map each authored edge's intent to its target, for ``submit_order``."""
    doc = build_ir(_parse(source), source_text=source).to_dict()
    return {
        edge["intent"]: edge["target"]
        for edge in doc["edges"]["authored"]
        if edge["source"] == _SOURCE_ID
    }


def _entry(name: str) -> ModuleManifestEntry:
    return ModuleManifestEntry(
        name=name,
        source=f"src/{name}.s0ma",
        output=f"{name}.py",
        ir=f"{name}.s0ma.json",
        source_map=f"{name}.s0ma.map",
        source_hash="sha256:0",
        output_hash="sha256:0",
        role="source",
    )


class TestAuthoredEdge:
    def test_fixture_validates_clean(self) -> None:
        errors = validate_module(_parse(_SOURCE), mode=StrictnessMode.STRICT)
        assert [e.code for e in errors if e.severity == "error"] == []

    def test_bare_imported_target_names_the_imported_component(self) -> None:
        targets = _authored_targets(_SOURCE)
        assert (
            targets["submit_order CALLS price_of: product + quantity to price"]
            == "catalog_domain::price_of"
        )

    def test_aliased_import_resolves_through_the_alias(self) -> None:
        aliased_line = _BARE_IMPORTED_LINE.replace("price_of:", "catalog_price:")
        source = (
            _SOURCE.replace(
                "    uses: [catalog_domain.Product, catalog_domain.price_of]\n",
                "    uses: [catalog_domain.Product, catalog_domain.price_of as catalog_price]\n",
            )
            .replace(_BARE_IMPORTED_LINE, aliased_line)
            .replace("price_of(product, quantity)", "catalog_price(product, quantity)")
        )
        targets = _authored_targets(source)
        assert (
            targets["submit_order CALLS catalog_price: product + quantity to price"]
            == "catalog_domain::price_of"
        )

    def test_bare_local_target_stays_in_the_declaring_module(self) -> None:
        targets = _authored_targets(_SOURCE)
        assert (
            targets["submit_order READS DISCOUNT_CENTS: flat discount"]
            == "ordering_application::DISCOUNT_CENTS"
        )

    def test_qualified_target_is_unchanged(self) -> None:
        source = _SOURCE.replace(
            _BARE_IMPORTED_LINE,
            _BARE_IMPORTED_LINE.replace("price_of:", "catalog_domain.price_of:"),
        )
        targets = _authored_targets(source)
        assert (
            targets["submit_order CALLS catalog_domain.price_of: product + quantity to price"]
            == "catalog_domain::price_of"
        )

    def test_unknown_bare_target_falls_back_to_the_declaring_module(self) -> None:
        # The validator rejects this name (DOES_NOT_EXIST); the builder
        # keeps its old fallback for it.
        source = _SOURCE.replace(
            _BARE_IMPORTED_LINE,
            _BARE_IMPORTED_LINE.replace("price_of:", "missing_rule:"),
        )
        targets = _authored_targets(source)
        assert (
            targets["submit_order CALLS missing_rule: product + quantity to price"]
            == "ordering_application::missing_rule"
        )


class TestSelfContext:
    def test_dependencies_name_the_imported_component(self, tmp_path: Path) -> None:
        ir = build_ir(_parse(_SOURCE), source_text=_SOURCE).to_dict()
        build_dir = tmp_path / "build"
        build_dir.mkdir()
        (build_dir / f"{_MODULE}.s0ma.json").write_text(
            json.dumps(ir, sort_keys=True), encoding="utf-8"
        )
        document = build_self_context_document(build_dir, [_entry(_MODULE)])
        component = next(c for c in document["components"] if c["id"] == _SOURCE_ID)
        assert component["dependencies"] == [
            "catalog_domain::price_of",
            "ordering_application::DISCOUNT_CENTS",
        ]


class TestEmittedPython:
    def test_dependencies_keep_the_bare_name(self) -> None:
        emitted = PythonEmitter(module_name=_MODULE).emit(_parse(_SOURCE))
        match = re.search(r"dependencies=\[.*?\]", emitted)
        assert match is not None
        assert match.group(0) == 'dependencies=["price_of", "DISCOUNT_CENTS"]'


class TestSharedName:
    """A local declaration and a ``uses:`` import with the same name."""

    def test_validator_reports_the_collision(self) -> None:
        module = _parse(_SOURCE + _LOCAL_PRICE_OF)
        errors = validate_module(module, mode=StrictnessMode.DEV)
        collisions = [
            e for e in errors
            if e.code == "NAMESPACE_COLLISION" and e.context.get("name") == "price_of"
        ]
        assert len(collisions) == 1
        assert not [
            e for e in errors
            if e.code == "DOES_NOT_EXIST" and e.context.get("target") == "price_of"
        ]

    def test_edge_resolves_to_the_local_declaration_like_the_namespace(self) -> None:
        source = _SOURCE + _LOCAL_PRICE_OF
        ns, _ = build_namespaces(_parse(source))
        entry = ns.lookup_component_ref("price_of")
        assert entry is not None
        assert entry.origin == "local"
        targets = _authored_targets(source)
        edge_target = targets["submit_order CALLS price_of: product + quantity to price"]
        assert edge_target == entry.canonical_name == "ordering_application::price_of"
