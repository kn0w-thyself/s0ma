"""Local cold/warm measurements for the static probe. No time-based pass/fail."""

from __future__ import annotations

import hashlib
import json
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from probe import HERE, build, compile_project


def milliseconds(fn):
    start = time.perf_counter()
    fn()
    return round(1000 * (time.perf_counter() - start))


def measure(source, work):
    # A fresh Python process on every CLI invocation. The first call has no
    # previously built artifacts. Warm runs may benefit from the OS file cache.
    def cli():
        subprocess.run(
            [sys.executable, HERE / "probe.py", "check", source],
            check=True,
            stdout=subprocess.DEVNULL,
            timeout=45,
        )

    first = milliseconds(cli)
    repeats = [milliseconds(cli) for _ in range(5)]
    in_process = [milliseconds(lambda: compile_project(source)) for _ in range(3)]
    dest = work / source.name
    build_time = milliseconds(lambda: build(source, dest))
    # The manifest includes the complete sorted artifact hash inventory.
    digest = hashlib.sha256((dest / "build.s0ma.json").read_bytes()).hexdigest()
    return dict(
        first_ms=first,
        warm_ms=repeats,
        median_ms=statistics.median(repeats),
        same_python_ms=in_process,
        build_ms=build_time,
        manifest_sha256=digest,
    )


def version(*cmd):
    return subprocess.check_output(cmd, text=True, cwd=HERE).strip()


def main():
    output = dict(
        system=platform.system(),
        release=platform.release(),
        arch=platform.machine(),
        python=platform.python_version(),
        node=version("node", "-v"),
        typescript=version("node", "-p", "require('typescript/package.json').version"),
    )
    with tempfile.TemporaryDirectory() as work:
        for name in ("refund", "shop"):
            output[name] = measure(HERE / "fixtures" / name, Path(work))
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
