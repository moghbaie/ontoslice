"""Find mentions by looking up every phrase in the loaded ontologies. Offline, no model."""

from __future__ import annotations

import re
from collections.abc import Iterable

from ..link.linker import Linker
from ..text.split import Sentence
from .mention import Mention

_TOKEN = re.compile(r"\w+(?:['’]\w+)?")
_MAX_WORDS = 8
# Ordinary words that are also names or synonyms somewhere in the ontologies.
_STOPWORDS = {
    "a", "about", "after", "all", "also", "an", "and", "any", "are", "as", "at", "be", "been", "before",
    "both", "but", "by", "can", "did", "do", "does", "done", "down", "due", "during", "each", "few",
    "for", "from", "had", "has", "have", "he", "her", "here", "him", "his", "how", "i", "if", "in",
    "into", "is", "it", "its", "may", "me", "more", "most", "my", "no", "nor", "not", "of", "off", "on",
    "once", "only", "or", "other", "our", "out", "over", "own", "per", "same", "she", "so", "some",
    "such", "than", "that", "the", "their", "them", "then", "there", "these", "they", "this", "those",
    "through", "to", "too", "under", "until", "up", "was", "we", "well", "were", "what", "when",
    "where", "which", "while", "who", "why", "will", "with", "would", "you", "your", "normal",
    "patient", "day", "days", "today", "daily", "week", "weeks", "month", "months", "year", "years",
    "time", "hour", "hours", "mg", "ml", "kg", "cm", "mm",
}  # fmt: skip


def find_mentions(
    sentences: Iterable[Sentence], linker: Linker, stoplist: Iterable[str] = ()
) -> list[Mention]:
    """Longest match first. Where one phrase fits several entity types, a preferred name
    beats a synonym, then config order decides."""
    stop = _STOPWORDS | {w.lower() for w in stoplist}
    mentions: list[Mention] = []
    for sentence in sentences:
        banned = linker.blocked(sentence.text)
        tokens = list(_TOKEN.finditer(sentence.text))
        i = 0
        while i < len(tokens):
            step = 1
            for n in range(min(_MAX_WORDS, len(tokens) - i), 0, -1):
                a, b = tokens[i].start(), tokens[i + n - 1].end()
                surface = sentence.text[a:b]
                if n == 1 and (surface.lower() in stop or len(surface) < 2 or surface.isdigit()):
                    continue
                if etype := _match(linker, surface, banned):
                    start = sentence.start + a
                    mentions.append(
                        Mention(start, start + len(surface), surface, etype, sentence, "dictionary")
                    )
                    step = n
                    break
            i += step
    return mentions


def _match(linker: Linker, surface: str, banned: set[str]) -> str | None:
    blocked = synonym = None
    for etype in linker.entities:
        link = linker.exact(surface, etype, banned)
        # A preferred name beats a synonym: "heparin" is the drug, not the heparin assay.
        if link and link.method.endswith("label"):
            return etype
        if link and link.method.endswith("exact_synonym"):
            synonym = synonym or etype
        # A blocked name is still a mention: report it as unmapped instead of hiding it.
        if banned and not link and linker.exact(surface, etype):
            blocked = blocked or etype
    return synonym or blocked
