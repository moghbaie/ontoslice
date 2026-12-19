"""Text in, ontology sub-structures out."""

from __future__ import annotations

import time
from collections.abc import Iterable, Mapping
from pathlib import Path

from pydantic import ValidationError

from .config import BranchRule, Config, Lateral, load_config
from .errors import ConfigError
from .extract.dictionary_ner import find_mentions
from .extract.gliner_ner import GlinerExtractor
from .extract.mention import Mention, combine
from .link.embed import EmbeddingMatcher
from .link.linker import Linker
from .link.rerank import Reranker
from .ontologies.download import load_ontology
from .ontologies.model import Ontology
from .result import Result
from .subset.build import Subset, build_subset
from .subset.lateral import add_lateral
from .subset.prune import collapse_chains
from .text.context import ContextTagger
from .text.split import split_text


class Pipeline:
    """Loads a config's ontologies and models once, then runs on any number of texts.

    `gliner`, `embedder` and `reranker` can be passed in to replace the configured back ends.
    """

    def __init__(
        self,
        config: Config | str | Path,
        gliner: GlinerExtractor | None = None,
        embedder: EmbeddingMatcher | None = None,
        reranker: Reranker | None = None,
    ) -> None:
        self.config = config if isinstance(config, Config) else load_config(config)
        started = time.perf_counter()
        self.tagger = ContextTagger(self.config.context)
        options = self.config.extraction
        if gliner is None and options.mode != "dictionary":
            gliner = GlinerExtractor(options.gliner_model, options.threshold)
        self.gliner = gliner
        self.ontologies: dict[str, Ontology] = {
            key: load_ontology(key, source) for key, source in self.config.ontologies.items()
        }
        self._check_ids()
        self.linker = Linker(self.config, self.ontologies, embedder, reranker)
        self.load_seconds = time.perf_counter() - started

    def _check_ids(self) -> None:
        """Every ID in the config must exist in the version that was loaded."""
        for label, entity in self.config.entity_types.items():
            for term in (*entity.roots, *entity.exclude):
                self.ontologies[entity.ontology].require(term, f"entity_types.{label}")
        for key, rule in self.config.branches.items():
            for term in (*rule.split_at, *rule.systems):
                self.ontologies[key].require(term, f"branches.{key}")

    def extract(self, text: str, doc: str = "") -> list[Mention]:
        """Mentions with their context and link, in text order."""
        mode = self.config.extraction.mode
        sentences = split_text(text, self.tagger.known_section)
        found: list[Mention] = []
        # Whole ontologies are only searched by name: "cell ontology" is no use as a label.
        labels = [label for label, e in self.config.entity_types.items() if e.roots]
        if mode != "dictionary" and self.gliner and labels:
            found += self.gliner.find_mentions(sentences, labels)
        if mode != "gliner":
            found += find_mentions(sentences, self.linker, self.config.extraction.stoplist)
        mentions = combine(found, self.linker)
        for m in mentions:
            m.doc = doc
            m.context = self.tagger.tag(m.sentence, m.start, m.end)
            m.link = self.linker.link(m.text, m.entity_type, m.sentence.text)
        return mentions

    def _lateral(
        self, relations: list[str] | str | None, depth: int | None, complete: str | None, keep: bool | None
    ) -> Lateral:
        """The config's lateral options, with those given to this call on top."""
        given = {"relations": relations, "depth": depth, "complete": complete, "keep_incomplete": keep}
        changed = {k: v for k, v in given.items() if v is not None}
        try:
            return Lateral.model_validate({**self.config.lateral.model_dump(), **changed})
        except ValidationError as e:
            problems = "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors())
            raise ConfigError(f"lateral options are not valid: {problems}") from e

    def _subsets(
        self,
        seeds: dict[str, set[str]],
        parents: int | str | None,
        merge: bool | None,
        prune: str | None,
        lateral: Lateral,
    ) -> dict[str, Subset]:
        if parents is not None and parents != "root" and (not isinstance(parents, int) or parents < 0):
            raise ConfigError(f"branch_parents must be 0, a positive number or 'root', not {parents!r}")
        if prune not in (None, "none", "chains"):
            raise ConfigError(f"prune must be 'none' or 'chains', not {prune!r}")
        relations = tuple(self.config.relations)
        subsets = {}
        for key, onto in self.ontologies.items():
            if not seeds.get(key):
                continue
            roots = [
                r
                for e in self.config.entity_types.values()
                if e.ontology == key
                for r in e.roots or onto.tops()
            ]
            subsets[key] = build_subset(
                onto,
                seeds[key],
                self.config.branches.get(key, BranchRule()),
                list(dict.fromkeys(roots)),
                relations,
                self.config.parents_for(key) if parents is None else parents,
                self.config.merge_branches if merge is None else merge,
            )
            if (prune or self.config.prune) == "chains":
                collapse_chains(subsets[key])
        add_lateral(subsets, self.ontologies, lateral)
        return subsets

    def run(
        self,
        text: str | Mapping[str, str],
        *,
        branch_parents: int | str | None = None,
        merge_branches: bool | None = None,
        prune: str | None = None,
        lateral_relations: list[str] | str | None = None,
        lateral_depth: int | None = None,
        complete_lateral: str | None = None,
        keep_incomplete: bool | None = None,
        shacl: bool | None = None,
        shapes: list[str] | None = None,
    ) -> Result:
        """Run on one text, or on several given as {name: text}, which share one result.

        Options left at None come from the config. Sideways links, such as disease_has_location, are
        included unless `lateral_relations` is [] or "none"; it can also list the relations to follow.
        `prune="chains"` leaves out the in-between terms of each branch, and marks the links that skip them.
        """
        lateral = self._lateral(lateral_relations, lateral_depth, complete_lateral, keep_incomplete)
        started = time.perf_counter()
        docs = {"text": text} if isinstance(text, str) else dict(text)
        mentions = [m for name, body in docs.items() for m in self.extract(body, name)]
        extracted = time.perf_counter()
        seeds: dict[str, set[str]] = {}
        for m in mentions:
            if m.link and m.context in self.config.context.subset_contexts:
                seeds.setdefault(self.config.entity_types[m.entity_type].ontology, set()).add(m.link.term_id)
        subsets = self._subsets(seeds, branch_parents, merge_branches, prune, lateral)
        result = Result(self.config, self.ontologies, subsets, mentions, list(docs))
        result.options = self._options(branch_parents, merge_branches, prune, lateral)
        result.timings = {
            "load": self.load_seconds,
            "extract_and_link": extracted - started,
            "subset": time.perf_counter() - extracted,
        }
        if self.config.validation.shacl if shacl is None else shacl:
            result.validate(shapes or self.config.validation.shapes)
        return result

    def from_ids(
        self,
        ids: Iterable[str],
        *,
        branch_parents: int | str | None = None,
        merge_branches: bool | None = None,
        prune: str | None = None,
        lateral_relations: list[str] | str | None = None,
        lateral_depth: int | None = None,
        complete_lateral: str | None = None,
        keep_incomplete: bool | None = None,
    ) -> Result:
        """Build the subsets for a given list of term IDs, without any text."""
        seeds: dict[str, set[str]] = {}
        for term_id in ids:
            for key, onto in self.ontologies.items():
                if current := onto.resolve(term_id):
                    seeds.setdefault(key, set()).add(current)
                    break
            else:
                raise ConfigError(f"{term_id} is not in any of: {', '.join(self.ontologies)}")
        lateral = self._lateral(lateral_relations, lateral_depth, complete_lateral, keep_incomplete)
        subsets = self._subsets(seeds, branch_parents, merge_branches, prune, lateral)
        result = Result(self.config, self.ontologies, subsets, [], [])
        result.options = self._options(branch_parents, merge_branches, prune, lateral)
        return result

    def _options(
        self, parents: int | str | None, merge: bool | None, prune: str | None, lateral: Lateral
    ) -> dict[str, object]:
        """What was really used, for run.json: the config may have been overridden."""
        levels = {k: self.config.parents_for(k) if parents is None else parents for k in self.ontologies}
        return {
            "branch_parents": levels,
            "merge_branches": self.config.merge_branches if merge is None else merge,
            "prune": prune or self.config.prune,
            "lateral": lateral.model_dump(),
        }


def run(
    text: str | Mapping[str, str],
    config: Config | str | Path,
    *,
    branch_parents: int | str | None = None,
    merge_branches: bool | None = None,
    prune: str | None = None,
    lateral_relations: list[str] | str | None = None,
    lateral_depth: int | None = None,
    complete_lateral: str | None = None,
    keep_incomplete: bool | None = None,
    shacl: bool | None = None,
    shapes: list[str] | None = None,
) -> Result:
    """Load everything and run once. For many calls, keep a `Pipeline` instead."""
    return Pipeline(config).run(
        text,
        branch_parents=branch_parents,
        merge_branches=merge_branches,
        prune=prune,
        lateral_relations=lateral_relations,
        lateral_depth=lateral_depth,
        complete_lateral=complete_lateral,
        keep_incomplete=keep_incomplete,
        shacl=shacl,
        shapes=shapes,
    )
