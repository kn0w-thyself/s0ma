"""Lookup invariants for projected npm trees."""

import pytest
from s0ma_dsl.typescript.workspace_layout import layout


def test_host_and_plugin_both_see_a_dependency_shared_with_the_peer():
    graph = {
        "": {"plugin": "p", "legacy": "d"},
        "p": {"x": "x1", "peer": "q"},
        "q": {"x": "x1"},
        "d": {"x": "x2"},
        "x1": {}, "x2": {},
    }
    paths = layout(graph, {"p": {"peer"}})
    assert paths["q"] == "node_modules/peer"
    assert paths["x1"] == "node_modules/x"
    assert paths["x2"] == "node_modules/legacy/node_modules/x"


def test_two_plugin_installations_keep_separate_peers():
    graph = {
        "": {"left": "a", "right": "b"},
        "a": {"plugin": "p1", "peer": "q1"},
        "b": {"plugin": "p2", "peer": "q2"},
        "p1": {"peer": "q1"}, "p2": {"peer": "q2"},
        "q1": {}, "q2": {},
    }
    peers = {"p1": {"peer"}, "p2": {"peer"}}
    paths = layout(graph, peers)
    for i, side in enumerate(("left", "right"), 1):
        scope = f"node_modules/{side}/node_modules/"
        assert paths[f"p{i}"] == scope + "plugin"
        assert paths[f"q{i}"] == scope + "peer"
    graph["p2"]["peer"] = "q1"
    with pytest.raises(ValueError, match="peer"):
        layout(graph, peers)


def test_no_accidental_optional_dependency_and_no_duplicate_in_cycle():
    graph = {
        "": {"a": "a", "b": "b"},
        "a": {"x": "x1"}, "b": {"x": None}, "x1": {"a": "a"},
    }
    assert layout(graph, {})["x1"] == "node_modules/a/node_modules/x"
    with pytest.raises(ValueError, match="preserve"):
        layout(graph, {"a": {"x"}})
