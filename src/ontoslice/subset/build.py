"""Seeds -> subset -> branches (with roots, optional parents) -> triples."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ..config import BranchRule
from ..ontologies.model import Ontology

if TYPE_CHECKING:
    from .lateral import LateralEdge

Edge = tuple[str, str, str]  # subject, relation, object


@dataclass
class Branch:
    """One sub-structure: a root, the terms below it, and optional parents above it."""

    ontology: str
    root_id: str
    root_name: str
    roles: dict[str, str]  # term ID -> seed | branch | parent
    edges: list[Edge]
    kind: str = "split"  # split | system | other | merged
    lateral: list[LateralEdge] = field(default_factory=list)  # sideways links, when asked for
    # Filled in by pruning: the terms each inferred edge skips (one entry per path), what was removed,
    # and the hops of the whole branch.
    inferred: dict[Edge, list[tuple[str, ...]]] = field(default_factory=dict)
    pruned: list[str] = field(default_factory=list)
    removed_edges: list[Edge] = field(default_factory=list)
    distances: dict[str, int] | None = None

    @property
    def seeds(self) -> list[str]:
        return sorted(t for t, role in self.roles.items() if role == "seed")

    @property
    def terms(self) -> list[str]:
        """The branch's own terms (seeds included, added parents not)."""
        return sorted(t for t, role in self.roles.items() if role != "parent")

    def hops(self) -> dict[str, int]:
        """Steps in the ontology from the nearest seed up to each term."""
        if self.distances is not None:
            return self.distances
        up: dict[str, list[str]] = {}
        for s, _, o in self.edges:
            up.setdefault(s, []).append(o)
        hops = dict.fromkeys(self.seeds, 0)
        level = list(hops)
        while level:
            following = []
            for t in level:
                for parent in up.get(t, ()):
                    if parent not in hops:
                        hops[parent] = hops[t] + 1
                        following.append(parent)
            level = following
        return hops

    @property
    def parents(self) -> list[str]:
        return sorted(t for t, role in self.roles.items() if role == "parent")


@dataclass
class Subset:
    ontology: Ontology
    seeds: set[str]
    terms: set[str]
    branches: list[Branch] = field(default_factory=list)
    pruned: set[str] = field(default_factory=set)  # terms that pruning removed from every branch


def parents_above(onto: Ontology, root: str, levels: int | str) -> set[str]:
    """Ancestors within `levels` is_a steps of `root`, through every parent; "root" means all."""
    found: set[str] = set()
    frontier = {root}
    step = 0
    while frontier and (levels == "root" or step < int(levels)):
        frontier = {p for t in frontier for _, p in onto.up(t)} - found - {root}
        found |= frontier
        step += 1
    return found


def _edges(onto: Ontology, terms: Iterable[str], relations: Iterable[str]) -> list[Edge]:
    inside = set(terms)
    relations = tuple(relations)
    return [(t, rel, p) for t in sorted(inside) for rel, p in onto.up(t, relations) if p in inside]


def _make(
    onto: Ontology,
    root: str,
    seeds: set[str],
    relations: tuple[str, ...],
    levels: int | str,
    kind: str,
) -> Branch | None:
    """The branch of every path from a seed up to `root`, or None when no seed reaches it."""
    covered = {s for s in seeds if root in onto.ancestors([s], relations)}
    if not covered:
        return None
    closure = onto.ancestors(covered, relations)
    # Walk down from the root inside the closure: what is reached lies on a seed-to-root path.
    child_edges: dict[str, list[str]] = {}
    for t in closure:
        for _, p in onto.up(t, relations):
            child_edges.setdefault(p, []).append(t)
    inside = {root}
    stack = [root]
    while stack:
        for child in child_edges.get(stack.pop(), ()):
            if child not in inside:
                inside.add(child)
                stack.append(child)
    roles = {t: "seed" if t in covered else "branch" for t in inside}
    own = _edges(onto, inside, relations)
    above = parents_above(onto, root, levels) - inside
    roles |= {t: "parent" for t in above}
    # Only the root attaches to the added parents; other cross-links would blur the branch.
    upper = [e for e in _edges(onto, above | {root}, ("is_a",)) if e not in own]
    return Branch(onto.key, root, onto.name(root), roles, own + upper, kind)


def split(
    onto: Ontology,
    seeds: set[str],
    rule: BranchRule,
    entity_roots: list[str],
    relations: tuple[str, ...],
    levels: int | str,
) -> list[Branch]:
    """Branches for one ontology. Every seed ends up in at least one branch."""
    branches: list[Branch] = []
    above = onto.ancestors(seeds, relations)  # whole ontologies can have very many roots
    if rule.systems:
        linked = tuple(dict.fromkeys((*relations, "part_of")))
        made = (_make(onto, s, seeds, linked, levels, "system") for s in rule.systems)
        branches += [b for b in made if b]
    if rule.split_at or not rule.systems:
        split_nodes = rule.split_at or entity_roots
        roots = dict.fromkeys(
            c for node in split_nodes for c in sorted(onto.children.get(node, ())) if c in above
        )
        # A root that is itself a split node has already been divided further.
        for root in (r for r in roots if r not in split_nodes):
            if branch := _make(onto, root, seeds, relations, levels, "split"):
                branches.append(branch)
    left = seeds - {s for b in branches for s in b.seeds}
    for root in [
        *(r for r in entity_roots if r in above),
        *sorted(left),
    ]:  # the last resort is the seed on its own
        if not left:
            break
        if branch := _make(onto, root, left, relations, levels, "other"):
            branches.append(branch)
            left -= set(branch.seeds)
    return sorted(branches, key=lambda b: (b.kind == "other", -len(b.seeds), b.root_name))


def merge_branches(onto: Ontology, branches: list[Branch]) -> list[Branch]:
    """Join branches that share an added parent under their closest common parent."""
    todo = list(branches)
    while True:
        shared = Counter(p for b in todo for p in b.parents)
        best = [p for p, n in shared.items() if n > 1]
        if not best:
            break
        # Most branches joined first, then the lowest parent (the one with the most ancestors).
        root = min(best, key=lambda p: (-shared[p], -len(onto.ancestors([p])), p))
        group = [b for b in todo if root in b.parents]
        above = onto.ancestors([root]) - {root}
        roles: dict[str, str] = {}
        for branch in group:
            for t, role in branch.roles.items():
                new = role if role != "parent" or t in above else "branch"
                # Parents that do not lead to the new root stay parents of the group.
                if role == "parent" and t != root and root not in onto.ancestors([t]):
                    new = "parent"
                if roles.get(t) != "seed" and not (roles.get(t) == "branch" and new == "parent"):
                    roles[t] = new
        edges = list(dict.fromkeys(e for b in group for e in b.edges))
        merged = Branch(onto.key, root, onto.name(root), roles, edges, "merged")
        todo = [b for b in todo if b not in group] + [merged]
    return sorted(todo, key=lambda b: (b.kind == "other", -len(b.seeds), b.root_name))


def build_subset(
    onto: Ontology,
    seeds: set[str],
    rule: BranchRule,
    entity_roots: list[str],
    relations: tuple[str, ...] = ("is_a",),
    levels: int | str = 0,
    merge: bool = False,
) -> Subset:
    terms = onto.ancestors(seeds, relations)
    branches = split(onto, seeds, rule, entity_roots, relations, levels)
    for branch in branches:
        terms |= set(branch.terms)
    if merge:
        branches = merge_branches(onto, branches)
    return Subset(onto, seeds, terms, branches)
