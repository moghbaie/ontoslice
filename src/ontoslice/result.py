"""What a run returns: tables, branches, and everything needed to write the output folder."""

from __future__ import annotations

from functools import cached_property
from pathlib import Path

import pandas as pd
from rdflib import Graph

from .config import Config
from .extract.mention import Mention
from .ontologies.model import Ontology, prefix_of
from .subset.build import Branch, Subset
from .subset.lateral import COMPLETE
from .validate.shacl import ValidationReport, validate_graph

MENTION_COLUMNS = [
    "doc", "start", "end", "text", "section", "entity_type", "context", "ontology", "term_id", "term_name",
    "match_method", "match_type", "score", "used_as_seed", "source", "note",
]  # fmt: skip
BRANCH_COLUMNS = [
    "ontology", "branch_root", "root_name", "kind", "seed_count", "term_count", "parent_count", "seeds",
]  # fmt: skip
TRIPLE_COLUMNS = [
    "ontology", "branch_root", "subject", "subject_label", "subject_role", "predicate", "predicate_label",
    "object", "object_label", "object_role", "scope", "status", "direction", "hop", "object_prefix",
    "object_replacement", "inferred", "via",
]  # fmt: skip


def _readable(relation: str) -> str:
    return relation.replace("_", " ")


class Result:
    def __init__(
        self,
        config: Config,
        ontologies: dict[str, Ontology],
        subsets: dict[str, Subset],
        mention_list: list[Mention],
        docs: list[str],
    ) -> None:
        self.config = config
        self.ontologies = ontologies
        self.subsets = subsets
        self.mention_list = mention_list
        self.docs = docs
        self.timings: dict[str, float] = {}
        self.options: dict[str, object] = {}
        self.validation: ValidationReport | None = None

    def is_seed(self, m: Mention) -> bool:
        return m.link is not None and m.context in self.config.context.subset_contexts

    @cached_property
    def branches(self) -> list[Branch]:
        return [b for s in self.subsets.values() for b in s.branches]

    @cached_property
    def mentions(self) -> pd.DataFrame:
        rows = []
        for m in self.mention_list:
            key = self.config.entity_types[m.entity_type].ontology
            link = m.link
            rows.append(
                [
                    m.doc, m.start, m.end, m.text, m.sentence.section, m.entity_type, m.context, key,
                    link.term_id if link else "", self.ontologies[key].name(link.term_id) if link else "",
                    link.method if link else "unmapped", link.match_type if link else "",
                    link.score if link else None, self.is_seed(m), m.source, link.note if link else "",
                ]
            )  # fmt: skip
        return pd.DataFrame(rows, columns=MENTION_COLUMNS)

    @cached_property
    def branch_table(self) -> pd.DataFrame:
        rows = [
            [b.ontology, b.root_id, b.root_name, b.kind, len(b.seeds), len(b.terms), len(b.parents),
             " ".join(b.seeds)]
            for b in self.branches
        ]  # fmt: skip
        return pd.DataFrame(rows, columns=BRANCH_COLUMNS)

    @cached_property
    def triples(self) -> pd.DataFrame:
        """Every edge of every branch. An edge in two branches has a row for each.

        Rows with scope "branch" form the hierarchy; "lateral" rows are the sideways links. An `inferred`
        row is a link made by pruning; `via` has the terms it skips.
        """
        rows: list[list[object]] = []
        names = {k: o.relation_names for k, o in self.ontologies.items()}
        seeds = {t for s in self.subsets.values() for t in s.seeds}
        for b in self.branches:
            name = self.ontologies[b.ontology].name
            hops = b.hops()
            for s, p, o in b.edges:
                paths = b.inferred.get((s, p, o), [])
                hop = hops[s] + 1 + min(map(len, paths), default=0)
                via = " ".join(dict.fromkeys(t for path in paths for t in path))
                rows.append(
                    [b.ontology, b.root_id, s, name(s), b.roles[s], p, _readable(p), o, name(o), b.roles[o],
                     "branch", COMPLETE, "up", hop, prefix_of(o), "", bool(paths), via]
                )  # fmt: skip
            for e in b.lateral:
                # A term of the text stays a "seed" where it is linked to from another branch.
                subject_role, object_role = (
                    b.roles.get(t, "seed" if t in seeds else "outside") for t in (e.subject, e.object)
                )
                rows.append(
                    [e.ontology, b.root_id, e.subject, e.subject_label, subject_role, e.predicate,
                     _readable(names[e.ontology].get(e.predicate, e.predicate)), e.object,
                     e.object_label, object_role, "lateral", e.status, e.direction, e.hop,
                     prefix_of(e.object), e.replacement, False, ""]
                )  # fmt: skip
        return pd.DataFrame(rows, columns=TRIPLE_COLUMNS)

    @cached_property
    def usage(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        """(per branch, per term): in how many texts each one is used, directly or below it."""
        relations = tuple(dict.fromkeys([*self.config.relations]))
        branch_rows, term_rows = [], []
        for key, subset in self.subsets.items():
            onto = subset.ontology
            # Where branches follow part_of (body systems), usage has to follow it too.
            linked = (
                (*relations, "part_of") if any(b.kind == "system" for b in subset.branches) else relations
            )
            direct: dict[str, set[str]] = {}
            for m in self.mention_list:
                if m.link and self.is_seed(m) and self.config.entity_types[m.entity_type].ontology == key:
                    direct.setdefault(m.link.term_id, set()).add(m.doc)
            used: dict[str, set[str]] = {}
            for seed, docs in direct.items():
                for t in onto.ancestors([seed], linked) & subset.terms:
                    used.setdefault(t, set()).update(docs)
            for b in subset.branches:
                texts = {d for s in b.seeds for d in direct.get(s, ())}
                branch_rows.append([key, b.root_id, b.root_name, len(texts)])
            for t in sorted(used, key=lambda t: (-len(used[t]), t)):
                term_rows.append([key, t, onto.name(t), len(direct.get(t, ())), len(used[t])])
        return (
            pd.DataFrame(branch_rows, columns=["ontology", "branch_root", "root_name", "texts"]),
            pd.DataFrame(term_rows, columns=["ontology", "term_id", "term_name", "texts_direct", "texts"]),
        )

    @cached_property
    def graphs(self) -> tuple[Graph, Graph]:
        from .export.rdf import mentions_graph, triples_graph

        return triples_graph(self), mentions_graph(self)

    def validate(self, shapes: list[str] | None = None) -> ValidationReport:
        triples, mentions = self.graphs
        self.validation = validate_graph(triples + mentions, shapes or self.config.validation.shapes)
        return self.validation

    def to_dir(self, path: str | Path) -> Path:
        from .export.folder import write_folder

        return write_folder(self, Path(path))
