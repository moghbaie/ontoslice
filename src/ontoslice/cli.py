"""The `ontoslice` command."""

from __future__ import annotations

import csv
import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

import typer

from . import __version__
from .config import load_config
from .errors import ConfigError, OntosliceError
from .export.folder import validate_folder
from .ontologies.download import load_ontology
from .pipeline import Pipeline
from .registry import load_registry
from .result import Result
from .validate.shacl import ValidationReport

app = typer.Typer(help="Find the parts of standard ontologies that a text uses.", no_args_is_help=True)
ConfigOption = Annotated[
    str, typer.Option("--config", "-c", help="YAML file, or a built-in name: clinical, …")
]
OutOption = Annotated[Path, typer.Option("--out", "-o", help="Output folder.")]
ParentsOption = Annotated[
    str | None, typer.Option("--branch-parents", help="Levels to add above each branch root: 0, N or 'root'.")
]
MergeBranchesOption = Annotated[
    bool | None,
    typer.Option("--merge-branches/--no-merge-branches", help="Join branches that share an added parent."),
]
LateralOption = Annotated[
    str | None,
    typer.Option(
        "--lateral", help="Comma-separated relations to follow sideways, e.g. disease_has_location."
    ),
]
LateralDepthOption = Annotated[int | None, typer.Option(min=1, help="Steps sideways from each seed.")]
CompleteLateralOption = Annotated[
    str | None, typer.Option(help="What to add about the object of a lateral link: none, label or ancestors.")
]
KeepIncompleteOption = Annotated[
    bool | None,
    typer.Option("--keep-incomplete/--drop-incomplete", help="Lateral links whose object is not available."),
]


@contextmanager
def _readable_errors() -> Iterator[None]:
    try:
        yield
    except OntosliceError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e


def _version(value: bool) -> None:
    if value:
        typer.echo(f"ontoslice {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[bool, typer.Option("--version", callback=_version, is_eager=True)] = False,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Log downloads and other steps.")] = False,
) -> None:
    logging.basicConfig(format="%(message)s", level=logging.WARNING, stream=sys.stderr)
    logging.getLogger("ontoslice").setLevel(logging.INFO if verbose else logging.WARNING)


def _parents(value: str | None) -> int | str | None:
    if value is None or value == "root":
        return value
    if not value.isdigit():
        raise typer.BadParameter("--branch-parents must be 0, a positive number or 'root'")
    return int(value)


def _split(value: str | None) -> list[str] | None:
    return None if value is None else [v.strip() for v in value.split(",") if v.strip()]


def _read_texts(path: Path) -> dict[str, str]:
    if path.is_dir():
        files = {
            p.relative_to(path).as_posix(): p for p in sorted(path.rglob("*")) if p.suffix in (".txt", ".md")
        }
        if not files:
            raise ConfigError(f"no .txt or .md files in {path}")
    elif path.is_file():
        files = {path.name: path}
    else:
        raise ConfigError(f"no such file or folder: {path}")
    texts = {}
    for name, file in files.items():
        try:
            # newline="" keeps offsets equal to those in the file.
            with file.open(encoding="utf-8", newline="") as f:
                texts[name] = f.read()
        except UnicodeDecodeError as e:
            raise ConfigError(f"{file} is not UTF-8 text") from e
    return texts


def _summary(result: Result, folder: Path) -> None:
    table = result.mentions
    linked = int((table.term_id != "").sum())
    found = f"{len(table)} mentions, {linked} linked, " if result.docs else ""
    typer.echo(f"{folder}: {found}{len(result.branches)} branches in {len(result.subsets)} ontologies")


def _report_validation(report: ValidationReport) -> None:
    typer.echo(
        f"SHACL: {'conforms' if report.conforms else 'does not conform'} "
        f"({len(report.violations)} violations, {len(report.warnings)} warnings)"
    )
    for level, messages in report.by_level():
        for message in messages[:20]:
            typer.echo(f"  {level}: {message}")
        if len(messages) > 20:
            typer.echo(f"  … {len(messages) - 20} more in REPORT.md")


