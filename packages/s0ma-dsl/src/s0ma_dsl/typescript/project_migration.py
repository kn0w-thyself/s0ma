"""Inputs and compatibility files of a separate TypeScript project draft."""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from s0ma_dsl.typescript import jsonc, locked, perimeter
from s0ma_dsl.typescript.compiler import encoded, standard_libs, validate_compiler_options
from s0ma_dsl.typescript.dependencies import _entry
from s0ma_dsl.typescript.workspace import Bundle, Workspace

_FIELDS = ("dependencies", "devDependencies", "optionalDependencies",
           "peerDependencies", "peerDependenciesMeta")


def javascript_path(source: str) -> str:
    return re.sub(r"(?:ts|[jt]sx)$", "js", source)


def _write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(payload)


def _installed(root: Path, relative: str, digest: str) -> bytes:
    parent = root
    *parts, name = relative.split("/")
    for part in parts:
        parent = _entry(parent, part, directory=True)
    payload = locked._read(_entry(parent, name))
    if locked._digest(payload) != digest:
        raise ValueError(f"{relative}: npm input changed during migration")
    return payload


@dataclass
class ProjectInputs:
    root: Path
    roster: dict[str, Any]
    sources: dict[str, bytes]
    tests: dict[str, bytes]
    imports: dict[str, dict[str, str]] = field(default_factory=dict)
    workspace: Workspace | None = None
    bundle: Bundle | None = None
    declarations: dict[str, frozenset[str]] = field(default_factory=dict)
    unavailable: list[str] = field(default_factory=list)
    declarations_only: set[str] = field(default_factory=set)
    probe_roots: tuple[set[str], set[str]] | None = None
    redirect_evidence: dict[str, str] = field(default_factory=dict)
    owned: dict[str, frozenset[str]] = field(default_factory=dict)
    npm: dict[str, Any] = field(default_factory=dict)

    package_type: str = "module"
    out_dir: str | None = None
    bundler: bool = False
    incremental: bool = False
    checked_indexes: bool = False
    type_host: str | None = None
    jsx: bool = False
    split_deps: bool = False
    libs: tuple[str, ...] = field(default=(), init=False)
    source_module: str = field(default="ESNext", init=False)
    paths: dict[str, list[str]] = field(default_factory=dict, init=False)
    aliases: dict[str, str] = field(default_factory=dict, init=False)

    def validate(self) -> None:
        metadata = self.manifest()
        self.package_type = metadata.get("type", "commonjs")
        if self.package_type not in ("module", "commonjs") or "s0ma" in metadata:
            raise ValueError("Expected an ordinary Node project with type module or commonjs")
        if self.type_host:
            self.libs = ("es2022", "dom", "dom.iterable") if self.type_host == "browser" else (
                "es2022",
            )
        if self.bundler:
            self.package_type = "module"
        if not self.incremental and ("bin" in metadata or "imports" in metadata):
            raise ValueError("package.json: bin and internal imports need manual migration")
        if self.jsx:
            outputs: set[str] = set()
            for path in self.sources:
                if not path.endswith((".tsx", ".jsx", ".ts")):
                    continue
                js = javascript_path(path).casefold()
                if js in outputs:
                    raise ValueError(f"{path}: ambiguous JSX output {js}")
                outputs.add(js)
        for entry in self.roster["files"]:
            path = entry["path"]
            if entry["role"] == "asset" and Path(path).name.lower() == "package.json":
                raise ValueError(f"{path}: nested package boundaries are unsupported")
        if self.incremental:
            self._incremental_options()
        else:
            self._layout()
        if not self.sources:
            raise ValueError("No TypeScript implementations under the source root")

    def _bundler_options(self, opts: dict[str, Any]) -> None:
        if self.jsx:
            if (
                str(opts.get("jsx", "react-jsx")).lower() != "react-jsx"
                or opts.get("jsxImportSource", "react") != "react"
                or "jsxFactory" in opts or "jsxFragmentFactory" in opts
                or opts.get("checkJs") is False and any(p.endswith(".jsx") for p in self.sources)
            ):
                raise ValueError("--jsx requires React automatic JSX and checked JavaScript")
            for key in ("jsx", "jsxImportSource", "allowJs", "checkJs"):
                opts.pop(key, None)
        kinds = {s.lower(): s for s in ("ES2015", "ES2020", "ES2022", "ESNext", "Preserve")}
        module = str(opts.get("module", "ESNext")).lower()
        if (
            module not in kinds
            or str(opts.get("moduleResolution", "bundler")).lower() != "bundler"
            or any(k in opts for k in ("customConditions", "moduleSuffixes", "rootDirs"))
            or opts.get("resolvePackageJsonExports") is False
        ):
            raise ValueError("--bundler requires ESM or Preserve and default Bundler conditions")
        self.source_module = kinds[module]

        # Literal virtual paths only, anchored to the declared project. A
        # prefix must not silently turn into a similarly named npm package.
        base = opts.get("baseUrl", ".")
        root = self.roster["source_root"]
        if not isinstance(base, str) or PurePosixPath(base).as_posix() not in (".", root):
            raise ValueError("--bundler requires a project or source root baseUrl")
        paths = opts.get("paths", {})
        if not isinstance(paths, dict):
            raise ValueError("--bundler requires a paths object")
        for key, values in paths.items():
            if self.jsx and key in ("react/*", "react/jsx-runtime"):
                raise ValueError("Cannot remap the automatic JSX runtime")
            if (
                not re.fullmatch(r"[A-Za-z0-9_@~$#-][A-Za-z0-9_@~$#./-]*(?:/\*)?", key)
                or not isinstance(values, list) or not values
            ):
                raise ValueError(f"Unsupported bundler paths pattern {key!r}")
            self.paths[key] = []
            for value in values:
                if (
                    not isinstance(value, str) or "\\" in value or ":" in value
                    or ".." in value.split("/") or value.count("*") != key.count("*")
                    or ("*" in value and not value.endswith("/*"))
                ):
                    raise ValueError(f"Unsupported bundler path {value!r}")
                target = PurePosixPath(base, value)
                if not target.is_relative_to(root) or "node_modules" in target.parts:
                    raise ValueError(f"Bundler path {value!r} is outside {root}")
                self.paths[key].append(target.as_posix())

    def _host_options(self, opts: dict[str, Any]) -> None:
        if "lib" not in opts:
            return
        if not self.type_host:
            if self.incremental:
                return
            raise ValueError("Use --type-host to select standard libraries")
        libs = standard_libs(opts.pop("lib"))
        if ("dom" in libs) != (self.type_host == "browser"):
            raise ValueError("The configured lib conflicts with --type-host")
        self.libs = libs

    def _incremental_options(self) -> None:
        """Use direct source-root mappings and checked indexes without loading plugins."""
        if not (self.root / "tsconfig.json").exists():
            return
        try:
            path = _entry(self.root, "tsconfig.json")
            config = jsonc.loads(locked._read(path).decode("utf-8"))
        except (OSError, ValueError):
            return
        opts = config.get("compilerOptions")
        if not isinstance(opts, dict):
            return
        self._host_options(opts)
        if opts.get("noUncheckedIndexedAccess") is True:
            self.checked_indexes = True
        if self.bundler:
            self._bundler_options(opts)
            return
        paths = opts.get("paths")
        if "extends" in config or opts.get("baseUrl", ".") not in (".", "./"):
            return
        if not isinstance(paths, dict):
            return
        root = self.roster["source_root"]
        self.aliases = {
            prefix: root + "/" for prefix in ("@/", "~/")
            if paths.get(prefix + "*") in ([root + "/*"], ["./" + root + "/*"])
            and not any(k.startswith(prefix) and k != prefix + "*" for k in paths)
        }

    def _layout(self) -> None:
        """Match the explicit perimeter, without inheriting compiler plugins or globs."""
        if not (self.root / "tsconfig.json").exists():
            return
        path = _entry(self.root, "tsconfig.json")
        try:
            config = jsonc.loads(locked._read(path).decode("utf-8-sig"))
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
        if config.keys() - {"include", "compilerOptions"}:
            raise ValueError(f"{path}: expected only include and compilerOptions")
        root = self.roster["source_root"]
        include = config.get("include", [root])
        if (
            not isinstance(include, list) or len(include) != 1 or not isinstance(include[0], str)
            or PurePosixPath(include[0]).as_posix() not in {root, root + "/**/*"}
        ):
            raise ValueError(f"{path}: include must match the selected source root {root}")
        opts = config.get("compilerOptions", {})
        if not isinstance(opts, dict):
            raise ValueError(f"{path}: expected a compilerOptions object")
        self._host_options(opts)
        if self.bundler:
            self._bundler_options(opts)
            opts.pop("module", None)
            opts.pop("moduleResolution", None)
            opts.pop("baseUrl", None)
            opts.pop("paths", None)
            if opts.get("noEmit") is True:
                opts.pop("noEmit")
        if "outDir" in opts and "rootDir" not in opts:
            raise ValueError(f"{path}: set rootDir to {root} explicitly when using outDir")
        declared = opts.pop("rootDir", root)
        if not isinstance(declared, str) or PurePosixPath(declared).as_posix() != root:
            raise ValueError(f"{path}: rootDir must match the selected source root {root}")
        if "outDir" in opts:
            out = opts.pop("outDir")
            if not isinstance(out, str) or not re.fullmatch(r"(?:\./)?[\w-]+(?:/[\w-]+)*/?", out):
                raise ValueError(f"{path}: expected a relative outDir")
            folder = PurePosixPath(out)
            if "node_modules" in (part.casefold() for part in folder.parts):
                raise ValueError(f"{path}: node_modules is reserved")
            for key in ("source_root", "test_root"):
                perimeter._require_disjoint(folder, PurePosixPath(self.roster[key]))
            self.out_dir = folder.as_posix()
        self.checked_indexes |= validate_compiler_options(opts).checked_indexes

    def manifest(self) -> dict[str, Any]:
        path = _entry(self.root, "package.json")
        return locked._object(locked._text(locked._read(path), path), path)

    def _snapshot(
        self, imports: dict[str, dict[str, str]],
    ) -> tuple[dict[str, Any], dict[str, str]]:
        return locked.snapshot(self.root, imports, node_types=self.type_host in (None, "node"))

    def _resolve(
        self, workspace: Workspace, roots: set[str], runtime: set[str],
    ) -> Bundle:
        return workspace.resolve(roots, runtime=runtime & roots if self.split_deps else None)

    def _bundle(self, workspace: Workspace) -> Bundle:
        names = {key: locked._package_name(key, v["from"]) for key, v in self.imports.items()}
        live = {names[key] for key, value in self.imports.items() if value["kind"] != "type"}
        return self._resolve(workspace, set(names.values()), live)

    def ambient_types(self) -> dict[str, str]:
        if self.workspace:
            return self._resolve(self.workspace, set(), set()).types()
        if (self.root / "package-lock.json").is_file():
            return self._snapshot({})[1]
        return {}

    def available(
        self, files: list[dict[str, Any]]
    ) -> tuple[frozenset[str], dict[str, str]]:
        """Probe the lock only for possible candidates. Re-pin the final selection together."""
        if not self.workspace and not (self.root / "package-lock.json").is_file():
            return frozenset(), {}
        packages: dict[str, set[str]] = {}
        runtime: set[str] = set()
        types_only: set[str] = set()
        for item in files:
            if any(not re.match(r"line \d+: TS\d+:", issue) for issue in item["blockers"]):
                continue
            for ref in item["imports"]:
                spec = ref["from"]
                if spec.startswith("."):
                    continue
                try:
                    name = locked._package_name("probe", spec)
                except ValueError:
                    continue
                packages.setdefault(name, set()).add(spec)
                (types_only if ref["typeOnly"] else runtime).add(name)
        if self.workspace:
            return self._probe_workspace(self.workspace, packages, runtime, types_only)
        available = set()
        virtual: dict[str, str] = {}
        remaining = locked.MAX_TYPES_BYTES
        for name, imports in sorted(packages.items()):
            try:
                binding = {"from": name, "kind": "namespace"}
                _, types = self._snapshot({"probe": binding})
            except (ValueError, OSError):
                continue
            size = sum(len(v.encode()) for k, v in types.items() if k not in virtual)
            if size > remaining:
                continue
            if any(k in virtual and virtual[k] != v for k, v in types.items()):
                self.unavailable.append(f"{name}: conflicting declaration installations")
                continue
            remaining -= size
            keys = frozenset(types)
            self.declarations.update(dict.fromkeys(imports, keys))
            available.update(imports)
            virtual.update(types)
        return frozenset(available), virtual

    def _probe_workspace(
        self, workspace: Workspace, packages: dict[str, set[str]],
        runtime: set[str], types_only: set[str],
    ) -> tuple[frozenset[str], dict[str, str]]:
        # Joint resolution assigns one stable virtual path per installation.
        candidates = set(packages)
        if not candidates:
            return frozenset(), {}
        try:
            bundle = self._resolve(workspace, candidates, runtime)
        except (ValueError, OSError):
            candidates.clear()
            for name in sorted(packages):
                try:
                    bundle = self._resolve(workspace, candidates | {name}, runtime)
                except (ValueError, OSError) as exc:
                    if not self.split_deps:
                        self.unavailable.append(f"{name}: {exc}")
                        continue
                    role = "runtime" if name in runtime else "declarations"
                    self.unavailable.append(f"{name} ({role}): {exc}")
                    if name not in runtime or name not in types_only:
                        continue
                    # Different files can use the same package in different roles.
                    # A successful declaration retry must never authorize a value import.
                    runtime.remove(name)
                    try:
                        bundle = self._resolve(workspace, candidates | {name}, runtime)
                    except (ValueError, OSError) as failed:
                        self.unavailable.append(f"{name} (declarations): {failed}")
                        continue
                candidates.add(name)
            if not candidates:
                return frozenset(), {}
        self.declarations = {
            spec: bundle.closures[name] for name in candidates for spec in packages[name]
        }
        if self.split_deps:
            self.probe_roots = (candidates, runtime)
            self.owned = {
                spec: bundle.owned[name] for name in candidates for spec in packages[name]
            }
            self.declarations_only = {
                spec for name in candidates - runtime for spec in packages[name]
            }
        return frozenset(self.declarations), bundle.types()

    def redirect_types(
        self, proposals: list[dict[str, Any]], installed: frozenset[str],
        keep: frozenset[str], types: dict[str, str], ambient: set[str],
    ) -> dict[str, dict[str, Any]]:
        """Only rescue a type through an independently accepted direct dependency."""
        accepted: dict[str, dict[str, Any]] = {}
        if not self.workspace or not self.probe_roots:
            return accepted
        for item in proposals:
            if not item["rewrites"] or not all(
                r["from"] in installed - keep and r["to"] in keep
                and ambient.isdisjoint(self.owned[r["from"]] - self.owned[r["to"]])
                for r in item["rewrites"]
            ):
                continue
            # The proof depends on every loaded declaration including
            # third-party global augmentations. Recheck the exact file set.
            self.redirect_evidence = types
            for ref in item["rewrites"]:
                for key in ("viaDeclaration", "providerDeclaration"):
                    path = ref[key]
                    ref[key + "Hash"] = locked._digest(types[path].encode())
            accepted[item["path"]] = item
        return accepted

    def dependencies(self, files: list[dict[str, Any]]) -> dict[str, str]:
        for item in files:
            for ref in item["imports"]:
                specifier = ref["from"]
                if specifier.startswith("."):
                    continue
                local, name = ref["alias"], ref["symbol"]
                kind = "type" if ref["typeOnly"] else "named"
                binding = {"from": specifier, "kind": kind, "name": name}
                if name in ("*", "default"):
                    binding = {"from": specifier, "kind": (
                        "namespace" if name == "*" else "default"
                    )}
                if ref.get("require"):
                    binding = {"from": specifier, "kind": "require"}
                if self.imports.setdefault(local, binding) != binding:
                    raise ValueError(f"{item['path']}: conflicting npm bindings for {local}")
        if not self.imports and not (
            self.type_host == "node"
            and (self.workspace or (self.root / "package-lock.json").is_file())
        ):
            return {}
        if self.workspace:
            self.bundle = self._bundle(self.workspace)
            return self.bundle.types()
        self.npm, virtual = self._snapshot(self.imports)
        return virtual

    def stage(self, stage: Path, settings: dict[str, Any]) -> None:
        """Carry only the selected locked files. Never inherit hooks or scripts."""
        manifest = self.manifest()
        package = {k: manifest[k] for k in _FIELDS if k in manifest and self.npm}
        if self.bundle:
            settings["imports"] = self.imports
            package["dependencies"] = self.bundle.dependencies
            for relative, payload in self.bundle.files.items():
                _write(stage / relative, payload)
        if self.npm:
            settings["imports"] = self.imports
            lock = _installed(self.root, "package-lock.json", self.npm["lock"])
            _write(stage / "package-lock.json", lock)
            for folder, record in self.npm["packages"].items():
                for name, digest in record["files"].items():
                    path = f"{folder}/{name}"
                    _write(stage / path, _installed(self.root, path, digest))
        package.update(private=True, type="module", s0ma=settings)
        _write(stage / "package.json", encoded(package).encode())
        options: dict[str, Any] = {}
        if self.libs:
            options["lib"] = list(self.libs)
        if self.type_host == "neutral":
            options["types"] = []
        if self.checked_indexes:
            options["noUncheckedIndexedAccess"] = True
        if self.jsx and "s0maJsxRuntime" in self.imports:
            options["jsx"] = "react-jsx"
        if options:
            config = {"compilerOptions": options}
            _write(stage / "tsconfig.json", encoded(config).encode())

    def check_unchanged(self) -> None:
        current, _, _ = perimeter.inventory(
            self.root, self.roster["source_root"], self.roster["test_root"]
        )
        if current != self.roster:
            raise ValueError("Project changed during migration")
        perimeter.registered(self.root, current)
        if self.workspace:
            current_ws = Workspace(
                self.workspace.root, self.root, type_host=self.type_host,
                standalone=self.workspace.standalone,
            )
            if self.redirect_evidence and self.probe_roots is not None:
                types = self._resolve(current_ws, *self.probe_roots).types()
                if types != self.redirect_evidence:
                    raise ValueError("Package re-export changed during migration")
            if current_ws.receipt != self.workspace.receipt or (
                self.bundle and self._bundle(current_ws) != self.bundle
            ):
                raise ValueError("Workspace changed during migration")
        if self.npm and self._snapshot(self.imports)[0] != self.npm:
            raise ValueError("Installed dependencies changed during migration")

    def module(self, path: str, taken: set[str]) -> str:
        relative = Path(path).relative_to(self.roster["source_root"]).with_suffix("")
        name = re.sub(r"[^A-Za-z_0-9]", "_", relative.as_posix())
        if not name or name[0].isdigit():
            name = "src_" + name
        if name.lower() in taken or len(name) > 96:
            name = name[:80] + "_" + hashlib.sha256(path.encode()).hexdigest()[:12]
        return name

    def compatibility(
        self, stage: Path, files: list[dict[str, Any]], plan: dict[str, Any]
    ) -> None:
        """Expose only original exports, with JS and declaration paths matching NodeNext."""
        contents = {} if self.incremental else self.tests.copy()
        facades: set[str] = set()
        for item, entry in zip(files, plan["files"], strict=True):
            path = item["path"]
            paths = [path]
            if self.out_dir:
                tail = PurePosixPath(path).relative_to(self.roster["source_root"])
                paths.append((PurePosixPath(self.out_dir) / tail).as_posix())
            for target in paths:
                js = javascript_path(target)
                types = re.sub(r"\.([cm]?)(?:ts|[jt]sx)$", r".d.\1ts", target)
                code, api = _facade(item, entry, js)
                if js in contents or types in contents:
                    raise ValueError(f"{path}: compatibility file collision")
                contents[js] = code.encode()
                contents[types] = api.encode()
                facades.update((js, types))
            entry["compatibility"] = "compat/" + javascript_path(path)
        package: dict[str, Any] = {"private": True, "type": self.package_type}
        manifest = {} if self.incremental else self.manifest()
        if "name" in manifest:
            if not isinstance(manifest["name"], str):
                raise ValueError("package.json: expected a string name")
            package["name"] = manifest["name"]
        if self.package_type == "module":
            for cjs, esm in _dual_entries(manifest.get("exports"), facades).items():
                if cjs in contents:
                    raise ValueError(f"{cjs}: compatibility file collision")
                # Node 22.20 loads synchronous ESM via require. Both conditions
                # see the same exports and share a single module instance.
                target = json.dumps("./" + posixpath.basename(esm))
                contents[cjs] = f'"use strict";\nmodule.exports = require({target});\n'.encode()
                facades.add(cjs)
        for key in ("main", "types", "typings", "exports"):
            if key in manifest:
                _check_entry(key, manifest[key], facades)
                package[key] = manifest[key]
        # Conditional exports are ordered. Sorting "default" before "require"
        # can silently select a different runtime entry.
        contents["package.json"] = (json.dumps(package, indent=2) + "\n").encode()
        plan["compatibility"] = []
        for name, data in sorted(contents.items()):
            _write(stage / "compat" / name, data)
            plan["compatibility"].append({
                "path": "compat/" + name, "sha256": locked._digest(data),
                "role": "test" if name in self.tests else "facade",
            })


