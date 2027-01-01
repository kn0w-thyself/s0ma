"""Black-box checks of the installed s0ma command. No compiler module is imported."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
CLI = Path(sys.executable).with_name("s0ma.exe" if os.name == "nt" else "s0ma")
CATALOG = "src/catalog_domain.s0ma"
RETURN = "return product.unit_price_cents * quantity;"
JSON = ("--format", "json")
NODE = ("--node", "node")


def s0ma(cwd, *args, fails=False, **env):
    result = subprocess.run(
        [CLI, *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, **env},
        timeout=60,
    )
    output = result.stdout + result.stderr
    assert (result.returncode != 0) == fails, output
    assert "Traceback" not in output, output
    return output if fails else result.stdout


def tree(root):
    return {
        p.relative_to(root).as_posix(): p.read_bytes() if p.is_file() else None
        for p in root.rglob("*")
    }


def change(path, before, after):
    text = path.read_text(encoding="utf-8")
    assert text.count(before) == 1
    path.write_bytes(text.replace(before, after).encode())


def digest(root):
    return hashlib.sha256((root / "build/build.s0ma.json").read_bytes()).hexdigest()


def report(root, *args):
    data = json.loads(s0ma(root, *args))
    assert data["build"].removeprefix("sha256:") == digest(root)
    return data


def freshness(root):
    data = json.loads(s0ma(root, "graph", ".", *JSON, "--detail", "full"))
    assert len(data["modules"]) == 7
    return data["freshness"]


def create(cwd, root, **options):
    args = ("--language", "typescript", "--template", "service")
    return s0ma(cwd, "new", "project", root, *args, **options)


@pytest.fixture
def shop(tmp_path):
    root = tmp_path / "my shop"
    create(tmp_path, root)
    return root


@pytest.fixture
def built(shop):
    s0ma(shop.parent, "--project-root", shop, "build")
    return shop


def test_new_creates_exactly_the_fixture(tmp_path, shop):
    expected = tree(HERE / "fixtures/shop")
    assert tree(shop) == expected
    assert "build" not in expected
    # A second attempt must not replace the user's project.
    change(shop / CATALOG, "Compute the line price", "Calculate the line price")
    edited = tree(shop)
    create(tmp_path, shop, fails=True)
    assert tree(shop) == edited


@pytest.mark.parametrize("folder", [".", "src", "tests"])
def test_check_covers_the_project_without_writing(shop, folder):
    before = tree(shop)
    s0ma(shop / folder, "check")
    assert tree(shop) == before
    # Errors in either root are found regardless of the starting directory.
    for path, old, new in (
        (CATALOG, RETURN, 'return "wrong";'),
        ("tests/catalog_domain_tests.s0ma", "!== 750", "!== missing_name"),
    ):
        original = (shop / path).read_bytes()
        change(shop / path, old, new)
        broken = tree(shop)
        assert Path(path).name in s0ma(shop / folder, "check", fails=True)
        assert tree(shop) == broken
        (shop / path).write_bytes(original)


def test_build_and_safe_rebuild(tmp_path, shop):
    sources = tree(shop)
    args = ("--project-root", shop, "build")
    s0ma(tmp_path, *args)
    assert {p.name for p in tmp_path.iterdir()} == {shop.name}
    after = tree(shop)
    # Only the published build is new, with no staging directory left behind.
    added = after.keys() - sources.keys()
    assert {name.split("/")[0] for name in added} == {"build"}
    assert {name: after[name] for name in sources} == sources
    assert freshness(shop)["status"] == "fresh"
    first = digest(shop)
    s0ma(tmp_path, *args)
    assert digest(shop) == first
    change(shop / CATALOG, "Compute the line price", "Calculate the line price")
    facts = freshness(shop)
    assert (facts["status"], facts["stale_modules"]) == ("stale", ["catalog_domain"])
    s0ma(tmp_path, *args)
    assert digest(shop) != first
    assert freshness(shop)["status"] == "fresh"
    assert {p.name for p in shop.iterdir()} == {
        name for name in after if "/" not in name
    }


def test_reports_identify_the_build(built):
    before = tree(built)
    host = report(built, "verify-host", *NODE, *JSON)
    assert len(host["modules"]) == len(host["registrations"]) == 4
    assert host["host"]["executable"].startswith("sha256:")
    assert host["stdout"] == ""
    assert "tests" not in host
    assert len(report(built, "test", *NODE)["tests"]) == 3
    example = report(built, "examples", "run", "src", "place_order", *NODE, *JSON)
    assert example["stdout"].strip() == "750"
    assert tree(built) == before


def test_edited_output_is_never_overwritten(built):
    with (built / "build/catalog_domain.mjs").open("a", encoding="utf-8") as out:
        out.write("// edited by hand")
    change(built / CATALOG, "Compute the line price", "Calculate the line price")
    before = tree(built)
    s0ma(built.parent, "--project-root", built, "build", fails=True)
    assert tree(built) == before
    s0ma(built, "verify-host", *NODE, *JSON, fails=True)


def test_invalid_source_keeps_the_verified_build(built):
    report(built, "verify-host", *NODE, *JSON)
    change(built / CATALOG, RETURN, 'return "wrong";')
    before = tree(built)
    error = s0ma(built.parent, "--project-root", built, "build", fails=True)
    assert "catalog_domain.s0ma" in error and "2322" in error
    assert tree(built) == before
    facts = freshness(built)
    assert (facts["status"], facts["stale_modules"]) == ("stale", ["catalog_domain"])
    change(built / CATALOG, 'return "wrong";', RETURN)
    assert freshness(built)["status"] == "fresh"


def test_missing_host_never_falls_back_to_python(shop):
    before = tree(shop)
    for command in ("check", "build"):
        error = s0ma(shop, "--project-root", shop, command, fails=True, PATH="")
        assert "node" in error.lower()
        # Neither Python output nor a partial build may appear.
        assert tree(shop) == before


def test_tests_only_run_with_an_explicit_host(shop):
    change(shop / "tests/catalog_domain_tests.s0ma", "!== 750", "!== 751")
    s0ma(shop, "--project-root", shop, "build")
    before = tree(shop)
    refused = s0ma(shop, "test", fails=True)
    assert "--node" in refused
    assert "price mismatch" not in refused
    # The same failing test is reached once a host has been selected.
    assert "price mismatch" in s0ma(shop, "test", *NODE, fails=True)
    assert tree(shop) == before


def test_refuse_unsupported_or_mixed_requests(shop, tmp_path):
    other = tmp_path / "other"
    create(tmp_path, other)
    before = tree(tmp_path)
    for args in (
        ("check", "src", other / "src"),
        ("--project-root", other, "build", shop),
        ("build", "--output-dir", "out"),
        ("build", "--mode", "release"),
        ("build", "--force"),
        ("build", "--clean"),
        ("test", *NODE, "--", "pytest-flag"),
        ("verify-host", "--python", "python"),
        ("score", "."),
        ("examples", "run", "src", "place_order"),
        ("check", "src/missing.s0ma"),
    ):
        s0ma(shop, *args, fails=True)
    assert tree(tmp_path) == before


def test_graph_needs_neither_node_nor_authoring_tools(built):
    for target in (".", "build"):
        graph = json.loads(
            s0ma(
                built,
                "graph",
                target,
                "--detail",
                "full",
                *JSON,
                PATH="",
                S0MA_TYPESCRIPT_HOME="missing",
            )
        )
        assert graph["freshness"]["status"] == "fresh"
    assert "S0MA_TYPESCRIPT_HOME" in s0ma(
        built, "check", fails=True, S0MA_TYPESCRIPT_HOME="relative"
    )
    s0ma(built, "build", "--no-cache")
    assert json.loads(s0ma(built, "doctor", *JSON))["language"] == "typescript"


def test_stale_or_wrongly_pinned_hosts_never_count_as_verification(built):
    pin = "sha256:" + digest(built)
    report(built, "verify-host", *NODE, "--expected-build", pin, *JSON)
    for args in (
        ("test",),
        ("examples", "run", "src", "place_order"),
        ("verify-host",),
    ):
        error = s0ma(built, *args, *NODE, "--expected-build", pin + "0", fails=True)
        assert "digest" in error
        s0ma(built, *args, *NODE, fails=True, S0MA_VERIFY_CONTRACTS="0")
    change(built / CATALOG, "Compute the line price", "Calculate the line price")
    assert "stale" in s0ma(built, "test", *NODE, fails=True).lower()


def test_python_rejects_node_options(tmp_path):
    before = tree(tmp_path)
    assert "TypeScript" in s0ma(tmp_path, "test", *NODE, fails=True)
    assert tree(tmp_path) == before
