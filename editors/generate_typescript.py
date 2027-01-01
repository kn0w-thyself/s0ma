"""Generate the opt-in TypeScript-body variant of the s0ma TextMate grammar.

Run with --write to regenerate; the default checks the file on disk byte for byte.
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "s0ma.tmLanguage.json"
TARGET = HERE / "s0ma-typescript.tmLanguage.json"


def render(source: bytes) -> bytes:
    """Return the TypeScript grammar derived from the standard grammar's bytes."""
    grammar = json.loads(source)
    fence = grammar["repository"]["body-fence"]
    if (
        grammar["scopeName"] != "source.s0ma"
        or fence["name"] != "meta.embedded.block.python"
        or fence["patterns"] != [{"include": "source.python"}]
    ):
        raise ValueError("standard grammar changed shape; update generate_typescript.py")

    grammar["name"] = "s0ma (TypeScript)"
    grammar["scopeName"] = "source.s0ma.typescript"
    # Only the standard grammar claims .s0ma; this one must be selected explicitly.
    grammar.pop("fileTypes", None)
    grammar["information_for_contributors"] = [
        "Generated from s0ma.tmLanguage.json by generate_typescript.py; do not edit.",
        "Opt-in alternate: it declares no fileTypes, so associate it explicitly.",
    ]
    fence["name"] = "meta.embedded.block.typescript"
    fence["patterns"] = [{"include": "source.ts"}]
    if "comment" in fence:
        fence["comment"] = fence["comment"].replace("Python", "TypeScript")
    return (json.dumps(grammar, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="write the generated grammar")
    args = parser.parse_args(argv)

    expected = render(SOURCE.read_bytes())
    if args.write:
        TARGET.write_bytes(expected)
        return 0
    if not TARGET.is_file() or TARGET.read_bytes() != expected:
        print(f"{TARGET.name} is missing or stale; run with --write", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
