"""Select the modules an incremental TypeScript migration can convert together."""

from __future__ import annotations

import posixpath
import re
from collections import Counter
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Container, Iterable

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")


def _named(name: str) -> bool:
    return bool(_IDENTIFIER.fullmatch(name)) and name != "__s0ma"


def _own(item: dict[str, Any]) -> list[str]:
    """Reasons to refuse a module regardless of what it imports."""
    reasons = list(item["blockers"])
    if not item.get("barrel") and not reasons and not any(
        p["exported"] for p in item["declarations"]
    ):
        reasons.append("expected a named export")
    reasons.extend(
        f"unsupported or reserved declaration name {p['name']!r}"
        for p in item["declarations"] if not _named(p["name"])
    )
    return reasons


def target_path(path: str, specifier: str, known: Container[str]) -> str | None:
    base = posixpath.normpath(posixpath.join(posixpath.dirname(path), specifier))
    index = posixpath.normpath(posixpath.join(base, "index.ts"))
    renamed, changed = re.subn(r"\.([cm]?)js$", r".\1ts", base)
    if specifier.rsplit("/", 1)[-1] in ("", ".", ".."):
        candidates = [index]
    elif changed:
        candidates = [renamed]
        if base.endswith(".js"):
            candidates.extend([renamed + "x", base + "x"])
    else:
        candidates = [base + ".ts", index]
    return next((name for name in candidates if name in known), None)


def _binding(ref: dict[str, Any], exported: dict[str, str] | None) -> str | None:
    """Check one local import. Exports are None if the target itself is refused."""
    symbol, alias, source = ref["symbol"], ref["alias"], ref["from"]
    if ref.get("require") or symbol == "default" or not _named(symbol) or not _named(alias):
        return f"invalid binding {symbol!r} as {alias!r} from {source}"
    if exported is None:
        return None
    if symbol not in exported:
        return f"{symbol} is not exported by {source}"
    if ref["typeOnly"] and exported[symbol] not in ("MODEL", "SERVICE"):
        return f"only MODEL and class imports can be type-only: {symbol} from {source}"
    return None


def _components(edges: dict[str, list[str]], importers: dict[str, list[str]]) -> dict[str, str]:
    """Map each module to one representative of its strongly connected component."""
    order: list[str] = []
    seen: set[str] = set()
    for root in edges:
        if root in seen:
            continue
        seen.add(root)
        stack = [(root, iter(edges[root]))]
        while stack:
            path, rest = stack[-1]
            following = next((p for p in rest if p not in seen), None)
            if following is None:
                order.append(path)
                stack.pop()
            else:
                seen.add(following)
                stack.append((following, iter(edges[following])))
    component: dict[str, str] = {}
    for root in reversed(order):
        if root in component:
            continue
        component[root] = root
        todo = [root]
        while todo:
            for path in importers[todo.pop()]:
                if path not in component:
                    component[path] = root
                    todo.append(path)
    return component


def _closure(paths: Iterable[str], importers: dict[str, list[str]]) -> set[str]:
    """Refused modules together with everything that imports them."""
    rejected = set(paths)
    todo = list(rejected)
    while todo:
        for path in importers[todo.pop()]:
            if path not in rejected:
                rejected.add(path)
                todo.append(path)
    return rejected


def select(
    files: list[dict[str, Any]], *, installed: frozenset[str] = frozenset(),
    declarations_only: Container[str] = frozenset(),
) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    """Return the convertible modules in input order, and reasons for all other paths.

    Every member of an import cycle is refused, as is every otherwise convertible
    module sharing a component name. Neither choice depends on the input order.
    """
    items = {item["path"]: item for item in files}
    reasons = {path: _own(item) for path, item in items.items()}
    exports = {
        path: {p["name"]: p["kind"] for p in item["declarations"] if p["exported"]}
        for path, item in items.items() if not reasons[path]
    }
    edges: dict[str, list[str]] = {}
    importers: dict[str, list[str]] = {path: [] for path in items}
    for path, item in items.items():
        targets: dict[str, None] = {}
        # A pure re-export stays in compat. It requires every target, even
        # a type-only one, for the original declaration surface to resolve.
        for source in item.get("targets", []):
            target = target_path(path, source, items)
            if target is None:
                reasons[path].append(f"re-export target not found: {source}")
            else:
                targets[target] = None
        for ref in item["imports"]:
            source = ref["from"]
            if source.split("/", 1)[0] not in (".", ".."):
                if source in installed:
                    if not ref["typeOnly"] and source in declarations_only:
                        reasons[path].append(f"Only type imports could be verified for {source}")
                    continue
                alias = source.startswith(("@/", "~", "#", "/"))
                reasons[path].append(
                    f"path alias has no target: {source}" if alias
                    else f"requires a supported installed and locked npm import: {source}"
                )
                continue
            target = target_path(path, source, items)
            if target is None:
                reasons[path].append(f"import target not found: {source}")
                continue
            targets[target] = None
            reason = _binding(ref, exports.get(target))
            if reason:
                reasons[path].append(reason)
        edges[path] = list(targets)
        for target in targets:
            importers[target].append(path)

    component = _components(edges, importers)
    sizes = Counter(component.values())
    for path, root in component.items():
        if sizes[root] > 1 or path in edges[path]:
            reasons[path].append(f"import cycle through {root}")

    # Only modules that could otherwise be converted compete for a name.
    rejected = _closure((path for path in items if reasons[path]), importers)
    owners: dict[str, list[str]] = {}
    for path, item in items.items():
        if path not in rejected:
            for part in item["declarations"]:
                if part["kind"] != "HELPER":
                    owners.setdefault(part["name"], []).append(path)
    for name, paths in owners.items():
        if len(paths) > 1:
            for position, path in enumerate(paths):
                # Name a single other owner so that reasons stay linear.
                other = paths[0] if position else paths[1]
                reasons[path].append(f"duplicate component name {name} also in {other}")
    rejected = _closure((path for path in items if reasons[path]), importers)

    # Name direct imports only. Their own entries explain the rest of the chain.
    for path, targets_of in edges.items():
        reasons[path].extend(
            f"imports rejected module {target}" for target in targets_of
            if target in rejected and component[target] != component[path]
        )
    return (
        [item for item in files if item["path"] not in rejected],
        {path: list(dict.fromkeys(reasons[path])) for path in items if path in rejected},
    )
