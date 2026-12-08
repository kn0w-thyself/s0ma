"""Where ``@component`` reads a part's source file.

ADR-018 section 6: ``@component`` reads ``source_file`` from the function
its wrappers wrap, through ``inspect.unwrap``, so a part under a contract
decorator or ``observed_by`` keeps its own file, and the structural
verifier finds no ``source_file mismatch`` for it. The entity is still
returned unmodified.
"""

from __future__ import annotations

import importlib
import itertools
import os
import sys
import textwrap
from typing import TYPE_CHECKING

import pytest

from s0ma.decorators import component
from s0ma.ganglia import observed_by
from s0ma.registry import get_registry
from s0ma.types import ComponentKind, Layer
from s0ma.verifiers.structural import StructuralVerifier

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path


_COUNTER = itertools.count()


@pytest.fixture()
def make_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[[str, str], str]]:
    """Write a module under a fresh name and return that name."""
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


def _held(_signal: object) -> bool:
    return True


class TestSourceFile:
    def test_a_wired_part_keeps_its_own_file(
        self, make_module: Callable[[str, str], str], tmp_path: Path
    ) -> None:
        module = make_module(
            "wired_part",
            """
            from s0ma.decorators import component
            from s0ma.ganglia import observed_by
            from s0ma.types import ComponentKind, Layer

            def watch(signal):
                return True

            @component(
                name="wired_part_for_source_file",
                kind=ComponentKind.FUNCTION,
                layer=Layer.DOMAIN,
                intent="A wired part whose source file is checked",
            )
            @observed_by(watch)
            def part():
                return 7
            """,
        )
        loaded = importlib.import_module(module)
        spec = get_registry(persist=False).get("wired_part_for_source_file")
        assert spec is not None
        assert spec.source_file == str(tmp_path / f"{module}.py")
        assert loaded.part.__component__ is spec
        assert loaded.part() == 7

    def test_component_still_returns_the_entity_unmodified(self) -> None:
        @observed_by(_held)
        def inner() -> int:
            return 7

        decorated = component(
            name="unmodified_entity",
            kind=ComponentKind.FUNCTION,
            layer=Layer.DOMAIN,
            intent="A part whose entity is returned as it was given",
        )(inner)
        assert decorated is inner

    def test_a_part_under_postcondition_keeps_its_file_and_verifies(
        self, make_module: Callable[[str, str], str], tmp_path: Path
    ) -> None:
        module = make_module(
            "postcondition_part",
            """
            from s0ma.decorators import component
            from s0ma.types import ComponentKind, Layer
            from s0ma.verifiers.contracts import postcondition

            @component(
                name="postcondition_part_for_source_file",
                kind=ComponentKind.FUNCTION,
                layer=Layer.DOMAIN,
                intent="A part under a postcondition whose file is checked",
            )
            @postcondition(lambda result: result > 0, "returns a positive number")
            def part():
                return 7
            """,
        )
        importlib.import_module(module)
        registry = get_registry(persist=False)
        spec = registry.get("postcondition_part_for_source_file")
        assert spec is not None
        assert spec.source_file == str(tmp_path / f"{module}.py")
        result = StructuralVerifier().verify(registry)
        mismatches = [
            a
            for a in result.anomalies
            if a.component_name == "postcondition_part_for_source_file"
            and "source_file mismatch" in a.message
        ]
        assert mismatches == []
