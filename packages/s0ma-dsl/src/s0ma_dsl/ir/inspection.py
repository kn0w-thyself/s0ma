"""Opt-in readers for data-only inspection. Executable loaders stay target-specific."""

from __future__ import annotations

from typing import Any

from s0ma_dsl.ir.schema import IRSchemaVersionError

TYPESCRIPT_ENVELOPE = "4.0.0-experiment"


def inspection_model(document: dict[str, Any]) -> dict[str, Any]:
    """Unwrap the experimental target only where the consumer never executes bodies."""
    if document.get("schema_version") != TYPESCRIPT_ENVELOPE:
        return document
    model = document.get("model")
    if (
        set(document) != {"schema_version", "language", "runtime", "model"}
        or document["language"] != "typescript"
        or document["runtime"] != "node"
        or not isinstance(model, dict)
        or model.get("schema_version") != "3.0.0"
    ):
        raise IRSchemaVersionError(
            "Invalid TypeScript/Node inspection envelope. Rebuild with the experimental toolchain."
        )
    return model
