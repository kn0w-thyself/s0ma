"""Source maps remain useful after the compiler discards its virtual program."""

import json
import pytest
from test_installed import RETURN, s0ma


@pytest.fixture(scope="module")
def shop(tmp_path_factory):
    cwd = tmp_path_factory.mktemp("sourcemaps")
    root = cwd / "shop"
    s0ma(
        cwd, "new", "project", root, "--language", "typescript", "--template", "service"
    )
    s0ma(cwd, "--project-root", root, "build")
    return root


@pytest.fixture(scope="module")
def modules(shop):
    """Emitted code and embedded source of every module that has a map."""
    found = {}
    for path in (shop / "build").rglob("*.mjs.map"):
        data = json.loads(path.read_text(encoding="utf-8"))
        contents = data.get("sourcesContent")
        assert contents, f"{path.name}: no sourcesContent"
        assert len(contents) == len(data["sources"]), path.name
        assert all(contents), f"{path.name}: missing source text"
        code = path.with_suffix("").read_text(encoding="utf-8")
        found[path.with_suffix("")] = code, "\n".join(contents)
    return found


def test_every_referenced_map_embeds_its_sources(shop, modules):
    referenced = {
        path
        for path in (shop / "build").rglob("*.mjs")
        if "sourceMappingURL=" in path.read_text(encoding="utf-8")
    }
    assert referenced
    assert modules.keys() == referenced


def test_embedded_sources_contain_the_authored_bodies(shop, modules):
    assert RETURN in modules[shop / "build/catalog_domain.mjs"][1]
    examples = [
        source for path, (_, source) in modules.items() if "__s0ma" not in source
    ]
    assert any("console.log(" in source for source in examples)
