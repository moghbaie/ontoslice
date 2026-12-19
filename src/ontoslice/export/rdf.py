"""RDF export. `triples.ttl` is the subset; `mentions.ttl` is the evidence behind it.

part_of edges are written as plain triples between classes, which is simple to query and load into a
graph store; in OWL they would be existential restrictions. Use the ROBOT export for real OWL.
"""

from __future__ import annotations

from hashlib import sha256
from typing import TYPE_CHECKING
from urllib.parse import quote

from rdflib import RDF, RDFS, XSD, Graph, Literal, URIRef

from ..rdfnames import OBO, OS, curie_to_iri, external_iri, relation_iri

if TYPE_CHECKING:
    from ..result import Result


def _graph() -> Graph:
    g = Graph()
    g.bind("os", OS)
    g.bind("obo", OBO)
    return g


def _ontology(g: Graph, result: Result, key: str) -> URIRef:
    onto = result.ontologies[key]
    node = URIRef(f"urn:ontoslice:ontology:{quote(key)}:{quote(onto.version)}")
    g.add((node, RDF.type, OS.Ontology))
    g.add((node, RDFS.label, Literal(key)))
    g.add((node, OS.version, Literal(onto.version)))
    return node


def triples_graph(result: Result) -> Graph:
    g = _graph()
    for b in result.branches:
        onto = result.ontologies[b.ontology]
        source = _ontology(g, result, b.ontology)
        branch = URIRef(f"urn:ontoslice:branch:{quote(b.ontology)}:{quote(b.root_id)}")
        g.add((branch, RDF.type, OS.Branch))
        g.add((branch, RDFS.label, Literal(b.root_name)))
        g.add((branch, OS.root, curie_to_iri(b.root_id)))
        g.add((branch, OS.inOntology, source))
        for term_id, role in b.roles.items():
            term = curie_to_iri(term_id)
            g.add((term, RDFS.label, Literal(onto.name(term_id))))
            g.add((term, OS.inOntology, source))
            member = URIRef(f"{branch}:member:{quote(term_id)}")
            g.add((branch, OS.member, member))
            g.add((member, RDF.type, OS.Membership))
            g.add((member, OS.branch, branch))
            g.add((member, OS["term"], term))
            g.add((member, OS.role, Literal(role)))
        for s, relation, o in b.edges:
            subject, obj = curie_to_iri(s), curie_to_iri(o)
            g.add((subject, relation_iri(relation), obj))
            if relation not in ("is_a", "part_of"):
                g.add((subject, OS.otherRelation, obj))  # lets shapes follow relations they do not know
        for (s, relation, o), paths in b.inferred.items():
            key = sha256(" ".join((s, relation, o)).encode()).hexdigest()[:16]
            link = URIRef(f"{branch}:inferred:{key}")
            g.add((link, RDF.type, OS.InferredLink))
            g.add((link, OS.branch, branch))
            g.add((link, OS.subject, curie_to_iri(s)))
            g.add((link, OS.predicate, relation_iri(relation)))
            g.add((link, OS.object, curie_to_iri(o)))
            for skipped in {t for path in paths for t in path}:
                g.add((link, OS.via, curie_to_iri(skipped)))
        for e in b.lateral:
            external = e.status == "object_external"
            subject, obj = (
                curie_to_iri(e.subject),
                external_iri(e.object) if external else curie_to_iri(e.object),
            )
            predicate = relation_iri(e.predicate)
            g.add((subject, predicate, obj))
            g.add((subject, RDFS.label, Literal(e.subject_label)))
            if e.object_label:
                g.add((obj, RDFS.label, Literal(e.object_label)))
            key = sha256(" ".join((e.subject, e.predicate, e.object)).encode()).hexdigest()[:16]
            link = URIRef(f"{branch}:lateral:{key}")
            g.add((link, RDF.type, OS.LateralLink))
            g.add((link, OS.branch, branch))
            g.add((link, OS.subject, subject))
            g.add((link, OS.predicate, predicate))
            g.add((link, OS.object, obj))
            g.add((link, OS.status, Literal(e.status)))
            g.add((link, OS.hop, Literal(e.hop)))
            g.add((link, OS.direction, Literal(e.direction)))
            if e.replacement:
                g.add((link, OS.replacement, curie_to_iri(e.replacement)))
    return g


def mentions_graph(result: Result) -> Graph:
    g = _graph()
    for m in result.mention_list:
        key = result.config.entity_types[m.entity_type].ontology
        node = URIRef(f"urn:ontoslice:mention:{quote(m.doc, safe='')}:{m.start}-{m.end}")
        g.add((node, RDF.type, OS.Mention))
        g.add((node, OS.document, Literal(m.doc)))
        g.add((node, OS.text, Literal(m.text)))
        g.add((node, OS.start, Literal(m.start)))
        g.add((node, OS.end, Literal(m.end)))
        g.add((node, OS.entityType, Literal(m.entity_type)))
        g.add((node, OS.context, Literal(m.context)))
        g.add((node, OS.usedAsSeed, Literal(result.is_seed(m))))
        if not m.link:
            continue
        onto = result.ontologies[key]
        term = curie_to_iri(m.link.term_id)
        g.add((node, OS.linkedTerm, term))
        g.add((node, OS.matchMethod, Literal(m.link.method)))
        g.add((node, OS.matchType, Literal(m.link.match_type)))
        g.add((node, OS.score, Literal(str(m.link.score), datatype=XSD.decimal)))
        g.add((node, OS.ontologyVersion, Literal(onto.version)))
        g.add((term, RDFS.label, Literal(onto.name(m.link.term_id))))
        g.add((term, OS.inOntology, _ontology(g, result, key)))
        for ancestor in onto.ancestors([m.link.term_id]):
            g.add((term, OS.selfOrAncestor, curie_to_iri(ancestor)))
    return g
