"""Project migration from explicitly selected, installed workspaces.

Treat member links as lock-checked edges, never as folders to recursively copy.
The resulting inventory is for the ordinary offline verifier, not npm ci.
"""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from s0ma_dsl.typescript import locked
from s0ma_dsl.typescript.dependencies import _entry
from s0ma_dsl.typescript.toolchain import node_env, toolchain
from s0ma_dsl.typescript.workspace_layout import Edges, layout


def _encoded(value: object) -> bytes:
    # Conditional exports depend on key order.
    return (json.dumps(value, indent=2) + "\n").encode()


def _mapping(value: object, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{label}: expected a mapping")
    return value


def _document(folder: Path, name: str, hashes: dict[str, str]) -> str:
    path = _entry(folder, name)
    data = locked._read(path)
    hashes[name] = locked._digest(data)
    return locked._text(data, path)


def _manifest(folder: Path, hashes: dict[str, str]) -> dict[str, Any]:
    return locked._object(_document(folder, "package.json", hashes), folder / "package.json")


def _pnpm(root: Path, hashes: dict[str, str]) -> dict[str, Any]:
    tools = toolchain().tools
    texts = [_document(root, name, hashes) for name in ("pnpm-workspace.yaml", "pnpm-lock.yaml")]
    result = subprocess.run(
        ["node", str(tools / "workspace.mjs")], cwd=tools, env=node_env(),
        input=json.dumps(texts), capture_output=True, timeout=30, text=True, encoding="utf-8",
    )
    if result.returncode:
        raise ValueError(f"Cannot read pnpm workspace: {result.stderr[:512]}")
    return _mapping(json.loads(result.stdout), "pnpm workspace")


def _short_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:32]


def _store_key(name: str, version: str, limit: int = 120) -> str:
    """pnpm 11 escapes nested groups before shortening a long virtual-store path."""
    _contexts(version)
    key = (name + "@" + version).replace("/", "+")
    key = re.sub(r"\)\(|[()]", "_", key.removesuffix(")"))
    if len(key) > limit or key.lower() != key:
        return key[:limit - 33] + "_" + _short_hash(key)
    return key


def _contexts(version: str, level: int = 0) -> dict[str, str]:
    """Validate nested peer contexts and return the top-level providers."""
    if level > 32 or not locked.VERSION.fullmatch(version.partition("(")[0]):
        raise ValueError("Invalid or excessively nested pnpm version")
    groups: dict[str, str] = {}
    depth = 0
    start = 0
    for i, char in enumerate(version):
        if char == "(":
            if not depth:
                start = i + 1
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                raise ValueError("Invalid pnpm peer context")
            if not depth:
                entry = version[start:i]
                if re.fullmatch(r"[a-f0-9]{32}", entry) and i == len(version)-1 and not groups:
                    return {"": entry}
                name, _, _ = entry.partition("(")[0].rpartition("@")
                locked._check_name(name, "pnpm peer")
                if name in groups:
                    raise ValueError(f"Duplicate pnpm peer {name}")
                groups[name] = entry[len(name) + 1:]
                _contexts(groups[name], level + 1)
        elif not depth and start:
            raise ValueError("Invalid pnpm peer context suffix")
    if depth:
        raise ValueError("Unclosed pnpm peer context")
    return groups


