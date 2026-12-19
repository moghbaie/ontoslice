"""The OBO Foundry registry: which ontologies exist, and where their files and repositories are."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from .ontologies.download import cache_dir, fetch_first

REGISTRY_URLS = (
    "https://obofoundry.org/registry/ontologies.jsonld",
    "https://raw.githubusercontent.com/OBOFoundry/OBOFoundry.github.io/master/registry/ontologies.jsonld",
)


@dataclass(frozen=True)
class Entry:
    id: str
    title: str
    domain: str
    status: str
    repository: str
    files: tuple[str, ...]


def load_registry(refresh: bool = False) -> list[Entry]:
    path = cache_dir() / "ontologies.jsonld"
    if refresh or not path.is_file():
        fetch_first(REGISTRY_URLS, path)
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return [
        Entry(
            id=o["id"],
            title=o.get("title") or "",
            domain=o.get("domain") or "",
            status=o.get("activity_status") or "",
            repository=o.get("repository") or "",
            files=tuple(p["id"] for p in o.get("products") or []),
        )
        for o in data["ontologies"]
    ]
