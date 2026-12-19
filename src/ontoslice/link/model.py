from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Link:
    """How a mention was linked. `match_type` says what the link claims:
    exact (same concept), close (similar name, worth checking) or broader (a more general term)."""

    term_id: str
    method: str
    match_type: str
    score: float
    note: str = ""
