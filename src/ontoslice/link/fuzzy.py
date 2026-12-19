"""Fuzzy name matching, with a guard against look-alikes that mean something else."""

from __future__ import annotations

import re

from rapidfuzz import fuzz, process

from ..ontologies.index import BranchIndex, normalize
from .model import Link

# Names that differ in one of these are different concepts, however similar they are as strings.
_OPPOSITES = [
    ("hypo", "hyper"), ("macro", "micro"), ("tachy", "brady"), ("intra", "extra"), ("inter", "intra"),
    ("pre", "post"), ("endo", "exo"), ("poly", "oligo"),
]  # fmt: skip
_WORDS = {
    "left", "right", "upper", "lower", "acute", "chronic", "anterior", "posterior", "proximal", "distal",
    "medial", "lateral", "superior", "inferior", "primary", "secondary", "systolic", "diastolic", "high",
    "low", "increased", "decreased", "elevated", "reduced", "benign", "malignant", "congenital", "acquired",
    "dorsal", "ventral", "male", "female", "maternal", "paternal", "dominant", "recessive", "arterial",
    "venous", "no", "non", "not", "without", "i", "ii", "iii", "iv", "v", "vi",
}  # fmt: skip
_MIN_LENGTH = 5


def _signature(text: str) -> tuple[frozenset[str], tuple[int, ...]]:
    words = text.split()
    distinctive = {w for w in words if w in _WORDS or len(w) == 1 or re.search(r"\d", w)}
    prefixes = tuple(sum(w.startswith(p) for w in words) for pair in _OPPOSITES for p in pair)
    return frozenset(distinctive), prefixes


def compatible(a: str, b: str) -> bool:
    """False when two normalized names differ in a number, a side, hypo/hyper and the like."""
    return _signature(a) == _signature(b)


def fuzzy_candidates(index: BranchIndex, surface: str, cutoff: float, limit: int = 10) -> list[Link]:
    key = normalize(surface)
    if len(key) < _MIN_LENGTH:
        return []
    hits = process.extract(key, index.keys, scorer=fuzz.token_sort_ratio, score_cutoff=cutoff, limit=50)
    best: dict[str, Link] = {}
    for name, score, _ in hits:
        if not compatible(key, name):
            continue
        for entry in index.names[name]:
            if entry.term_id not in best and entry.kind != "RELATED":
                link = Link(entry.term_id, "fuzzy", "close", round(score / 100, 3), f"matched {entry.text!r}")
                best[entry.term_id] = link
    return list(best.values())[:limit]