def _check_pnpm_peers(
    version: str, registry: dict[str, Any], snapshot: dict[str, Any],
    manifest: dict[str, Any], key: str,
) -> set[str]:
    """Check optional wildcards from metadata or a pinned pnpm package extension."""
    declared = locked._ranges(registry, key)
    ranges = locked._ranges(manifest, key)
    meta = manifest.get("peerDependenciesMeta", {})
    contexts = _contexts(version)
    required = locked._table(snapshot, "dependencies", key)
    optional = locked._table(snapshot, "optionalDependencies", key)
    implicit = {
        name for name in declared.optional_peers - ranges.peer.keys()
        if declared.peer[name] == "*" and (
            (isinstance(meta.get(name), dict) and meta[name].get("optional") is True)
            or (name not in meta and name in optional and name in contexts
                and name not in required and name not in ranges.required
                and name not in ranges.optional)
        )
    }
    if (
        {**ranges.peer, **dict.fromkeys(implicit, "*")} != declared.peer
        or ranges.optional_peers | implicit != declared.optional_peers
    ):
        raise ValueError(f"{key}: peer ranges differ from pnpm-lock.yaml")
    dependencies = {**required, **optional}
    if "" in contexts:
        # Peer-list and virtual store digests are independent. Never guess
        # transitive pins or treat a digest as a wildcard.
        providers = sorted(f"{n}@{dependencies[n]}" for n in declared.peer if n in dependencies)
        if not providers or _short_hash(")(".join(providers)) != contexts[""]:
            raise ValueError(f"{key}: cannot reproduce shortened pnpm peer list from snapshot")
    for name in declared.peer.keys() & contexts.keys():
        # A hoisted key may abbreviate a provider to its exact version.
        # The provider's full snapshot and its own dependencies are checked
        # separately when walking its edge.
        pin = dependencies.get(name)
        if not pin or contexts[name] not in (pin, pin.partition("(")[0]):
            raise ValueError(f"{key}: peer context for {name} differs from snapshot")
    return implicit


def _installed(parent: Path, root: Path, name: str) -> Path | None:
    """Find the first installation Node would see. Only the leaf can be a link."""
    locked._check_name(name, "workspace")
    while True:
        current = parent
        for part in ("node_modules", *name.split("/")):
            candidate = current / part
            if not os.path.lexists(candidate):
                break
            if candidate == parent / "node_modules" / name:
                if part not in os.listdir(current):
                    raise ValueError(f"Incorrect case for {name}")
                return candidate
            current = _entry(current, part, directory=True)
        if parent == root:
            return None
        parent = parent.parent


def _require_link(path: Path, target: Path) -> None:
    """Require a direct link (or Windows junction) to a checked, unlinked path."""
    raw = os.readlink(path)
    if os.name == "nt":
        raw = raw.removeprefix("\\\\?\\")
    direct = Path(os.path.abspath(path.parent / raw))
    if direct != target or path.resolve(strict=True) != target:
        raise ValueError(f"{path}: installed link target differs from workspace lock")


def _payloads(
    folder: Path, local: bool, budget: locked._Budget, *, declarations_only: bool = False,
) -> dict[str, bytes]:
    directory = _entry(folder, "dist", directory=True) if local else folder
    files, _ = locked._scan(directory, budget, dist=local, declarations_only=declarations_only)
    result = {}
    for relative, digest in files.items():
        if local and relative.endswith((".js.map", ".cjs.map", ".mjs.map", ".d.ts.map",
                                         ".d.cts.map", ".d.mts.map")):
            continue
        if local and (
            any(p.startswith(".") for p in relative.split("/"))
            or not relative.endswith((".js", ".mjs", ".cjs", ".json", *locked.DECLARATIONS))
        ):
            raise ValueError(f"{relative}: unsupported workspace dist asset")
        *parts, name = relative.split("/")
        parent = directory
        for part in parts:
            parent = _entry(parent, part, directory=True)
        data = locked._read(_entry(parent, name))
        if digest != locked._digest(data):
            raise ValueError(f"{relative} changed during migration")
        result[("dist/" if local else "") + relative] = data
    if local:
        for name in sorted(os.listdir(folder)):
            if re.fullmatch(r"(?:LICEN[SC]E|NOTICE)(?:[.](?:md|txt))?", name, re.I):
                result[name] = locked._read(_entry(folder, name))
    return result


