"""Loader for OWL files (any RDF syntax rdflib reads): named classes, labels, synonyms, hierarchy.

Meant for small and medium ontologies. For large ones, convert to OBO first
(`robot convert --input x.owl --output x.obo`), which loads far faster.
"""

from __future__ import annotations

import logging
from pathlib import Path

from rdflib import OWL, RDF, RDFS, Graph, Literal, Namespace, URIRef
from rdflib.util import guess_format

from ..rdfnames import iri_to_curie
from .model import Ontology, Synonym, Term
from .obo import RELATION_ALIASES, short_version

OIO = Namespace("http://www.geneontology.org/formats/oboInOwl#")
REPLACED_BY = URIRef("http://purl.obolibrary.org/obo/IAO_0100001")
SCOPES = {
    OIO.hasExactSynonym: "EXACT",
    OIO.hasRelatedSynonym: "RELATED",
    OIO.hasBroadSynonym: "BROAD",
    OIO.hasNarrowSynonym: "NARROW",
}


def parse_owl(path: Path, key: str) -> Ontology:
    g = Graph()
    # rdflib logs a traceback for every badly written date or number, which do not matter here.
    noisy = logging.getLogger("rdflib.term")
    level = noisy.level
    noisy.setLevel(logging.ERROR)
    try:
        g.parse(path, format=guess_format(str(path)) or "xml")
    finally:
        noisy.setLevel(level)
    version = "unversioned"
    for onto in g.subjects(RDF.type, OWL.Ontology):
        found = g.value(onto, OWL.versionIRI) or g.value(onto, OWL.versionInfo)
        if found:
            version = short_version(str(found))
    relation_names = {}
    for declared in g.subjects(RDF.type, OWL.ObjectProperty):
        if isinstance(declared, URIRef) and (label := g.value(declared, RDFS.label)):
            curie = iri_to_curie(str(declared))
            relation_names[RELATION_ALIASES.get(curie, curie)] = str(label)
    terms: dict[str, Term] = {}
    for cls in g.subjects(RDF.type, OWL.Class):
        if not isinstance(cls, URIRef):
            continue
        term = Term(iri_to_curie(str(cls)))
        labels = [x for x in g.objects(cls, RDFS.label) if isinstance(x, Literal)]
        labels.sort(key=lambda x: (x.language not in (None, "en"), str(x)))
        term.name = str(labels[0]) if labels else ""
        for parent in g.objects(cls, RDFS.subClassOf):
            if isinstance(parent, URIRef):
                if parent != OWL.Thing:
                    term.parents.append(iri_to_curie(str(parent)))
                continue
            prop, target = g.value(parent, OWL.onProperty), g.value(parent, OWL.someValuesFrom)
            if isinstance(prop, URIRef) and isinstance(target, URIRef):
                relation = iri_to_curie(str(prop))
                term.relations.append((RELATION_ALIASES.get(relation, relation), iri_to_curie(str(target))))
        for prop, scope in SCOPES.items():
            term.synonyms += [Synonym(str(s), scope) for s in g.objects(cls, prop)]
        deprecated = g.value(cls, OWL.deprecated)
        term.obsolete = deprecated is not None and str(deprecated).lower() in ("true", "1")
        if replacement := g.value(cls, REPLACED_BY):
            text = str(replacement)
            term.replaced_by = iri_to_curie(text) if text.startswith("http") else text
        terms[term.id] = term
    return Ontology(key, version, terms, path=str(path), relation_names=relation_names)
