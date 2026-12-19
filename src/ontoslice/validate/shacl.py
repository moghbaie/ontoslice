"""Optional SHACL validation of the RDF output (pySHACL)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from rdflib import RDF, SH, Graph, URIRef

from ..errors import ConfigError, MissingExtraError
from ..rdfnames import iri_to_curie

SHAPES_DIR = Path(__file__).parent / "shapes"


@dataclass
class ValidationReport:
    conforms: bool
    violations: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    shapes: list[str] = field(default_factory=list)
    turtle: str = ""

    def by_level(self) -> list[tuple[str, list[str]]]:
        return [("Violation", self.violations), ("Warning", self.warnings)]

    def failed(self, fail_on: str) -> bool:
        """Whether a run with this `fail_on` setting should count as failed."""
        if fail_on == "never":
            return False
        return bool(self.violations) or (fail_on == "warning" and bool(self.warnings))


def load_shapes(names: list[str]) -> Graph:
    g = Graph()
    for name in names:
        path = Path(name) if name.endswith(".ttl") else SHAPES_DIR / f"{name}.ttl"
        if not path.is_file():
            known = ", ".join(sorted(p.stem for p in SHAPES_DIR.glob("*.ttl")))
            raise ConfigError(f"shapes not found: {name} (built in: {known}; or give a .ttl file)")
        try:
            g.parse(path, format="turtle")
        except SyntaxError as e:
            raise ConfigError(f"{path} is not valid Turtle: {e}") from e
    return g


def validate_graph(data: Graph, shapes: list[str]) -> ValidationReport:
    try:
        from pyshacl import validate
    except ImportError as e:
        raise MissingExtraError("SHACL validation", "shacl") from e
    _, results, text = validate(data, shacl_graph=load_shapes(shapes))
    if not isinstance(results, Graph):
        raise ConfigError(f"SHACL validation could not run: {text}")
    violations: list[str] = []
    warnings: list[str] = []
    for result in results.subjects(RDF.type, SH.ValidationResult):
        node = results.value(result, SH.focusNode)
        messages = sorted(str(m) for m in results.objects(result, SH.resultMessage))
        shown = iri_to_curie(str(node)) if isinstance(node, URIRef) else str(node)
        line = f"{shown}: {'; '.join(messages)}"
        severity = results.value(result, SH.resultSeverity)
        (violations if severity == SH.Violation else warnings).append(line)
    turtle = results.serialize(format="turtle")
    return ValidationReport(not violations, sorted(violations), sorted(warnings), list(shapes), turtle)
