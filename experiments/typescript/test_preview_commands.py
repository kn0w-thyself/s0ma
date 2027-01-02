"""Black-box checks of static verify, score and strict gates through s0ma."""

import hashlib
import json
import shutil

import pytest
from test_installed import CATALOG, JSON, NODE, change, create, digest, s0ma, tree

GATE = ("--gate-mode", "strict")
SCORE_GATE = ("score", ".", *GATE)
STATIC = (("verify", "."), ("score", "."), SCORE_GATE)
RETURN = "return product.unit_price_cents * quantity;"
SENTINEL = "APP_EXECUTED"


def pin(root):
    return "sha256:" + digest(root)


def host_gate(root, expected, **options):
    args = (*GATE, *NODE, "--expected-build", expected, *JSON)
    return s0ma(root, "verify-host", *args, **options)


def accept(root):
    before = tree(root)
    for args in STATIC:
        data = json.loads(s0ma(root, *args, *JSON))
        assert data["build"] == pin(root)
        assert (data["language"], data["runtime"]) == ("typescript", "node")
    assert tree(root) == before


def refuse(root):
    before = tree(root)
    for args in STATIC:
        s0ma(root, *args, *JSON, fails=True)
    assert tree(root) == before


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "strict shop"
    args = ("--language", "typescript", "--template", "service", *("--mode", "strict"))
    s0ma(tmp_path, "new", "project", root, *args)
    return root


@pytest.fixture
def built(project):
    s0ma(project, "build")
    return project


@pytest.fixture
def dev(tmp_path):
    root = tmp_path / "dev shop"
    create(tmp_path, root)
    s0ma(root, "build")
    return root


def test_strict_host_gate_reports_the_pinned_build(built):
    before = tree(built)
    accept(built)
    assert json.loads(host_gate(built, pin(built)))["build"] == pin(built)
    assert "--expected-build" in s0ma(built, "verify-host", *GATE, *NODE, fails=True)
    assert tree(built) == before


def test_static_commands_never_execute_the_application(project):
    sentinel = f'if (quantity > 0) throw new RangeError("{SENTINEL}"); '
    change(project / CATALOG, RETURN, sentinel + RETURN)
    s0ma(project, "check")
    s0ma(project, "build")
    accept(project)
    # The sentinel is live: running the application does reach it.
    assert SENTINEL in s0ma(project, "test", *NODE, fails=True)


def test_changed_source_is_refused_until_restored(built):
    original = (built / CATALOG).read_bytes()
    change(built / CATALOG, "Compute the line price", "Calculate the line price")
    refuse(built)
    host_gate(built, pin(built), fails=True)
    (built / CATALOG).write_bytes(original)
    accept(built)


def test_unmanaged_typescript_in_src_is_refused(built):
    rogue = built / "src/rogue.mts"
    rogue.write_text("export const rogue = 1;", encoding="utf-8")
    refuse(built)
    rogue.unlink()
    accept(built)


@pytest.mark.parametrize("forged", [False, True])
def test_altered_output_is_refused_even_with_forged_hashes(built, forged):
    expected = pin(built)
    output = built / "build/catalog_domain.mjs"
    original = output.read_bytes()
    # Same length, so a size check alone cannot explain the refusal.
    altered = original.replace(b"must be at least 1", b"must be at least 2")
    assert altered != original
    output.write_bytes(altered)
    if forged:
        manifest = built / "build/build.s0ma.json"
        text = manifest.read_text(encoding="utf-8")
        before = hashlib.sha256(original).hexdigest()
        assert before in text
        text = text.replace(before, hashlib.sha256(altered).hexdigest())
        manifest.write_bytes(text.encode())
    refuse(built)
    host_gate(built, expected, fails=True)


def test_missing_build_is_refused_without_creating_one(built):
    expected = pin(built)
    shutil.rmtree(built / "build")
    refuse(built)
    host_gate(built, expected, fails=True)
    assert not (built / "build").exists()


def test_strict_gates_refuse_a_dev_build(dev):
    before = tree(dev)
    # The build is valid and correctly pinned; only its mode is wrong.
    s0ma(dev, "verify-host", *NODE, "--expected-build", pin(dev), *JSON)
    s0ma(dev, *SCORE_GATE, *JSON, fails=True)
    host_gate(dev, pin(dev), fails=True)
    assert tree(dev) == before


def test_strict_host_gate_refuses_another_pin(built, dev):
    assert pin(dev) != pin(built)
    before = tree(built)
    for expected in (pin(dev), "sha256:" + "0" * 64):
        assert "digest" in host_gate(built, expected, fails=True)
    assert tree(built) == before
    host_gate(built, pin(built))


@pytest.mark.parametrize("switch", ["S0MA_VERIFY_CONTRACTS", "S0MA_DISPATCH_GANGLIA"])
def test_strict_gates_refuse_disabled_switches(built, switch):
    before = tree(built)
    s0ma(built, *SCORE_GATE, *JSON, fails=True, **{switch: "0"})
    host_gate(built, pin(built), fails=True, **{switch: "0"})
    assert tree(built) == before
    host_gate(built, pin(built))


@pytest.mark.parametrize("command", ["verify", "score"])
def test_static_commands_refuse_unsupported_flags(built, command):
    before = tree(built)
    for flags in (
        NODE,
        ("--force",),
        ("--no-cache",),
        ("--output-dir", "out"),
    ):
        assert flags[0] in s0ma(built, command, ".", *flags, fails=True)
    s0ma(built, command, ".", "--", "pytest-flag", fails=True)
    assert tree(built) == before


@pytest.mark.parametrize("mode", ["release", "migration"])
def test_preview_scoring_goes_through_shared_coverage_checks(project, mode):
    s0ma(project, "build", "--mode", mode)
    report = json.loads(
        s0ma(project, "score", ".", "--gate-mode", mode, "--gate", *JSON)
    )
    assert report["overall"] == 100
    assert report["gate"]["passes"] is True
    assert report["host_verified"] is False
    assert report["public_nerves"] == report["declared_test_evidence"] > 0
    assert json.loads(s0ma(project, "score", *JSON))["gate"]["passes"] is None
    assert "--gate-mode" in s0ma(project, "score", "--gate", fails=True)


def test_release_requires_coverage(project):
    (project / "src/app_map.s0ma").unlink()
    assert "doc" in s0ma(project, "build", "--mode", "release", fails=True).lower()
