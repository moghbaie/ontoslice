"""In-memory ontology: terms, the hierarchy, and traversal."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from ..errors import ConfigError

_IDENTIFIERS = re.compile(r"^https?://identifiers\.org/([^/:]+)[/:]")


def prefix_of(term_id: str) -> str:
    """`HP:0002094` -> `HP`; empty for an ID that is a web address."""
    if match := _IDENTIFIERS.match(term_id):
        return match[1].upper()
    return "" if "://" in term_id or ":" not in term_id else term_id.split(":")[0]


@dataclass(slots=True)
class Synonym:
    text: str
    scope: str  # EXACT, RELATED, BROAD or NARROW


@dataclass(slots=True)
class Term:
    id: str
    name: str = ""
    parents: list[str] = field(default_factory=list)
    relations: list[tuple[str, str]] = field(default_factory=list)  # (relation, target)
    synonyms: list[Synonym] = field(default_factory=list)
    obsolete: bool = False
    replaced_by: str | None = None


@dataclass
class Ontology:
    key: str
    version: str
    terms: dict[str, Term]
    alt_ids: dict[str, str] = field(default_factory=dict)
    path: str = ""
    sha256: str = ""
    prefix: str = ""  # of the ontology's own terms; files also bundle terms from elsewhere
    relation_names: dict[str, str] = field(default_factory=dict)  # relation ID -> readable name

    def __post_init__(self) -> None:
        self.children: dict[str, list[str]] = {}
        for term in self.terms.values():
            for parent in term.parents:
                self.children.setdefault(parent, []).append(term.id)

    def set_prefix(self, registered: str) -> None:
        """Use the registered prefix if the file has it, else the most common one. Frequency alone
        misleads: cl.obo holds more GO terms than CL terms."""
        counts = Counter(prefix_of(t.id) for t in self.terms.values() if not t.obsolete)
        match = [p for p in counts if registered and p.lower() == registered.lower()]
        self.prefix = match[0] if match else max(counts, key=lambda p: (counts[p], p), default="")

    def own_terms(self) -> set[str]:
        """The live terms this ontology defines itself."""
        return {t.id for t in self.terms.values() if not t.obsolete and prefix_of(t.id) == self.prefix}

    def tops(self) -> list[str]:
        """Its own terms that are not below another one of its own."""
        own = self.own_terms()
        return sorted(t for t in own if not own.intersection(self.terms[t].parents))

    def name(self, term_id: str) -> str:
        term = self.terms.get(term_id)
        return term.name if term and term.name else term_id

    def resolve(self, term_id: str) -> str | None:
        """Current ID for `term_id`, following alternative and replaced IDs; None if unknown."""
        seen: set[str] = set()
        current: str | None = term_id
        while current and current not in seen:
            seen.add(current)
            term = self.terms.get(current)
            if term is None:
                current = self.alt_ids.get(current)
            elif term.obsolete:
                current = term.replaced_by
            else:
                return current
        return None

    def require(self, term_id: str, where: str) -> None:
        term = self.terms.get(term_id)
        if term is None or term.obsolete:
            state = "is obsolete" if term else "does not exist"
            current = self.resolve(term_id)
            hint = f"; use {current} ({self.name(current)})" if current else ""
            raise ConfigError(f"{where}: {term_id} {state} in {self.key} (version {self.version}){hint}")

    def up(self, term_id: str, relations: Iterable[str] = ("is_a",)) -> list[tuple[str, str]]:
        """Edges (relation, parent) from a term to live terms that this ontology defines."""
        term = self.terms.get(term_id)
        if term is None:
            return []
        wanted = set(relations)
        edges = [("is_a", p) for p in term.parents] if "is_a" in wanted else []
        edges += [edge for edge in term.relations if edge[0] in wanted]
        return [e for e in dict.fromkeys(edges) if e[1] in self.terms and not self.terms[e[1]].obsolete]

    def ancestors(self, seeds: Iterable[str], relations: Iterable[str] = ("is_a",)) -> set[str]:
        """The seeds and everything above them."""
        relations = tuple(relations)
        seen = set(seeds)
        stack = list(seen)
        while stack:
            for _, parent in self.up(stack.pop(), relations):
                if parent not in seen:
                    seen.add(parent)
                    stack.append(parent)
        return seen

    def descendants(self, roots: Iterable[str]) -> set[str]:
        """The roots and everything below them through is_a."""
        seen = set(roots)
        stack = list(seen)
        while stack:
            for child in self.children.get(stack.pop(), ()):
                if child not in seen:
                    seen.add(child)
                    stack.append(child)
        return seen
