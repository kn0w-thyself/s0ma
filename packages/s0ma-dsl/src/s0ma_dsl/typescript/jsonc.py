"""Parse tsconfig JSONC: strict JSON plus comments, trailing commas and a BOM."""

from __future__ import annotations

import json
import math
import re
from typing import Any

TOKEN = re.compile(
    r'"(?:[^"\\\n]|\\.)*"'  # string
    r"|//[^\n\r\u2028\u2029]*"  # line comment
    r"|/\*.*?\*/|/\*"  # block comment, or its unterminated start
    r'|\s+|[^\s"/,:\[\]{}]+|.',  # whitespace, number or word, punctuation
    re.DOTALL,
)


def _error(message: str, text: str, pos: int) -> ValueError:
    line = text.count("\n", 0, pos) + 1
    column = pos - text.rfind("\n", 0, pos)
    return ValueError(f"invalid JSONC: {message} at line {line} column {column}")


def _finite(word: str) -> bool:
    try:
        return math.isfinite(float(word))
    except ValueError:
        return True  # Not a number, so the JSON parser decides.


def loads(text: str) -> dict[str, Any]:
    """Return the JSONC object, or raise ValueError with a line and column."""
    text = text.removeprefix("\ufeff")
    # Blanks replace comments and trailing commas, so every offset is preserved.
    out: list[str] = []
    scopes: list[set[str] | None] = []
    keys: list[tuple[set[str], int, str]] = []
    before = previous = ""
    comma = 0
    for match in TOKEN.finditer(text):
        token, pos = match.group(), match.start()
        if token == "/*":
            raise _error("unterminated comment", text, pos)
        if token == '"':
            raise _error("unterminated string", text, pos)
        if token.startswith(("//", "/*")):
            out.append(re.sub(r"[^\r\n]", " ", token))
            continue
        if token.isspace():
            out.append(token)
            continue
        if token in ("{", "["):
            scopes.append(set() if token == "{" else None)
        elif token in ("}", "]"):
            if previous == "," and before not in ("", "{", "[", ",", ":"):
                out[comma] = " "
            if scopes:
                scopes.pop()
        elif token == ",":
            comma = len(out)
        elif token.startswith('"'):
            scope = scopes[-1] if scopes else None
            if scope is not None and previous in ("{", ","):
                keys.append((scope, pos, token))
        elif not _finite(token):
            raise _error(f"non-finite number {token[:40]}", text, pos)
        out.append(token)
        before, previous = previous, token
    cleaned = "".join(out)
    try:
        data: object = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise _error(exc.msg, text, exc.pos) from exc
    except RecursionError as exc:
        raise ValueError("invalid JSONC: nesting is too deep") from exc
    for seen, pos, token in keys:
        key = json.loads(token)
        if key in seen:
            raise _error(f"duplicate key {key!r}", text, pos)
        seen.add(key)
    if not isinstance(data, dict):
        raise _error("expected an object", text, len(cleaned) - len(cleaned.lstrip()))
    return data
