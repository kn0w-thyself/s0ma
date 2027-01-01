"""Project migration from explicitly selected, installed workspaces.

Treat member links as lock-checked edges, never as folders to recursively copy.
The resulting inventory is for the ordinary offline verifier, not npm ci.
"""

from __future__ import annotations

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


def _installed(parent: Path, root: Path, name: str) -> Path:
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
            raise ValueError(f"No installed {name} within the workspace")
        parent = parent.parent


def _require_link(path: Path, target: Path) -> None:
    """Require a direct link (or Windows junction) to a checked, unlinked path."""
    raw = os.readlink(path)
    if os.name == "nt":
        raw = raw.removeprefix("\\\\?\\")
    direct = Path(os.path.abspath(path.parent / raw))
    if direct != target or path.resolve(strict=True) != target:
        raise ValueError(f"{path}: installed link target differs from workspace lock")


def _payloads(folder: Path, local: bool, budget: locked._Budget) -> dict[str, bytes]:
    directory = _entry(folder, "dist", directory=True) if local else folder
    files, _ = locked._scan(directory, budget, dist=local)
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


@dataclass
class Bundle:
    receipt: dict[str, Any]
    dependencies: dict[str, str] = field(default_factory=dict)
    files: dict[str, bytes] = field(default_factory=dict)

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


class Workspace:
    def __init__(self, root: Path, source: Path) -> None:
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
        self.receipt: dict[str, Any] = {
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

    def _locate(self, parent: _Package, name: str, wanted: str) -> _Package:
        path = _installed(parent.folder, self.root, name)
        key = path.relative_to(self.root).as_posix()
        target = None
        plain_version = False
        if self.pnpm:
            deps = _mapping(parent.record.get("dependencies"), f"{key} dependencies")
            version = deps.get(name)
            if parent.local:
                edge = _mapping(version, f"{key} pnpm importer")
                if edge.get("specifier") != wanted:
                    raise ValueError(f"{key}: specifier differs from pnpm-lock.yaml")
                version = edge.get("version")
            if not isinstance(version, str):
                raise ValueError(f"{key}: missing pnpm version")
            if version.startswith("link:") and parent.local:
                base = parent.folder.relative_to(self.root).as_posix()
                target = posixpath.normpath(posixpath.join(base, version[5:]))
            else:
                exact = version.partition("(")[0]
                plain_version = version == exact
                registry = _mapping(self.registry.get(f"{name}@{exact}"), f"{key} resolution")
                resolution = _mapping(registry.get("resolution"), f"{key} resolution")
                if not resolution.get("integrity") or resolution.get("type"):
                    raise ValueError(f"{key}: expected a pnpm registry package")
                record = _mapping(self.snapshots.get(f"{name}@{version}"), f"{key} snapshot")
        else:
            record = _mapping(self.members.get(key), f"npm lock entry for {key}")
            if record.get("link") is True:
                target = record.get("resolved")
                if not isinstance(target, str):
                    raise ValueError(f"{key}: expected a workspace link")
            else:
                exact = locked._check_locked(record, name, key)["version"]
        if target is not None:
            package = self._member(target)
            _require_link(path, package.folder)
            if package.folder == self.app.folder:
                raise ValueError(f"{key}: workspace link target mismatch or self-reference")
            locked._check_locked(package.manifest, name, key)
            locked._check_manifest(package.manifest, package.manifest, name, key)
            return package
        if self.isolated:
            # Standard pnpm virtual store keys. Peer contexts and patched
            # versions have different keys and require their own proof.
            if not locked.VERSION.fullmatch(exact) or not plain_version:
                raise ValueError(f"{key}: expected an exact isolated pnpm version")
            store_key = name.replace("/", "+") + "@" + exact
            folder = self.root
            for part in ("node_modules", ".pnpm", store_key, "node_modules", *name.split("/")):
                folder = _entry(folder, part, directory=True)
            _require_link(path, folder)
        else:
            folder = _entry(path.parent, path.name, directory=True)
        hashes: dict[str, str] = {}
        manifest = _manifest(folder, hashes)
        expected = {**manifest, "version": exact} if self.pnpm else record
        locked._check_locked(expected, name, key)
        locked._check_manifest(manifest, expected, name, key)
        return _Package(folder, manifest, record, False, hashes)

    def resolve(self, roots: set[str]) -> Bundle:
        """Project one compatible physical installation per name into a flat draft."""
        origins: dict[str, Any] = {}
        bundle = Bundle({**self.receipt, "packages": origins})
        budget = locked._Budget()
        packages: dict[str, Any] = {"": {"dependencies": bundle.dependencies}}
        local_paths = set()
        pending = [(self.app, bundle.dependencies)]
        while pending:
            parent, output = pending.pop()
            required = locked._ranges(parent.manifest, str(parent.folder)).required
            for name in sorted(roots if parent is self.app else required):
                if name not in required:
                    raise ValueError(f"{name} is not in dependencies")
                wanted = required[name]
                pkg = self._locate(parent, name, wanted)
                if wanted.startswith("workspace:") and pkg.local:
                    wanted = wanted[10:]
                    if wanted in ("*", "^", "~"):
                        wanted = pkg.manifest["version"]
                if not locked.RANGE.fullmatch(wanted):
                    raise ValueError(f"{name}: unsupported workspace range {wanted!r}")
                output[name] = wanted
                relative = pkg.folder.relative_to(self.root).as_posix()
                if name in origins:
                    if origins[name]["path"] != relative:
                        raise ValueError(f"{name}: multiple physical installations")
                    continue
                if len(origins) >= locked.MAX_PACKAGES:
                    raise ValueError("Too many workspace packages")
                origin = {"path": relative, "version": pkg.manifest["version"], **pkg.hashes}
                origins[name] = origin
                files = _payloads(pkg.folder, pkg.local, budget)
                meta = dict(pkg.manifest)
                ranges = locked._ranges(meta, name)
                if ranges.optional or ranges.peer:
                    raise ValueError(f"{name}: optional and peer edges need manual review")
                if pkg.local:
                    for field_name in ("scripts", "devDependencies", "packageManager"):
                        meta.pop(field_name, None)
                prefix = f"node_modules/{name}"
                if pkg.local:
                    local_paths.add(prefix)
                packages[prefix] = meta
                if ranges.required:
                    meta["dependencies"] = {}
                    pending.append((pkg, meta["dependencies"]))
                for file, data in files.items():
                    bundle.files[f"{prefix}/{file}"] = data
        for path, package in packages.items():
            if path in local_paths:
                bundle.files[path + "/package.json"] = _encoded(package)
            packages[path] = {k: v for k, v in package.items() if k in {
                "name", "version", "dependencies", "license", "peerDependencies",
            }}
        bundle.files["package-lock.json"] = _encoded({
            "lockfileVersion": 3, "packages": packages, "s0maWorkspace": bundle.receipt,
        })
        return bundle
