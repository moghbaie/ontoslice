"""The mention record, and how mentions from several extractors are combined."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ..link.linker import Linker
from ..link.model import Link
from ..text.split import Sentence


@dataclass
class Mention:
    start: int
    end: int
    text: str
    entity_type: str
    sentence: Sentence
    source: str  # dictionary or gliner
    doc: str = ""
    context: str = "affirmed"
    link: Link | None = None

    def overlaps(self, other: Mention) -> bool:
        return self.start < other.end and other.start < self.end


def combine(mentions: Iterable[Mention], linker: Linker) -> list[Mention]:
    """Union without overlaps. A span the ontology knows exactly beats one it does not, then the
    longer span wins; for the same span GLiNER's type wins, since it has read the sentence."""

    def rank(m: Mention) -> tuple[bool, int, bool, int]:
        exact = linker.exact(m.text, m.entity_type, linker.blocked(m.sentence.text))
        return (exact is None, m.start - m.end, m.source != "gliner", m.start)

    kept: list[Mention] = []
    for mention in sorted(mentions, key=rank):
        if not any(mention.overlaps(k) for k in kept):
            kept.append(mention)
    return sorted(kept, key=lambda m: m.start)
