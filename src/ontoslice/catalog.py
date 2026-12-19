"""The ontologies that can be added by name or by category, without writing out their details.

`configs/obo_catalog.tsv` is a tested snapshot of the OBO Foundry registry, made by
`tools/build_catalog.py`. Its status column says what happened when each one was loaded:
ok, large (works, but slow or memory-hungry) or fails.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from .errors import ConfigError

CATALOG = Path(__file__).parent / "configs" / "obo_catalog.tsv"


@dataclass(frozen=True)
class Item:
    id: str
    prefix: str
    category: str
    file: str
    terms: int
    status: str
    title: str


@cache
def catalog() -> dict[str, Item]:
    with CATALOG.open(encoding="utf-8", newline="") as f:
        rows = csv.DictReader(f, delimiter="\t")
        return {r["id"]: Item(**{**r, "terms": int(r["terms"] or 0)}) for r in rows}  # type: ignore[arg-type]


def categories() -> dict[str, list[Item]]:
    """Category -> its ontologies, the biggest category first."""
    found: dict[str, list[Item]] = {}
    for item in catalog().values():
        found.setdefault(item.category, []).append(item)
    return dict(sorted(found.items(), key=lambda c: (-len(c[1]), c[0])))


def find_category(name: str) -> str:
    """The category meant by a full name or by one of its words ("anatomy")."""
    known = list(categories())
    wanted = name.strip().lower()
    if wanted in known:
        return wanted
    hits = [c for c in known if wanted in re.split(r"\W+", c)]
    if len(hits) == 1:
        return hits[0]
    problem = f"could mean {' or '.join(hits)}" if hits else "is not a category"
    raise ConfigError(f"{name!r} {problem}. Categories: {'; '.join(known)}")


def get(onto_id: str) -> Item:
    item = catalog().get(onto_id.strip().lower())
    if item is None:
        raise ConfigError(
            f"{onto_id!r} is not an active OBO Foundry ontology (see `ontoslice list-ontologies`)"
        )
    return item


def members(category: str) -> tuple[list[Item], list[Item]]:
    """(ontologies a category adds, those it leaves out because they are large or do not load)."""
    items = categories()[find_category(category)]
    return [i for i in items if i.status == "ok"], [i for i in items if i.status != "ok"]


def _label(item: Item, taken: Iterable[str]) -> str:
    label = re.sub(r"\(.*?\)|\b(the|ontology|ontologies|of|for|an?)\b", " ", item.title.lower())
    label = " ".join(re.sub(r"[^\w\s-]", " ", label).split()) or item.id
    return f"{label} ({item.id})" if label in taken else label


def expand(data: dict[str, Any]) -> dict[str, Any]:
    """Turn the `categories` and `add` of a config into `ontologies` and `entity_types` entries."""
    wanted = [i for c in data.get("categories") or [] for i in members(c)[0]]
    for onto_id in data.get("add") or []:
        item = get(onto_id)
        if item.status == "fails":
            raise ConfigError(
                f"{item.id} ({item.title}) cannot be loaded: its published file is missing or broken"
            )
        wanted.append(item)
    ontologies = dict(data.get("ontologies") or {})
    entity_types = dict(data.get("entity_types") or {})
    present = {o.get("id") for o in ontologies.values() if isinstance(o, dict)} | set(ontologies)
    for item in wanted:
        if item.id not in present:
            present.add(item.id)
            ontologies[item.id] = {"id": item.id, "file": item.file}
            entity_types[_label(item, entity_types)] = {"ontology": item.id}
    return {**data, "ontologies": ontologies, "entity_types": entity_types}


def ask(read: Callable[[str], str] = input, write: Callable[[str], None] = print) -> dict[str, Any]:
    """Ask which base config, categories and ontologies to use. Returns the config as a dict."""
    from .config import builtin_names

    bases = builtin_names()

    def question(prompt: str, parse: Callable[[str], Any]) -> Any:
        while True:
            try:
                return parse(read(prompt).strip())
            except ConfigError as e:
                write(f"  {e}")

    def base(answer: str) -> str | None:
        if answer and answer not in bases:
            raise ConfigError(f"choose one of {', '.join(bases)}, or press Enter for none")
        return answer or None

    names = list(categories())

    def chosen(answer: str) -> list[str]:
        picked = []
        for part in filter(None, (p.strip() for p in answer.split(","))):
            if part.isdigit():
                if not 1 <= int(part) <= len(names):
                    raise ConfigError(f"there is no category {part}")
                picked.append(names[int(part) - 1])
            else:
                picked.append(find_category(part))
        return list(dict.fromkeys(picked))

    start = question(f"Start from a ready-made config? ({', '.join(bases)}; Enter for none): ", base)
    write("\nCategories:")
    for number, name in enumerate(names, 1):
        write(f"  {number:>2}. {name} ({len(members(name)[0])} ontologies)")
    data: dict[str, Any] = {"name": "custom", "categories": [], "add": []}
    if start:
        data["extends"] = start
    for name in question("Which to add? (numbers or names, with commas; Enter for none): ", chosen):
        usable, left_out = members(name)
        write(f"\n{name}:")
        for item in [*usable, *(i for i in left_out if i.status == "large")]:
            note = "  [large: only added if you name it]" if item.status == "large" else ""
            write(f"  {item.id:<12} {item.terms:>9,} terms  {item.title}{note}")
        allowed = {i.id for i in usable} | {i.id for i in left_out if i.status == "large"}

        def pick(answer: str, allowed: set[str] = allowed) -> list[str]:
            ids = [p.strip().lower() for p in answer.split(",") if p.strip()]
            if unknown := [i for i in ids if i not in allowed]:
                raise ConfigError(f"not in this list: {', '.join(unknown)}")
            return ids

        if ids := question("Which ones? (IDs with commas; Enter for all that are not large): ", pick):
            data["add"] += ids
        else:
            data["categories"].append(name)
    if not (start or data["categories"] or data["add"]):
        write("\nNothing chosen; using the clinical config.")
        data["extends"] = "clinical"
    return data
