"""Sideways links: what the terms in the text are connected to, outside the is_a hierarchy.

A branch only holds edges on a path to its root. Here, edges of the relations the user asked for are
followed from the seed terms, and each is labelled with how much is known about its object, so that an
incomplete triple is kept and marked instead of dropped.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache

from rapidfuzz import process

from ..config import Lateral, builtin
from ..errors import ConfigError
from ..ontologies.model import Ontology
from ..ontologies.obo import RELATION_ALIASES
from .build import Branch, Subset

COMPLETE = "complete"
OUTSIDE = "object_outside_subset"
NOT_LOADED = "object_not_loaded"
EXTERNAL = "object_external"
OBSOLETE = "object_obsolete"
MISSING = "object_missing"
INCOMPLETE = {NOT_LOADED, EXTERNAL, OBSOLETE, MISSING}

DIRECTIONS = {"is_a": "up", "part_of": "up", "has_part": "down"}
# Bookkeeping that is written as relations in some files.
METADATA = {
    "curated_content_resource", "excluded_subclassof", "dc_contributor", "seealso", "should_conform_to",
    "implements_design_pattern", "source_atlas", "fma_set_term",
}  # fmt: skip
_IDENTIFIERS = re.compile(r"^https?://identifiers\.org/([^/:]+)[/:]")


@dataclass(frozen=True)
class LateralEdge:
    ontology: str  # the ontology that states the edge
    subject: str
    predicate: str
    object: str
    subject_label: str
    object_label: str  # empty when unknown
    status: str
    hop: int
    direction: str
    replacement: str = ""  # the current ID, when the object is obsolete and has one


@cache
def known_prefixes() -> frozenset[str]:
    """Prefixes of the ontologies registered at the OBO Foundry (a snapshot, so no download)."""
    return frozenset(builtin("obo_prefixes.txt").read_text(encoding="utf-8").split())


def prefix_of(term_id: str) -> str:
    if match := _IDENTIFIERS.match(term_id):
        return match[1].upper()
    return "" if "://" in term_id or ":" not in term_id else term_id.split(":")[0]


def _plain(relation: str) -> str:
    return re.sub(r"[\W_]+", "_", RELATION_ALIASES.get(relation, relation).lower())


class LateralFinder:
    def __init__(self, options: Lateral, ontologies: dict[str, Ontology], roots: Iterable[str]) -> None:
        self.options = options
        self.ontologies = ontologies
        self.homes: dict[str, Ontology] = {}  # prefix -> the loaded ontology that defines it
        for onto in ontologies.values():
            # Files bundle terms imported from elsewhere; the most common prefix is the file's own.
            counts = Counter(prefix_of(t) for t in onto.terms)
            own = {counts.most_common(1)[0][0]}
            own |= {
                prefix_of(r) for r in roots if r in onto.terms and counts[prefix_of(r)] > len(onto.terms) / 4
            }
            for prefix in own:
                self.homes.setdefault(prefix, onto)
        self.relations = self._match_relations()
        directions = {_plain(k): v for k, v in {**DIRECTIONS, **options.directions}.items()}
        self.directions = directions

    def _match_relations(self) -> dict[str, set[str]]:
        """Per ontology, the relation IDs meant by the requested IDs or names."""
        used = {
            key: {r for t in onto.terms.values() if not t.obsolete for r, _ in t.relations}
            for key, onto in self.ontologies.items()
        }
        matched: dict[str, set[str]] = {key: set() for key in used}
        for wanted in self.options.relations:
            found = False
            for key, relations in used.items():
                names = self.ontologies[key].relation_names
                hits = {r for r in relations if _plain(wanted) in (_plain(r), _plain(names.get(r, r)))}
                matched[key] |= hits
                found |= bool(hits)
            if not found:
                available = {
                    self.ontologies[key].relation_names.get(r, r).replace(" ", "_")
                    for key, relations in used.items()
                    for r in relations
                }
                choices = sorted(n for n in available if _plain(n) not in METADATA)
                close = [n for n, _, _ in process.extract(wanted, choices, processor=_plain, limit=5)]
                hint = f"; the closest are: {', '.join(close)}" if close else ""
                raise ConfigError(f"no loaded ontology uses the lateral relation {wanted!r}{hint}")
        return matched

    def direction(self, source: Ontology, relation: str) -> str:
        name = source.relation_names.get(relation, relation)
        return self.directions.get(_plain(relation)) or self.directions.get(_plain(name)) or "sideways"

    def _classify(self, source: Ontology, object_id: str, inside: set[str]) -> tuple[str, str]:
        """(status, replacement ID) of an edge's object."""
        home = self.homes.get(prefix_of(object_id))
        holder = home or source
        term = holder.terms.get(object_id)
        if (term and term.obsolete) or (term is None and object_id in holder.alt_ids):
            return OBSOLETE, holder.resolve(object_id) or ""
        if home is None:
            return (NOT_LOADED if prefix_of(object_id) in known_prefixes() else EXTERNAL), ""
        if term is None:
            return MISSING, ""
        return (COMPLETE if object_id in inside else OUTSIDE), ""

    def _label(self, source: Ontology, term_id: str) -> str:
        if self.options.complete == "none":
            return ""
        for onto in (self.homes.get(prefix_of(term_id)), source):
            if onto and (term := onto.terms.get(term_id)) and term.name:
                return term.name
        return ""

    def find(self, branch: Branch, inside: set[str]) -> list[LateralEdge]:
        """The links of one branch. `inside` holds the terms of all subsets of the run."""
        found: dict[tuple[str, str, str], LateralEdge] = {}
        present = set(branch.edges)

        def add(source: Ontology, s: str, p: str, o: str, hop: int) -> str:
            status, replacement = self._classify(source, o, inside)
            if status in INCOMPLETE and not self.options.keep_incomplete:
                return status
            old = found.get((s, p, o))
            if (s, p, o) not in present and (old is None or hop < old.hop):
                found[s, p, o] = LateralEdge(
                    source.key, s, p, o, source.name(s), self._label(source, o), status, hop,
                    self.direction(source, p), replacement,
                )  # fmt: skip
            return status

        reached: dict[str, int] = {}  # object in a loaded ontology -> hop
        frontier = [(self.ontologies[branch.ontology], seed) for seed in branch.seeds]
        visited = set(branch.seeds)
        for hop in range(1, self.options.depth + 1):
            following = []
            for source, subject in frontier:
                for predicate, obj in dict.fromkeys(source.terms[subject].relations):
                    if predicate not in self.relations[source.key]:
                        continue
                    if add(source, subject, predicate, obj, hop) in (COMPLETE, OUTSIDE):
                        reached.setdefault(obj, hop)
                        if obj not in visited:
                            visited.add(obj)
                            following.append((self.homes[prefix_of(obj)], obj))
            frontier = following
        if self.options.complete == "ancestors":
            for obj, start in reached.items():
                home = self.homes[prefix_of(obj)]
                level, seen, hop = {obj}, {obj}, start
                while level:
                    hop += 1
                    above = set()
                    for t in sorted(level):
                        for _, parent in home.up(t):
                            add(home, t, "is_a", parent, hop)
                            above.add(parent)
                    level = above - seen
                    seen |= above
        return sorted(found.values(), key=lambda e: (e.hop, e.subject, e.predicate, e.object))


def add_lateral(
    subsets: dict[str, Subset], ontologies: dict[str, Ontology], options: Lateral, roots: Iterable[str]
) -> None:
    """Fill in `lateral` on every branch."""
    if not options.relations:
        return
    finder = LateralFinder(options, ontologies, roots)
    inside = {t for s in subsets.values() for t in s.terms}
    for subset in subsets.values():
        for branch in subset.branches:
            branch.lateral = finder.find(branch, inside)
