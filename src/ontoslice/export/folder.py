"""Write a result to a folder, and read one back for validation."""

from __future__ import annotations

import json
import platform
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from rdflib import Graph

from ..errors import ConfigError
from ..validate.shacl import ValidationReport, validate_graph
from .report import VALIDATION_HEADING, build_report, validation_section
from .robot import robot_files

if TYPE_CHECKING:
    from ..result import Result

MANIFEST = "run.json"


def _remove_previous(folder: Path) -> None:
    """Delete the files an earlier run wrote here, so no stale ontology is left behind."""
    manifest = folder / MANIFEST
    if not manifest.is_file():
        return
    try:
        files = json.loads(manifest.read_text(encoding="utf-8"))["files"]
    except (ValueError, KeyError, TypeError):
        return  # not one of ours
    for name in files:
        if isinstance(name, str) and Path(name).name == name:
            (folder / name).unlink(missing_ok=True)


def write_folder(result: Result, folder: Path) -> Path:
    from .. import __version__

    triples, mentions = result.graphs
    files = {
        "mentions.csv": result.mentions.to_csv(index=False),
        "branches.csv": result.branch_table.to_csv(index=False),
        "triples.csv": result.triples.to_csv(index=False),
        "triples.ttl": triples.serialize(format="turtle"),
        "mentions.ttl": mentions.serialize(format="turtle"),
        "REPORT.md": build_report(result),
        **robot_files(result),
    }
    if len(result.docs) > 1:
        files["branch_usage.csv"], files["term_usage.csv"] = (t.to_csv(index=False) for t in result.usage)
    if result.validation:
        files["validation.ttl"] = result.validation.turtle
    run = {
        "ontoslice": __version__,
        "python": platform.python_version(),
        "finished": datetime.now(UTC).isoformat(timespec="seconds"),
        "texts": result.docs,
        "ontologies": {k: {"version": o.version, "sha256": o.sha256} for k, o in result.ontologies.items()},
        "seconds": {k: round(v, 3) for k, v in result.timings.items()},
        "options": result.options,
        "pruned_terms": {k: len(s.pruned) for k, s in result.subsets.items() if s.pruned},
        "config": result.config.model_dump(mode="json"),
        "files": sorted([*files, "validation.ttl"]),
    }
    folder.mkdir(parents=True, exist_ok=True)
    _remove_previous(folder)
    for name, content in files.items():
        (folder / name).write_text(content, encoding="utf-8", newline="")
    (folder / "robot_commands.sh").chmod(0o755)
    (folder / MANIFEST).write_text(json.dumps(run, indent=2) + "\n", encoding="utf-8")
    return folder


def validate_folder(folder: Path, shapes: list[str]) -> ValidationReport:
    """Validate an output folder, possibly edited since, and record the outcome in it."""
    data = Graph()
    for name in ("triples.ttl", "mentions.ttl"):
        if not (folder / name).is_file():
            raise ConfigError(f"{folder} is not an ontoslice output folder: {name} is missing")
        try:
            data.parse(folder / name, format="turtle")
        except SyntaxError as e:  # rdflib's BadSyntax
            raise ConfigError(f"{folder / name} is not valid Turtle: {e}") from e
    report = validate_graph(data, shapes)
    (folder / "validation.ttl").write_text(report.turtle, encoding="utf-8")
    summary = folder / "REPORT.md"
    if summary.is_file():  # the validation section is always the last one
        before = summary.read_text(encoding="utf-8").split(VALIDATION_HEADING)[0].rstrip()
        summary.write_text(f"{before}\n\n{validation_section(report)}", encoding="utf-8")
    return report
