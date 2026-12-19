"""Per-domain abbreviation lists.

A TSV with the columns: abbreviation, expansion, and optionally `broader` when the expansion is
a more general concept (HFrEF -> heart failure), so that the link is flagged as such.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ..errors import ConfigError


@dataclass(frozen=True)
class Expansion:
    text: str
    broader: bool = False


class Abbreviations:
    def __init__(self, entries: dict[str, Expansion] | None = None) -> None:
        self.entries = entries or {}

    @classmethod
    def load(cls, path: str | Path | None) -> Abbreviations:
        if path is None:
            return cls()
        entries = {}
        for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip() or line.startswith("#"):
                continue
            cells = [c.strip() for c in line.split("\t")]
            if len(cells) < 2 or not all(cells[:2]) or (len(cells) > 2 and cells[2] not in ("", "broader")):
                raise ConfigError(f"{path}:{number}: expected abbreviation<TAB>expansion[<TAB>broader]")
            entries[cells[0]] = Expansion(cells[1], len(cells) > 2 and cells[2] == "broader")
        return cls(entries)

    def _get(self, text: str) -> Expansion | None:
        """Entries written in lower case match any case; the others match as written."""
        return self.entries.get(text) or self.entries.get(text.lower())

    def __contains__(self, surface: str) -> bool:
        return self._get(surface.strip()) is not None

    def expand(self, surface: str) -> Expansion | None:
        """Expansion of the whole span, or of the abbreviations among its words."""
        if whole := self._get(surface.strip()):
            return whole
        broader = changed = False

        def replace(match: re.Match[str]) -> str:
            nonlocal broader, changed
            entry = self._get(match[0])
            if entry is None:
                return match[0]
            changed, broader = True, broader or entry.broader
            return entry.text

        text = re.sub(r"[\w/]+", replace, surface)
        return Expansion(text, broader) if changed else None
