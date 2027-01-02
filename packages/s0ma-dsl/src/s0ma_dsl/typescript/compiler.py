"""Create, check, build or inspect an experimental TypeScript project on Node ESM."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from s0ma_dsl import __version__
from s0ma_dsl.ast_nodes.enums import Relation
from s0ma_dsl.ast_nodes.nodes import GanglionDecl, TestDecl
from s0ma_dsl.codegen.build_manifest import (
    BuildManifest,
    ModuleManifestEntry,
    compute_file_hash,
)
from s0ma_dsl.codegen.observes_resolver import ProjectContext
from s0ma_dsl.codegen.self_context import emit_self_context_artifacts
from s0ma_dsl.codegen.watches_resolver import ResolvedWatches, resolve_watches
from s0ma_dsl.config import StrictnessMode
from s0ma_dsl.graph_export import inventory_freshness
from s0ma_dsl.ir.builder import build_ir
from s0ma_dsl.ir.inspection import TYPESCRIPT_ENVELOPE, inspection_model
from s0ma_dsl.parser import body_extractor as bodies
from s0ma_dsl.parser import s0ma_parser as parser
from s0ma_dsl.parser.binding import BodyBinding
from s0ma_dsl.resolver import dependency
from s0ma_dsl.semantic.derived_edges import DerivedEdge
from s0ma_dsl.semantic.doc_validator import check_release_doc_coverage, validate_docs
from s0ma_dsl.semantic.validator import IntraModuleValidator
from s0ma_dsl.targets import discover_target
from s0ma_dsl.typescript.dependencies import collect
from s0ma_dsl.typescript.locked import snapshot
from s0ma_dsl.typescript.publish import prior_build, publish, require_unlocked
from s0ma_dsl.typescript.toolchain import TYPESCRIPT as TS_VERSION
from s0ma_dsl.typescript.toolchain import node_env, toolchain

if TYPE_CHECKING:
    from collections.abc import Iterator

    from s0ma_dsl.ast_nodes.enums import Kind
    from s0ma_dsl.ast_nodes.nodes import CellDecl, NerveDecl, S0maModule
    from s0ma_dsl.errors import S0maError
    from s0ma_dsl.parser.binding import Diagnostics

SCHEMA = "s0ma-build-manifest@2-experiment"


def encoded(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def extract(body: str, filename: str, line: int) -> bodies.BodyInfo:
    rows = body.replace("\r\n", "\n").split("\n")
    for offset, row in enumerate(rows):
        if row and not row.startswith("    "):
            raise ValueError(f"{filename}:{line + offset}: ambiguous body indentation")
    canonical = "\n".join(row[4:] for row in rows)
    if not canonical.strip():
        raise ValueError(f"{filename}:{line}: empty TypeScript body")
    return bodies.BodyInfo(bodies.BodyType.UNKNOWN, body, canonical)


def validate_text(
    info: bodies.BodyInfo, name: str, path: str, line: int, mode: StrictnessMode
) -> Diagnostics:
    # Syntax and type checks need the complete virtual program.
    if "\x00" in info.dedented_text:
        raise ValueError(f"{path}:{line}: unexpected NUL in {name}")
    return []


def validate_component(
    info: bodies.BodyInfo,
    declaration: str,
    name: str,
    kind: Kind | None,
    path: str,
    line: int,
    mode: StrictnessMode,
) -> Diagnostics:
    return validate_text(info, name, path, line, mode)


TYPESCRIPT = BodyBinding(extract, validate_component, validate_text)


# Preserve none and pending markers through the canonical model. Only values
# that need a host capability are refused here.
UNSUPPORTED_FIELDS = {
    "dataclass_invariants": "dataclass_invariants",
    "expected_exceptions": "expected_exceptions",
    "internal_helpers": "internal",
    "serves_as": "serves_as",
    "consumes_via_dict": "consumes_via_dict",
    "declares_attributes": "declares_attributes",
    "mocks": "mocks",
}


def parse(
    text: str,
    path: str,
    *,
    mode: StrictnessMode = StrictnessMode.DEV,
    warnings: list[S0maError] | None = None,
) -> S0maModule:
    # Reject unsupported file-backed CONSTANTs before the shared parser tries
    # to resolve their paths against a diagnostic (project-relative) filename.
    for declaration in parser._split_declarations(text, path):
        if declaration.decl_type == "cell" and "content" in declaration.fields:
            raise ValueError(f"{path}:{declaration.start_line}: unsupported TypeScript file embed")
    module, findings = parser.parse_s0ma_with_warnings(text, path, mode=mode, _binding=TYPESCRIPT)
    if warnings is not None:
        warnings.extend(findings)
    if (
        module.module.exports_helpers
        or any(h.inline for h in module.helpers)
        or module.integrations
        or module.axons
        or any(r.alias or r.is_from_import for r in module.module.requires)
        or module.module.soft_requires
        or module.module.deferred_requires
        or module.module.runtime_only_requires
    ):
        raise ValueError(f"{path}: unsupported declaration or external dependency")
    exceptions = {c.name for c in module.cells if c.kind.value == "EXCEPTION"}
    for nerve in module.nerves:
        for target in nerve.raises:
            if target not in exceptions:
                raise ValueError(
                    f"{path}: {nerve.name} raises {target}, expected a local EXCEPTION cell"
                )
    for decl in module.all_declarations:
        for key, spelling in UNSUPPORTED_FIELDS.items():
            if getattr(decl, key, None):
                raise ValueError(
                    f"{path}:{decl.location.start_line if decl.location else 1}: "
                    f"{getattr(decl, 'name', 'declaration')} uses unsupported "
                    f"TypeScript field {spelling}"
                )
    return module


def watcher_bindings(modules: dict[str, S0maModule]) -> dict[str, ResolvedWatches]:
    """Exactly the local function wiring checked in the virtual program."""
    context = ProjectContext(modules=list(modules.values()))
    bound = {}
    for name, m in modules.items():
        local = {n.name for n in m.nerves}
        for watcher in m.ganglia:
            if (
                watcher.scope.value != "FUNCTION_BOUNDARY"
                or not watcher.body
                or not set(watcher.observes) <= local
            ):
                raise ValueError(f"{name}: TypeScript watchers require local function targets")
            resolved = resolve_watches(
                watcher, name, context, function_targets=frozenset(f"{name}::{n}" for n in local)
            )
            if resolved.errors:
                raise resolved.errors[0]
            bound[f"{name}:{watcher.name}"] = resolved
    return bound


def unit(
    path: str,
    text: str,
    m: S0maModule,
    modules: dict[str, S0maModule],
    bound: dict[str, ResolvedWatches],
    installed: dict[str, dict[str, str]], *, jsx: bool = False,
) -> dict[str, Any]:
    name = m.module.name
    if (
        not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name)
        or name.lower().startswith("__npm_")
        or name.lower()
        in {
            "dispatch",
            "inspect",
            "host",
        }
    ):
        raise ValueError(f"{path}: reserved or invalid module name")
    starts = {d.start_line: d.body_start_line for d in parser._split_declarations(text, path)}
    rows: list[str] = []
    lines: list[int | None] = []
    parts: list[dict[str, object]] = []

    def emit(content: str, start: int | None = None) -> None:
        for i, row in enumerate(content.split("\n")):
            rows.append(row)
            lines.append(None if start is None else start + i)

    for item in m.module.uses:
        dep, symbol = item.qualified_name.rsplit(".", 1)
        if dep not in modules:
            raise ValueError(f"{path}: missing module {dep}")
        provider = modules[dep]
        if symbol not in provider.module.exports:
            raise ValueError(f"{path}: {symbol} is not exported")
        type_only = any(c.name == symbol and c.kind.value == "MODEL" for c in provider.cells)
        binding = symbol if not item.alias else f"{symbol} as {item.alias}"
        emit(f'import {"type " if type_only else ""}{{ {binding} }} from "./{dep}.mjs";')

    requires = [r.module_path for r in m.module.requires]
    for package in requires:
        # The compiler emits the exact JSX helpers used. A second namespace
        # import would change the public spelling of inferred return types.
        if jsx and package == "s0maJsxRuntime":
            continue
        npm_import = installed.get(package, {})
        specifier = json.dumps(npm_import.get("from", f"./__npm_{package}.mjs"))
        match npm_import.get("kind", "namespace"):
            case "require":
                emit(f"import {package} = require({specifier});")
            case "default":
                emit(f"import {package} from {specifier};")
            case "type":
                emit(f"import type {{ {npm_import['name']} as {package} }} from {specifier};")
            case "named":
                emit(f"import {{ {npm_import['name']} as {package} }} from {specifier};")
            case "namespace":
                emit(f"import * as {package} from {specifier};")
            case _:
                raise ValueError(f"{path}: unknown npm binding {package}")
    for helper in m.helpers:
        if not helper.location or not helper.body or helper.name in m.module.exports:
            raise ValueError(f"{path}: expected a module-private helper function")
        emit(helper.body, starts[helper.location.start_line])
    wiring: dict[str, list[str]] = {}
    if m.ganglia:
        emit('import { observed } from "./dispatch.mjs";')
    for watcher in m.ganglia:
        watched = bound[f"{name}:{watcher.name}"].targets
        for target in dict.fromkeys(watcher.observes):
            wired = {
                "name": name + "::" + watcher.name,
                "watches": f"{name}::{target}" in watched,
            }
            wiring.setdefault(target, []).append(
                "{..." + json.dumps(wired) + ", evaluate: " + watcher.name + "}"
            )

    exports, records = [], []
    components: list[CellDecl | NerveDecl | GanglionDecl | TestDecl] = [
        *m.cells,
        *m.nerves,
        *m.ganglia,
        *m.tests,
    ]
    # Class declarations and constants have temporal dead zones. Keep their
    # relative definition order, including static field initializers.
    components.sort(key=lambda part: part.location.start_line if part.location else 0)
    for d in components:
        kind = (
            "TEST"
            if isinstance(d, TestDecl)
            else "GANGLION"
            if isinstance(d, GanglionDecl)
            else d.kind.value
        )
        if (
            d.location is None
            or not d.body
            or kind
            not in {
                "FUNCTION",
                "SERVICE",
                "ADAPTER",
                "MODEL",
                "CONSTANT",
                "EXCEPTION",
                "TEST",
                "GANGLION",
            }
        ):
            raise ValueError(f"{path}: unsupported component {d.name}")
        component_id = f"{name}::{d.name}"
        wrapped = d.name in wiring
        parts.append({"name": d.name, "kind": kind, "wrapped": wrapped})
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
    # An inferred registry array can pull private types into the declaration
    # surface of an unrelated export. Registry consumers inspect values by kind.
    registry = "export const __s0ma: { id: string; kind: string; value: unknown }[]"
    emit(registry + " = [" + ", ".join(records) + "];")
    return {
        "name": name,
        "path": path,
        "lines": lines,
        "parts": parts,
        "helpers": [h.name for h in m.helpers],
        "requires": requires,
        "lockedImports": {k: installed[k] for k in requires if k in installed},
        "text": "\n".join(rows) + "\n",
    }


def project_settings(source: Path) -> tuple[Path, StrictnessMode]:
    target = discover_target(source)
    if target is None:
        raise ValueError(f"{source}: no TypeScript project")
    if target.language != "typescript":
        raise ValueError(f"{target.root}: Python project, use s0ma directly")
    defaults: dict[str, object] = {
        "language": "typescript",
        "runtime": "node",
        "source_roots": ["src"],
        "test_roots": ["tests"],
        "build_dir": "build",
        "mode": "dev",
    }
    defaults["imports"] = target.settings.get("imports", {})
    defaults["mode"] = target.settings.get("mode", "dev")
    for key, value in target.settings.items():
        if defaults.get(key) != value:
            raise ValueError(
                f"{target.root}: unsupported experiment setting {key}={value!r}. "
                f"This preview supports {defaults[key]!r}."
            )
    return target.root, StrictnessMode(defaults["mode"])


def project(source: Path) -> Path:
    return project_settings(source)[0]


@dataclass(frozen=True)
class CompilerProfile:
    checked_indexes: bool = False
    libs: tuple[str, ...] = ()
    neutral: bool = False
    jsx: bool = False

    @property
    def node_types(self) -> bool:
        return not self.neutral and "dom" not in self.libs

    def versions(self) -> dict[str, str]:
        result = {}
        if self.checked_indexes:
            result["noUncheckedIndexedAccess"] = "true"
        if self.jsx:
            result["jsx"] = "react-jsx"
        if self.neutral:
            result["types"] = "none"
        if self.libs:
            result["lib"] = ",".join(self.libs)
        return result


def standard_libs(value: object) -> tuple[str, ...]:
    """Restrict the virtual compiler to explicit, bundled standard libraries."""
    if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
        raise ValueError("tsconfig.json: expected a lib array")
    libs = tuple(str(v).lower() for v in value)
    if libs[0] not in ("es2020", "es2021", "es2022") or libs[1:] not in (
        (), ("dom",), ("dom", "dom.iterable"),
    ):
        raise ValueError("tsconfig.json: unsupported lib selection")
    return libs


def validate_tsconfig(root: Path) -> CompilerProfile:
    config = root / "tsconfig.json"
    if config.is_symlink():
        raise ValueError("tsconfig.json must be a regular file in the project")
    if not config.exists():
        return CompilerProfile()
    data = json.loads(config.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.keys() - {"compilerOptions"}:
        raise ValueError("tsconfig.json supports only compilerOptions")
    return validate_compiler_options(data.get("compilerOptions", {}))


def validate_compiler_options(supplied: object) -> CompilerProfile:
    # The virtual compiler always uses these settings. Never load a plugin,
    # follow extends or use a tsconfig to expand the approved input files.
    options: dict[str, Any] = {
        "strict": True,
        "target": "ES2022",
        "module": "NodeNext",
        "moduleResolution": "NodeNext",
        "sourceMap": True,
        "jsx": "react-jsx",
        "declaration": True,
        "noEmitOnError": True,
        "types": [],
    }
    if not isinstance(supplied, dict):
        raise ValueError("tsconfig.json compilerOptions must be an object")
    libs = standard_libs(supplied["lib"]) if "lib" in supplied else ()
    if libs:
        options["lib"] = supplied["lib"]
    checked = supplied.get("noUncheckedIndexedAccess", False)
    if not isinstance(checked, bool):
        raise ValueError("tsconfig.json: noUncheckedIndexedAccess must be boolean")
    options["noUncheckedIndexedAccess"] = checked
    for key, value in supplied.items():
        if (
            key not in options
            or type(value) is not type(options[key])
            or (
                value != options[key]
                and not (isinstance(value, str) and value.casefold() == options[key].casefold())
            )
        ):
            raise ValueError(f"tsconfig.json: unsupported compiler option {key}={value!r}")
    return CompilerProfile(
        checked, libs, bool(libs) and "types" in supplied, "jsx" in supplied,
    )


def source_files(root: Path) -> Iterator[Path]:
    for folder in ("src", "tests"):
        base = root / folder
        if base.is_symlink():
            raise ValueError(f"{folder}: linked source root")
        for f in sorted(base.rglob("*.s0ma")):
            if not f.is_file() or f.is_symlink() or not f.resolve().is_relative_to(base.resolve()):
                raise ValueError(f"{f.name}: unsafe source path")
            if project(f) != root.resolve():
                raise ValueError(f"{f.name}: mixed project roots")
            yield f


NPM_LOCK = "npm.s0ma.lock"


def _dependencies(
    root: Path, names: set[str], profile: CompilerProfile, *,
    exports: dict[str, list[str]] | None = None
) -> tuple[dict[str, dict[str, str]], dict[str, str], dict[str, str]]:
    """Return installed bindings, inventory artifacts and virtual declarations."""
    if not names and not (
        profile.libs and profile.node_types and os.path.lexists(root / "package-lock.json")
    ):
        return {}, {}, {}
    target = discover_target(root)
    if target is None:
        raise ValueError("Cannot discover npm project")
    aliases = target.settings.get("imports", {})
    if not isinstance(aliases, dict):
        raise ValueError("Invalid s0ma.imports")
    if not aliases and not os.path.lexists(root / "package-lock.json"):
        return {}, collect(root, names), {}
    bindings: dict[str, dict[str, str]] = {}
    for key in sorted(names):
        value = aliases.get(key, key)
        bindings[key] = {"from": value, "kind": "namespace"} if isinstance(value, str) else value
    inventory, virtual = snapshot(root, bindings, node_types=profile.node_types)
    contents = encoded(inventory)
    if exports is not None:
        tools = toolchain().tools
        result = subprocess.run(
            [
                "node", "--experimental-vm-modules", "--experimental-import-meta-resolve",
                str(tools / "resolve.mjs"), str(root.resolve()),
            ],
            input=contents, capture_output=True, encoding="utf-8",
            timeout=25, cwd=tools, env=node_env(),
        )
        if result.returncode:
            raise ValueError(result.stderr[:2048])
        exports.update(json.loads(result.stdout))
    return bindings, {NPM_LOCK: contents}, virtual


@dataclass
class StaticAnalysis:
    """Exact parsed modules and symbol evidence from an uncached compilation."""

    modules: dict[str, S0maModule] = field(default_factory=dict)
    evidence: dict[str, dependency.ModuleEvidence] = field(default_factory=dict)


def compile_project(
    root: Path,
    *,
    mode: StrictnessMode | None = None,
    warnings: list[S0maError] | None = None,
    watcher_report: dict[str, Any] | None = None,
    analysis: StaticAnalysis | None = None,
    expected_profile: CompilerProfile | None = None,
) -> tuple[list[ModuleManifestEntry], dict[str, str]]:
    discovered, configured = project_settings(root)
    mode = mode or configured
    if discovered != root.resolve():
        raise ValueError("expected a project root")
    profile = validate_tsconfig(root)
    if expected_profile is not None and expected_profile != profile:
        raise ValueError("TypeScript compiler options changed before compilation.")
    modules: dict[str, S0maModule] = {}
    sources: dict[str, tuple[str, str]] = {}
    seen_names = set()
    for f in source_files(root):
        path = f.relative_to(root).as_posix()
        text = f.read_text(encoding="utf-8")
        m = parse(text, path, mode=mode, warnings=warnings)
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
                    raise ValueError(f"{name}: production cannot use test module {owner}")
    filenames = {name: pair[0] for name, pair in sources.items()}
    findings: list[S0maError] = []
    for name, module in modules.items():
        validator = IntraModuleValidator(mode=mode, filename=filenames[name])
        findings.extend(validator.validate_declarations(module))
    findings.extend(validate_docs(modules, filenames=filenames, mode=mode))
    findings.extend(check_release_doc_coverage(modules, filenames=filenames, mode=mode))
    for finding in findings:
        if finding.severity == "error":
            raise finding
        if warnings is not None:
            warnings.append(finding)
    bound = watcher_bindings(modules)
    names = {r.module_path for mod in modules.values() for r in mod.module.requires}
    runtime_exports: dict[str, list[str]] = {}
    installed, vendor, virtual = _dependencies(root, names, profile, exports=runtime_exports)
    units = [
        unit(*sources[n], m, modules, bound, installed, jsx=profile.jsx)
        for n, m in modules.items()
    ]
    if profile.libs:
        units[0]["libs"] = profile.libs
        units[0]["nodeTypes"] = profile.node_types
    if profile.jsx:
        if installed.get("s0maJsxRuntime") != {
            "kind": "namespace", "from": "react/jsx-runtime",
        }:
            raise ValueError("React JSX requires a locked s0maJsxRuntime namespace")
        units[0]["jsx"] = True
    if profile.checked_indexes:
        units[0]["checkedIndexes"] = True
    if NPM_LOCK in vendor:
        units[0]["npmFiles"] = virtual
        units[0]["npmExports"] = runtime_exports
    elif vendor:
        units[0]["vendor"] = {k: v for k, v in vendor.items() if k.endswith((".mjs", ".d.mts"))}
    examples: list[dict[str, Any]] = []
    for n, m in modules.items():
        for example in m.examples:
            if example.runs_in != "standalone" or not re.fullmatch(r"[A-Za-z_]\w*", example.name):
                raise ValueError("only standalone examples supported")
            path, text = sources[n]
            start = next(
                d.body_start_line
                for d in parser._split_declarations(text, path)
                if example.location is not None and d.start_line == example.location.start_line
            )
            if start is None:
                raise ValueError(f"{path}: missing example body")
            body = example.python_body
            examples.append(
                {
                    "name": f"{n}.example.{example.name}",
                    "path": path,
                    "example": True,
                    "text": body,
                    "lines": [start + i for i in range(len(body.splitlines()))],
                }
            )
    if not shutil.which("node"):
        raise ValueError("Node is missing. Put the tested Node 22.20.0 executable on PATH.")
    tools = toolchain().tools
    result = subprocess.run(
        ["node", str(tools / "analyze.mjs")],
        input=json.dumps(units + examples),
        text=True,
        capture_output=True,
        timeout=25,
        cwd=tools,
        env=node_env(),
        encoding="utf-8",
    )
    if result.returncode:
        raise ValueError(result.stderr)
    facts = json.loads(result.stdout)
    if "diagnostics" in facts:
        raise TypeScriptDiagnosticsError(facts["diagnostics"])
    for owner, mod in modules.items():
        for nerve in mod.nerves:
            for exc in nerve.raises:
                facts["edges"].append(
                    {
                        "source": f"{owner}::{nerve.name}",
                        "target": f"{owner}::{exc}",
                        "relation": "RAISES",
                        "origin": "raises_field",
                    }
                )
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
        evidence[name] = dependency.ModuleEvidence(frozenset(facts["references"][name]), relations)
    errors = dependency.resolve_dependencies(
        modules, mode=mode, filenames=filenames, check_imports=False, evidence=evidence
    )
    if errors:
        raise ValueError(
            "resolution or missing symbol evidence: " + str([e.message for e in errors])
        )
    if analysis is not None:
        analysis.modules.update(modules)
        analysis.evidence.update(evidence)
    files = facts["artifacts"]
    files.update(vendor)
    for unit_example in examples:
        files[unit_example["name"] + ".s0ma.map"] = encoded(
            {"source": unit_example["path"], "lines": unit_example["lines"]}
        )
    entries = []
    for u in units:
        name = u["name"]
        m = modules[name]
        path, text = sources[name]
        output = name + ".mjs"
        ir_name, mapping = name + ".s0ma.json", name + ".s0ma.map"
        authored = build_ir(
            m, source_file=path, source_text=text, transpiled_file=output
        ).to_dict()["edges"]["authored"]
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
        ir = build_ir(
            m, derived_edges=derived, source_file=path, source_text=text, transpiled_file=output
        ).to_dict()
        files[ir_name] = encoded(
            {
                "schema_version": TYPESCRIPT_ENVELOPE,
                "language": "typescript",
                "runtime": "node",
                "model": ir,
            }
        )
        files[mapping] = encoded({"source": path, "lines": u["lines"]})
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
    if watcher_report is not None:
        from s0ma_dsl.graph_export import source_watchers

        watcher_report.update(source_watchers(modules, filenames, bound=bound))
    return entries, files


def dependency_order(entries: list[ModuleManifestEntry], files: dict[str, str]) -> list[str]:
    """Stable dependency-first order, checked independently by the Node host."""
    requires: dict[str, list[str]] = {}
    for entry in entries:
        model = json.loads(files[entry.ir])["model"]
        uses = model["imports"]["uses"].get("value") or []
        requires[entry.name] = sorted({item.split(".")[0] for item in uses})
    active: set[str] = set()
    ordered: dict[str, None] = {}

    def visit(name: str) -> None:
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


def tool_versions() -> dict[str, str]:
    """Bind the whole program to the actual tools, including unversioned preview edits."""
    binding = toolchain()
    if not shutil.which("node"):
        raise ValueError("Node is missing. Put the tested Node 22.20.0 executable on PATH.")
    paths = [
        Path(__file__),
        binding.tools / "analyze.mjs",
        binding.tools / "resolve.mjs",
        binding.tools / "commonjs.mjs",
        Path(__file__).with_name("locked.py"),
        *(binding.runtime / name for name in ("host.mjs", "inspect.mjs", "dispatch.mjs")),
    ]
    return {
        "node": subprocess.check_output(
            ["node", "--version"], text=True, timeout=5, env=node_env(), cwd=binding.tools
        ).strip(),
        "typescript": TS_VERSION,
        "dsl": __version__,
        "binding": compute_file_hash(
            encoded(
                {path.name: compute_file_hash(path.read_text(encoding="utf-8")) for path in paths}
            )
        ),
    }


def _sources_unchanged(root: Path, entries: list[ModuleManifestEntry]) -> bool:
    expected = {entry.source: entry.source_hash for entry in entries}
    return expected == {
        f.relative_to(root).as_posix(): compute_file_hash(f.read_text(encoding="utf-8"))
        for f in source_files(root)
    }


def build(
    root: Path,
    dest: Path,
    *,
    replace: bool = False,
    no_cache: bool = False,
    mode: StrictnessMode | None = None,
    warnings: list[S0maError] | None = None,
    analysis: StaticAnalysis | None = None,
) -> dict[str, Any]:
    if not replace and (dest.exists() or dest.is_symlink()):
        raise FileExistsError(f"{dest}: choose a new build directory")
    require_unlocked(dest)
    previous = prior_build(dest)
    discovered, configured = project_settings(root)
    if discovered != root.resolve():
        raise ValueError("expected a project root")
    mode = mode or configured
    versions = tool_versions()
    profile = validate_tsconfig(root)
    versions.update(profile.versions())
    if previous is not None:
        verify_inventory(dest)
        # Freshness covers src, tests and every pinned npm input. An edit
        # to a body, declaration or wiring invalidates the whole program.
        if analysis is None and not no_cache and dest.parent.resolve() == root.resolve():
            cached: dict[str, Any] = json.loads((dest / "build.s0ma.json").read_bytes())
            if (
                cached.get("cacheable") is True
                and cached.get("toolchain") == versions
                and cached.get("mode") == mode.value
                and freshness(root, dest)["status"] == "fresh"
            ):
                require_unlocked(dest)
                if prior_build(dest) != previous:
                    raise ValueError("Build changed during verification. Run s0ma build again.")
                return cached
    findings: list[S0maError] = []
    entries, files = compile_project(
        root, mode=mode, warnings=findings, analysis=analysis, expected_profile=profile
    )
    if warnings is not None:
        warnings.extend(findings)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as scratch:
        staging = Path(scratch) / "build"
        staging.mkdir()
        manifest = write_build(
            entries,
            files,
            staging,
            configured=configured,
            mode=mode,
            versions=versions,
            cacheable=not findings,
        )
        verify_inventory(staging)
        if NPM_LOCK in files:
            previous_imports = json.loads(files[NPM_LOCK])["imports"]
            _, inputs, _ = _dependencies(root, set(previous_imports), profile)
            if inputs.get(NPM_LOCK) != files[NPM_LOCK]:
                raise ValueError("npm inputs changed during compilation. Run s0ma build again.")
        if validate_tsconfig(root) != profile:
            raise ValueError("TypeScript compiler options changed during compilation.")
        if project_settings(root) != (discovered, configured) or not _sources_unchanged(
            root, entries
        ):
            raise ValueError("TypeScript inputs changed during compilation. Run s0ma build again.")
        publish(staging, dest, expected=previous)
        return manifest


def verify_inventory(dest: Path) -> None:
    """Run the trusted installed verifier, never a script from the build."""
    result = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            'import { verifyArtifacts } from "./host.mjs"; '
            "verifyArtifacts(new URL(process.argv[1]));",
            dest.resolve().as_uri() + "/",
        ],
        capture_output=True,
        encoding="utf-8",
        timeout=15,
        cwd=toolchain(compiler=False).runtime,
        env=node_env(),
    )
    if result.returncode:
        raise ValueError(result.stderr[:2048])


def write_build(
    entries: list[ModuleManifestEntry],
    files: dict[str, str],
    dest: Path,
    *,
    configured: StrictnessMode,
    mode: StrictnessMode,
    versions: dict[str, str],
    cacheable: bool,
) -> dict[str, Any]:
    binding = toolchain()
    for filename, data in files.items():
        if Path(filename).name != filename or filename in {"", ".", ".."} or "\\" in filename:
            raise ValueError("Invalid output filename")
        (dest / filename).write_bytes(data.encode())
    for runtime in ("dispatch.mjs", "inspect.mjs", "host.mjs"):
        shutil.copyfile(binding.runtime / runtime, dest / runtime)
    refs = emit_self_context_artifacts(dest, entries)
    manifest = {
        "schema": SCHEMA,
        "language": "typescript",
        "runtime": "node",
        "mode": mode.value,
        "configured_mode": configured.value,
        "toolchain": versions,
        "cacheable": cacheable,
        "topological_import_order": dependency_order(entries, files),
        "modules": [e.to_dict() for e in entries],
        "self_context": refs.to_dict(),
        "hashes": {p.name: compute_file_hash(p.read_bytes()) for p in dest.iterdir()},
    }
    (dest / "build.s0ma.json").write_bytes(encoded(manifest).encode())
    return manifest


def freshness(root: Path, dest: Path) -> dict[str, Any]:
    """Inspect source and inventory drift without importing any built application."""
    if dest.is_symlink():
        raise ValueError("Linked TypeScript build directory")
    root, dest = root.resolve(), dest.resolve()
    if dest.parent != root:
        raise ValueError("view expects a build directly under its project")
    if prior_build(dest) is None:
        raise ValueError("No build found. Run s0ma build first.")
    raw = json.loads((dest / "build.s0ma.json").read_text(encoding="utf-8"))
    if (raw["schema"], raw["language"], raw["runtime"]) != (
        SCHEMA,
        "typescript",
        "node",
    ):
        raise ValueError("wrong target")
    try:
        modules = tuple(ModuleManifestEntry(**data) for data in raw["modules"])
        for entry in modules:
            if (
                not re.fullmatch(r"[A-Za-z_]\w*", entry.name)
                or entry.ir != entry.name + ".s0ma.json"
            ):
                raise ValueError("invalid TypeScript module name or IR")
            if not isinstance(entry.source, str) or "\\" in entry.source:
                raise ValueError("invalid source path")
    except (KeyError, TypeError) as exc:
        raise ValueError("Malformed TypeScript module inventory") from exc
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
    packages: set[str] = set()
    for m in modules:
        path = dest / m.ir
        if path.is_symlink() or compute_file_hash(path.read_bytes()) != raw["hashes"][m.ir]:
            raise ValueError("IR drift")
        document = json.loads(path.read_bytes())
        if not isinstance(document, dict) or document.get("schema_version") != TYPESCRIPT_ENVELOPE:
            raise ValueError("Expected TypeScript IR. Rebuild the project.")
        model = inspection_model(document)
        imports = model.get("imports")
        if not isinstance(imports, dict) or not isinstance(imports.get("requires"), dict):
            raise ValueError("Malformed import inventory")
        names = imports["requires"].get("value") or []
        if not isinstance(names, list) or any(not isinstance(n, str) for n in names):
            raise ValueError("Malformed package list")
        packages.update(names)
        module = model.get("module")
        if not isinstance(module, dict) or module.get("name") != m.name:
            raise ValueError("TypeScript IR identity mismatch. Rebuild the project.")
    config = validate_tsconfig(root)
    metadata = BuildManifest(SCHEMA, root.name, dest.name, "experiment", modules=modules)
    freshness = inventory_freshness(metadata, root)
    profile = raw.get("toolchain", {})
    expected = config.versions()
    if not isinstance(profile, dict) or any(
        profile.get(key) != expected.get(key)
        for key in ("noUncheckedIndexedAccess", "lib", "types", "jsx")
    ):
        freshness["status"] = "stale"
        freshness["stale_modules"] = sorted(m.name for m in modules)
    if packages or NPM_LOCK in raw["hashes"]:
        _, dependencies, _ = _dependencies(root, packages, config)
        if any(
            compute_file_hash(content.encode()) != raw["hashes"].get(name)
            for name, content in dependencies.items()
        ):
            freshness["status"] = "stale"
            freshness["stale_modules"] = sorted(m.name for m in modules)
    _, configured = project_settings(root)
    if raw.get("configured_mode") != configured.value or raw.get("mode") not in {
        item.value for item in StrictnessMode
    }:
        freshness["status"] = "stale"
        freshness["stale_modules"] = sorted(m.name for m in modules)
    existing = {entry.source for entry in modules}
    additions = {
        f.stem for f in source_files(root) if f.relative_to(root).as_posix() not in existing
    }
    if additions:
        freshness["stale_modules"] = sorted(set(freshness["stale_modules"]) | additions)
        freshness["status"] = "stale"
    return freshness


def view(root: Path, dest: Path) -> dict[str, Any]:
    from s0ma_dsl.graph_export import collect_graph

    verify_inventory(dest)
    status = freshness(root, dest)
    graph = collect_graph(dest, detail="full")
    graph["freshness"] = status
    return graph


def scaffold(destination: Path, *, mode: StrictnessMode = StrictnessMode.DEV) -> None:
    if destination.exists() or destination.is_symlink():
        raise ValueError(f"{destination} already exists. Choose a new directory.")
    template = toolchain(compiler=False).tools / "fixtures/shop"
    sources = list(source_files(template))
    if not sources:
        raise ValueError("Missing TypeScript service template")
    destination.mkdir(parents=True)
    package = destination / "package.json"
    shutil.copyfile(template / "package.json", package)
    if mode is not StrictnessMode.DEV:
        data = json.loads(package.read_bytes())
        data["s0ma"]["mode"] = mode.value
        package.write_bytes(encoded(data).encode())
    for source in sources:
        target = destination / source.relative_to(template)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


class TypeScriptDiagnosticsError(ValueError):
    def __init__(self, findings: list[dict[str, Any]]) -> None:
        self.findings = findings
        super().__init__(encoded(findings))

    def describe(self) -> Iterator[str]:
        for item in self.findings:
            label = "generated " if item["generated"] else ""
            yield (
                f"{label}{item['file']}:{item['line']}:{item['column']}: "
                f"TS{item['code']} {item['text']}"
            )
