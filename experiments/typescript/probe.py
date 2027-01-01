"""Create, check, build or inspect an experimental TypeScript project on Node ESM."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from s0ma_dsl.ast_nodes.enums import Relation
from s0ma_dsl.codegen.build_manifest import (
    BuildManifest,
    ModuleManifestEntry,
    compute_file_hash,
)
from s0ma_dsl.codegen.self_context import emit_self_context_artifacts
from s0ma_dsl.errors import S0maError
from s0ma_dsl.graph_export import inventory_freshness
from s0ma_dsl.ir.builder import build_ir
from s0ma_dsl.ir.inspection import TYPESCRIPT_ENVELOPE
from s0ma_dsl.parser import body_extractor as bodies
from s0ma_dsl.parser import s0ma_parser as parser
from s0ma_dsl.parser.binding import BodyBinding
from s0ma_dsl.resolver import dependency
from s0ma_dsl.semantic.derived_edges import DerivedEdge
from s0ma_dsl.targets import discover_target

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


# Preserve none and pending markers through the canonical model. Only values
# that need a host capability are refused here.
UNSUPPORTED_FIELDS = {
    "dataclass_invariants": "dataclass_invariants",
    "expected_exceptions": "expected_exceptions",
    "raises": "raises",
    "internal_helpers": "internal",
    "serves_as": "serves_as",
    "consumes_via_dict": "consumes_via_dict",
    "declares_attributes": "declares_attributes",
    "mocks": "mocks",
}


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
    for decl in module.all_declarations:
        for key, spelling in UNSUPPORTED_FIELDS.items():
            if getattr(decl, key, None):
                raise ValueError(
                    f"{path}:{decl.location.start_line}: "
                    f"{decl.name} uses unsupported TypeScript field {spelling}"
                )
    return module


def unit(path, text, m, modules):
    name = m.module.name
    if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name) or name.lower() in {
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
        if dep not in modules:
            raise ValueError(f"{path}: missing module {dep}")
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
    defaults = {
        "language": "typescript",
        "runtime": "node",
        "source_roots": ["src"],
        "test_roots": ["tests"],
        "build_dir": "build",
        "mode": "dev",
    }
    for key, value in target.settings.items():
        if defaults.get(key) != value:
            raise ValueError(
                f"{target.root}: unsupported experiment setting {key}={value!r}. "
                f"This preview supports {defaults[key]!r}."
            )
    return target.root


def validate_tsconfig(root):
    config = root / "tsconfig.json"
    if config.is_symlink():
        raise ValueError("tsconfig.json must be a regular file in the project")
    if not config.exists():
        return
    # The virtual compiler always uses these settings. Never load a plugin,
    # follow extends or use a tsconfig to expand the approved input files.
    options = {
        "strict": True,
        "target": "ES2022",
        "module": "NodeNext",
        "moduleResolution": "NodeNext",
        "sourceMap": True,
        "declaration": True,
        "noEmitOnError": True,
        "types": [],
    }
    data = json.loads(config.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.keys() - {"compilerOptions"}:
        raise ValueError("tsconfig.json supports only compilerOptions")
    supplied = data.get("compilerOptions", {})
    if not isinstance(supplied, dict):
        raise ValueError("tsconfig.json compilerOptions must be an object")
    for key, value in supplied.items():
        if (
            key not in options
            or type(value) is not type(options[key])
            or (
                value != options[key]
                and not (
                    isinstance(value, str)
                    and value.casefold() == options[key].casefold()
                )
            )
        ):
            raise ValueError(
                f"tsconfig.json: unsupported compiler option {key}={value!r}"
            )


def node_env():
    # A caller's preload flags can execute code even on a static check.
    return {
        key: value
        for key, value in os.environ.items()
        if key.upper() not in {"NODE_OPTIONS", "NODE_PATH", "NODE_COMPILE_CACHE"}
    }


def source_files(root):
    for folder in ("src", "tests"):
        base = root / folder
        if base.is_symlink():
            raise ValueError(f"{folder}: linked source root")
        for f in sorted(base.rglob("*.s0ma")):
            if (
                not f.is_file()
                or f.is_symlink()
                or not f.resolve().is_relative_to(base.resolve())
            ):
                raise ValueError(f"{f.name}: unsafe source path")
            if project(f) != root.resolve():
                raise ValueError(f"{f.name}: mixed project roots")
            yield f


def compile_project(root):
    if project(root) != root.resolve():
        raise ValueError("expected a project root")
    validate_tsconfig(root)
    modules, sources = {}, {}
    seen_names = set()
    for f in source_files(root):
        path = f.relative_to(root).as_posix()
        text = f.read_text(encoding="utf-8")
        m = parse(text, path)
        name = m.module.name
        if name.casefold() in seen_names:
            raise ValueError(f"{path}: duplicate module")
        if name != f.stem:
            raise ValueError(f"{path}: module name must match file stem")
        if path.startswith("src/") and m.tests:
            raise ValueError(f"{path}: test declarations require a test module")
        seen_names.add(name.casefold())
        modules[name] = m
        sources[name] = (path, text)
    if not any(path.startswith("src/") for path, _ in sources.values()):
        raise ValueError("empty project")
    for name, m in modules.items():
        if sources[name][0].startswith("src/"):
            for use in m.module.uses:
                owner = use.qualified_name.rpartition(".")[0]
                if owner in sources and sources[owner][0].startswith("tests/"):
                    raise ValueError(
                        f"{name}: production cannot use test module {owner}"
                    )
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
    if not shutil.which("node"):
        raise ValueError(
            "Node is missing. Put the tested Node 22.20.0 executable on PATH."
        )
    package = HERE / "node_modules/typescript/package.json"
    if (
        not package.is_file()
        or json.loads(package.read_bytes()).get("version") != "7.1.2"
    ):
        raise ValueError(
            "TypeScript 7.1.2 is required. Run npm ci --ignore-scripts "
            "in experiments/typescript."
        )
    result = subprocess.run(
        ["node", str(HERE / "analyze.mjs")],
        input=json.dumps(units + examples),
        text=True,
        capture_output=True,
        timeout=25,
        cwd=HERE,
        env=node_env(),
        encoding="utf-8",
    )
    if result.returncode:
        raise ValueError(result.stderr)
    facts = json.loads(result.stdout)
    if "diagnostics" in facts:
        raise TypeScriptDiagnostics(facts["diagnostics"])
    evidence = {}
    for name in modules:
        relations = frozenset(
            (
                edge["source"].split("::")[1],
                edge["target"].split("::")[1],
                Relation(edge["relation"]),
            )
            for edge in facts["edges"]
            if edge["source"].startswith(name + "::")
        )
        evidence[name] = dependency.ModuleEvidence(
            frozenset(facts["references"][name]), relations
        )
    errors = dependency.resolve_dependencies(
        modules, check_imports=False, evidence=evidence
    )
    if errors:
        raise ValueError(
            "resolution or missing symbol evidence: " + str([e.message for e in errors])
        )
    files = facts["artifacts"]
    for example in examples:
        files[example["name"] + ".s0ma.map"] = encoded(
            dict(source=example["path"], lines=example["lines"])
        )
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
        files[ir_name] = encoded(
            dict(
                schema_version=TYPESCRIPT_ENVELOPE,
                language="typescript",
                runtime="node",
                model=ir,
            )
        )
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


def dependency_order(entries, files):
    """Stable dependency-first order, checked independently by the Node host."""
    requires = {}
    for entry in entries:
        model = json.loads(files[entry.ir])["model"]
        uses = model["imports"]["uses"].get("value") or []
        requires[entry.name] = sorted({item.split(".")[0] for item in uses})
    active, ordered = set(), {}

    def visit(name):
        if name in active:
            raise ValueError(f"cyclic module dependency at {name}")
        if name not in ordered:
            active.add(name)
            for target in requires[name]:
                visit(target)
            active.remove(name)
            ordered[name] = None

    for name in sorted(requires):
        visit(name)
    return list(ordered)


def build(root, dest):
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(f"{dest}: choose a new build directory")
    entries, files = compile_project(root)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as scratch:
        staging = Path(scratch) / "build"
        staging.mkdir()
        manifest = write_build(entries, files, staging)
        verify_inventory(staging)
        if dest.exists() or dest.is_symlink():
            raise FileExistsError(f"{dest}: build directory already exists")
        staging.rename(dest)
        return manifest


def verify_inventory(dest):
    """Run the trusted installed verifier, never a script from the build."""
    result = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            'import { verify } from "./host.mjs"; verify(new URL(process.argv[1]));',
            dest.resolve().as_uri() + "/",
        ],
        capture_output=True,
        encoding="utf-8",
        timeout=15,
        cwd=RUNTIME,
        env=node_env(),
    )
    if result.returncode:
        raise ValueError(result.stderr[:2048])


def write_build(entries, files, dest):
    for filename, data in files.items():
        (dest / filename).write_bytes(data.encode())
    for runtime in ("dispatch.mjs", "inspect.mjs", "host.mjs"):
        shutil.copyfile(RUNTIME / runtime, dest / runtime)
    refs = emit_self_context_artifacts(dest, entries)
    manifest = dict(
        schema=SCHEMA,
        language="typescript",
        runtime="node",
        toolchain={
            "node": subprocess.check_output(
                ["node", "--version"], text=True, timeout=5, env=node_env(), cwd=HERE
            ).strip(),
            "typescript": json.loads(
                (HERE / "node_modules/typescript/package.json").read_text(
                    encoding="utf-8"
                )
            )["version"],
        },
        topological_import_order=dependency_order(entries, files),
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
    verify_inventory(dest)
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
    validate_tsconfig(root)
    metadata = BuildManifest(
        SCHEMA, root.name, dest.name, "experiment", modules=modules
    )
    graph = studi0_state.read_graph(dest)
    freshness = inventory_freshness(metadata, root)
    existing = {entry.source for entry in modules}
    additions = {
        f.stem
        for f in source_files(root)
        if f.relative_to(root).as_posix() not in existing
    }
    if additions:
        freshness["stale_modules"] = sorted(set(freshness["stale_modules"]) | additions)
        freshness["status"] = "stale"
    graph["freshness"] = freshness
    return graph


class TypeScriptDiagnostics(ValueError):
    def __init__(self, findings):
        self.findings = findings
        super().__init__(encoded(findings))

    def describe(self):
        for item in self.findings:
            label = "generated " if item["generated"] else ""
            yield (
                f"{label}{item['file']}:{item['line']}:{item['column']}: "
                f"TS{item['code']} {item['text']}"
            )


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
            if args.destination.exists() or args.destination.is_symlink():
                raise ValueError(
                    f"{args.destination} already exists. Choose a new directory."
                )
            # Only copy the template inputs. A local build, scratch file or
            # nested destination must never become part of a new project.
            template = HERE / "fixtures/shop"
            sources = list(source_files(template))
            args.destination.mkdir(parents=True)
            shutil.copyfile(template / "package.json", args.destination / "package.json")
            for source in sources:
                target = args.destination / source.relative_to(template)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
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
    except TypeScriptDiagnostics as exc:
        sys.exit("\n".join(exc.describe()))
    except S0maError as exc:
        sys.exit(f"{exc.file}:{exc.line}:{exc.column}: {exc.code} {exc.message}")
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"{args.operation}: {exc}")


if __name__ == "__main__":
    main()
