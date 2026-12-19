"""Rebuild src/ontoslice/configs/obo_catalog.tsv by loading every active OBO Foundry ontology.

    uv run python tools/build_catalog.py results/survey

Downloads several GB into the ontoslice cache and can take an hour. Each ontology is loaded in its own
process, and its outcome kept in the given folder, so an interrupted run picks up where it stopped.
"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ontoslice.catalog import CATALOG
from ontoslice.config import OntologySource
from ontoslice.errors import OntosliceError
from ontoslice.ontologies.download import cache_dir, load_ontology
from ontoslice.registry import load_registry

TIMEOUT = 1800  # seconds for one ontology, download included
LARGE_TERMS, LARGE_SECONDS = 500_000, 60


def survey_one(onto_id: str, target: Path) -> None:
    entry = next(e for e in load_registry() if e.id == onto_id)
    listed = sorted(
        {f.split("/")[-1] for f in entry.files if f.endswith(".obo")}, key=lambda f: ("basic" not in f, f)
    )
    tried = {}
    for file in dict.fromkeys([f"{onto_id}.obo", *listed, f"{onto_id}.owl"]):
        started = time.perf_counter()
        try:
            onto = load_ontology(onto_id, OntologySource(id=onto_id, file=file))
        except (OntosliceError, Exception) as e:  # any parser error counts as a failure
            tried[file] = f"{type(e).__name__}: {e}"[:300]
            continue
        live = sum(not t.obsolete for t in onto.terms.values())
        outcome = {"ok": True, "file": file, "live": live, "load_s": time.perf_counter() - started}
        target.write_text(json.dumps({"id": onto_id, **outcome}))
        return
    target.write_text(json.dumps({"id": onto_id, "tried": tried}))


def main() -> None:
    folder = Path(sys.argv[1])
    if len(sys.argv) == 3:
        survey_one(sys.argv[2], folder / f"{sys.argv[2]}.json")
        return
    folder.mkdir(parents=True, exist_ok=True)
    active = [e for e in load_registry() if e.status == "active"]

    def run(onto_id: str) -> dict:
        out = folder / f"{onto_id}.json"
        if not out.is_file() or not json.loads(out.read_text()).get("ok"):
            command = [sys.executable, __file__, str(folder), onto_id]
            try:
                subprocess.run(command, timeout=TIMEOUT, capture_output=True, check=True)
            except subprocess.SubprocessError as e:
                out.write_text(json.dumps({"id": onto_id, "error": str(e)[:300]}))
        return json.loads(out.read_text())

    with ThreadPoolExecutor(4) as pool:
        outcomes = {r["id"]: r for r in pool.map(run, [e.id for e in active])}
    registry = json.loads((cache_dir() / "ontologies.jsonld").read_text())["ontologies"]
    prefixes = {o["id"]: o.get("preferredPrefix") or o["id"].upper() for o in registry}
    with CATALOG.open("w", encoding="utf-8", newline="") as f:
        table = csv.writer(f, delimiter="\t", lineterminator="\n")
        table.writerow(["id", "prefix", "category", "file", "terms", "status", "title"])
        for e in sorted(active, key=lambda e: e.id):
            r = outcomes[e.id]
            status = "fails"
            if r.get("ok"):
                big = r["live"] > LARGE_TERMS or r["load_s"] > LARGE_SECONDS
                status = "large" if big else "ok"
            row = [e.id, prefixes[e.id], e.domain, r.get("file", ""), r.get("live", 0), status, e.title]
            table.writerow(row)
    print(f"{len(active)} ontologies, {sum(bool(r.get('ok')) for r in outcomes.values())} load")


if __name__ == "__main__":
    main()
