"""Single-process experiment. No production entry point or product schema changes."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from s0ma_dsl.ast_nodes.enums import Relation
from s0ma_dsl.parser.binding import BodyBinding
from s0ma_dsl.targets import discover_target
from s0ma_dsl.graph_export import inventory_freshness
from s0ma_dsl.codegen.build_manifest import (
    BuildManifest,
    ModuleManifestEntry,
    compute_file_hash,
)
from s0ma_dsl.codegen.self_context import emit_self_context_artifacts
from s0ma_dsl.ir.builder import build_ir
from s0ma_dsl.ir.inspection import TYPESCRIPT_ENVELOPE
from s0ma_dsl.parser import body_extractor as bodies
from s0ma_dsl.parser import s0ma_parser as parser
from s0ma_dsl.resolver import dependency
from s0ma_dsl.semantic.derived_edges import DerivedEdge

HERE = Path(__file__).resolve().parent
RUNTIME = HERE.parents[1] / "packages" / "s0ma-core-ts"
SCHEMA = "s0ma-build-manifest@2-experiment"


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def extract(body, filename, line):
    rows = body.replace("\r\n", "\n").split("\n")
    for offset, row in enumerate(rows):
        if row and not row.startswith("    "):
            raise ValueError(f"{filename}:{line + offset}: ambiguous body indentation")
    canonical = "\n".join(row[4:] for row in rows)
    if not canonical.strip():
        raise ValueError(f"{filename}:{line}: empty TypeScript body")
    return bodies.BodyInfo(bodies.BodyType.UNKNOWN, body, canonical)


def validate_text(info, name, path, line, mode):
    # Syntax and type checks need the complete virtual program.
    if "\x00" in info.dedented_text:
        raise ValueError(f"{path}:{line}: unexpected NUL in {name}")
    return []


def validate_component(info, declaration, name, kind, path, line, mode):
    if declaration == "helper":
        raise ValueError(f"{path}:{line}: unsupported helper {name}")
    return validate_text(info, name, path, line, mode)


TYPESCRIPT = BodyBinding(extract, validate_component, validate_text)


def parse(text, path):
    module = parser.parse_s0ma(text, path, _binding=TYPESCRIPT)
    if (
        module.helpers
        or module.integrations
        or module.axons
        or module.module.requires
        or module.module.soft_requires
        or module.module.deferred_requires
        or module.module.runtime_only_requires
    ):
        raise ValueError(f"{path}: unsupported declaration or external dependency")
    return module


def unit(path, text, m, modules):
    name = m.module.name
    if not re.fullmatch(r"[A-Za-z_]\w*", name) or name in {
        "dispatch",
        "inspect",
        "host",
    }:
        raise ValueError(f"{path}: reserved or invalid module name")
    starts = {
        d.start_line: d.body_start_line for d in parser._split_declarations(text, path)
    }
    rows, lines, parts = [], [], []

    def emit(content, start=None):
        for i, row in enumerate(content.split("\n")):
            rows.append(row)
            lines.append(None if start is None else start + i)

    for item in m.module.uses:
        dep, symbol = item.qualified_name.rsplit(".", 1)
        target = modules[dep]
        if symbol not in target.module.exports:
            raise ValueError(f"{path}: {symbol} is not exported")
        type_only = any(
            c.name == symbol and c.kind.value == "MODEL" for c in target.cells
        )
        binding = symbol if not item.alias else f"{symbol} as {item.alias}"
        emit(
            f'import {"type " if type_only else ""}{{ {binding} }} from "./{dep}.mjs";'
        )

    wiring = {}
    if m.ganglia:
        emit('import { observed } from "./dispatch.mjs";')
    for watcher in m.ganglia:
        if (
            watcher.scope.value != "FUNCTION_BOUNDARY"
            or not watcher.body
            or not set(watcher.watches) <= set(watcher.observes)
        ):
            raise ValueError(f"{path}: unsupported watcher")
        for target in watcher.observes:
            if target not in {n.name for n in m.nerves}:
                raise ValueError(f"{path}: only local nerves can be observed")
            wired = {
                "name": name + "::" + watcher.name,
                "watches": target in watcher.watches,
            }
            wiring.setdefault(target, []).append(
                "{..." + json.dumps(wired) + ", evaluate: " + watcher.name + "}"
            )

    exports, records = [], []
    for d in (*m.cells, *m.nerves, *m.ganglia, *m.tests):
        kind = (
            "TEST" if d in m.tests else "GANGLION" if d in m.ganglia else d.kind.value
        )
        if not d.body or kind not in {
            "FUNCTION",
            "SERVICE",
            "ADAPTER",
            "MODEL",
            "CONSTANT",
            "TEST",
            "GANGLION",
        }:
            raise ValueError(f"{path}: unsupported component {d.name}")
        component_id = f"{name}::{d.name}"
        wrapped = d.name in wiring
        parts.append(dict(name=d.name, kind=kind, wrapped=wrapped))
        if wrapped:
            emit(f'const {d.name} = observed("{component_id}",')
        emit(d.body, starts[d.location.start_line])
        if wrapped:
            emit(", [" + ", ".join(wiring[d.name]) + "]);")
        type_only = kind == "MODEL"
        value = "undefined" if type_only else d.name
        records.append(f'{{id:"{component_id}",kind:"{kind}",value:{value}}}')
        if d.name in m.module.exports:
            exports.append(("type " if type_only else "") + d.name)
    emit("export { " + ", ".join(exports) + " };")
    emit("export const __s0ma = [" + ", ".join(records) + "];")
    return dict(
        name=name, path=path, lines=lines, parts=parts, text="\n".join(rows) + "\n"
    )


def project(source):
    target = discover_target(source)
    if target is None:
        raise ValueError(f"{source}: no TypeScript project")
    if target.language != "typescript":
        raise ValueError(f"{target.root}: Python project, use s0ma directly")
    if target.settings.keys() - {"language", "runtime"}:
        raise ValueError(f"{target.root}: unsupported experiment settings")
    return target.root


def compile_project(root):
    if project(root) != root.resolve():
        raise ValueError("expected a project root")
    modules, sources = {}, {}
    for folder in ("src", "tests"):
        for f in sorted((root / folder).rglob("*.s0ma")):
            path = f.relative_to(root).as_posix()
            text = f.read_text(encoding="utf-8")
            m = parse(text, path)
            name = m.module.name
            if name in modules:
                raise ValueError(f"{path}: duplicate module")
            modules[name] = m
            sources[name] = (path, text)
    if not modules:
        raise ValueError("empty project")
    units = [unit(*sources[n], m, modules) for n, m in modules.items()]
    examples = []
    for n, m in modules.items():
        for example in m.examples:
            if example.runs_in != "standalone" or not re.fullmatch(
                r"[A-Za-z_]\w*", example.name
            ):
                raise ValueError("only standalone examples supported")
            path, text = sources[n]
            start = next(
                d.body_start_line
                for d in parser._split_declarations(text, path)
                if d.start_line == example.location.start_line
            )
            body = example.python_body
            examples.append(
                dict(
                    name=f"{n}.example.{example.name}",
                    path=path,
                    example=True,
                    text=body,
                    lines=[start + i for i in range(len(body.splitlines()))],
                )
            )
    result = subprocess.run(
        ["node", str(HERE / "analyze.mjs")],
        input=json.dumps(units + examples),
        text=True,
        capture_output=True,
        timeout=25,
        cwd=HERE,
    )
    if result.returncode:
        raise ValueError(result.stderr)
    facts = json.loads(result.stdout)
    if "diagnostics" in facts:
        raise ValueError(encoded(facts["diagnostics"]))
    evidence = {}
    for name in modules:
        relations = frozenset(
            (edge["source"].split("::")[1], edge["target"].split("::")[1],
             Relation(edge["relation"]))
            for edge in facts["edges"] if edge["source"].startswith(name + "::")
        )
        evidence[name] = dependency.ModuleEvidence(frozenset(facts["references"][name]), relations)
    errors = dependency.resolve_dependencies(modules, check_imports=False, evidence=evidence)
    if errors:
        raise ValueError("resolution or missing symbol evidence: " + str([e.message for e in errors]))
    files = facts["artifacts"]
    entries = []
    for u in units:
        name = u["name"]
        m = modules[name]
        path, text = sources[name]
        output = name + ".mjs"
        ir_name, mapping = name + ".s0ma.json", name + ".s0ma.map"
        kwargs = dict(source_file=path, source_text=text, transpiled_file=output)
        authored = build_ir(m, **kwargs).to_dict()["edges"]["authored"]
        declared = {(e["source"], e["target"], e["relation"]) for e in authored}
        seen = {
            (e["source"], e["target"], e["relation"], e["origin"])
            for e in facts["edges"]
            if e["source"].startswith(name + "::")
        }
        missing = declared - {(s, t, r) for s, t, r, _ in seen}
        if missing:
            raise ValueError(f"{path}: missing symbol evidence {sorted(missing)}")
        derived = [
            DerivedEdge(s.split("::")[1], t.split("::")[1], t, Relation(r), origin)
            for s, t, r, origin in sorted(seen)
            if (s, t, r) not in declared
        ]
        ir = build_ir(m, derived_edges=derived, **kwargs).to_dict()
        files[ir_name] = encoded(dict(
            schema_version=TYPESCRIPT_ENVELOPE, language="typescript", runtime="node", model=ir
        ))
        files[mapping] = encoded(dict(source=path, lines=u["lines"]))
        role = "test" if path.startswith("tests/") else "source"
        entries.append(
            ModuleManifestEntry(
                name,
                path,
                output,
                ir_name,
                mapping,
                compute_file_hash(text),
                compute_file_hash(files[output]),
                role,
            )
        )
    return entries, files


def build(root, dest):
    entries, files = compile_project(root)
    dest.mkdir(parents=True, exist_ok=False)
    for filename, data in files.items():
        (dest / filename).write_bytes(data.encode())
    for runtime in ("dispatch.mjs", "inspect.mjs", "host.mjs"):
        shutil.copyfile(RUNTIME / runtime, dest / runtime)
    refs = emit_self_context_artifacts(dest, entries)
    manifest = dict(
        schema=SCHEMA,
        language="typescript",
        runtime="node",
        modules=[e.to_dict() for e in entries],
        self_context=refs.to_dict(),
        hashes={p.name: compute_file_hash(p.read_bytes()) for p in dest.iterdir()},
    )
    (dest / "build.s0ma.json").write_bytes(encoded(manifest).encode())
    return manifest


def view(root, dest):
    """Read the experiment as data in a single-use process.

    Lift just the inventory into the graph exporter's existing freshness
    calculation. Never hand the shim to the executable Python bootstrap.
    """
    from s0ma_studi0 import studi0_state

    root, dest = root.resolve(), dest.resolve()
    if dest.parent != root:
        raise ValueError("view expects a build directly under its project")
    raw = json.loads((dest / "build.s0ma.json").read_text(encoding="utf-8"))
    if (raw["schema"], raw["language"], raw["runtime"]) != (
        SCHEMA,
        "typescript",
        "node",
    ):
        raise ValueError("wrong target")
    modules = tuple(ModuleManifestEntry(**data) for data in raw["modules"])
    if not modules or len({m.name for m in modules}) != len(modules):
        raise ValueError("invalid module inventory")
    for m in modules:
        src = Path(m.source)
        if (
            m.role not in ("source", "test")
            or not src.parts
            or src.is_absolute()
            or ".." in src.parts
            or not (root / src).resolve().is_relative_to(root)
            or src.parts[0] != ("src" if m.role == "source" else "tests")
            or src.suffix != ".s0ma"
        ):
            raise ValueError("invalid source path or role")
    if {m.ir for m in modules} != {
        p.name for p in dest.glob("*.s0ma.json") if p.name != "build.s0ma.json"
    }:
        raise ValueError("unmanaged IR")
    for m in modules:
        path = dest / m.ir
        if (
            path.is_symlink()
            or compute_file_hash(path.read_bytes()) != raw["hashes"][m.ir]
        ):
            raise ValueError("IR drift")
    metadata = BuildManifest(
        SCHEMA, root.name, dest.name, "experiment", modules=modules
    )
    graph = studi0_state.read_graph(dest)
    graph["freshness"] = inventory_freshness(metadata, root)
    return graph


def main():
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("operation", choices=("check", "build", "view"))
    cli.add_argument("source", type=Path)
    cli.add_argument("output", nargs="?", type=Path)
    args = cli.parse_args()
    args.source = project(args.source)
    if args.operation == "view":
        print(encoded(view(args.source, args.output or args.source / "build")), end="")
    elif args.operation == "check":
        entries, _ = compile_project(args.source)
        print(f"Checked {len(entries)} modules")
    elif args.output is None:
        cli.error("build requires a new output directory")
    else:
        build(args.source, args.output)


if __name__ == "__main__":
    main()
