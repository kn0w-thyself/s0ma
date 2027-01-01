"""Explicit execution is independent from checking and never counts missing evidence."""

import json
import shutil
import sys

import pytest
from probe import HERE, build, compute_file_hash
from run import bounded, execute
from test_experiment import change, fixture, run


def test_explicit_host_and_isolated_examples(tmp_path, monkeypatch):
    root = fixture(tmp_path)
    dest = tmp_path / "built application"
    build(root, dest)
    digest = compute_file_hash((dest / "build.s0ma.json").read_bytes())
    selected = shutil.which("node")
    assert selected
    for flag in ("S0MA_VERIFY_CONTRACTS", "S0MA_DISPATCH_GANGLIA"):
        monkeypatch.setenv(flag, "1")
    monkeypatch.setenv("NODE_OPTIONS", "--require=never-load-user-code")
    report = execute("verify-host", dest, selected, expected=digest)
    assert report["build"] == digest
    assert len(report["modules"]) == len(report["registrations"]) == 4
    assert report["host"]["executable"].startswith("sha256:")
    assert report["stdout"] == ""
    verified = json.loads(
        run(sys.executable, HERE / "run.py", "test", dest, "--node", selected)
    )
    assert len(verified["tests"]) == 3
    assert verified["build"] == report["build"]
    example = execute("example", dest, selected, example="app_map::place_order")
    assert example["stdout"].strip() == "750"
    assert example["build"] == digest
    with pytest.raises(ValueError, match="Unknown example"):
        execute("example", dest, selected, example="app_map::missing")
    with pytest.raises(ValueError, match="digest"):
        execute("verify-host", dest, selected, expected="sha256:other")
    with pytest.raises(ValueError, match="Cannot find selected"):
        execute("verify-host", dest, tmp_path / "no-such-node")
    for flag in ("S0MA_VERIFY_CONTRACTS", "S0MA_DISPATCH_GANGLIA"):
        monkeypatch.setenv(flag, "0")
        with pytest.raises(ValueError, match="requires contract checks"):
            execute("verify-host", dest, selected)
        monkeypatch.setenv(flag, "1")


def test_failing_and_missing_tests_never_report_success(tmp_path):
    root = fixture(tmp_path)
    change(root / "tests/catalog_domain_tests.s0ma", "!== 750", "!== 751")
    dest = tmp_path / "bad"
    build(root, dest)
    assert "tests" not in execute("verify-host", dest, "node")
    with pytest.raises(ValueError, match="price mismatch"):
        execute("test", dest, "node")
    other = tmp_path / "no-tests"
    build(fixture(tmp_path, "refund"), other)
    with pytest.raises(ValueError, match="No tests registered"):
        execute("test", other, "node")


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_unbounded_child_output_is_refused(tmp_path, stream):
    with pytest.raises(ValueError, match="64 KiB"):
        bounded(
            ["node", "-e", f'process.{stream}.write("x".repeat(70000))'], tmp_path, 5
        )


def test_hung_child_is_stopped(tmp_path):
    with pytest.raises(ValueError, match="timed out"):
        bounded(["node", "-e", "setInterval(() => {}, 1000)"], tmp_path, 0.3)
