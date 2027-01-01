"""Child limits and receipt checks, using this Python interpreter in place of Node."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from time import monotonic
from typing import Any

import pytest

from s0ma_dsl.typescript import execution

# Copies a prepared receipt, if any, to the location requested by execute().
FAKE = """
import pathlib, sys
source = pathlib.Path(__file__).with_name("receipt.json")
if source.exists():
    pathlib.Path(sys.argv[4]).write_bytes(source.read_bytes())
print("ran", sys.argv[1])
"""

FIELDS: dict[str, dict[str, Any]] = {
    "example": {"example": "shop::order"},
    "test": {"tests": ["shop_tests::price"]},
    "verify-host": {"modules": ["shop"], "registrations": ["shop::order"]},
}


@pytest.fixture(autouse=True)
def child_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(execution, "node_env", lambda: dict(os.environ))


@pytest.fixture
def build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    script = tmp_path / "actions.mjs"
    script.write_text(FAKE, encoding="utf-8")
    monkeypatch.setattr(execution, "actions_path", lambda: script)
    root = tmp_path / "built application"
    root.mkdir()
    (root / "build.s0ma.json").write_bytes(b"{}")
    return root


def record(operation: str) -> dict[str, Any]:
    return {
        "schema": "s0ma-node-execution@1-experiment",
        "operation": operation,
        "build": "sha256:" + hashlib.sha256(b"{}").hexdigest(),
        "host": {
            "runtime": "node",
            "version": "v24.1.0",
            "platform": "linux",
            "arch": "x64",
            "executable": "sha256:" + hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest(),
        },
        "dispatch": True,
        "verification": True,
        **FIELDS[operation],
    }


def run(build: Path, operation: str, receipt: bytes) -> dict[str, Any]:
    (build.parent / "receipt.json").write_bytes(receipt)
    example = "shop::order" if operation == "example" else ""
    return execution.execute(operation, build, sys.executable, example=example)


@pytest.mark.parametrize("operation", sorted(FIELDS))
def test_complete_receipt_is_returned_with_output(build: Path, operation: str) -> None:
    expected = record(operation)
    result = run(build, operation, json.dumps(expected).encode())
    assert result.pop("stdout").strip() == f"ran {operation}"
    assert result.pop("stderr") == ""
    assert result == expected


@pytest.mark.parametrize(
    ("operation", "changes", "message"),
    [
        ("test", {"schema": "other"}, "does not match"),
        ("test", {"operation": "example"}, "does not match"),
        ("test", {"build": "sha256:other"}, "does not match"),
        ("test", {"tests": []}, "No tests registered"),
        ("test", {"tests": None}, "Malformed"),
        ("test", {"tests": ["shop::a", "shop::a"]}, "Malformed"),
        ("test", {"dispatch": 1}, "Malformed"),
        ("test", {"extra": True}, "Malformed"),
        ("example", {"example": "shop::other"}, "does not match"),
        ("verify-host", {"host": {"runtime": "node"}}, "Malformed"),
        (
            "verify-host",
            {"host": {**record("verify-host")["host"], "executable": "sha256:bad"}},
            "Malformed",
        ),
        (
            "verify-host",
            {"host": {**record("verify-host")["host"], "executable": "sha256:" + "0" * 64}},
            "selected Node executable",
        ),
        ("verify-host", {"dispatch": False}, "requires contract checks"),
        ("verify-host", {"verification": False}, "requires contract checks"),
        ("verify-host", {"modules": []}, "Malformed"),
        ("verify-host", {"registrations": ["other::order"]}, "Malformed"),
    ],
)
def test_bad_evidence_is_refused(
    build: Path, operation: str, changes: dict[str, Any], message: str
) -> None:
    receipt = json.dumps({**record(operation), **changes}).encode()
    with pytest.raises(ValueError, match=message):
        run(build, operation, receipt)


@pytest.mark.parametrize(
    ("receipt", "message"),
    [
        (b"", "Missing or oversized"),
        (b" " * (execution.LIMIT + 1), "Missing or oversized"),
        (b"{", "Malformed"),
        (b"[]", "Malformed"),
    ],
    ids=["empty", "oversized", "invalid", "not-an-object"],
)
def test_unreadable_receipt_is_refused(build: Path, receipt: bytes, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        run(build, "test", receipt)


def test_missing_receipt_is_refused(build: Path) -> None:
    with pytest.raises(ValueError, match="Missing or oversized"):
        execution.execute("test", build, sys.executable)


def test_bad_requests_are_refused_before_execution(build: Path) -> None:
    with pytest.raises(ValueError, match="Unknown execution request"):
        execution.execute("other", build, sys.executable)
    with pytest.raises(ValueError, match="Cannot find selected"):
        execution.execute("test", build, build / "no-such-node")
    with pytest.raises(ValueError, match="Selected build digest"):
        execution.execute("test", build, sys.executable, expected="sha256:other")


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_output_limit_applies_to_each_stream(tmp_path: Path, stream: str) -> None:
    def command(size: int, then: str = "") -> list[str]:
        code = f"import sys, time; sys.{stream}.write('x' * {size}); sys.{stream}.flush(); {then}"
        return [sys.executable, "-c", code]

    result = execution.bounded(command(execution.LIMIT), tmp_path, 30)
    assert result[stream == "stderr"] == "x" * execution.LIMIT
    assert result[stream != "stderr"] == ""
    with pytest.raises(ValueError, match="64 KiB"):
        execution.bounded(command(execution.LIMIT + 1, "time.sleep(60)"), tmp_path, 30)


def test_failed_child_reports_its_error(tmp_path: Path) -> None:
    command = [sys.executable, "-c", "import sys; sys.stderr.write('broken'); sys.exit(3)"]
    with pytest.raises(ValueError, match="Node exited with 3\nbroken"):
        execution.bounded(command, tmp_path, 30)


def test_hung_child_is_stopped(tmp_path: Path) -> None:
    command = [sys.executable, "-c", "import time; time.sleep(60)"]
    with pytest.raises(ValueError, match="timed out after 0.3 seconds"):
        execution.bounded(command, tmp_path, 0.3)


def test_inherited_pipe_does_not_hang_the_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(execution, "DRAIN_SECONDS", 0.5)
    code = (
        "import subprocess, sys; "
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(40)'], "
        "stdout=sys.stdout, stderr=sys.stderr)"
    )
    started = monotonic()
    with pytest.raises(ValueError, match="kept its output open"):
        execution.bounded([sys.executable, "-c", code], tmp_path, 30)
    assert monotonic() - started < 30
