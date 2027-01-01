"""Black-box checks of strict mode through the installed s0ma command."""

import json
import re
import shutil

import pytest
from test_installed import HERE, change, create, digest, freshness, s0ma, tree

CATALOG = "src/catalog_domain.s0ma"


def strict(tmp_path, name):
    root = tmp_path / name
    shutil.copytree(
        HERE / "fixtures" / name, root, ignore=shutil.ignore_patterns("build")
    )
    package = root / "package.json"
    data = json.loads(package.read_text(encoding="utf-8"))
    data["s0ma"]["mode"] = "strict"
    package.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return root


def build(root, *args, **options):
    return s0ma(root.parent, "--project-root", root, "build", *args, **options)


def verify(root):
    data = json.loads(s0ma(root, "verify-host", "--node", "node", "--format", "json"))
    assert data["build"].removeprefix("sha256:") == digest(root)


@pytest.mark.parametrize("name", ["shop", "refund"])
def test_strict_project_checks_builds_and_verifies(tmp_path, name):
    root = strict(tmp_path, name)
    sources = tree(root)
    s0ma(root, "check")
    assert tree(root) == sources
    build(root)
    built = tree(root)
    assert {path.split("/")[0] for path in built.keys() - sources.keys()} == {"build"}
    assert {path: built[path] for path in sources} == sources
    verify(root)
    assert tree(root) == built


def test_new_project_can_start_strict(tmp_path):
    dev, root = tmp_path / "dev", tmp_path / "strict"
    create(tmp_path, dev)
    args = ("--language", "typescript", "--template", "service", "--mode", "strict")
    s0ma(tmp_path, "new", "project", root, *args)
    expected, actual = tree(dev), tree(root)
    package = json.loads(expected.pop("package.json"))
    package["s0ma"]["mode"] = "strict"
    assert json.loads(actual.pop("package.json")) == package
    assert actual == expected
    s0ma(root, "check")
    build(root)
    verify(root)


@pytest.mark.parametrize("prebuilt", [False, True])
def test_false_guide_assertion_fails_without_writing(tmp_path, prebuilt):
    root = strict(tmp_path, "shop")
    if prebuilt:
        build(root)
    change(
        root / "src/app_map.s0ma",
        "nerve::submit_order.visibility == PUBLIC",
        "nerve::submit_order.visibility == INTERNAL",
    )
    before = tree(tmp_path)
    assert "app_map" in s0ma(root, "check", fails=True)
    assert tree(tmp_path) == before
    assert "app_map" in build(root, fails=True)
    assert tree(tmp_path) == before


def test_incompatible_imported_type_keeps_the_previous_build(tmp_path):
    root = strict(tmp_path, "shop")
    build(root)
    original = tree(root)
    # Valid inside the catalog, so only modules importing Product can fail.
    change(root / CATALOG, "readonly sku: string;", "readonly sku: number;")
    before = tree(root)
    for args in ((), ("--no-cache",)):
        error = build(root, *args, fails=True)
        assert set(re.findall(r"\w+\.s0ma\b", error)) - {"catalog_domain.s0ma"}
        assert tree(root) == before
    assert freshness(root)["status"] == "stale"
    # A failed build must not poison the next successful one.
    (root / CATALOG).write_bytes(original[CATALOG])
    build(root)
    assert tree(root) == original
    assert freshness(root)["status"] == "fresh"


def test_first_warm_and_uncached_builds_are_identical(tmp_path):
    root = strict(tmp_path, "shop")
    output = root / "build"
    build(root)
    first = tree(output)
    for args in ((), ("--no-cache",)):
        build(root, *args)
        assert tree(output) == first
        # Publishing from nothing must match replacing an existing build.
        shutil.rmtree(output)
        build(root, *args)
        assert tree(output) == first
    # Reused work must reflect an edit exactly as an uncached build does.
    change(root / CATALOG, "Compute the line price", "Calculate the line price")
    build(root)
    warm = tree(output)
    assert warm != first
    build(root, "--no-cache")
    assert tree(output) == warm


def test_pending_fields_change_severity_and_stale_the_configured_build(tmp_path):
    root = tmp_path / "shop"
    create(tmp_path, root)
    change(
        root / CATALOG, "    requires: none", '    requires: pending("review imports")'
    )
    build(root)
    assert "SEMANTIC_PENDING_DEBT" in s0ma(
        root, "check", "--mode", "strict", fails=True
    )
    assert "SEMANTIC_PENDING_DEBT" in build(root, "--mode", "strict", fails=True)
    assert freshness(root)["status"] == "fresh"
    package = root / "package.json"
    data = json.loads(package.read_bytes())
    data["s0ma"]["mode"] = "strict"
    package.write_bytes(json.dumps(data).encode())
    assert freshness(root)["status"] == "stale"
    assert "SEMANTIC_PENDING_DEBT" in build(root, fails=True)


def test_file_embeds_fail_before_the_parser_can_read_paths(tmp_path):
    root = strict(tmp_path, "shop")
    with (root / CATALOG).open("a", encoding="utf-8") as f:
        f.write("""
cell LABEL :: DOMAIN
    kind: CONSTANT
    visibility: INTERNAL
    intent: "Embed a label."
    schema: "string"
    invariants: none
    covered_by: none
    content: @file("does-not-exist")
""")
    assert "unsupported TypeScript file embed" in s0ma(root, "check", fails=True)
