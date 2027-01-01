"""Per-invocation body handling. Host syntax trees stay in their binding."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from s0ma_dsl.parser.body_extractor import extract_body, validate_body, validate_example_body

if TYPE_CHECKING:
    from collections.abc import Callable

    from s0ma_dsl.ast_nodes.enums import Kind
    from s0ma_dsl.config import StrictnessMode
    from s0ma_dsl.errors import S0maParseError, S0maSemanticError
    from s0ma_dsl.parser.body_extractor import BodyInfo

    Diagnostics = list[S0maParseError | S0maSemanticError]


@dataclass(frozen=True)
class BodyBinding:
    """Extract canonical text once and check declarations and examples separately."""

    extract: Callable[[str, str, int], BodyInfo]
    validate: Callable[
        [BodyInfo, str, str, Kind | None, str, int, StrictnessMode], Diagnostics
    ]
    validate_example: Callable[[BodyInfo, str, str, int, StrictnessMode], Diagnostics]


PYTHON = BodyBinding(extract_body, validate_body, validate_example_body)
