"""Exercise the installed TypeScript compiler against the local fixtures."""

import subprocess
import sys
from pathlib import Path

from s0ma_dsl.codegen.build_manifest import compute_file_hash as compute_file_hash
from s0ma_dsl.errors import S0maError
from s0ma_dsl.typescript.compiler import (
    TYPESCRIPT as TYPESCRIPT,
    SCHEMA as SCHEMA,
    TypeScriptDiagnosticsError,
    build,
    compile_project,
    encoded,
    parse as parse,
    project,
    scaffold,
    view,
)

HERE = Path(__file__).resolve().parent
RUNTIME = HERE.parents[1] / "packages" / "s0ma-core-ts"


def main():
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="operation", required=True)
    new = commands.add_parser("new", help="copy the service example to a new project")
    new.add_argument("destination", type=Path)
    for action, hint in [
        ("check", "analyze without writing or running the project"),
        ("build", "write a new, verified build"),
        ("view", "show the graph and source freshness as JSON"),
    ]:
        cmd = commands.add_parser(action, help=hint)
        cmd.add_argument("source", type=Path, help="project directory or source file")
        if action != "check":
            cmd.add_argument(
                "output", type=Path, nargs="?", help="default: PROJECT/build"
            )
    args = cli.parse_args()
    try:
        if args.operation == "new":
            scaffold(args.destination)
            print(
                f"Created {args.destination}. Edit src/catalog_domain.s0ma to change the price."
            )
            print(f'Next, run uv run --project ../.. python probe.py build "{args.destination}"')
            return
        root = project(args.source)
        if args.operation == "check":
            entries, _ = compile_project(root)
            print(f"Checked {len(entries)} modules. No application code ran.")
        elif args.operation == "view":
            print(encoded(view(root, args.output or root / "build")), end="")
        else:
            dest = args.output or root / "build"
            manifest = build(root, dest)
            print(f"Built {len(manifest['modules'])} modules in {dest}.")
            print(f'Run tests with uv run --project ../.. python run.py test "{dest}" --node node')
    except TypeScriptDiagnosticsError as exc:
        sys.exit("\n".join(exc.describe()))
    except S0maError as exc:
        sys.exit(f"{exc.file}:{exc.line}:{exc.column}: {exc.code} {exc.message}")
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"{args.operation}: {exc}")


if __name__ == "__main__":
    main()
