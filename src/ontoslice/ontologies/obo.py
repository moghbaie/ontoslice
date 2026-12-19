"""A small, fast parser for the parts of OBO files the package needs."""

from __future__ import annotations

import re
from pathlib import Path

from .model import Ontology, Synonym, Term

# Some ontologies write the standard relations by ID, others by shorthand.
RELATION_ALIASES = {"BFO:0000050": "part_of", "BFO:0000051": "has_part"}
_SYNONYM = re.compile(r'"((?:[^"\\]|\\.)*)"\s*(EXACT|RELATED|BROAD|NARROW)?')
_ESCAPE = re.compile(r"\\(.)")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def unescape(text: str) -> str:
    if "\\" not in text:
        return text
    return _ESCAPE.sub(lambda m: {"n": "\n", "W": " ", "t": "\t"}.get(m[1], m[1]), text)


def short_version(data_version: str) -> str:
    """`hp/releases/2026-12-09` -> `2026-12-09`; other schemes are kept, made safe for a path."""
    if match := _DATE.search(data_version):
        return match[0]
    return re.sub(r"[^\w.-]+", "_", data_version).strip("._") or "unversioned"


def read_version(path: Path) -> str:
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.startswith("data-version:"):
                return short_version(line[13:].strip())
            if line.startswith("["):
                break
    return "unversioned"


def parse_obo(path: Path, key: str) -> Ontology:
    terms: dict[str, Term] = {}
    alt_ids: dict[str, str] = {}
    relation_names: dict[str, str] = {}
    relation = ""
    version = "unversioned"
    term: Term | None = None
    stanza = ""
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line[0] == "[":
                stanza, term = line.strip(), None
                continue
            tag, sep, value = line.partition(": ")
            if not sep:
                continue
            if not stanza:
                if tag == "data-version":
                    version = short_version(value.strip())
                continue
            if stanza == "[Typedef]":
                if tag == "id":
                    relation = RELATION_ALIASES.get(value.strip(), value.strip())
                elif tag == "name":
                    relation_names[relation] = value.strip()
                continue
            if stanza != "[Term]":
                continue
            if tag == "id":
                term_id = value.split()[0]
                term = terms.setdefault(term_id, Term(term_id))
            elif term is None:
                continue
            elif tag == "name":
                term.name = unescape(value.strip())
            elif tag == "is_a":
                term.parents.append(value.split()[0])
            elif tag == "synonym":
                if match := _SYNONYM.match(value):
                    term.synonyms.append(Synonym(unescape(match[1]), match[2] or "RELATED"))
            elif tag == "relationship":
                parts = value.split()
                if len(parts) >= 2:
                    term.relations.append((RELATION_ALIASES.get(parts[0], parts[0]), parts[1]))
            elif tag == "alt_id":
                alt_ids[value.split()[0]] = term.id
            elif tag == "is_obsolete":
                term.obsolete = value.startswith("true")
            elif tag == "replaced_by":
                term.replaced_by = value.split()[0]
    return Ontology(key, version, terms, alt_ids, path=str(path), relation_names=relation_names)
