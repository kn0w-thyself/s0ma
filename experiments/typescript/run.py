"""Run an explicit host operation against a trusted, immutable experimental build."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from threading import Thread

from probe import HERE, compute_file_hash, node_env

LIMIT = 64 * 1024


def bounded(command, cwd, timeout):
    """Limit each pipe while the child runs, including on non-zero exit."""
    with subprocess.Popen(
        command,
        cwd=cwd,
        env=node_env(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as child:
        output, errors = bytearray(), bytearray()

        def collect(pipe, data):
            while chunk := pipe.read1(8192):
                data.extend(chunk)
                if len(data) > LIMIT:
                    child.kill()
                    return

        readers = [
            Thread(target=collect, args=pair, daemon=True)
            for pair in [(child.stdout, output), (child.stderr, errors)]
        ]
        for thread in readers:
            thread.start()
        try:
            child.wait(timeout=timeout)
        except subprocess.TimeoutExpired as err:
            child.kill()
            child.wait()
            raise ValueError(f"Node timed out after {timeout} seconds") from err
        finally:
            for thread in readers:
                thread.join(timeout=1)
        if max(len(output), len(errors)) > LIMIT:
            raise ValueError("Node output exceeded 64 KiB")
        if child.returncode:
            detail = (errors or output).decode("utf-8", errors="replace")
            raise ValueError(f"Node exited with {child.returncode}\n{detail}")
        return output.decode("utf-8", errors="replace"), errors.decode(
            "utf-8", errors="replace"
        )


def execute(operation, build, node, *, example="", expected=None, timeout=20):
    executable = shutil.which(os.fspath(node))
    if not executable:
        raise ValueError(f"Cannot find selected Node executable {node!r}")
    build = build.resolve(strict=True)
    manifest = build / "build.s0ma.json"
    if manifest.is_symlink():
        raise ValueError("Refusing linked manifest")
    digest = compute_file_hash(manifest.read_bytes())
    if expected is not None and expected != digest:
        raise ValueError("Selected build digest does not match the manifest")
    with tempfile.TemporaryDirectory() as scratch:
        receipt = Path(scratch) / "result.json"
        command = [
            str(Path(executable).resolve()),
            str(HERE / "actions.mjs"),
            operation,
            build.as_uri() + "/",
            digest,
            str(receipt),
            example,
        ]
        stdout, stderr = bounded(command, scratch, timeout)
        if not receipt.is_file() or receipt.stat().st_size > LIMIT:
            raise ValueError("Missing or oversized Node execution record")
        result = json.loads(receipt.read_bytes())
        if (
            result.get("schema") != "s0ma-node-execution@1-experiment"
            or result.get("operation") != operation
            or result.get("build") != digest
            or compute_file_hash(manifest.read_bytes()) != digest
        ):
            raise ValueError("Execution record does not match this operation and build")
        return {**result, "stdout": stdout, "stderr": stderr}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["verify-host", "example", "test"])
    parser.add_argument("build", type=Path)
    parser.add_argument("example", nargs="?", help="module::example")
    parser.add_argument(
        "--node", required=True, help="Node executable or absolute path"
    )
    parser.add_argument("--expected", help="sha256:… digest of build.s0ma.json")
    args = parser.parse_args()
    if (args.operation == "example") != bool(args.example):
        parser.error("only the example command takes a module::example name")
    try:
        result = execute(
            args.operation,
            args.build,
            args.node,
            example=args.example or "",
            expected=args.expected,
        )
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
