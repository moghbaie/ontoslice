"""Optional pruning: shorten the chains of a branch, without losing a term of the text or a fork."""

from __future__ import annotations

from .build import Branch, Edge, Subset

# A chain of these has a known meaning: is_a all the way is is_a, and with any part_of in it, part_of.
COMPOSABLE = {"is_a", "part_of"}


def _collapse(branch: Branch) -> None:
    up: dict[str, list[tuple[str, str]]] = {}
    down: dict[str, list[str]] = {}
    for s, relation, o in branch.edges:
        up.setdefault(s, []).append((relation, o))
        down.setdefault(o, []).append(relation)
    skip = {
        t
        for t, role in branch.roles.items()
        if role == "branch" and t != branch.root_id
        and len(up.get(t, ())) == len(down.get(t, ())) == 1
        and {up[t][0][0], down[t][0]} <= COMPOSABLE
    }  # fmt: skip
    if not skip:
        return
    branch.distances = branch.hops()  # in steps of the ontology, so taken before terms go
    stated = {e for e in branch.edges if e[0] not in skip and e[2] not in skip}
    edges: dict[Edge, None] = {}
    for s, relation, o in branch.edges:
        if s in skip:
            continue
        path = []
        while o in skip:
            path.append(o)
            following, o = up[o][0]
            relation = "part_of" if "part_of" in (relation, following) else "is_a"
        edge = (s, relation, o)
        if path and s == o:  # a circle in the ontology
            continue
        edges[edge] = None
        if path and edge not in stated:
            branch.inferred.setdefault(edge, []).append(tuple(path))
    branch.removed_edges = [e for e in branch.edges if e not in stated]
    branch.edges = list(edges)
    branch.roles = {t: role for t, role in branch.roles.items() if t not in skip}
    branch.pruned = sorted(skip)


def collapse_chains(subset: Subset) -> None:
    """Replace each run of in-between terms by one inferred edge.

    Kept are the terms of the text, branch roots, added parents, and every term with more than one
    edge up or down.
    """
    for branch in subset.branches:
        _collapse(branch)
    kept = {t for b in subset.branches for t in b.roles}
    subset.pruned = {t for b in subset.branches for t in b.pruned} - kept
    subset.terms -= subset.pruned
