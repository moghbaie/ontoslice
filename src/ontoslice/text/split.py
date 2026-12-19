"""Split text into sections and sentences, keeping character offsets into the original text."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass

_HEADER = re.compile(
    r"^[ \t]*(?:#{1,6}[ \t]*)?(?P<name>[A-Za-z][A-Za-z0-9 /&'()\-]{1,60}?)[ \t]*(?P<colon>:|$)"
)
_BULLET = re.compile(r"^[ \t]*(?:[-*•]|\d{1,2}[.)])[ \t]+")
_END = re.compile(r"[.!?][\"')\]]*\s+(?=[\"'(\[]?[A-Z0-9])")
_NOT_END = re.compile(
    r"(?:\b(?:Dr|Mr|Mrs|Ms|Prof|St|vs|approx|e\.g|i\.e|etc|cf|Fig|Figs|al|No|Eq|Ref)|\b[A-Z])\.$"
)
_WRAP_WIDTH = 50  # a line shorter than this was ended on purpose, not wrapped


@dataclass(frozen=True)
class Sentence:
    start: int
    end: int
    text: str
    section: str


def _header(line: str, known: Callable[[str], bool]) -> tuple[str, int] | None:
    """(section name, offset where its content starts) when the line opens a section."""
    match = _HEADER.match(line)
    if not match:
        return None
    name = match["name"].strip()
    rest = line[match.end() :].strip()
    if known(name) and match["colon"]:
        return name, match.end()
    marked = line.lstrip().startswith("#") or match["colon"] == ":" or (name.isupper() and len(name) > 3)
    if not rest and (marked or known(name)):
        return name, len(line)
    return None


def split_text(text: str, known_section: Callable[[str], bool] = lambda _: False) -> list[Sentence]:
    """Sentences in order, each with the name of the section it is in ("" before any header)."""
    blocks: list[tuple[int, int, str]] = []  # (start, end, section): runs of soft-wrapped lines
    section, start, previous = "", None, ""
    offset = 0

    def close(end: int) -> None:
        nonlocal start
        if start is not None:
            blocks.append((start, end, section))
            start = None

    for raw in text.splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        header = _header(line, known_section)
        if header:
            close(offset)
            section, content = header
            if line[content:].strip():
                start = offset + content
        elif not line.strip():
            close(offset)
        else:
            bullet = _BULLET.match(line)
            ended = len(previous.rstrip()) < _WRAP_WIDTH and not line.lstrip()[0].islower()
            if bullet or ended or previous.rstrip().endswith((".", "!", "?", ":", ";")):
                close(offset)
            if start is None:
                start = offset + (bullet.end() if bullet else 0)
        previous = line
        offset += len(raw)
    close(len(text))
    return [s for block in blocks for s in _sentences(text, *block)]


def _sentences(text: str, start: int, end: int, section: str) -> Iterator[Sentence]:
    cuts = [start]
    for match in _END.finditer(text, start, end):
        if not _NOT_END.search(text, cuts[-1], match.start() + 1):
            cuts.append(match.end())
    for a, b in zip(cuts, [*cuts[1:], end], strict=True):
        piece = text[a:b]
        a += len(piece) - len(piece.lstrip())
        if piece := piece.strip():
            yield Sentence(a, a + len(piece), piece, section)