@app.command()
def fetch(
    config: ConfigOption,
    refresh: Annotated[bool, typer.Option(help="Download again, even if cached.")] = False,
) -> None:
    """Download the ontologies of a config into the cache."""
    with _readable_errors():
        for key, source in load_config(config).ontologies.items():
            onto = load_ontology(key, source, refresh)
            live = sum(not t.obsolete for t in onto.terms.values())
            typer.echo(f"{key}: version {onto.version}, {live:,} terms")


@app.command()
def run(
    source: Annotated[Path, typer.Argument(help="A text file, or a folder of .txt and .md files.")],
    config: ConfigOption,
    out: OutOption = Path("results"),
    mode: Annotated[str | None, typer.Option(help="Override extraction: dictionary, gliner or both.")] = None,
    merge: Annotated[
        bool, typer.Option("--merge", help="One combined result for a folder of texts.")
    ] = False,
    branch_parents: ParentsOption = None,
    merge_branches: MergeBranchesOption = None,
    lateral: LateralOption = None,
    lateral_depth: LateralDepthOption = None,
    complete_lateral: CompleteLateralOption = None,
    keep_incomplete: KeepIncompleteOption = None,
    shacl: Annotated[bool | None, typer.Option("--shacl/--no-shacl", help="Validate the output.")] = None,
    shapes: Annotated[str | None, typer.Option(help="Comma-separated shape sets or .ttl files.")] = None,
) -> None:
    """Find mentions, link them, and write the ontology subsets they use."""
    parents = _parents(branch_parents)
    with _readable_errors():
        cfg = load_config(config)
        if mode is not None:
            if mode not in ("dictionary", "gliner", "both"):
                raise ConfigError(f"--mode must be dictionary, gliner or both, not {mode!r}")
            cfg.extraction.mode = mode  # type: ignore[assignment]
        if shapes is not None and shacl is None:
            shacl = True
        texts = _read_texts(source)
        pipeline = Pipeline(cfg)
        # A folder without --merge gets one output folder per text.
        jobs = [(texts, out)]
        if source.is_dir() and not merge:
            jobs = [({name: text}, out / name) for name, text in texts.items()]
        failed = False
        for job, folder in jobs:
            result = pipeline.run(
                job,
                branch_parents=parents,
                merge_branches=merge_branches,
                lateral_relations=_split(lateral),
                lateral_depth=lateral_depth,
                complete_lateral=complete_lateral,
                keep_incomplete=keep_incomplete,
                shacl=shacl,
                shapes=shapes.split(",") if shapes else None,
            )
            result.to_dir(folder)
            _summary(result, folder)
            if result.validation:
                _report_validation(result.validation)
                failed |= result.validation.failed(cfg.validation.fail_on)
    if failed:
        raise typer.Exit(1)


@app.command()
def subset(
    ids: Annotated[Path, typer.Argument(help="File with one term ID per line; # starts a comment.")],
    config: ConfigOption,
    out: OutOption = Path("results"),
    branch_parents: ParentsOption = None,
    merge_branches: MergeBranchesOption = None,
    lateral: LateralOption = None,
    lateral_depth: LateralDepthOption = None,
    complete_lateral: CompleteLateralOption = None,
    keep_incomplete: KeepIncompleteOption = None,
) -> None:
    """Build the subsets for a list of term IDs, without any text."""
    parents = _parents(branch_parents)
    with _readable_errors():
        if not ids.is_file():
            raise ConfigError(f"no such file: {ids}")
        lines = (line.split("#")[0].strip() for line in ids.read_text(encoding="utf-8").splitlines())
        cfg = load_config(config)
        cfg.extraction.mode = "dictionary"  # no text, so no need to load a model
        cfg.linking.embedding = cfg.linking.rerank.enabled = False
        result = Pipeline(cfg).from_ids(
            filter(None, lines),
            branch_parents=parents,
            merge_branches=merge_branches,
            lateral_relations=_split(lateral),
            lateral_depth=lateral_depth,
            complete_lateral=complete_lateral,
            keep_incomplete=keep_incomplete,
        )
        result.to_dir(out)
        _summary(result, out)


