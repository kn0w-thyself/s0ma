"""Build local archives and use the wheel's CLI outside the source tree.

Run after npm ci in this directory and uv sync --all-packages --all-extras.
Only uv build may need the build backend from its configured package index.
Both consumer installs are offline. Nothing is published.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


def run(*argv, cwd, env=None):
    result = subprocess.run(
        [str(part) for part in argv],
        cwd=cwd,
        check=True,
        text=True,
        encoding="utf-8",
        capture_output=True,
        env=env,
        timeout=150,
    )
    return result.stdout


def smoke(work):
    env = os.environ.copy()
    for key in ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME", "S0MA_TYPESCRIPT_HOME"):
        env.pop(key, None)
    npm = shutil.which("npm")
    if not npm:
        raise RuntimeError("Install npm and the pinned Node host first.")
    for package in ("core", "dsl"):
        run(
            "uv",
            "build",
            "--wheel",
            "--package",
            "s0ma-lang-" + package,
            "--out-dir",
            work,
            cwd=REPO,
            env=env,
        )
    venv = work / "venv"
    run("uv", "venv", "--python", sys.executable, venv, cwd=work, env=env)
    scripts = venv / ("Scripts" if os.name == "nt" else "bin")
    python = scripts / ("python.exe" if os.name == "nt" else "python")
    cli = scripts / ("s0ma.exe" if os.name == "nt" else "s0ma")
    run(
        "uv",
        "pip",
        "install",
        "--offline",
        *(
            ["--no-index", "--find-links", env["S0MA_WHEELHOUSE"]]
            if env.get("S0MA_WHEELHOUSE")
            else []
        ),
        "--python",
        python,
        *work.glob("*.whl"),
        cwd=work,
        env=env,
    )
    run(
        python,
        "-I",
        "-c",
        "import sys, pathlib, s0ma_dsl; "
        "assert pathlib.Path(s0ma_dsl.__file__).is_relative_to(sys.prefix)",
        cwd=work,
        env=env,
    )
    # Seed the prefix from the lockfile. No registry metadata or install scripts
    # should be needed after the source checkout's npm ci.
    prefix = work / "trusted tools"
    prefix.mkdir()
    for name in ("package.json", "package-lock.json"):
        shutil.copyfile(HERE / name, prefix / name)
    flags = ["--offline", "--ignore-scripts", "--no-audit", "--no-fund"]
    run(npm, "ci", *flags, cwd=prefix, env=env)
    for package in (REPO / "packages/s0ma-core-ts", HERE):
        run(
            npm,
            "pack",
            "--offline",
            "--ignore-scripts",
            "--pack-destination",
            work,
            cwd=package,
            env=env,
        )
    run(npm, "install", *flags, *work.glob("*.tgz"), cwd=prefix, env=env)
    env["S0MA_TYPESCRIPT_HOME"] = str(prefix)

    def command(*args, cwd=work):
        return run(cli, *args, cwd=cwd, env=env)

    root = work / "my shop"
    command("new", "project", root, "--language", "typescript")
    command("doctor", cwd=root)
    command("check", cwd=root / "src")
    command("build", cwd=root)
    command("build", "--no-cache", cwd=root)
    output = ("--format", "json")
    graph = json.loads(command("graph", root, "--detail", "full", *output))
    assert graph["freshness"]["status"] == "fresh" and len(graph["modules"]) == 7
    host = ("--node", "node")
    receipt = json.loads(command("verify-host", *host, *output, cwd=root))
    pinned = (*host, "--expected-build", receipt["build"])
    tests = json.loads(command("test", *pinned, cwd=root))
    assert len(tests["tests"]) == 3
    example = json.loads(
        command("examples", "run", "src", "place_order", *pinned, *output, cwd=root)
    )
    assert example["stdout"].strip() == "750"
    assert receipt["build"] == tests["build"] == example["build"]
    # Verify fresh, installed release evidence before extending the demo.
    command("build", "--mode", "release", cwd=root)
    gate = ("--gate-mode", "release")
    score = json.loads(command("score", ".", *gate, "--gate", *output, cwd=root))
    assert score["gate"]["passes"] and not score["host_verified"]
    release_pin = (*host, "--expected-build", score["build"])
    proof = json.loads(command("verify-host", *gate, *release_pin, *output, cwd=root))
    assert proof["build"] == score["build"] and proof["gate"]["passes"]
    assert json.loads(command("test", *release_pin, cwd=root))["build"] == proof["build"]
    # Use the packaged migration analyzer and declaration comparator offline.
    leaf = work / "shipping.ts"
    leaf.write_bytes(b"export function fee(cents: number) { return cents >= 5000 ? 0 : 500; }")
    draft = work / "shipping draft"
    converted = json.loads(command(
        "migrate", "typescript", leaf, "--apply", "--output-dir", draft, *output
    ))
    assert converted["applied"] and converted["declarations_match"]
    debt = json.loads(command("score", ".", *output, cwd=draft))
    assert debt["pending"] and debt["gate"]["passes"] is None
    assert debt["faculties"]["metacognition"]["metrics"]["declared_test_evidence"]["covered"] == 0
    assert json.loads(command("verify-host", *host, *output, cwd=draft))["build"] == debt["build"]
    # Cross the package boundary with a Node workspace and an original test.
    existing = work / "fee app"
    (existing / "src").mkdir(parents=True)
    (existing / "tests").mkdir()
    (existing / "src/shipping.ts").write_bytes(leaf.read_bytes())
    (existing / "package.json").write_bytes(b'{"type":"module"}')
    (existing / "tests/fee.cjs").write_bytes(
        b"require('node:assert').strictEqual(require('../src/shipping.js').fee(100), 500);"
    )
    migrated = work / "fee draft"
    request = ("migrate", "typescript", existing, "--project")
    assert json.loads(command(*request, "--register", *output))["registered"]
    plan = json.loads(command(*request, "--output-dir", migrated, "--apply", *output))
    assert plan["declarations_match"] and not plan["behavior_verified"]
    run("node", "compat/tests/fee.cjs", cwd=migrated, env=env)
    # Reuse only the offline package fixture. All commands run through the
    # installed wheel with a separate tools prefix outside the checkout.
    from test_npm_lock import lock

    installed = work / "locked shop"
    command("new", "project", installed, "--language", "typescript")
    lock(installed, nested=True)
    command("build", "--mode", "release", cwd=installed)
    evidence = json.loads(command("verify", ".", *output, cwd=installed))
    result = json.loads(command("test", *host, "--expected-build", evidence["build"], cwd=installed))
    assert len(result["tests"]) == 3
    print("Installed migration, scoring and nested npm imports passed.")
    # Exercise exactly what an author sees in the installed package.
    guide = prefix / "node_modules/s0ma-typescript-tools-local/README"
    source = guide.read_text(encoding="utf-8").split("```s0ma\n")[1].split("```")[0]
    addition = root / "src/shipping_domain.s0ma"
    addition.write_bytes(source.encode())
    command("check", "--mode", "strict", cwd=root)
    command("build", "--mode", "strict", cwd=root)
    shipping = ("examples", "run", "src", "shipping_boundary", *host)
    assert command(*shipping, cwd=root).strip() == "shipping ok"
    addition.write_bytes(source.replace(">= 5000", "> 5000").encode())
    command("build", "--mode", "strict", cwd=root)
    try:
        command(*shipping, cwd=root)
    except subprocess.CalledProcessError as error:
        assert "expected free delivery" in error.stderr
    else:
        raise AssertionError("The guide's threshold mutation escaped its example")
    addition.write_bytes(source.encode())
    command("build", "--mode", "strict", cwd=root)
    assert command(*shipping, cwd=root).strip() == "shipping ok"
    # Apply the guide's optional helper + declared exception exactly as printed.
    declarations = guide.read_text(encoding="utf-8").split("```s0ma\n")[2].split("```")[0]
    extended = (
        source.replace("exports: [delivery_cents]", "exports: [delivery_cents, OrderError]")
        .replace("raises: none", "raises: [OrderError]")
        .replace("RangeError", "OrderError")
        .replace("{ delivery_cents }", "{ delivery_cents, OrderError }")
        .replace("subtotal >= 5000", "is_free(subtotal)")
        .replace("nerve delivery_cents ::", declarations + "\nnerve delivery_cents ::")
    )
    addition.write_bytes(extended.encode())
    command("build", "--mode", "strict", cwd=root)
    assert command(*shipping, cwd=root).strip() == "shipping ok"
    print("Installed guide passed, including helpers, exceptions and the threshold mutation.")
    print(
        "Wheel and npm archives passed. Seven modules, three tests, example returned 750."
    )


if __name__ == "__main__":
    try:
        with tempfile.TemporaryDirectory() as scratch:
            smoke(Path(scratch).resolve())
    except subprocess.CalledProcessError as error:
        print(error.stdout, error.stderr, file=sys.stderr)
        raise
