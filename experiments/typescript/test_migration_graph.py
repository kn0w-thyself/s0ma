"""Offline checks of the dependency selection behind incremental migration."""

from itertools import permutations

import pytest
from s0ma_dsl.typescript.migration_graph import select


def module(stem, *needs, name=None, helper=None, blockers=()):
    """Describe src/STEM.ts. Each need is "provider" or "provider:symbol"."""
    imports = []
    for need in needs:
        provider, _, symbol = need.partition(":")
        symbol = symbol or provider
        imports.append(
            {"from": f"./{provider}.js", "symbol": symbol, "alias": symbol, "typeOnly": False}
        )
    declarations = [{"kind": "FUNCTION", "name": name or stem, "exported": True}]
    if helper:
        declarations.append({"kind": "HELPER", "name": helper, "exported": False})
    return {
        "path": f"src/{stem}.ts", "imports": imports,
        "declarations": declarations, "blockers": list(blockers),
    }


def kept(*files):
    """Return the selected stems after checking that every file is accounted for once."""
    paths = [item["path"] for item in files]
    selected, rejected = select(list(files))
    chosen = [item["path"] for item in selected]
    assert sorted([*chosen, *rejected]) == sorted(paths)
    for reasons in rejected.values():
        assert reasons and all(isinstance(reason, str) and reason for reason in reasons)
    return {path.removeprefix("src/").removesuffix(".ts") for path in chosen}


def test_empty_input():
    assert kept() == set()


def test_failures_propagate_in_any_input_order():
    specs = [
        ("top", "middle"), ("middle", "bad"), ("bad",), ("leaf",), ("user", "leaf"),
    ]
    for order in permutations(specs):
        files = [
            module(*spec, blockers=["unsupported"] if spec[0] == "bad" else ())
            for spec in order
        ]
        assert kept(*files) == {"leaf", "user"}


@pytest.mark.parametrize("step", [1, -1])
@pytest.mark.parametrize("fails", [False, True])
def test_long_chain(step, fails):
    size = 2500
    files = [module(f"n{i}", f"n{i + 1}") for i in range(size - 1)]
    files.append(module(f"n{size - 1}", blockers=["unsupported"] if fails else ()))
    expected = set() if fails else {f"n{i}" for i in range(size)}
    assert kept(*files[::step]) == expected


def test_cycles_are_handled_as_a_whole():
    clean = [module("a", "b"), module("b", "c"), module("c", "a"), module("free")]
    assert kept(*clean) in ({"free"}, {"a", "b", "c", "free"})
    failed = [module("a", "b"), module("b", "c"), module("c", "a", "bad")]
    assert kept(*failed, module("bad", blockers=["unsupported"]), module("free")) == {"free"}


def test_fanout_in_both_directions():
    leaves = [f"n{i}" for i in range(200)]
    users = [module(stem, "hub") for stem in leaves]
    assert kept(module("hub"), *users) == {"hub", *leaves}
    assert kept(module("hub", blockers=["unsupported"]), *users) == set()
    # One failed provider removes its consumer, but not the other providers.
    providers = [module(stem) for stem in leaves]
    bad = module("bad", blockers=["unsupported"])
    assert kept(module("hub", *leaves, "bad"), *providers, bad) == set(leaves)


@pytest.mark.parametrize("need", ["absent", "lib:missing", "lib:private"])
def test_missing_exports_reject_consumers_only(need):
    files = [module("top", "user"), module("user", need), module("lib", helper="private")]
    assert kept(*files) == {"lib"}


def test_duplicate_components_and_their_consumers_are_rejected():
    first, second = module("first", name="same"), module("second", name="same")
    user = module("user", "first:same")
    for files in permutations([first, second, user, module("free")]):
        assert kept(*files) == {"free"}


def test_rejected_modules_do_not_reserve_component_names():
    bad = module("bad", name="same", blockers=["unsupported"])
    stale = module("stale", "bad:same", name="other")
    files = [bad, stale, module("good", name="same"), module("fine", name="other")]
    for order in permutations(files):
        assert kept(*order) == {"good", "fine"}


def test_private_helpers_may_share_a_name():
    assert kept(module("a", helper="clean"), module("b", helper="clean")) == {"a", "b"}
