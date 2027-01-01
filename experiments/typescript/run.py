"""Exercise a built fixture with the same runner as the installed CLI."""

import argparse
import json
import sys
from pathlib import Path

from s0ma_dsl.typescript.execution import bounded as bounded, execute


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
