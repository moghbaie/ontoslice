"""IRIs used in the RDF outputs, and conversion between IRIs and CURIEs."""

from __future__ import annotations

import re
from urllib.parse import quote

from rdflib import RDFS, Namespace, URIRef

OBO = Namespace("http://purl.obolibrary.org/obo/")
OS = Namespace("https://github.com/moghbaie/ontoslice/vocab#")
PART_OF = OBO["BFO_0000050"]
_OBO_LOCAL = re.compile(r"^([A-Za-z][A-Za-z0-9]*)_(\w+)$")


def curie_to_iri(curie: str) -> URIRef:
    if curie.startswith(("http://", "https://")):
        return URIRef(curie)
    return OBO[curie.replace(":", "_", 1)]


def external_iri(identifier: str) -> URIRef:
    """IRI of something that is not an ontology term, such as the gene HGNC:1234."""
    if identifier.startswith(("http://", "https://")):
        return URIRef(identifier)
    return URIRef(f"https://identifiers.org/{quote(identifier, safe=':')}")


def iri_to_curie(iri: str) -> str:
    """OBO PURLs become CURIEs; any other IRI is kept whole, so it stays unambiguous."""
    if iri.startswith(str(OBO)) and (match := _OBO_LOCAL.match(iri[len(str(OBO)) :])):
        return f"{match[1]}:{match[2]}"
    return iri


def relation_iri(relation: str) -> URIRef:
    if relation == "is_a":
        return RDFS.subClassOf
    if relation == "part_of":
        return PART_OF
    if ":" in relation:
        return curie_to_iri(relation)
    return OS[f"relation/{relation}"]
