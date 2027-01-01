"""Inputs and compatibility files of a separate TypeScript project draft."""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from s0ma_dsl.typescript import locked, perimeter
from s0ma_dsl.typescript.compiler import encoded, validate_tsconfig
from s0ma_dsl.typescript.dependencies import _entry

_FIELDS = ("dependencies", "devDependencies", "optionalDependencies",
           "peerDependencies", "peerDependenciesMeta")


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
    npm: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        metadata = self.manifest()
        if metadata.get("type") != "module" or "s0ma" in metadata:
            raise ValueError("Expected an ordinary TypeScript package with type: module")
        for entry in self.roster["files"]:
            path = entry["path"]
            if entry["role"] == "asset" and Path(path).name.lower() == "package.json":
                raise ValueError(f"{path}: nested package boundaries are unsupported")
        validate_tsconfig(self.root)
        if not self.sources:
            raise ValueError("No TypeScript implementations under the source root")

    def manifest(self) -> dict[str, Any]:
        path = _entry(self.root, "package.json")
        return locked._object(locked._text(locked._read(path), path), path)

    def dependencies(self, files: list[dict[str, Any]]) -> dict[str, str]:
        for item in files:
            for ref in item["imports"]:
                specifier = ref["from"]
                if specifier.startswith("."):
                    continue
                if ref["typeOnly"]:
                    raise ValueError(f"{item['path']}: type-only npm imports are unsupported")
                local, name = ref["alias"], ref["symbol"]
                binding = {"from": specifier, "kind": "named", "name": name}
                if name in ("*", "default"):
                    binding = {"from": specifier, "kind": (
                        "namespace" if name == "*" else "default"
                    )}
                if self.imports.setdefault(local, binding) != binding:
                    raise ValueError(f"{item['path']}: conflicting npm bindings for {local}")
        if not self.imports:
            return {}
        self.npm, virtual = locked.snapshot(self.root, self.imports)
        return virtual

    def stage(self, stage: Path, settings: dict[str, Any]) -> None:
        """Carry only the selected locked files. Never inherit hooks or scripts."""
        manifest = self.manifest()
        package = {k: manifest[k] for k in _FIELDS if k in manifest and self.npm}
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

    def check_unchanged(self) -> None:
        current, _, _ = perimeter.inventory(
            self.root, self.roster["source_root"], self.roster["test_root"]
        )
        if current != self.roster:
            raise ValueError("Project changed during migration")
        perimeter.registered(self.root, current)
        if self.npm and locked.snapshot(self.root, self.imports)[0] != self.npm:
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
        contents = self.tests.copy()
        for item, entry in zip(files, plan["files"], strict=True):
            path = item["path"]
            js = path[:-2] + "js"
            types = re.sub(r"\.(m?)ts$", r".d.\1ts", path)
            if item.get("barrel"):
                code, api = item["js"], item["api"]
            else:
                target = posixpath.relpath(
                    f"build/{entry['module']}.mjs", posixpath.dirname("compat/" + js)
                )
                exported = [p for p in item["declarations"] if p["exported"]]
                values = [p["name"] for p in exported if p["kind"] != "MODEL"]
                names = [("type " if p["kind"] == "MODEL" else "") + p["name"]
                         for p in exported]
                suffix = f" }} from {json.dumps(target)};\n"
                code = "export { " + ", ".join(values) + suffix
                api = "export { " + ", ".join(names) + suffix
            if js in contents or types in contents:
                raise ValueError(f"{path}: compatibility file collision")
            contents[js] = code.encode()
            contents[types] = api.encode()
            entry["compatibility"] = "compat/" + js
        plan["compatibility"] = []
        for name, data in sorted(contents.items()):
            _write(stage / "compat" / name, data)
            plan["compatibility"].append({
                "path": "compat/" + name, "sha256": locked._digest(data),
                "role": "test" if name in self.tests else "facade",
            })
