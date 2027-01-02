"""Draft a separate, buildable Node project from a closed set of TypeScript modules."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from s0ma_dsl.errors import S0maError
from s0ma_dsl.typescript import perimeter
from s0ma_dsl.typescript.compiler import build, encoded
from s0ma_dsl.typescript.migration_graph import select, target_path
from s0ma_dsl.typescript.project_migration import ProjectInputs, javascript_path
from s0ma_dsl.typescript.toolchain import node_env, toolchain
from s0ma_dsl.typescript.workspace import Workspace

_PENDING = 'pending("Confirm behavior with the owner before promotion")'
_EXTENSIONS = {".ts", ".mts", ".cts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".s0ma"}
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")


def _sources(source: Path) -> dict[str, bytes]:
    """Only inspect regular inputs. Never silently drop an unsupported code file."""
    files: dict[str, bytes] = {}
    total = 0
    base = source if source.is_dir() else source.parent
    todo = [source]
    while todo:
        item = todo.pop()
        if item.is_symlink() or getattr(item, "is_junction", lambda: False)():
            raise ValueError(f"{item}: linked inputs are unsupported")
        if item.is_dir():
            todo.extend(
                p for p in sorted(item.iterdir(), reverse=True)
                if p.name not in (".git", "node_modules")
            )
        elif item == source or item.suffix.lower() in _EXTENSIONS:
            if not item.is_file():
                raise ValueError(f"{item}: expected a regular source file")
            total += item.stat().st_size
            if len(files) >= 256 or total > 8 * 1024 * 1024:
                raise ValueError("Select a smaller leaf (at most 256 files and 8 MiB)")
            files[item.relative_to(base).as_posix()] = item.read_bytes()
    if not files:
        raise ValueError(f"{source}: no TypeScript sources found")
    return files


def _analyze(request: object) -> dict[str, Any]:
    tools = toolchain().tools
    result = subprocess.run(
        ["node", str(tools / "migration.mjs")],
        input=json.dumps(request), capture_output=True, encoding="utf-8",
        timeout=45, cwd=tools, env=node_env(),
    )
    if result.returncode:
        raise ValueError(result.stderr[:2048])
    response: dict[str, Any] = json.loads(result.stdout)
    return response


def _field(names: list[str]) -> str:
    return "[" + ", ".join(names) + "]" if names else "none"


def _declaration(part: dict[str, Any]) -> str:
    name, kind = part["name"], part["kind"]
    if not _IDENTIFIER.fullmatch(name) or name == "__s0ma":
        raise ValueError(f"unsupported or reserved declaration name {name!r}")
    access = "PUBLIC" if part["exported"] else "INTERNAL"
    if kind == "HELPER":
        header = f"helper {name} :: DOMAIN\n    intent: {_PENDING}"
    elif kind in {"MODEL", "CONSTANT"}:
        header = f"""cell {name} :: DOMAIN
    kind: {kind}
    visibility: {access}
    intent: {_PENDING}
    schema: {_PENDING}
    invariants: none
    covered_by: none"""
    elif kind in {"FUNCTION", "SERVICE"}:
        header = f"""nerve {name} :: DOMAIN
    kind: {kind}
    visibility: {access}
    intent: {_PENDING}
    expects: {_PENDING}
    guarantees: {_PENDING}
    forbids: {_PENDING}
    evaluates_at: FUNCTION_BOUNDARY
    provides: none
    returns: none
    raises: none
    interface: none
    latency_ms: none
    depends_on: none
    internal: none
    expected_exceptions: none
    consumes_via_dict: none
    declares_attributes: none
    covered_by: none"""
    else:
        raise ValueError(f"unsupported declaration {kind}")
    body = "\n".join("    " + row if row else "" for row in part["body"].split("\n"))
    return f"{header}\n    ---\n{body}"


def _render(
    item: dict[str, Any],
    modules: dict[str, str],
    exports: list[str],
    models: set[tuple[str, str]],
) -> tuple[str, dict[str, str]]:
    path = item["path"]
    requires = []
    uses = []
    targets = {}
    for ref in item["imports"]:
        if not ref["from"].startswith("."):
            requires.append(ref["alias"])
            targets[ref["from"]] = ref["from"]
            continue
        key = target_path(path, ref["from"], modules)
        if key is None or not _IDENTIFIER.fullmatch(ref["alias"]):
            raise ValueError(f"{path}: unsupported relative import {ref['from']}")
        if ref["typeOnly"] and (key, ref["symbol"]) not in models:
            raise ValueError(f"{path}: only MODEL and class imports can be type-only")
        targets[ref["from"]] = f"./{modules[key]}.mjs"
        use = f"{modules[key]}.{ref['symbol']}"
        if ref["alias"] != ref["symbol"]:
            use += " as " + ref["alias"]
        uses.append(use)
    header = f"""module {modules[path]}
    layer: DOMAIN
    version: 0.1.0
    intent: {_PENDING}
    exports: {_field(exports)}
    requires: {_field(requires)}
    uses: {_field(uses)}
    soft_requires: none
    runtime_only_requires: none
    deferred_requires: none
    exports_helpers: none"""
    parts = [_declaration(part) for part in item["declarations"]]
    return "\n\n".join([header, *parts]) + "\n", targets


def _stage(
    stage: Path, files: list[dict[str, Any]], modules: dict[str, str], plan: dict[str, Any],
    project: ProjectInputs | None,
) -> None:
    (stage / "src").mkdir(parents=True)
    (stage / "tests").mkdir()
    settings: dict[str, Any] = {"language": "typescript", "runtime": "node", "mode": "migration"}
    if project:
        project.stage(stage, settings)
    else:
        package = {"private": True, "type": "module", "s0ma": settings}
        (stage / "package.json").write_bytes(encoded(package).encode())
    models = {
        (item["path"], part["name"])
        for item in files for part in item["declarations"] if part["kind"] in ("MODEL", "SERVICE")
    }
    targets = {}
    for item, entry in zip(files, plan["files"], strict=True):
        if item.get("barrel"):
            continue
        text, targets[item["path"]] = _render(item, modules, entry["exports"], models)
        (stage / entry["destination"]).write_bytes(text.encode())
    build(stage, stage / "build", no_cache=True)
    pairs = []
    for item in files:
        if item.get("barrel"):
            continue
        declaration = stage / "build" / (modules[item["path"]] + ".d.mts")
        pairs.append({
            "path": item["path"], "original": item["api"],
            "generated": declaration.read_text(encoding="utf-8"),
            "targets": targets[item["path"]],
            "defaultExport": item.get("defaultExport"),
            "defaultOnly": item.get("defaultOnly", False),
            "defaultBindings": item.get("defaultBindings", {}),
        })
    plan["blockers"].extend(_analyze({"compare": pairs})["blockers"])
    if not plan["blockers"]:
        if project:
            project.compatibility(stage, files, plan)
        plan["declarations_match"] = True
        receipt = {**plan, "applied": True}
        (stage / "s0ma-migration.json").write_bytes(encoded(receipt).encode())


def migrate(
    source: Path, output: Path | None, *, apply: bool, project: bool = False,
    source_root: str | None = None, test_root: str | None = None, register: bool = False,
    inventory_only: bool = False, incremental: bool = False, allow_initializers: bool = False,
    type_host: str | None = None, jsx: bool = False, split_deps: bool = False,
    bundler: bool = False, checked_indexes: bool = False, classes: bool = False,
    workspace_root: Path | None = None, keep_source: list[str] | None = None,
) -> dict[str, Any]:
    """Preview and apply run the same checks. Only a complete project may be published."""
    plan: dict[str, Any] = {
        "schema": "s0ma-typescript-migration@1-experiment",
        "files": [], "blockers": [], "applied": False, "declarations_match": False,
        "layer": "DOMAIN", "mode": "migration", "behavior_verified": False,
    }
    try:
        kept = set(keep_source or ())
        if kept and not incremental:
            raise ValueError("--keep-source requires --incremental")
        if split_deps and (not project or inventory_only or register):
            raise ValueError("--split-deps requires --project conversion")
        if jsx and not bundler:
            raise ValueError("--jsx requires --project --bundler")
        if type_host is not None and (
            not project or inventory_only or type_host not in ("node", "browser", "neutral")
        ):
            raise ValueError("--type-host requires --project and node, browser or neutral")
        if bundler and (not project or inventory_only):
            raise ValueError("--bundler requires --project conversion")
        if workspace_root is not None and (not project or inventory_only):
            raise ValueError("--workspace-root requires --project conversion")
        if classes and (not project or inventory_only):
            raise ValueError("--classes requires --project conversion")
        if checked_indexes and (not project or inventory_only):
            raise ValueError("--checked-indexes requires --project conversion")
        if allow_initializers and (not project or inventory_only):
            raise ValueError("--allow-initializers requires --project conversion")
        if incremental and (not project or inventory_only or register):
            raise ValueError(
                "Use --incremental with --project and without --inventory or --register"
            )
        if not project and (source_root is not None or test_root is not None
                            or register or inventory_only):
            raise ValueError("Use --project to select roots, inventory or register a project")
        if (register or inventory_only) and (apply or output is not None):
            raise ValueError("Inventory and registration cannot be combined with conversion")
        if apply and output is None:
            raise ValueError("--apply requires --output-dir NEW_DIRECTORY")
        if output is not None:
            if os.path.lexists(output) or not output.parent.is_dir():
                raise ValueError("Choose a new output directory under an existing directory")
            if output.resolve().is_relative_to(source.resolve()):
                raise ValueError("Choose an output directory outside the source")
        inputs = None
        if project:
            plan["schema"] = "s0ma-typescript-project-migration@1-experiment"
            roster, raw, tests = perimeter.inventory(
                source, "src" if source_root is None else source_root,
                "tests" if test_root is None else test_root,
            )
            if kept:
                if unknown := sorted(kept.difference(raw)):
                    raise ValueError(
                        f"--keep-source expects exact paths in the source inventory: {unknown}"
                    )
                plan["kept_sources"] = sorted(kept)
            inputs = ProjectInputs(
                source.resolve(), roster, raw, tests, incremental=incremental,
                checked_indexes=checked_indexes, bundler=bundler, type_host=type_host, jsx=jsx,
                split_deps=split_deps,
            )
            plan["roster"] = roster
            plan["registered"] = perimeter.registered(source, roster)
            if inventory_only:
                if register:
                    perimeter.register(source, roster)
                    plan["registered"] = True
                return plan
            if workspace_root is not None:
                inputs.workspace = Workspace(workspace_root, inputs.root, type_host=type_host)
                plan["workspace"] = inputs.workspace.receipt
            elif split_deps and (inputs.root / "package-lock.json").is_file():
                inputs.workspace = Workspace(
                    inputs.root, inputs.root, type_host=type_host, standalone=True,
                )
            if split_deps:
                plan["splitDependencies"] = True
            inputs.validate()
            if jsx:
                plan["jsx"] = "react-jsx"
            if type_host:
                plan["typeHost"] = type_host
                plan["lib"] = list(inputs.libs)
            if bundler:
                plan["moduleResolution"] = "bundler"
                plan["sourceModule"] = inputs.source_module
            plan["noUncheckedIndexedAccess"] = inputs.checked_indexes
        else:
            raw = _sources(source)
        sources = [
            # ECMAScript treats CR CRLF as two line terminators. Replacing
            # CRLF alone would leave a new CRLF and lose a template newline.
            {"path": path, "text": re.sub(r"\r\n?", "\n", data.decode("utf-8"))}
            for path, data in raw.items()
        ]
        if inputs:
            request: dict[str, Any] = {
                "sources": sources, "project": True, "packageType": inputs.package_type,
                "allowInitializers": allow_initializers, "aliases": inputs.aliases,
                "checkedIndexes": inputs.checked_indexes, "directTypes": incremental,
                "classes": classes, "bundler": bundler, "paths": inputs.paths, "jsx": jsx,
                "sourceModule": inputs.source_module, "libs": inputs.libs,
                "nodeTypes": type_host in (None, "node"),
            }
            if type_host == "node" and incremental:
                request["npmFiles"] = inputs.ambient_types()
            files = _analyze(request)["files"]
            if incremental:
                installed, types = inputs.available(
                    [item for item in files if item["path"] not in kept]
                )
                if inputs.unavailable:
                    plan["dependency_blockers"] = inputs.unavailable
                # Retry once without the closures containing invalid declarations.
                # A global conflict or an unsuccessful retry still fails closed.
                redirected: dict[str, dict[str, Any]] = {}
                for attempt in range(2):
                    if not installed:
                        break
                    query = {**request, "npmFiles": types, "probeDependencies": True}
                    if split_deps and bundler and not attempt:
                        query["projectTypes"] = {
                            # Other app roots can disappear after selection. Only
                            # the owner's own graph can supply a referenced global.
                            k: sorted(inputs.owned[k]) for k in sorted(installed)
                        }
                    probe = _analyze(query)
                    if not probe["dependencyErrors"]:
                        files = probe["files"]
                        for item in files:
                            if route := redirected.get(item["path"]):
                                item.setdefault("projected", route["text"])
                                item["rewrites"] = (
                                    route["normalized"] + route["rewrites"]
                                    + item.get("rewrites", [])
                                )
                        break
                    plan.setdefault("dependency_blockers", []).extend(probe["dependencyErrors"])
                    bad = set(probe["invalidDeclarations"])
                    keep = frozenset(k for k in installed if bad.isdisjoint(inputs.declarations[k]))
                    if attempt or keep == installed:
                        installed = frozenset()
                        break
                    if probe.get("proposals"):
                        redirected = inputs.redirect_types(
                            probe["proposals"], installed, keep, types, set(probe["ambient"]),
                        )
                        request["sources"] = [
                            {"path": s["path"], "text": redirected.get(s["path"], s)["text"]}
                            for s in sources
                        ]
                    installed = keep
                    types = {k: types[k] for spec in keep for k in inputs.declarations[spec]}
                for item in files:
                    if item["path"] in kept:
                        item["blockers"].append("kept in source by --keep-source")
                files, deferred = select(
                    files, installed=installed, declarations_only=inputs.declarations_only,
                )
                plan["schema"] = "s0ma-typescript-incremental-migration@1-experiment"
                plan["deferred"] = [
                    {"path": path, "reasons": reasons} for path, reasons in deferred.items()
                ]
                # Compile again in isolation. Excluded code must not supply
                # ambient declarations or otherwise influence this draft.
                selected = {item["path"]: item for item in files}
                request["directTypes"] = False
                request["sources"] = [
                    {"path": path, "text": selected[path].get("projected", source["text"])}
                    for source in sources if (path := source["path"]) in selected
                ]
            virtual = inputs.dependencies(files)
            for item in files:
                for rewrite in item.get("rewrites", []):
                    provider = rewrite.get("providerDeclaration")
                    if provider and virtual.get(provider) != inputs.redirect_evidence[provider]:
                        raise ValueError("Type provider changed after project selection")
            if inputs.bundle:
                key = "workspace" if workspace_root is not None else "npm"
                plan[key] = inputs.bundle.receipt
            if virtual or (incremental and files):
                files = _analyze({**request, "npmFiles": virtual})["files"]
                if incremental:
                    for item in files:
                        item["rewrites"] = selected[item["path"]].get("rewrites", [])
            if virtual:
                plan["imports"] = inputs.imports
        else:
            files = _analyze(sources)["files"]
        if project:
            plan["initializers"] = [
                {"path": item["path"], "name": part["name"], "line": part["line"]}
                for item in files for part in item["declarations"] if part.get("initializer")
            ]
            plan["import_rewrites"] = {
                item["path"]: item["rewrites"] for item in files if item.get("rewrites")
            }
        modules: dict[str, str] = {}
        seen: set[str] = set()
        for item in files:
            path = item["path"]
            if item.get("barrel"):
                plan["files"].append({
                    "path": path, "sha256": "sha256:" + hashlib.sha256(raw[path]).hexdigest(),
                    "module": None, "exports": item.get("exports", []),
                    "destination": "compat/" + javascript_path(path), "declarations": [],
                })
                plan["blockers"].extend(f"{path}: {reason}" for reason in item["blockers"])
                continue
            name = inputs.module(path, seen) if inputs else Path(path).stem.replace("-", "_")
            if not _IDENTIFIER.fullmatch(name) or name.lower() in seen:
                item["blockers"].append(f"invalid or duplicate module name {name!r}")
            seen.add(name.lower())
            modules[path] = name
            parts = item["declarations"]
            exports = [p["name"] for p in parts if p["exported"]]
            if not exports:
                item["blockers"].append("expected a named export")
            plan["files"].append({
                "path": path, "sha256": "sha256:" + hashlib.sha256(raw[path]).hexdigest(),
                "module": name, "exports": exports, "destination": f"src/{name}.s0ma",
                **{k: item[k] for k in ("defaultExport", "defaultOnly") if k in item},
                "declarations": [
                    {key: p[key] for key in ("name", "kind", "line")} for p in parts
                ],
            })
            plan["blockers"].extend(f"{path}: {reason}" for reason in item["blockers"])
        if not modules:
            plan["blockers"].append("Expected at least one implementation module")
        if plan["blockers"]:
            return plan
        parent = output.parent if apply and output is not None else None
        with tempfile.TemporaryDirectory(dir=parent, prefix="s0ma-migrate-") as temp:
            stage = Path(temp).resolve() / "project"
            _stage(stage, files, modules, plan, inputs)
            if not plan["blockers"] and inputs:
                inputs.check_unchanged()
                if register:
                    perimeter.register(source, inputs.roster)
                    plan["registered"] = True
            if not plan["blockers"] and apply and output is not None:
                if (not inputs and _sources(source) != raw) or os.path.lexists(output):
                    raise ValueError("Inputs or destination changed during migration")
                stage.rename(output)
                plan["applied"] = True
    except (ValueError, OSError, S0maError, subprocess.SubprocessError) as exc:
        plan["blockers"].append(str(exc))
    return plan
