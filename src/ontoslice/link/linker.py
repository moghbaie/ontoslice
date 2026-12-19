"""Link a mention to one term of the branch mapped to its entity type, or to nothing."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import replace

from ..config import Config
from ..ontologies.index import BranchIndex, normalize
from ..ontologies.model import Ontology
from ..text.abbrev import Abbreviations
from .embed import EmbeddingMatcher
from .fuzzy import fuzzy_candidates
from .model import Link
from .rerank import Reranker

# Scores of rule-based matches order them by trust; they are not probabilities.
KINDS = {"label": ("label", 1.0), "EXACT": ("exact_synonym", 0.95), "RELATED": ("related_synonym", 0.8)}
BROADER_SCORE = 0.6
_TAIL = re.compile(r"\s+(?:with|without|of|due to|secondary to|from|in|on|at|for|by)\s.*$", re.I)


class Linker:
    def __init__(
        self,
        config: Config,
        ontologies: dict[str, Ontology],
        embedder: EmbeddingMatcher | None = None,
        reranker: Reranker | None = None,
    ) -> None:
        self.options = config.linking
        self.ontologies = ontologies
        self.entities = config.entity_types
        self.indexes = {
            label: BranchIndex(ontologies[e.ontology], e) for label, e in config.entity_types.items()
        }
        self.abbreviations = Abbreviations.load(config.abbreviations)
        self._blocks = [(b.term, re.compile(b.when, re.I)) for b in self.options.blocks]
        if embedder is None and self.options.embedding:
            embedder = EmbeddingMatcher(self.options.embed_model)
        if reranker is None and self.options.rerank.enabled:
            reranker = Reranker(self.options.rerank)
        self.embedder, self.reranker = embedder, reranker

    def ontology(self, etype: str) -> Ontology:
        return self.ontologies[self.entities[etype].ontology]

    def blocked(self, sentence: str) -> set[str]:
        return {term for term, when in self._blocks if when.search(sentence)}

    def _lookup(self, surface: str, etype: str, banned: set[str]) -> Link | None:
        hits = [n for n in self.indexes[etype].lookup(surface) if n.term_id not in banned]
        if not hits:
            return None
        best = hits[0]
        method, score = KINDS[best.kind]
        others = dict.fromkeys(n.term_id for n in hits if n.kind == best.kind and n.term_id != best.term_id)
        note = f"ambiguous: also {', '.join(others)}" if others else ""
        return Link(best.term_id, method, "exact", score, note)

    def exact(self, surface: str, etype: str, banned: set[str] | None = None) -> Link | None:
        """Abbreviation, label and synonym matches only."""
        banned = banned or set()
        # The domain's own abbreviation list outranks the many acronyms found in ontologies.
        if expansion := self.abbreviations.expand(surface):
            if link := self._lookup(expansion.text, etype, banned):
                note = f"expanded to {expansion.text!r}"
                link = replace(link, method=f"abbreviation+{link.method}", note=_join(note, link.note))
                if expansion.broader:
                    link = replace(link, match_type="broader", score=BROADER_SCORE)
                return link
            if surface in self.abbreviations:
                return None
        return self._lookup(surface, etype, banned)

    def _broader(self, surface: str, etype: str, banned: set[str]) -> Link | None:
        for shorter in _shorten(surface):
            if link := self._lookup(shorter, etype, banned):
                note = _join(f"no term for the full phrase; used {shorter!r}", link.note)
                return Link(link.term_id, f"broader+{link.method}", "broader", BROADER_SCORE, note)
        return None

    def link(self, surface: str, etype: str, sentence: str = "") -> Link | None:
        banned = self.blocked(sentence or surface)
        exact = self.exact(surface, etype, banned)
        if exact and not (self.reranker and exact.note.startswith("ambiguous")):
            return exact

        index = self.indexes[etype]
        expansion = self.abbreviations.expand(surface)
        text = expansion.text if expansion else surface
        limit = self.options.rerank.top_k
        candidates = [exact] if exact else []
        candidates += fuzzy_candidates(index, text, self.options.fuzzy_cutoff, limit)
        if self.embedder:
            candidates += self.embedder.candidates(index, text, self.options.embed_cutoff, limit)
        if self.options.broader_fallback and (broader := self._broader(text, etype, banned)):
            candidates.append(broader)
        unique: dict[str, Link] = {}
        for link in candidates:
            if link.term_id not in banned:
                unique.setdefault(link.term_id, link)
        shortlist = list(unique.values())
        if not shortlist:
            return None
        if self.reranker:
            return self.reranker.pick(self.ontology(etype), surface, etype, sentence, shortlist)
        return shortlist[0]


def _join(*notes: str) -> str:
    return "; ".join(n for n in notes if n)


def _shorten(surface: str) -> Iterator[str]:
    """Phrases that name a more general concept: drop what follows "with/of/...", then modifiers
    from the left ("severe ischemic cardiomyopathy" -> "ischemic cardiomyopathy" -> ...)."""
    head = _TAIL.sub("", surface)
    if head != surface:
        yield head
    words = head.split()
    for i in range(1, len(words)):
        rest = " ".join(words[i:])
        if len(normalize(rest)) >= 4:
            yield rest
