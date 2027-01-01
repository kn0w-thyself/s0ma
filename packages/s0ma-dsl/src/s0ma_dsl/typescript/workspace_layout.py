"""Project a physical dependency graph into a link-free Node installation."""

from __future__ import annotations

from collections import defaultdict

Edges = dict[str, dict[str, str | None]]


def _dominators(edges: Edges, parents: dict[str, set[str]]) -> dict[str, str]:
    """Find the closest package through which every path to each dependency passes."""
    all_nodes = set(edges)
    dom = {node: all_nodes.copy() for node in edges}
    dom[""] = {""}
    changed = True
    while changed:
        changed = False
        for node in parents:
            shared = set.intersection(*(dom[p] for p in parents[node])) | {node}
            if shared != dom[node]:
                dom[node] = shared
                changed = True
    return {n: max(dom[n] - {n}, key=lambda p: len(dom[p])) for n in parents}


def layout(edges: Edges, peers: dict[str, set[str]]) -> dict[str, str]:
    """Place each physical package once. Check the lookup from every consumer.

    The empty string is the migrating app. Nodes are physical, workspace-relative
    paths. Missing optional edges must remain missing, even after hoisting.
    """
    targets: dict[str, set[str | None]] = defaultdict(set)
    parents: dict[str, set[str]] = defaultdict(set)
    names: dict[str, str] = {}
    for owner, imports in edges.items():
        for name, target in imports.items():
            targets[name].add(target)
            if target is not None:
                parents[target].add(owner)
                names[target] = name
    # Hosts must see their plugin's installed peer too. Write these
    # visibility constraints separately from the actual manifest edges.
    lookups = {owner: dict(imports) for owner, imports in edges.items()}
    for plugin, dependencies in peers.items():
        for name in dependencies:
            peer = edges[plugin][name]
            if peer is None:
                continue
            for host in parents[plugin]:
                if lookups[host].setdefault(name, peer) != peer:
                    raise ValueError(f"{plugin}: incompatible {name} peer in {host or 'app'}")
    # Preserve the compact layout for unambiguous graphs. Otherwise use the
    # nearest shared scope. A peer must also be visible to its consumer's host.
    if all(len(choices) == 1 for choices in targets.values()):
        scopes = dict.fromkeys(names, "")
    else:
        # A package and its hosts must see the same peer. Include those
        # incoming edges before computing shared scopes, so dependencies
        # shared with the peer stay visible when the peer moves up.
        changed = True
        while changed:
            changed = False
            for owner, dependencies in peers.items():
                for name in dependencies:
                    provider = edges[owner][name]
                    if provider and not parents[owner] <= parents[provider]:
                        parents[provider].update(parents[owner])
                        changed = True
        scopes = _dominators(edges, parents)

    slots: dict[tuple[str, str], str] = {}
    for node, scope in scopes.items():
        key = scope, names[node]
        if key in slots:
            raise ValueError(f"{names[node]}: incompatible workspace installations in one scope")
        slots[key] = node
    for owner, imports in lookups.items():
        for name, expected in imports.items():
            scope = owner
            while scope and (scope, name) not in slots:
                scope = scopes[scope]
            if slots.get((scope, name)) != expected:
                raise ValueError(f"{owner}: cannot preserve resolution of {name}")

    def relative(node: str) -> str:
        parts = []
        while node:
            parts.append("node_modules/" + names[node])
            node = scopes[node]
        return "/".join(reversed(parts))

    return {node: relative(node) for node in names}
