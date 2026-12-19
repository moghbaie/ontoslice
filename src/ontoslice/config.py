"""Pydantic models for the YAML configuration (one file per domain)."""

from __future__ import annotations

import re
from importlib import resources
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, model_validator

from .errors import ConfigError

CURIE = re.compile(r"^[A-Za-z][\w.-]*:[\w.-]+$")


def _check_curie(value: str) -> str:
    if not CURIE.match(value):
        raise ValueError(f"{value!r} is not a term ID of the form PREFIX:NUMBER")
    return value


TermId = Annotated[str, AfterValidator(_check_curie)]
Context = Literal["affirmed", "negated", "hypothetical", "planned", "historical", "other_person"]
CONTEXTS: tuple[Context, ...] = (
    "affirmed", "negated", "hypothetical", "planned", "historical", "other_person",
)  # fmt: skip
BranchParents = Annotated[int, Field(ge=0)] | Literal["root"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OntologySource(_Model):
    """Where one ontology comes from: an OBO Foundry ID, or a local file in `path`."""

    source: Literal["obo"] = "obo"
    id: str | None = None
    version: str = "latest"
    file: str | None = None
    url: str | None = None  # for files outside the standard OBO locations
    path: Path | None = None

    @model_validator(mode="after")
    def _id_or_path(self) -> OntologySource:
        if self.id is None and self.path is None:
            raise ValueError("give either `id` (an OBO Foundry ID) or `path` (a local file)")
        return self


class EntityType(_Model):
    """Maps an extractor label to the ontology branch that is searched for it."""

    ontology: str
    roots: list[TermId] = Field(min_length=1)
    exclude: list[TermId] = []


class BranchRule(_Model):
    split_at: list[TermId] = []
    group_by: Literal["part_of"] | None = None
    systems: list[TermId] = []
    parents: BranchParents | None = None

    @model_validator(mode="after")
    def _systems(self) -> BranchRule:
        if bool(self.group_by) != bool(self.systems):
            raise ValueError("`group_by` and `systems` must be given together")
        return self


class Validation(_Model):
    shacl: bool = False
    shapes: list[str] = ["core"]
    fail_on: Literal["violation", "warning", "never"] = "violation"


class Extraction(_Model):
    mode: Literal["both", "gliner", "dictionary"] = "both"
    gliner_model: str = "urchade/gliner_medium-v2.1"
    threshold: float = Field(default=0.4, ge=0, le=1)
    stoplist: list[str] = []


class Rerank(_Model):
    """LLM pick-from-shortlist over an OpenAI-compatible endpoint. Local unless `allow_remote`."""

    enabled: bool = False
    base_url: str = "http://localhost:11434/v1"
    model: str = ""
    api_key_env: str | None = None
    allow_remote: bool = False
    top_k: int = Field(default=8, ge=1)


class Block(_Model):
    """Never link to `term` when the sentence matches the regular expression `when`."""

    term: TermId
    when: str = ".*"

    @model_validator(mode="after")
    def _regex(self) -> Block:
        try:
            re.compile(self.when)
        except re.error as e:
            raise ValueError(f"`when` is not a valid regular expression: {e}") from e
        return self


class Linking(_Model):
    fuzzy_cutoff: float = Field(default=88, ge=0, le=100)
    broader_fallback: bool = True
    embedding: bool = False
    embed_model: str = "cambridgeltl/SapBERT-from-PubMedBERT-fulltext-mean-token"
    embed_cutoff: float = Field(default=0.80, ge=0, le=1)
    rerank: Rerank = Rerank()
    blocks: list[Block] = []

    @model_validator(mode="before")
    @classmethod
    def _rerank_bool(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("rerank"), bool):
            data = {**data, "rerank": {"enabled": data["rerank"]}}
        return data


class Trigger(_Model):
    text: str
    category: Context
    direction: Literal["forward", "backward", "both"] = "forward"


class ContextConfig(_Model):
    rules: str = "general"
    triggers: list[Trigger] = []
    subset_contexts: list[Context] = ["affirmed", "historical", "planned"]


class Lateral(_Model):
    """Sideways links from the terms in the text. Off while `relations` is empty."""

    relations: list[str] = []  # relation IDs or names: an allow-list
    depth: int = Field(default=1, ge=1)
    complete: Literal["none", "label", "ancestors"] = "label"
    keep_incomplete: bool = True
    directions: dict[str, Literal["up", "down", "sideways"]] = {}

    @model_validator(mode="after")
    def _not_is_a(self) -> Lateral:
        if {"is_a", "subClassOf"} & set(self.relations):
            raise ValueError("is_a forms the branches; it cannot be a lateral relation")
        return self


class Config(_Model):
    name: str
    ontologies: dict[str, OntologySource] = Field(min_length=1)
    entity_types: dict[str, EntityType] = Field(min_length=1)
    branches: dict[str, BranchRule] = {}
    branch_parents: BranchParents = 0
    merge_branches: bool = False
    relations: list[str] = ["is_a"]
    lateral: Lateral = Lateral()
    validation: Validation = Validation()
    extraction: Extraction = Extraction()
    linking: Linking = Linking()
    context: ContextConfig = ContextConfig()
    abbreviations: str | None = None

    @model_validator(mode="after")
    def _cross_references(self) -> Config:
        known = ", ".join(self.ontologies)
        for label, entity in self.entity_types.items():
            if entity.ontology not in self.ontologies:
                raise ValueError(
                    f"entity type {label!r} uses ontology {entity.ontology!r}, "
                    f"which is not declared under `ontologies` ({known})"
                )
        for onto in self.branches:
            if onto not in self.ontologies:
                raise ValueError(f"`branches` names {onto!r}, not declared under `ontologies` ({known})")
        if "is_a" not in self.relations:
            raise ValueError("`relations` must include is_a")
        return self

    def parents_for(self, ontology: str) -> int | str:
        rule = self.branches.get(ontology)
        return self.branch_parents if rule is None or rule.parents is None else rule.parents


def builtin(*parts: str) -> Path:
    return Path(str(resources.files("ontoslice"))).joinpath("configs", *parts)


def builtin_names() -> list[str]:
    return sorted(p.stem for p in builtin().glob("*.yaml"))


def find_resource(value: str, base: Path, *builtin_parts: str) -> Path:
    """Resolve a file named in a config: next to the config first, then the built-in set."""
    for candidate in (base / value, Path(value), builtin(*builtin_parts, value)):
        if candidate.is_file():
            return candidate
    raise ConfigError(f"file not found: {value}")


def load_config(source: str | Path | dict[str, Any]) -> Config:
    """Load a config from a path, a built-in name (`clinical`, `clinical.yaml`) or a dict."""
    if isinstance(source, dict):
        data, base, where = source, Path.cwd(), "config"
    else:
        path = Path(source)
        if not path.is_file():
            path = builtin(f"{Path(source).stem}.yaml")
            if len(Path(source).parts) > 1 or not path.is_file():
                raise ConfigError(
                    f"config not found: {source} (built-in configs: {', '.join(builtin_names())})"
                )
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise ConfigError(f"{path}: not valid YAML: {e}") from e
        base, where = path.parent, str(path)
        if not isinstance(data, dict):
            raise ConfigError(f"{path}: expected a mapping at the top level")
    try:
        config = Config.model_validate(data)
    except ValidationError as e:
        lines = [f"  {'.'.join(map(str, err['loc'])) or '(top level)'}: {err['msg']}" for err in e.errors()]
        raise ConfigError(f"{where} is not valid:\n" + "\n".join(lines)) from e
    # Make file references absolute, so the config can be used from any directory.
    for onto in config.ontologies.values():
        if onto.path is not None:
            onto.path = (base / onto.path.expanduser()).resolve()
    if config.abbreviations:
        config.abbreviations = str(find_resource(config.abbreviations, base, "abbrev"))
    if config.context.rules.endswith((".yaml", ".yml")):
        config.context.rules = str(find_resource(config.context.rules, base, "context"))
    return config
