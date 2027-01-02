"""Run an explicit host operation against a trusted, immutable TypeScript build."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from contextlib import suppress
from pathlib import Path
from threading import Thread
from time import monotonic
from typing import IO, Any

from s0ma_dsl.typescript.toolchain import actions_path, node_env

LIMIT = 64 * 1024
DRAIN_SECONDS = 2.0

_SCHEMA = "s0ma-node-execution@1-experiment"
_EVIDENCE = {"schema", "operation", "build", "host", "dispatch", "verification"}
_FIELDS = {
    "example": {"example"},
    "test": {"tests"},
    "verify-host": {"modules", "registrations"},
}
_HOST = {"runtime", "version", "platform", "arch", "executable"}
_MALFORMED = "Malformed Node execution record"
_MISMATCH = "Execution record does not match this operation and build"


def _digest(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _stop(child: subprocess.Popen[bytes]) -> None:
    """Kill the child and, on POSIX, descendants still in its process group."""
    if sys.platform != "win32":
        with suppress(OSError):
            os.killpg(child.pid, signal.SIGKILL)
    child.kill()


def bounded(command: list[str], cwd: str | Path, timeout: float) -> tuple[str, str]:
    """Limit each pipe while the child runs, including on non-zero exit."""
    child = subprocess.Popen(
        command,
        cwd=cwd,
        env=node_env(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
        start_new_session=True,
    )
    assert child.stdout is not None and child.stderr is not None
    output, errors = bytearray(), bytearray()

    # Each reader owns its pipe: closing it elsewhere could block on a pending read.
    def collect(pipe: IO[bytes], data: bytearray) -> None:
        with pipe:
            while chunk := pipe.read(8192):
                data.extend(chunk)
                if len(data) > LIMIT:
                    _stop(child)
                    return

    readers = [
        Thread(target=collect, args=(child.stdout, output), daemon=True),
        Thread(target=collect, args=(child.stderr, errors), daemon=True),
    ]
    held = False
    try:
        for reader in readers:
            reader.start()
        child.wait(timeout=timeout)
        # A descendant that inherited a pipe can keep it open after the child exits.
        deadline = monotonic() + DRAIN_SECONDS
        for reader in readers:
            reader.join(max(0.0, deadline - monotonic()))
        held = any(reader.is_alive() for reader in readers)
    except subprocess.TimeoutExpired as err:
        raise ValueError(f"Node timed out after {timeout} seconds") from err
    finally:
        if held or child.returncode is None:
            _stop(child)
            child.wait()
            for reader in readers:
                if reader.is_alive():
                    reader.join(DRAIN_SECONDS)
    if max(len(output), len(errors)) > LIMIT:
        raise ValueError("Node output exceeded 64 KiB")
    if child.returncode:
        detail = (errors or output).decode("utf-8", errors="replace")
        raise ValueError(f"Node exited with {child.returncode}\n{detail}")
    if held:
        raise ValueError("Node exited but another process kept its output open")
    return output.decode("utf-8", errors="replace"), errors.decode("utf-8", errors="replace")


def _unique_names(value: object) -> bool:
    return (
        isinstance(value, list)
        and all(isinstance(item, str) and item for item in value)
        and len(set(value)) == len(value)
    )


def _valid_host(host: object) -> bool:
    return (
        isinstance(host, dict)
        and set(host) == _HOST
        and all(isinstance(value, str) and value for value in host.values())
        and host["runtime"] == "node"
        and re.fullmatch(r"v\d+\.\d+\.\d+\S*", host["version"]) is not None
        and re.fullmatch(r"sha256:[0-9a-f]{64}", host["executable"]) is not None
    )


def _read_receipt(path: Path) -> object:
    data = b""
    if path.is_file() and not path.is_symlink():
        with path.open("rb") as stream:
            data = stream.read(LIMIT + 1)
    if not data or len(data) > LIMIT:
        raise ValueError("Missing or oversized Node execution record")
    try:
        result: object = json.loads(data)
    except (ValueError, RecursionError) as err:
        raise ValueError(_MALFORMED) from err
    return result


def _check_receipt(result: object, operation: str, build: str, example: str) -> dict[str, Any]:
    """Accept only a complete record of the requested operation."""
    if not isinstance(result, dict):
        raise ValueError(_MALFORMED)
    if (
        result.get("schema") != _SCHEMA
        or result.get("operation") != operation
        or result.get("build") != build
    ):
        raise ValueError(_MISMATCH)
    if (
        set(result) != _EVIDENCE | _FIELDS[operation]
        or not _valid_host(result["host"])
        or not isinstance(result["dispatch"], bool)
        or not isinstance(result["verification"], bool)
    ):
        raise ValueError(_MALFORMED)
    if operation == "example":
        if result["example"] != example:
            raise ValueError(_MISMATCH)
    elif operation == "test":
        if not _unique_names(result["tests"]):
            raise ValueError(_MALFORMED)
        if not result["tests"]:
            raise ValueError("No tests registered in this build")
    else:
        if not result["dispatch"] or not result["verification"]:
            raise ValueError("Host verification requires contract checks and ganglion dispatch")
        modules, registrations = result["modules"], result["registrations"]
        if (
            not modules
            or not _unique_names(modules)
            or not _unique_names(registrations)
            or any(item.partition("::")[0] not in modules for item in registrations)
        ):
            raise ValueError(_MALFORMED)
    return result


def execute(
    operation: str,
    build: Path,
    node: str | Path,
    *,
    example: str = "",
    expected: str | None = None,
    timeout: float = 20,
) -> dict[str, Any]:
    """Run one operation and return its checked receipt with the captured output."""
    if operation not in _FIELDS:
        raise ValueError("Unknown execution request")
    executable = shutil.which(os.fspath(node))
    if not executable:
        raise ValueError(f"Cannot find selected Node executable {node!r}")
    build = build.resolve(strict=True)
    manifest = build / "build.s0ma.json"
    if manifest.is_symlink():
        raise ValueError("Refusing linked manifest")
    digest = _digest(manifest)
    if expected is not None and expected != digest:
        raise ValueError("Selected build digest does not match the manifest")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        receipt = Path(scratch).resolve() / "result.json"
        command = [
            str(Path(executable).resolve()),
            str(actions_path()),
            operation,
            build.as_uri() + "/",
            digest,
            str(receipt),
            example,
        ]
        stdout, stderr = bounded(command, scratch, timeout)
        result = _check_receipt(_read_receipt(receipt), operation, digest, example)
        if operation == "verify-host" and result["host"]["executable"] != _digest(Path(command[0])):
            raise ValueError("Verification receipt does not identify the selected Node executable")
        if manifest.is_symlink() or _digest(manifest) != digest:
            raise ValueError(_MISMATCH)
        return {**result, "stdout": stdout, "stderr": stderr}