@app.command()
def validate(
    folder: Annotated[Path, typer.Argument(help="An output folder, possibly edited.")],
    shapes: Annotated[str, typer.Option(help="Comma-separated shape sets or .ttl files.")] = "core",
    fail_on: Annotated[str, typer.Option(help="violation, warning or never.")] = "violation",
) -> None:
    """Check an output folder against SHACL shapes."""
    with _readable_errors():
        if fail_on not in ("violation", "warning", "never"):
            raise ConfigError(f"--fail-on must be violation, warning or never, not {fail_on!r}")
        report = validate_folder(folder, shapes.split(","))
    _report_validation(report)
    if report.failed(fail_on):
        raise typer.Exit(1)


@app.command()
def explain(
    folder: Annotated[Path, typer.Argument(help="An output folder.")],
    term: Annotated[str, typer.Option(help="Term ID, e.g. HP:0002094.")],
) -> None:
    """Say why a term is in the output: the mentions that link to it, or the seeds below it."""
    with _readable_errors():
        tables = {}
        for name in ("mentions", "triples"):
            path = folder / f"{name}.csv"
            if not path.is_file():
                raise ConfigError(f"{folder} is not an ontoslice output folder: {path.name} is missing")
            with path.open(encoding="utf-8", newline="") as f:
                tables[name] = list(csv.DictReader(f))
    direct = [m for m in tables["mentions"] if m["term_id"] == term]
    for m in direct:
        typer.echo(f"{m['doc']}:{m['start']}-{m['end']} {m['text']!r} -> {m['term_id']} {m['term_name']}")
        note = f"; {m['note']}" if m["note"] else ""
        typer.echo(
            f"  {m['entity_type']}, {m['context']}; "
            f"{m['match_method']} ({m['match_type']}, {m['score']}){note}"
        )
        typer.echo(f"  used as a seed: {'yes' if m['used_as_seed'] == 'True' else 'no'}")
    below: dict[str, list[dict[str, str]]] = {}
    lateral = [e for e in tables["triples"] if e.get("scope") == "lateral" and e["object"] == term]
    for edge in tables["triples"]:
        if edge.get("scope") == "lateral":
            continue
        below.setdefault(edge["object"], []).append(edge)
    seeds: dict[str, str] = {}
    seen, stack = {term}, [term]
    while stack:
        for edge in below.get(stack.pop(), ()):
            if edge["subject_role"] == "seed":
                seeds[edge["subject"]] = edge["subject_label"]
            if edge["subject"] not in seen:
                seen.add(edge["subject"])
                stack.append(edge["subject"])
    if seeds:
        typer.echo(f"{term} is above these terms from the text:")
        for seed, name in sorted(seeds.items()):
            typer.echo(f"  {seed} {name}")
    if lateral:
        typer.echo(f"{term} is linked to sideways from:")
        for line in dict.fromkeys(
            f"  {e['subject']} {e['subject_label']} ({e['predicate']})" for e in lateral
        ):
            typer.echo(line)
    if not direct and not seeds and not lateral:
        typer.echo(f"{term} is not in this output")
        raise typer.Exit(1)


@app.command("list-ontologies")
def list_ontologies(
    domain: Annotated[str | None, typer.Option(help="Part of a domain name, e.g. health.")] = None,
    refresh: Annotated[bool, typer.Option(help="Download the registry again.")] = False,
) -> None:
    """List the active ontologies of the OBO Foundry."""
    with _readable_errors():
        entries = [e for e in load_registry(refresh) if e.status == "active"]
        if domain:
            entries = [e for e in entries if domain.lower() in e.domain.lower()]
        if not entries:
            raise ConfigError(f"no active ontology has a domain matching {domain!r}")
    for e in entries:
        obo = "obo" if any(f.endswith(".obo") for f in e.files) else "owl"
        typer.echo(f"{e.id:<12} {obo:<4} {e.domain:<28} {e.title}")


if __name__ == "__main__":
    app()