def _type_edges(
    files: dict[str, bytes], declared: dict[str, str], ranges: locked._Ranges,
    manifest: dict[str, Any],
) -> set[str]:
    """Conservative union over every declaration, including its unused entry points.

    Only discard an edge when its name cannot occur in any literal reference.
    Keep peer constraints, ambient type providers and ambiguous escaped names.
    NodeNext still checks the projected installation in isolation.
    """
    selected = set(ranges.peer)
    chunks: list[bytes] = []
    for name, data in files.items():
        if name.endswith(locked.DECLARATIONS):
            # A numeric escape or continued line could hide any name. For
            # identity escapes keep the unescaped spelling too, without
            # treating a Windows path in a comment as a dependency on all JS.
            if b"\\" in data:
                if re.search(rb"\\(?:[0-9xu\r\n]|\xe2\x80[\xa8\xa9])", data):
                    return set(declared)
                chunks.append(data.replace(b"\\", b""))
            chunks.append(data)
        # Nested scopes can redirect #imports to arbitrary packages.
        elif name.endswith("/package.json") and "imports" in locked._object(
            locked._text(data, Path(name)), Path(name)
        ):
            return set(declared)
    if "imports" in manifest:
        return set(declared)
    text = b"\n".join(chunks)
    selected.update(
        key for key in declared if key.startswith("@types/") or key.encode() in text
    )
    return selected


def _reduce_manifest(meta: dict[str, Any], retained: set[str]) -> list[str]:
    omitted: set[str] = set()
    for field_name in ("dependencies", "optionalDependencies"):
        if field_name in meta:
            table = meta[field_name]
            omitted.update(table.keys() - retained)
            meta[field_name] = {k: v for k, v in table.items() if k in retained}
    for field_name in ("scripts", "devDependencies", "bin", "packageManager"):
        meta.pop(field_name, None)
    return sorted(omitted)


@dataclass
class Bundle:
    receipt: dict[str, Any]
    dependencies: dict[str, str] = field(default_factory=dict)
    files: dict[str, bytes] = field(default_factory=dict)

    # Identify the root imports affected by an invalid transitive declaration.
    closures: dict[str, frozenset[str]] = field(default_factory=dict)
    # A package's own dependencies, excluding type companions supplied
    # only because the application selected another root as well.
    owned: dict[str, frozenset[str]] = field(default_factory=dict)

    def types(self) -> dict[str, str]:
        return {
            name: locked._text(data, Path(name)) for name, data in self.files.items()
            if name.endswith(("/package.json", *locked.DECLARATIONS))
        }


@dataclass
class _Package:
    folder: Path
    manifest: dict[str, Any]
    record: dict[str, Any]
    local: bool
    hashes: dict[str, str] = field(default_factory=dict)
    implicit: set[str] = field(default_factory=set)


