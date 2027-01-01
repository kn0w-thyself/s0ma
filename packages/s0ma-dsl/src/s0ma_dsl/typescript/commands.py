"""Native CLI routing for the opt-in TypeScript preview."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from s0ma_dsl.config import StrictnessMode
from s0ma_dsl.errors import S0maError
from s0ma_dsl.targets import TargetError, discover_target

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable

    from s0ma_dsl.targets import ProjectTarget

_INPUTS = {
    "check": "source",
    "build": "project_dir",
    "transpile": "source",
    "test": "test_dir",
    "examples": "source",
    "graph": "target",
    "score": "project",
    "verify": "target",
}
_ALLOWED = {
    "new": {"--language", "--template", "--mode", "--quiet", "-q", "--format"},
    "check": {"--report-unwatched", "--mode", "--quiet", "-q", "--format"},
    "build": {"--mode", "--quiet", "-q", "--format", "--no-cache"},
    "graph": {"--format", "--detail"},
    "verify": {"--format"},
    "score": {"--format", "--gate-mode", "--gate"},
    "verify-host": {"--gate-mode", "--node", "--format", "--timeout", "--expected-build"},
    "examples": {"--node", "--format", "--timeout", "--expected-build", "--mode"},
    "test": {"--node", "--quiet", "-q", "--mode", "--expected-build"},
    "studi0": {"--no-open", "--port"},
    "doctor": {"--format"},
}


def _target(args: argparse.Namespace) -> ProjectTarget | None:
    explicit = bool(args.project_root)
    anchor = Path(args.project_root) if explicit else Path.cwd()
    configured = discover_target(anchor, explicit=explicit)
    paths = getattr(args, _INPUTS.get(args.command, ""), None)
    if not paths:
        return configured
    inputs = [Path(p) for p in (paths if isinstance(paths, list) else [paths])]
    targets = [discover_target(p) for p in inputs]
    if not any(t and t.language == "typescript" for t in [configured, *targets]):
        return None
    selected = (
        configured
        if explicit or (configured and configured.language == "typescript")
        else targets[0]
    )
    if not selected or selected.language != "typescript" or any(t != selected for t in targets):
        raise TargetError(
            "TypeScript commands require one project. Check paths and --project-root."
        )
    for p in inputs:
        if not p.exists():
            raise TargetError(f"TypeScript input does not exist: {p}")
        relative = p.resolve().relative_to(selected.root)
        if (
            args.command == "graph"
            and relative.parts
            and relative.parts != ("build",)
            and not (relative.parent == Path("build") and p.name.endswith(".s0ma.json"))
        ):
            raise TargetError("Select the TypeScript project, build directory or emitted IR.")
        if args.command == "verify" and relative.parts not in {(), ("build",)}:
            raise TargetError("TypeScript verify takes the project or its build directory.")
        if args.command == "build" and relative.parts:
            raise TargetError("TypeScript build takes the project root.")
        if (
            args.command in {"check", "examples", "test"}
            and relative.parts
            and (relative.parts[0] not in {"src", "tests"} or (p.is_file() and p.suffix != ".s0ma"))
        ):
            raise TargetError(f"Outside TypeScript source roots: {p}")
        if args.command == "test" and relative.parts != ("tests",):
            raise TargetError("TypeScript test runs the full tests directory.")
    return selected


def _options(args: argparse.Namespace, argv: list[str]) -> None:
    allowed = _ALLOWED.get(args.command)
    if allowed is None:
        raise TargetError(f"TypeScript preview does not support {args.command}.")
    for token in argv:
        flag = token.partition("=")[0]
        if flag.startswith("-") and flag != "--project-root" and flag not in allowed:
            raise TargetError(f"TypeScript {args.command} does not support {flag}.")
    if args.passthrough_args:
        raise TargetError("TypeScript commands do not accept passthrough arguments.")
    if getattr(args, "output_format", "text") not in {"json", "text"} and args.command != "graph":
        raise TargetError("TypeScript preview offers text or JSON output.")


def _report(args: argparse.Namespace, data: dict[str, Any], message: str) -> int:
    if getattr(args, "output_format", "text") == "json":
        print(json.dumps(data, indent=2))
    elif not getattr(args, "quiet", False):
        print(message)
    return 0


def _example(args: argparse.Namespace, root: Path, dest: Path) -> str:
    source = Path(args.source).resolve()
    manifest = json.loads((dest / "build.s0ma.json").read_bytes())
    matches: list[str] = []
    for entry in manifest["modules"]:
        if not (root / entry["source"]).resolve().is_relative_to(source):
            continue
        model = json.loads((dest / entry["ir"]).read_bytes())["model"]
        examples = model.get("examples")
        if not isinstance(examples, list):
            raise ValueError("Malformed example inventory. Rebuild the project.")
        for item in examples:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                raise ValueError("Invalid example. Rebuild the project.")
            qualified = entry["name"] + "::" + item["name"]
            if args.name in {item["name"], qualified}:
                matches.append(qualified)
    if len(matches) != 1:
        raise TargetError("Choose one example by name or module::name under the selected source.")
    return matches[0]


def _run(args: argparse.Namespace, root: Path, dest: Path, mode: StrictnessMode | None) -> int:
    from s0ma_dsl.typescript.compiler import freshness
    from s0ma_dsl.typescript.execution import execute
    from s0ma_dsl.typescript.publish import prior_build

    if not getattr(args, "node", None):
        raise TargetError("This executes application code. Select a trusted host with --node node.")
    if any(os.environ.get(k) == "0" for k in ("S0MA_DISPATCH_GANGLIA", "S0MA_VERIFY_CONTRACTS")):
        raise TargetError("Enable contract checks and ganglion dispatch before running.")
    timeout = getattr(args, "timeout", 20)
    if not math.isfinite(timeout) or timeout <= 0:
        raise TargetError("Select a finite, positive timeout.")
    digest = prior_build(dest)
    if digest is None:
        raise ValueError("Missing TypeScript build. Run s0ma build first.")
    if args.expected_build is not None and args.expected_build != digest:
        raise ValueError("Selected build digest does not match the manifest.")
    if (
        mode is not None
        and json.loads((dest / "build.s0ma.json").read_bytes()).get("mode") != mode.value
    ):
        raise ValueError(f"Run s0ma build --mode {mode.value} before executing this build.")
    if freshness(root, dest)["status"] != "fresh":
        raise ValueError("Stale TypeScript build. Run s0ma build again.")
    gate = getattr(args, "gate_mode", None)
    if gate:
        from s0ma_dsl.typescript.verification import verify

        if args.expected_build is None:
            raise ValueError("Host gates require --expected-build from s0ma verify.")
        if verify(root, gate_mode=gate)["build"] != digest:
            raise ValueError("Build digest changed while verifying.")
    example = _example(args, root, dest) if args.command == "examples" else ""
    op = "example" if example else args.command
    result = execute(op, dest, args.node, example=example, expected=digest, timeout=timeout)
    if gate:
        result["gate"] = {"mode": gate, "passes": True}
    if args.command == "test":
        if not args.quiet:
            print(json.dumps(result, indent=2))
        return 0
    return _report(args, result, result["stdout"].rstrip() if example else f"Verified {digest}")


def dispatch(
    args: argparse.Namespace,
    argv: list[str],
    graph: Callable[[argparse.Namespace], int],
    studio: Callable[[argparse.Namespace], int],
) -> int | None:
    """Return None for the existing Python path. Never retry a failed TS command there."""
    if args.command == "new" and getattr(args, "language", None) == "typescript":
        if args.type != "project" or not args.name or args.template not in {None, "service"}:
            raise TargetError("Use new project DIRECTORY --language typescript --template service.")
        root = Path(args.name)
    else:
        if args.command == "new" and args.type == "project":
            return None
        try:
            target = _target(args)
        except (TargetError, OSError):
            if args.command == "doctor":
                return None
            raise
        if not target or target.language != "typescript":
            if (
                getattr(args, "node", None) is not None
                or getattr(args, "expected_build", None) is not None
            ):
                raise TargetError("--node and --expected-build require a TypeScript project.")
            return None
        root = target.root

    _options(args, argv)
    from s0ma_dsl.typescript import compiler
    from s0ma_dsl.typescript.toolchain import TYPESCRIPT, toolchain

    try:
        if args.command == "new":
            compiler.scaffold(root, mode=StrictnessMode(args.mode))
            return _report(
                args,
                {"path": str(root), "language": "typescript"},
                f"Created {root}. Edit src/catalog_domain.s0ma, then run s0ma build in {root}.",
            )
        root, configured = compiler.project_settings(root)
        override = None
        if any(token.partition("=")[0] == "--mode" for token in argv):
            override = StrictnessMode(args.mode)
        dest = root / "build"
        if args.command == "graph":
            return graph(args)
        if args.command == "studi0":
            args.project_root = str(root)
            return studio(args)
        if args.command == "doctor":
            import shutil

            toolchain()
            if not shutil.which("node"):
                raise ValueError("Missing Node on PATH. Use Node 22.20.0.")
            compiler.validate_tsconfig(root)
            return _report(
                args,
                {
                    "language": "typescript",
                    "runtime": "node",
                    "compiler": TYPESCRIPT,
                    "project": str(root),
                    "mode": configured.value,
                    "experimental": True,
                },
                f"TypeScript {TYPESCRIPT} on Node (experimental, {configured.value}) in {root}",
            )
        warnings: list[S0maError] = []
        if args.command == "check":
            watchers: dict[str, Any] | None = {} if args.report_unwatched else None
            entries, _ = compiler.compile_project(
                root, mode=override, warnings=warnings, watcher_report=watchers
            )
            for warning in warnings:
                print(warning, file=sys.stderr)
            result: dict[str, Any] = {
                "language": "typescript",
                "modules": [e.name for e in entries],
            }
            message = f"Checked {len(entries)} modules. No application code ran."
            if watchers is not None:
                result["ganglion_watchers"] = watchers
                message += "\n" + watchers["note"]
                for part in watchers["parts"]:
                    message += f"\n{part['file']}:{part['line']} {part['name']} {part['state']}"
            return _report(args, result, message)
        if args.command == "build":
            manifest = compiler.build(
                root, dest, replace=True, no_cache=args.no_cache, mode=override, warnings=warnings
            )
            for warning in warnings:
                print(warning, file=sys.stderr)
            return _report(args, manifest, f"Built {len(manifest['modules'])} modules in {dest}.")
        if args.command in {"verify", "score"}:
            from s0ma_dsl.typescript.verification import verify

            if args.command == "score" and args.gate and not args.gate_mode:
                raise ValueError("--gate requires --gate-mode.")
            data = verify(
                root, gate_mode=getattr(args, "gate_mode", None), score=args.command == "score"
            )
            message = (
                f"Verified {data['build']} against a fresh static build. No application code ran."
            )
            if args.command == "score":
                pct = data["overall"]
                summary = "n/a" if pct is None else f"{pct:.1f}%"
                message += f" Public documentation and declared test coverage (mean) {summary}."
                if args.gate_mode:
                    message += " Gate passed." if data["gate"]["passes"] else " Gate failed."
            _report(args, data, message)
            return int(args.command == "score" and args.gate and not data["gate"]["passes"])
        return _run(args, root, dest, override)
    except TargetError:
        raise
    except compiler.TypeScriptDiagnosticsError as exc:
        if getattr(args, "output_format", "text") == "json":
            print(json.dumps({"diagnostics": exc.findings}))
        else:
            print("\n".join(exc.describe()), file=sys.stderr)
    except S0maError as exc:
        print(f"{exc.file}:{exc.line}:{exc.column}: {exc.code} {exc.message}", file=sys.stderr)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"s0ma {args.command}: {exc}", file=sys.stderr)
    return 1
