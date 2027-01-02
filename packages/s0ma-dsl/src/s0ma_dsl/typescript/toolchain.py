"""Select pinned tools independently of the project being compiled."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

TYPESCRIPT = "7.1.2"
PAIR = "0.0.0-experimental"
TOOLS_PACKAGE = "s0ma-typescript-tools-local"
RUNTIME_PACKAGE = "s0ma-core-ts-local"
SETUP = (
    "Set S0MA_TYPESCRIPT_HOME to an absolute, trusted npm prefix containing "
    "the matching experimental s0ma tools and runtime. "
    "In a development checkout run npm ci --ignore-scripts in experiments/typescript."
)


@dataclass(frozen=True)
class Toolchain:
    tools: Path
    runtime: Path
    compiler: Path


def _check_package(folder: Path, name: str, version: str) -> None:
    try:
        data = json.loads((folder / "package.json").read_bytes())
    except (OSError, ValueError) as exc:
        raise ValueError(f"Missing or invalid {name}@{version}. {SETUP}") from exc
    if not isinstance(data, dict) or (data.get("name"), data.get("version")) != (name, version):
        raise ValueError(f"Expected {name}@{version} at {folder}. {SETUP}")


def toolchain(*, compiler: bool = True) -> Toolchain:
    """Never search cwd, project node_modules, NODE_PATH or npm's network cache."""
    prefix = os.environ.get("S0MA_TYPESCRIPT_HOME")
    if prefix is not None:
        if not Path(prefix).is_absolute():
            raise ValueError(SETUP)
        modules = Path(prefix).resolve() / "node_modules"
        tools, runtime = modules / TOOLS_PACKAGE, modules / RUNTIME_PACKAGE
    else:
        here = Path(__file__).resolve()
        if here.parts[-6:-1] != ("packages", "s0ma-dsl", "src", "s0ma_dsl", "typescript"):
            raise ValueError(SETUP)
        repo = here.parents[5]
        tools = repo / "experiments" / "typescript"
        runtime = repo / "packages" / "s0ma-core-ts"
        modules = tools / "node_modules"
    _check_package(tools, TOOLS_PACKAGE, PAIR)
    _check_package(runtime, RUNTIME_PACKAGE, PAIR)
    # npm may nest a pinned dependency even when the prefix has another version.
    nested = tools / "node_modules" / "typescript"
    ts = nested if nested.exists() else modules / "typescript"
    if compiler:
        _check_package(ts, "typescript", TYPESCRIPT)
    return Toolchain(tools, runtime, ts)


def actions_path() -> Path:
    return toolchain(compiler=False).tools / "actions.mjs"


def node_env() -> dict[str, str]:
    """A preload can execute project code before the trusted analyzer even starts."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() not in {"NODE_OPTIONS", "NODE_PATH", "NODE_COMPILE_CACHE", "S0MA_TS_HOST"}
    }
    env["S0MA_TS_HOST"] = (toolchain(compiler=False).runtime / "host.mjs").as_uri()
    return env
