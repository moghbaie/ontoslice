"""Name and synonym lookup restricted to the ontology branch of one entity type."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cached_property

from ..config import EntityType
from .model import Ontology

_PUNCTUATION = re.compile(r"[^\w%+]+")
_POSSESSIVE = re.compile(r"['’]s\b")


def normalize(text: str) -> str:
    return _PUNCTUATION.sub(" ", _POSSESSIVE.sub("", text.lower())).strip().replace("_", " ")


def singular(text: str) -> str | None:
    """The phrase with its last word made singular, when it looks like a regular plural."""
    if len(text) < 5 or not text.endswith("s") or text.endswith(("ss", "us", "is")):
        return None
    if text.endswith("ies"):
        return text[:-3] + "y"
    if text.endswith(("ches", "shes", "xes", "sses")):
        return text[:-2]
    return text[:-1]


def is_acronym(text: str) -> bool:
    return len(text) <= 6 and " " not in text and sum(c.isupper() for c in text) >= 2


@dataclass(frozen=True, slots=True)
class Name:
    term_id: str
    kind: str  # label, EXACT or RELATED
    text: str


class BranchIndex:
    """Labels and synonyms of the terms below an entity type's roots (the roots themselves excluded:
    they are category names such as "disease", not something a text is about)."""

    def __init__(self, onto: Ontology, entity: EntityType) -> None:
        self.onto = onto
        if entity.roots:
            self.members = onto.descendants(entity.roots) - set(entity.roots)
        else:  # a top term without children is a term like any other, not a category
            self.members = onto.own_terms() - {t for t in onto.tops() if onto.children.get(t)}
        if entity.exclude:
            self.members -= onto.descendants(entity.exclude)
        self.names: dict[str, list[Name]] = {}
        for term_id in sorted(self.members):
            term = onto.terms[term_id]
            if term.obsolete or not term.name:
                continue
            self._add(Name(term_id, "label", term.name))
            for synonym in term.synonyms:
                if synonym.scope in ("EXACT", "RELATED"):
                    self._add(Name(term_id, synonym.scope, synonym.text))

    def _add(self, name: Name) -> None:
        if key := normalize(name.text):
            self.names.setdefault(key, []).append(name)

    @cached_property
    def keys(self) -> list[str]:
        return list(self.names)

    def lookup(self, surface: str) -> list[Name]:
        """Names equal to the surface form, best kind first. An acronym only matches in capitals,
        so the word "aids" is not the disease AIDS."""
        key = normalize(surface)
        for candidate in (key, singular(key)):
            hits = [
                n
                for n in self.names.get(candidate or "", ())
                if not is_acronym(n.text) or sum(c.isupper() for c in surface) >= 2
            ]
            if hits:
                order = {"label": 0, "EXACT": 1, "RELATED": 2}
                return sorted(hits, key=lambda n: (order[n.kind], n.term_id))
        return []
