"""Integration checks of the MCP authoring tools on an installed TypeScript project."""

import pytest
import test_installed as cli
from s0ma_mcp import tools

# Pytest collects these shared fixtures from the module namespace.
shop = cli.shop
built = cli.built

WRONG_PIN = "sha256:" + "0" * 64


def pin(root):
    return "sha256:" + cli.digest(root)


def accepted(response):
    assert response["ok"] is True, response
    assert response["language"] == "typescript"
    assert isinstance(response["result"], dict)
    return response["result"]


def refused(response):
    assert response["ok"] is False, response
    assert "Traceback" not in str(response)


def verify(root, **options):
    return tools.verify_host_tool(str(root), **options)


def example(root, **options):
    return tools.run_example_tool(str(root), example_name="place_order", **options)


def test_status_and_check_never_write(shop):
    before = cli.tree(shop)
    accepted(tools.project_status_tool(str(shop)))
    accepted(tools.check_tool(project_root=str(shop)))
    assert cli.tree(shop) == before
    cli.change(shop / cli.CATALOG, cli.RETURN, 'return "wrong";')
    broken = cli.tree(shop)
    refused(tools.check_tool(project_root=str(shop)))
    assert cli.tree(shop) == broken


def test_build_verify_and_run_example(shop):
    import json

    config = shop / "package.json"
    settings = json.loads(config.read_text())
    settings["s0ma"]["mode"] = "strict"
    config.write_text(json.dumps(settings))
    sources = cli.tree(shop)
    response = tools.build_project_tool(str(shop))
    assert accepted(response)["mode"] == "strict"
    assert response["build"] == pin(shop)
    after = cli.tree(shop)
    assert {name: after[name] for name in sources} == sources
    assert {name.split("/")[0] for name in after.keys() - sources.keys()} == {"build"}
    assert cli.freshness(shop)["status"] == "fresh"

    options = {"node": "node", "expected_build": pin(shop)}
    host = accepted(verify(shop, **options))
    run = accepted(example(shop, **options))
    for result in (host, run):
        assert result["build"].removeprefix("sha256:") == cli.digest(shop)
    assert run["stdout"].strip() == "750"
    assert cli.tree(shop) == after


@pytest.mark.parametrize("call", [verify, example])
@pytest.mark.parametrize("node", [None, "missing-node-executable"])
def test_absent_node_is_refused(built, call, node):
    before = cli.tree(built)
    refused(call(built, node=node, expected_build=pin(built)))
    assert cli.tree(built) == before


@pytest.mark.parametrize("call", [verify, example])
def test_digest_mismatch_is_refused(built, call):
    before = cli.tree(built)
    for expected in (WRONG_PIN, pin(built) + "0"):
        refused(call(built, node="node", expected_build=expected))
    assert cli.tree(built) == before


def test_unsupported_build_mode_is_refused(shop):
    before = cli.tree(shop)
    refused(tools.build_project_tool(str(shop), mode="unsupported"))
    assert cli.tree(shop) == before


@pytest.mark.parametrize("call", [verify, example])
def test_node_options_outside_a_typescript_project_are_refused(tmp_path, call):
    refused(call(tmp_path, node="node", expected_build=WRONG_PIN))
    assert cli.tree(tmp_path) == {}


def test_nested_build_is_refused(built):
    """NFR-6: published output is never treated as a project to build."""
    before = cli.tree(built)
    refused(tools.build_project_tool(str(built / "build"), mode="strict"))
    assert cli.tree(built) == before
