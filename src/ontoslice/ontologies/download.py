"""Fetch ontology files: OBO PURL, then the ontology's GitHub release. Cached by version."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import tempfile
import urllib.error
import urllib.request
from collections.abc import Iterable
from pathlib import Path

from ..catalog import catalog
from ..config import OntologySource
from ..errors import ConfigError, DownloadError
from .model import Ontology
from .obo import parse_obo, read_version

log = logging.getLogger(__name__)
PURL = "http://purl.obolibrary.org/obo"


def cache_dir() -> Path:
    root = os.environ.get("ONTOSLICE_CACHE")
    return Path(root).expanduser() if root else Path.home() / ".cache" / "ontoslice"


def fetch_first(urls: Iterable[str], target: Path) -> str:
    """Download the first URL that works to `target`, atomically. Returns that URL."""
    target.parent.mkdir(parents=True, exist_ok=True)
    errors = []
    for url in urls:
        fd, tmp = tempfile.mkstemp(dir=target.parent, suffix=".part")
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "ontoslice"})
            log.info("downloading %s", url)
            with os.fdopen(fd, "wb") as out, urllib.request.urlopen(request, timeout=60) as response:
                shutil.copyfileobj(response, out, 1 << 20)
                expected = response.headers.get("Content-Length")
                if expected and out.tell() != int(expected):
                    raise OSError(f"incomplete download ({out.tell()} of {expected} bytes)")
            os.replace(tmp, target)
            return url
        except (OSError, urllib.error.URLError) as e:
            errors.append(f"  {url}: {e}")
        finally:
            Path(tmp).unlink(missing_ok=True)
    raise DownloadError("no download location worked:\n" + "\n".join(errors))


def _purls(onto_id: str, file: str, version: str) -> list[str]:
    if version != "latest":
        return [f"{PURL}/{onto_id}/releases/{version}/{file}"]
    if file == f"{onto_id}.obo":
        return [f"{PURL}/{file}"]
    return [f"{PURL}/{onto_id}/{file}", f"{PURL}/{file}"]


def _github(onto_id: str, file: str, version: str) -> list[str]:
    from ..registry import load_registry

    try:
        repo = next((e.repository for e in load_registry() if e.id == onto_id), "").rstrip("/")
    except DownloadError:
        return []
    if not repo.startswith("https://github.com/"):
        return []
    if version == "latest":
        return [f"{repo}/releases/latest/download/{file}"]
    return [f"{repo}/releases/download/{tag}/{file}" for tag in (f"v{version}", version)]


def locate(source: OntologySource, refresh: bool = False) -> Path:
    """Path of the ontology file on disk, downloading it when needed."""
    if source.path is not None:
        if not source.path.is_file():
            raise ConfigError(f"ontology file not found: {source.path}")
        return source.path
    assert source.id is not None
    file = Path(source.file or f"{source.id}.obo").name
    home = cache_dir() / source.id
    pointer = home / f"{file}.latest.json"
    if source.version != "latest":
        pinned = home / source.version / file
        if pinned.is_file() and not refresh:
            return pinned
    elif pointer.is_file() and not refresh:
        cached = home / json.loads(pointer.read_text())["version"] / file
        if cached.is_file():
            return cached

    incoming = home / f"{file}.incoming"
    try:
        fetch_first([source.url] if source.url else _purls(source.id, file, source.version), incoming)
    except DownloadError as first:
        fallback = [] if source.url else _github(source.id, file, source.version)
        if not fallback:
            raise
        try:
            fetch_first(fallback, incoming)
        except DownloadError as second:
            raise DownloadError(f"{first}\n{second}") from second
    found = read_version(incoming) if file.endswith(".obo") else "unversioned"
    if source.version != "latest":
        if found not in (source.version, "unversioned"):
            log.warning("%s: asked for version %s, the file says %s", source.id, source.version, found)
        found = source.version
    target = home / found / file
    target.parent.mkdir(parents=True, exist_ok=True)
    os.replace(incoming, target)
    if source.version == "latest":
        pointer.write_text(json.dumps({"version": found}))
    return target


def load_ontology(key: str, source: OntologySource, refresh: bool = False) -> Ontology:
    path = locate(source, refresh)
    if path.suffix == ".obo":
        onto = parse_obo(path, key)
    else:
        from .owl import parse_owl

        onto = parse_owl(path, key)
    if not onto.terms:
        raise ConfigError(f"{path} contains no ontology terms")
    item = catalog().get(source.id or key)
    onto.set_prefix(item.prefix if item else source.id or key)
    with path.open("rb") as f:
        onto.sha256 = hashlib.file_digest(f, "sha256").hexdigest()
    return onto