class Workspace:
    def __init__(
        self, root: Path, source: Path, *, type_host: str | None = None,
        standalone: bool = False,
    ) -> None:
        self.standalone = standalone
        self.type_host = type_host
        self.root = root.resolve(strict=True)
        member = source.relative_to(self.root).as_posix()
        hashes: dict[str, str] = {}
        top = _manifest(self.root, hashes)
        self.isolated = False
        self.pnpm = os.path.lexists(self.root / "pnpm-lock.yaml")
        if self.pnpm:
            if os.path.lexists(self.root / "package-lock.json"):
                raise ValueError("Ambiguous workspace: both npm and pnpm locks")
            data = _pnpm(self.root, hashes)
            self.isolated = data["linker"] == "isolated"
            limit = data.get("storeLimit", 60 if os.name == "nt" else 120)
            if type(limit) is not int or not 34 <= limit <= 255:
                raise ValueError("Unsupported virtualStoreDirMaxLength")
            self.store_limit = limit
            patterns = data.get("patterns")
            self.members = _mapping(data.get("members"), "pnpm importers")
            self.registry = _mapping(data.get("registry", {}), "pnpm packages")
            self.snapshots = _mapping(data.get("snapshots", {}), "pnpm snapshots")
        else:
            lock = "package-lock.json"
            doc = locked._object(_document(self.root, lock, hashes), self.root / lock)
            if doc.get("lockfileVersion") not in (2, 3):
                raise ValueError("Expected npm lockfile version 2 or 3")
            self.members = _mapping(doc.get("packages"), "npm packages")
            if standalone:
                if source != self.root:
                    raise ValueError("Expected the root npm project")
                record = _mapping(self.members.get(""), "npm root")
                if locked._ranges(record, "package-lock.json") != locked._ranges(top, "package"):
                    raise ValueError("Dependencies differ from package-lock.json")
                self.app = _Package(
                    self.root, top, record, True, {"package.json": hashes["package.json"]},
                )
                self.patterns: list[str] = []
                self.receipt: dict[str, Any] = {"manager": "npm", "member": ".", "inputs": hashes}
                return
            patterns = top.get("workspaces")
            if _mapping(self.members.get(""), "npm root").get("workspaces") != patterns:
                raise ValueError("Workspace patterns differ from package-lock.json")
            if isinstance(patterns, dict):
                patterns = patterns.get("packages")
        if not isinstance(patterns, list) or not all(
            isinstance(p, str) and re.fullmatch(r"(?:[\w@-]+/)*(?:[\w@-]+|\*)", p)
            for p in patterns
        ):
            raise ValueError("Expected workspace member paths or a final /* wildcard")
        self.patterns = patterns
        self.app = self._member(member)
        self.receipt = {
            "manager": "pnpm" if self.pnpm else "npm", "member": member, "inputs": hashes,
            "manifest": self.app.hashes["package.json"],
            "layout": "isolated" if self.isolated else "hoisted",
        }

    def _member(self, key: str) -> _Package:
        if (
            not re.fullmatch(r"[\w@.-]+(?:/[\w@.-]+)*", key)
            or any(p.lower() in {".", "..", "node_modules"} for p in key.split("/"))
            or not any(key == p or (
                p.endswith("*") and key.startswith(p[:-1]) and "/" not in key[len(p)-1:]
            ) for p in self.patterns)
        ):
            raise ValueError(f"{key}: undeclared workspace member")
        record = _mapping(self.members.get(key), f"lock entry for {key}")
        folder = self.root
        for part in key.split("/"):
            folder = _entry(folder, part, directory=True)
        hashes: dict[str, str] = {}
        manifest = _manifest(folder, hashes)
        if not self.pnpm:
            name = manifest.get("name")
            if not isinstance(name, str) or record.get("name", name) != name:
                raise ValueError(f"{key}: workspace name mismatch")
            if record.get("version") != manifest.get("version") or (
                locked._ranges(record, key) != locked._ranges(manifest, key)
            ):
                raise ValueError(f"{key}: manifest differs from package-lock.json")
        return _Package(folder, manifest, record, True, hashes)

    def _locate(
        self, parent: _Package, name: str, wanted: str, *,
        optional: bool, peer: bool, dev_type: bool = False,
    ) -> _Package | None:
        path = _installed(parent.folder, self.root, name)
        actual = name
        if self.standalone:
            actual, _ = locked._registry_target(name, wanted, "npm")
            expected_path = locked._resolve(
                self.root, self.members,
                "" if parent.local else parent.folder.relative_to(self.root).as_posix(), name,
            )
            if (self.root / expected_path if expected_path else None) != path:
                raise ValueError(f"Unexpected npm resolution for {name}")
        if path is None:
            if optional:
                return None
            raise ValueError(f"No installed {name} within the workspace")
        key = path.relative_to(self.root).as_posix()
        target = None
        store_key = ""
        pnpm_pin: str | None = None
        if self.pnpm:
            deps = _mapping(parent.record.get("dependencies", {}), f"{key} dependencies")
            extra = _mapping(parent.record.get("optionalDependencies", {}), f"{key} optional")
            version = extra.get(name, deps.get(name))
            if parent.local:
                specifier = wanted
                if dev_type or (peer and version is None):
                    # A workspace member often develops against a pinned copy of
                    # its peer. Keep the peer range as a separate runtime check.
                    dev = _mapping(parent.record.get("devDependencies", {}), key)
                    version = dev.get(name)
                    specifier = locked._table(parent.manifest, "devDependencies", key).get(name, "")
                edge = _mapping(version, f"{key} pnpm importer")
                if not specifier or edge.get("specifier") != specifier:
                    raise ValueError(f"{key}: specifier differs from pnpm-lock.yaml")
                version = edge.get("version")
            if not isinstance(version, str):
                raise ValueError(f"{key}: missing pnpm version")
            if version.startswith("link:") and parent.local:
                base = parent.folder.relative_to(self.root).as_posix()
                target = posixpath.normpath(posixpath.join(base, version[5:]))
            else:
                pnpm_pin = version
                exact = version.partition("(")[0]
                if not locked.VERSION.fullmatch(exact):
                    raise ValueError(f"{key}: invalid pnpm version")
                if self.isolated:
                    store_key = _store_key(name, version, self.store_limit)
                registry = _mapping(self.registry.get(f"{name}@{exact}"), f"{key} resolution")
                resolution = _mapping(registry.get("resolution"), f"{key} resolution")
                if not resolution.get("integrity") or resolution.get("type"):
                    raise ValueError(f"{key}: expected a pnpm registry package")
                record = _mapping(self.snapshots.get(f"{name}@{version}"), f"{key} snapshot")
        else:
            record = _mapping(self.members.get(key), f"npm lock entry for {key}")
            if record.get("link") is True and not self.standalone:
                target = record.get("resolved")
                if not isinstance(target, str):
                    raise ValueError(f"{key}: expected a workspace link")
            else:
                exact = locked._check_locked(record, actual, key)["version"]
        if target is not None:
            package = self._member(target)
            _require_link(path, package.folder)
            if package.folder == self.app.folder:
                raise ValueError(f"{key}: workspace link target mismatch or self-reference")
            locked._check_locked(package.manifest, name, key)
            locked._check_manifest(package.manifest, package.manifest, name, key)
            return package
        if self.isolated:
            folder = self.root
            for part in ("node_modules", ".pnpm", store_key, "node_modules", *name.split("/")):
                folder = _entry(folder, part, directory=True)
            _require_link(path, folder)
        else:
            folder = _entry(path.parent, path.name, directory=True)
        hashes: dict[str, str] = {}
        manifest = _manifest(folder, hashes)
        expected = {**manifest, "version": exact} if self.pnpm else record
        locked._check_locked(expected, actual, key)
        locked._check_manifest(manifest, expected, actual, key)
        package = _Package(folder, manifest, record, False, hashes)
        if pnpm_pin is not None:
            package.implicit = _check_pnpm_peers(pnpm_pin, registry, record, manifest, key)
            if package.implicit:
                manifest["peerDependencies"] = {
                    **manifest.get("peerDependencies", {}),
                    **dict.fromkeys(sorted(package.implicit), "*"),
                }
                manifest["peerDependenciesMeta"] = {
                    **{name: {"optional": True} for name in sorted(package.implicit)},
                    **manifest.get("peerDependenciesMeta", {}),
                }
        return package

    def _companions(self, roots: set[str]) -> dict[str, str]:
        """Select only member-declared types. Never inherit global or parent ambient types."""
        if not self.standalone and not self.type_host and "react" not in roots:
            return {}
        names = {locked._types_name(n) for n in roots if not n.startswith("@types/")}
        if self.type_host == "node" or (self.standalone and self.type_host is None):
            names.add("@types/node")
        dev = locked._table(self.app.manifest, "devDependencies", "member")
        required = locked._table(self.app.manifest, "dependencies", "member")
        selected = {n: required.get(n, dev.get(n, "")) for n in names if n in dev or n in required}
        if not self.pnpm:
            pinned = locked._table(self.app.record, "devDependencies", "member")
            for name in selected.keys() - required.keys():
                if pinned.get(name) != dev[name]:
                    raise ValueError(f"{name}: devDependency differs from package-lock.json")
        return selected

    def resolve(self, roots: set[str], *, runtime: set[str] | None = None) -> Bundle:
        """Resolve physical dependencies before choosing any draft paths."""
        companions = self._companions(roots)
        if self.standalone:
            direct = locked._ranges(self.app.manifest, "package.json").required
            for name in sorted(roots):
                if name not in direct or name == self.app.manifest.get("name"):
                    raise ValueError(f"{name}: expected a direct npm dependency")
        nodes = {"": self.app}
        edges: Edges = {}
        peers: dict[str, set[str]] = {}
        # Finish all runtime paths before expanding any declaration-only path.
        # A shared installation always takes the stronger role, regardless of root order.
        pending = [""]
        deferred: list[str] = []
        live = {""}
        surfaces: dict[str, dict[str, bytes]] = {}
        budget = locked._Budget()
        while pending or deferred:
            owner = pending.pop() if pending else deferred.pop()
            if owner in edges:
                continue
            parent = nodes[owner]
            ranges = locked._ranges(parent.manifest, str(parent.folder))
            declared = {**ranges.peer, **ranges.required, **ranges.optional}
            if not owner:
                declared.update(companions)
            selected = set(declared) if owner else roots | companions.keys()
            edges[owner] = {}
            if owner:
                if owner not in live:
                    surface = _payloads(parent.folder, parent.local, budget, declarations_only=True)
                    surfaces[owner] = surface
                    selected = _type_edges(surface, declared, ranges, parent.manifest)
                peers[owner] = ranges.peer.keys() - ranges.required.keys() - ranges.optional.keys()
            for name in sorted(selected):
                if name not in declared:
                    raise ValueError(f"{name} is not in dependencies")
                required = name in ranges.required or (
                    name in ranges.peer and name not in ranges.optional_peers
                )
                child = self._locate(
                    parent, name, declared[name], optional=bool(owner) and not required,
                    peer=name in ranges.peer,
                    dev_type=not owner and name in companions and name not in ranges.required,
                )
                if child is None:
                    edges[owner][name] = None
                    continue
                key = child.folder.relative_to(self.root).as_posix()
                edges[owner][name] = key
                if key not in nodes:
                    if len(nodes) > locked.MAX_PACKAGES:
                        raise ValueError(
                            f"Too many workspace packages (limit {locked.MAX_PACKAGES}, "
                            f"reached at {name} from {owner or 'app'})"
                        )
                    nodes[key] = child
                    deferred.append(key)
                elif nodes[key] != child:
                    raise ValueError(f"{key}: conflicting workspace records")
                active = runtime is None or (owner in live if owner else name in runtime)
                if active and key not in live:
                    live.add(key)
                    pending.append(key)
        self._host_peers(nodes, edges, peers)
        # Standalone npm already has a physical, link-free layout. Preserve it,
        # including the absence of undeclared or differently nested packages.
        paths = {k: k for k in nodes if k} if self.standalone else layout(edges, peers)
        return self._bundle(
            nodes, edges, paths, companions, budget,
            surfaces if runtime is not None else None,
        )

    def _host_peers(
        self, nodes: dict[str, _Package], edges: Edges, peers: dict[str, set[str]],
    ) -> None:
        """A declared host peer can be used only through a plugin, with no source import."""
        app = locked._ranges(self.app.manifest, self.receipt["member"])
        declared = {**app.peer, **app.required, **app.optional}
        pending = list(edges[""].values())
        while pending:
            plugin = pending.pop()
            if not plugin:
                continue
            for name in sorted((peers[plugin] & declared.keys()) - edges[""].keys()):
                provider = edges[plugin][name]
                required = name in app.required or (
                    name in app.peer and name not in app.optional_peers
                )
                host = self._locate(
                    self.app, name, declared[name], optional=not required, peer=name in app.peer,
                )
                if not provider and not host:
                    continue
                if not provider or nodes[provider] != host:
                    raise ValueError(f"{plugin}: incompatible {name} peer in app")
                edges[""][name] = provider
                pending.append(provider)

    def _bundle(
        self, nodes: dict[str, _Package], edges: Edges, paths: dict[str, str],
        companions: dict[str, str], budget: locked._Budget,
        surfaces: dict[str, dict[str, bytes]] | None,
    ) -> Bundle:
        origins: dict[str, Any] = {}
        bundle = Bundle({**self.receipt, "packages": origins})
        packages: dict[str, Any] = {"": {"dependencies": bundle.dependencies}}

        def normalize(owner: str, name: str, wanted: str) -> str:
            key = edges[owner][name]
            if wanted.startswith("workspace:") and key and nodes[key].local:
                wanted = wanted[10:]
                if wanted in ("*", "^", "~"):
                    wanted = str(nodes[key].manifest["version"])
            if self.standalone:
                locked._registry_target(name, wanted, owner)
                return wanted
            if not locked.RANGE.fullmatch(wanted):
                raise ValueError(f"{name}: unsupported workspace range {wanted!r}")
            return wanted

        app = locked._ranges(self.app.manifest, self.receipt["member"])
        declared = {**app.peer, **app.required, **app.optional, **companions}
        for name in edges[""]:
            bundle.dependencies[name] = normalize("", name, declared[name])

        type_paths: dict[str, set[str]] = {}
        for key, prefix in sorted(paths.items(), key=lambda pair: pair[1]):
            pkg = nodes[key]
            types_only = surfaces is not None and key in surfaces
            files = (
                surfaces[key] if surfaces is not None and types_only
                else _payloads(pkg.folder, pkg.local, budget)
            )
            meta = dict(pkg.manifest)
            origin = prefix.removeprefix("node_modules/")
            origins[origin] = {
                "path": key, "version": meta["version"], "draft": prefix, **pkg.hashes,
            }
            if surfaces is not None:
                origins[origin]["role"] = "declarations" if types_only else "runtime"
            if types_only:
                omitted = _reduce_manifest(meta, set(edges[key]))
                if omitted:
                    origins[origin]["omittedDependencies"] = omitted
                if meta != pkg.manifest:
                    files["package.json"] = _encoded(meta)
            if pkg.implicit:
                # Only the draft spells out the inferred ranges. Keep the
                # original package.json digest and record this normalization.
                origins[origin]["implicitOptionalPeers"] = sorted(pkg.implicit)
                files["package.json"] = _encoded(meta)
            if pkg.local:
                for field_name in ("scripts", "devDependencies", "packageManager"):
                    meta.pop(field_name, None)
                for section in ("dependencies", "optionalDependencies", "peerDependencies"):
                    if section in meta:
                        meta[section] = {
                            name: normalize(key, name, value)
                            for name, value in meta[section].items()
                        }
                files["package.json"] = _encoded(meta)
            if surfaces is not None:
                origins[origin]["bytes"] = sum(map(len, files.values()))
            packages[prefix] = {k: v for k, v in meta.items() if k in {
                "name", "version", "dependencies", "license", "peerDependencies",
                "optionalDependencies", "peerDependenciesMeta",
            }}
            type_paths[key] = set()
            for file, data in files.items():
                path = f"{prefix}/{file}"
                bundle.files[path] = data
                if path.endswith(("/package.json", *locked.DECLARATIONS)):
                    type_paths[key].add(path)
        # A plugin can depend on a provider whose types the app also selected.
        # Associate the companion with the physical installation, never every
        # nested version of the same name. This adds no packages to the draft.
        companion_for = {
            key: edges[""][types] for name, key in edges[""].items()
            if key and (types := locked._types_name(name)) in companions
        }
        for name, root in edges[""].items():
            # Node globals still affect every consumer in the Node profile.
            pending = [root, companion_for.get(root)] if root else []
            if self.type_host in (None, "node") and "@types/node" in companions:
                pending.append(edges[""]["@types/node"])
            seen: set[str] = set()
            while pending:
                node = pending.pop()
                if node and node not in seen:
                    seen.add(node)
                    pending.extend(edges[node].values())
            owned = frozenset(path for n in seen for path in type_paths[n])
            bundle.owned[name] = owned
            # Probe failures in app-supplied peer types also affect the
            # plugin. They are not ambient declarations authored by it.
            pending = [companion_for[n] for n in seen if n in companion_for]
            extra: set[str] = set()
            while pending:
                node = pending.pop()
                if node and node not in seen:
                    seen.add(node)
                    extra.update(type_paths[node])
                    pending.extend(edges[node].values())
                    pending.append(companion_for.get(node))
            bundle.closures[name] = owned | extra if extra else owned
        if surfaces is not None:
            # These are unselected member declarations, not proof that a
            # similarly named transitive dependency is safe to drop.
            dev = locked._table(self.app.manifest, "devDependencies", "member")
            bundle.receipt["unselectedDevDependencies"] = sorted(dev.keys() - edges[""].keys())
        bundle.files["package-lock.json"] = _encoded({
            "lockfileVersion": 3, "packages": packages, "s0maWorkspace": bundle.receipt,
        })
        return bundle
