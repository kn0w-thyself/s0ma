"""Constructor edges follow the kind of the called component, project-wide.

A call to a known MODEL, ENUM, EXCEPTION or CONFIG cell derives a
``TYPE_USES`` edge with origin ``constructor_call``; a call to an imported
function does not. The kind lives in the provider module, so a provider
edit must refresh the edges of a consumer whose own source is unchanged.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from s0ma_dsl.cli.main import EXIT_SUCCESS, S0maCLI

if TYPE_CHECKING:
    from pathlib import Path


def _module(name: str, exports: str, uses: str = "none") -> str:
    return f"""\
module {name}
    layer: APPLICATION
    version: 0.1.0
    intent: "Fixture module for project-aware constructor edges."
    exports: [{exports}]
    requires: none
    uses: {uses}

    soft_requires: none
    runtime_only_requires: none
    deferred_requires: none
    exports_helpers: none
"""


def _cell(name: str, kind: str) -> str:
    base = "(Exception)" if kind == "EXCEPTION" else ""
    return f"""
cell {name} :: APPLICATION
    kind: {kind}
    visibility: PUBLIC
    intent: "Fixture cell {name} that a nerve body constructs."
    schema: "one field"
    invariants: none
    covered_by: none
    ---
    class {name}{base}:
        size: int = 4
"""


def _nerve(name: str, result: str, kind: str = "SERVICE") -> str:
    return f"""
nerve {name} :: APPLICATION
    kind: {kind}
    visibility: PUBLIC
    intent: "Fixture nerve {name} for the constructor edge tests."
    expects: none
    guarantees: "answers with a fixture value"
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
    ---
    def {name}() -> object:
        return {result}
"""


CELLS = {"Shape": "MODEL", "Shade": "ENUM", "Broken": "EXCEPTION", "Settings": "CONFIG"}
ALL_CELLS = "".join(_cell(name, kind) for name, kind in CELLS.items())
PROVIDERS = {
    "FUNCTION": _module("provider", "Thing") + _nerve("Thing", "4", "FUNCTION"),
    "MODEL": _module("provider", "Thing") + _cell("Thing", "MODEL"),
}
CONSUMER = _module("consumer", "assemble", "[provider.Thing as Item]") + _nerve(
    "assemble", "Item()"
)


def _edge(target: str) -> dict[str, str]:
    return {
        "origin": "constructor_call",
        "relation": "TYPE_USES",
        "source": "consumer::assemble",
        "target": target,
    }


EXPECTED = {"FUNCTION": [], "MODEL": [_edge("provider::Thing")]}


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "constructor-edges"\nversion = "0.1.0"\n'
        '[tool.s0ma]\nbuild_dir = "build"\n',
        encoding="utf-8",
    )
    (tmp_path / "src").mkdir()
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _write(project: Path, name: str, source: str) -> None:
    (project / "src" / f"{name}.s0ma").write_text(source, encoding="utf-8")


def _build_type_uses(project: Path) -> list[dict[str, str]]:
    """Build the project and return the consumer's derived TYPE_USES edges."""
    assert S0maCLI().run(["build", "src", "--output-dir", "build"]) == EXIT_SUCCESS
    ir = json.loads((project / "build" / "consumer.s0ma.json").read_text(encoding="utf-8"))
    edges = [edge for edge in ir["edges"]["derived"] if edge["relation"] == "TYPE_USES"]
    return sorted(edges, key=lambda edge: edge["target"])


@pytest.mark.parametrize("imported", [False, True], ids=["local", "imported"])
def test_every_constructable_kind_derives_an_edge(project: Path, imported: bool) -> None:
    if imported:
        _write(project, "provider", _module("provider", ", ".join(CELLS)) + ALL_CELLS)
        uses = ", ".join(f"provider.{name} as My{name}" for name in CELLS)
        calls = ", ".join(f"My{name}()" for name in CELLS)
        source = _module("consumer", "assemble", f"[{uses}]")
    else:
        calls = ", ".join(f"{name}()" for name in CELLS)
        source = _module("consumer", ", ".join([*CELLS, "assemble"])) + ALL_CELLS
    _write(project, "consumer", source + _nerve("assemble", f"({calls})"))

    owner = "provider" if imported else "consumer"
    assert S0maCLI().run(["check", "src"]) == EXIT_SUCCESS
    assert _build_type_uses(project) == [_edge(f"{owner}::{name}") for name in sorted(CELLS)]


@pytest.mark.parametrize("kind", ["FUNCTION", "MODEL"])
def test_fresh_check_and_build_of_an_aliased_import(project: Path, kind: str) -> None:
    _write(project, "provider", PROVIDERS[kind])
    _write(project, "consumer", CONSUMER)
    assert S0maCLI().run(["check", "src"]) == EXIT_SUCCESS
    assert _build_type_uses(project) == EXPECTED[kind]


def test_provider_kind_flip_refreshes_the_unchanged_consumer(project: Path) -> None:
    _write(project, "consumer", CONSUMER)
    for kind in ("FUNCTION", "MODEL", "FUNCTION"):
        _write(project, "provider", PROVIDERS[kind])
        assert _build_type_uses(project) == EXPECTED[kind]
        # A second build with nothing changed answers the same from the cache.
        assert _build_type_uses(project) == EXPECTED[kind]