def _dual_entries(target: object, facades: set[str], depth: int = 0) -> dict[str, str]:
    """Pair a declared require path only with its corresponding existing ESM entry."""
    if not isinstance(target, dict) or depth >= 12:
        return {}
    result = {}
    esm, cjs = target.get("import"), target.get("require")
    if (
        isinstance(esm, str) and esm.startswith("./") and esm.endswith(".js")
        and esm[2:] in facades and cjs == esm[:-3] + ".cjs" and cjs[2:] not in facades
    ):
        result[cjs[2:]] = esm[2:]
    for branch in target.values():
        result.update(_dual_entries(branch, facades, depth + 1))
    return result


def _check_entry(key: str, target: object, paths: set[str], depth: int = 0) -> None:
    """Only expose project entries the draft actually supplies."""
    if key == "exports" and isinstance(target, dict) and target and depth < 12:
        for child in target.values():
            _check_entry(key, child, paths, depth + 1)
        return
    if (isinstance(target, str) and target.removeprefix("./") in paths
            and (key != "exports" or target.startswith("./"))):
        return
    raise ValueError(f"package.json: unsupported {key} target {target!r}")


def _facade(item: dict[str, Any], entry: dict[str, Any], js: str) -> tuple[str, str]:
    if item.get("barrel"):
        return item["js"], item["api"]
    target = posixpath.relpath(
        f"build/{entry['module']}.mjs", posixpath.dirname("compat/" + js)
    )
    exported = [p for p in item["declarations"] if p["exported"]]
    values = [p["name"] for p in exported if p["kind"] != "MODEL"]
    if item["commonjs"]:
        # require(esm) is synchronous on our pinned Node host. Retain only
        # public values and the usual TypeScript marker.
        code = (
            '"use strict";\n'
            'Object.defineProperty(exports, "__esModule", {value: true});\n'
            f'const impl = require({json.dumps(target)});\n'
        )
        for name in values:
            if name in ("__esModule", "__proto__"):
                raise ValueError(f"{js}: reserved CommonJS export {name}")
            code += f"exports.{name} = impl.{name};\n"
        return code, item["api"]
    names = [("type " if p["kind"] == "MODEL" else "") + p["name"] for p in exported]
    if alias := entry.get("defaultExport"):
        if alias not in values:
            raise ValueError(f"{js}: missing named value for default export")
        if entry.get("defaultOnly"):
            values.remove(alias)
            names.remove(alias)
        values.append(f"{alias} as default")
        names.append(f"{alias} as default")
    suffix = f" }} from {json.dumps(target)};\n"
    return "export { " + ", ".join(values) + suffix, "export { " + ", ".join(names) + suffix
