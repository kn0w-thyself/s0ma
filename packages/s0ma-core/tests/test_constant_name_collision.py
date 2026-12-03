"""Two CONSTANT cells of one name from two modules.

``register_constant`` stores a constant under its bare name and calls
``register(spec, idempotent=True)``. The DSL emitter passes no
``source_file``, so before this check a second constant of the same name
from another module matched the first on ``source_file`` (``None`` on both
sides), was taken for the same constant declared again, and was dropped
without a word.

These tests pin the rule now in place:

- a constant whose name is already registered from another module raises
  the ``RegistrationError`` that ``register`` raises for a collision, and
  the stored entry is left as it was;
- the same constant registered again from the same module stays
  idempotent;
- when either side has no ``module_path`` (code emitted before the bridge
  forwarded it), the behavior is the one from before;
- a registry persisted by an earlier run that holds the constant under the
  module it used to live in raises the same error, and the same module
  stays idempotent.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from s0ma.exceptions import RegistrationError
from s0ma.registry import ComponentRegistry

if TYPE_CHECKING:
    from pathlib import Path

    from s0ma.models import ComponentSpec


def _constant(
    registry: ComponentRegistry,
    module_path: str | None,
    *,
    value: object = "catalog",
    name: str = "MARKER",
) -> ComponentSpec:
    """Register the constant *name* from *module_path* (left out when None)."""
    kwargs: dict[str, object] = {
        "name": name,
        "layer": "DOMAIN",
        "intent": "A marker string a module publishes",
        "value": value,
    }
    if module_path is not None:
        kwargs["module_path"] = module_path
    return registry.register_constant(**kwargs)  # type: ignore[arg-type]


class TestTwoModulesOneName:
    """A second module's constant of the same name is refused, not dropped."""

    def test_raises_registration_error_naming_both_modules(self) -> None:
        registry = ComponentRegistry(persist=False)
        _constant(registry, "catalog_domain")
        with pytest.raises(RegistrationError) as caught:
            _constant(registry, "probe_domain", value="probe")
        message = str(caught.value)
        assert "'MARKER'" in message
        assert "catalog_domain" in message
        assert "probe_domain" in message

    def test_the_message_is_the_one_register_gives_for_a_collision(self) -> None:
        registry = ComponentRegistry(persist=False)
        _constant(registry, "catalog_domain")
        with pytest.raises(RegistrationError) as caught:
            _constant(registry, "probe_domain", value="probe")
        assert str(caught.value) == (
            "Component 'MARKER' is already registered (first registered from "
            "'catalog_domain'). Attempted re-registration from 'probe_domain'."
        )

    def test_the_first_entry_is_left_as_it_was(self) -> None:
        registry = ComponentRegistry(persist=False)
        _constant(registry, "catalog_domain")
        with pytest.raises(RegistrationError):
            _constant(registry, "probe_domain", value="probe")
        stored = registry.get("MARKER")
        assert stored is not None
        assert stored.module_path == "catalog_domain"
        assert stored.qualified_name == "catalog_domain.MARKER"
        assert stored.metadata["value"] == "catalog"
        assert registry.count() == 1

    def test_a_type_of_that_name_from_another_module_is_refused_too(self) -> None:
        """The check looks at the stored entry, whatever registered it."""
        registry = ComponentRegistry(persist=False)
        registry.register_type(
            name="MARKER",
            layer="DOMAIN",
            intent="A type alias a module publishes",
            module_path="catalog_domain",
        )
        with pytest.raises(RegistrationError):
            _constant(registry, "probe_domain", value="probe")

    def test_different_names_from_two_modules_both_register(self) -> None:
        registry = ComponentRegistry(persist=False)
        _constant(registry, "catalog_domain")
        _constant(registry, "probe_domain", name="PROBE_MARKER", value="probe")
        stored = {
            spec.name: spec.module_path for spec in registry.get_all().values()
        }
        assert stored == {
            "MARKER": "catalog_domain",
            "PROBE_MARKER": "probe_domain",
        }


class TestOneModuleTwice:
    """Importing a module again registers its constant again, harmlessly."""

    def test_same_module_stays_idempotent(self) -> None:
        registry = ComponentRegistry(persist=False)
        first = _constant(registry, "catalog_domain")
        second = _constant(registry, "catalog_domain")
        assert registry.count() == 1
        stored = registry.get("MARKER")
        assert stored is first
        assert second.module_path == "catalog_domain"


class TestWithoutModulePath:
    """Code emitted before the bridge forwarded ``module_path`` behaves as before."""

    def test_neither_side_has_a_module_path(self) -> None:
        registry = ComponentRegistry(persist=False)
        _constant(registry, None)
        _constant(registry, None, value="probe")
        stored = registry.get("MARKER")
        assert stored is not None
        assert stored.module_path == ""
        assert stored.metadata["value"] == "catalog"
        assert registry.count() == 1

    def test_only_the_stored_entry_has_a_module_path(self) -> None:
        registry = ComponentRegistry(persist=False)
        _constant(registry, "catalog_domain")
        _constant(registry, None, value="probe")
        stored = registry.get("MARKER")
        assert stored is not None
        assert stored.module_path == "catalog_domain"

    def test_only_the_new_registration_has_a_module_path(self) -> None:
        registry = ComponentRegistry(persist=False)
        _constant(registry, None)
        _constant(registry, "probe_domain", value="probe")
        stored = registry.get("MARKER")
        assert stored is not None
        assert stored.module_path == ""


class TestPersistedRegistry:
    """A registry an earlier run persisted holds the constant under its old module.

    ``get_registry()`` and ``s0ma.initialize()`` persist by default, to
    ``.s0ma/registry.db``, and load every stored entry on the next start.
    When a constant moved to another module between two builds, the stored
    entry still names the module it used to live in.
    """

    def _persist_from(self, db_path: Path, module_path: str) -> None:
        earlier = ComponentRegistry(persist=True, db_path=db_path)
        try:
            _constant(earlier, module_path)
        finally:
            earlier.close()

    def test_same_name_from_another_module_raises(self, tmp_path: Path) -> None:
        db_path = tmp_path / "registry.db"
        self._persist_from(db_path, "settings_a")

        reloaded = ComponentRegistry(persist=True, db_path=db_path)
        try:
            loaded = reloaded.get("MARKER")
            assert loaded is not None
            assert loaded.module_path == "settings_a"
            with pytest.raises(RegistrationError) as caught:
                _constant(reloaded, "settings_b", value="moved")
            assert "settings_a" in str(caught.value)
            assert "settings_b" in str(caught.value)
        finally:
            reloaded.close()

    def test_same_name_from_the_same_module_stays_idempotent(
        self, tmp_path: Path,
    ) -> None:
        db_path = tmp_path / "registry.db"
        self._persist_from(db_path, "settings_a")

        reloaded = ComponentRegistry(persist=True, db_path=db_path)
        try:
            spec = _constant(reloaded, "settings_a")
            assert spec.module_path == "settings_a"
            stored = reloaded.get("MARKER")
            assert stored is not None
            assert stored.module_path == "settings_a"
            assert reloaded.count() == 1
        finally:
            reloaded.close()
