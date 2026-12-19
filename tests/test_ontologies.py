import json

import pytest
from conftest import FIXTURES

from ontoslice import ConfigError, DownloadError
from ontoslice.config import OntologySource
from ontoslice.ontologies import download
from ontoslice.ontologies.download import load_ontology
from ontoslice.ontologies.obo import parse_obo, short_version


def test_obo_parser():
    hp = parse_obo(FIXTURES / "hp.obo", "hp")
    assert hp.version == "2026-12-09"
    dyspnea = hp.terms["HP:0002094"]
    assert dyspnea.name == "Dyspnea"
    assert [(s.text, s.scope) for s in dyspnea.synonyms] == [
        ("Shortness of breath", "EXACT"),
        ('Breathing "trouble"', "RELATED"),
    ]
    assert hp.children["HP:0002094"] == ["HP:0012764"]


def test_comments_qualifiers_and_relation_ids_are_handled():
    mondo = parse_obo(FIXTURES / "mondo.obo", "mondo")
    assert mondo.terms["MONDO:7770006"].parents == ["MONDO:0700096"]
    assert "caused_by" not in mondo.terms  # typedefs are not terms
    assert mondo.relation_names == {"caused_by": "has genetic cause"}
    uberon = parse_obo(FIXTURES / "uberon.obo", "uberon")
    assert uberon.terms["UBERON:0000948"].relations == [("part_of", "UBERON:0004535")]


def test_old_ids_resolve():
    mondo = parse_obo(FIXTURES / "mondo.obo", "mondo")
    assert mondo.resolve("MONDO:0000002") == "MONDO:0005252"
    assert mondo.resolve("MONDO:9999999") == "MONDO:0005148"
    assert mondo.resolve("MONDO:0") is None


def test_ancestors_survive_a_cycle(tmp_path):
    path = tmp_path / "c.obo"
    path.write_text("[Term]\nid: X:1\nname: a\nis_a: X:2\n\n[Term]\nid: X:2\nname: b\nis_a: X:1\n")
    assert parse_obo(path, "x").ancestors(["X:1"]) == {"X:1", "X:2"}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("hp/releases/2026-12-09", "2026-12-09"), ("4.1 beta/2", "4.1_beta_2"), ("../..", "unversioned")],
)
def test_versions_are_safe_folder_names(raw, expected):
    assert short_version(raw) == expected


def test_owl_loader(tmp_path):
    path = tmp_path / "x.ttl"
    path.write_text("""
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix obo: <http://purl.obolibrary.org/obo/> .
@prefix oio: <http://www.geneontology.org/formats/oboInOwl#> .
<http://example.org/x> a owl:Ontology ; owl:versionInfo "2026-01-02" .
obo:X_1 a owl:Class ; rdfs:label "organ" ; rdfs:subClassOf owl:Thing .
obo:X_2 a owl:Class ; rdfs:label "heart" ; oio:hasExactSynonym "cor" ; rdfs:subClassOf obo:X_1 ,
  [ a owl:Restriction ; owl:onProperty obo:BFO_0000050 ; owl:someValuesFrom obo:X_3 ] .
obo:X_3 a owl:Class ; rdfs:label "body" ; owl:deprecated true .
""")
    onto = load_ontology("x", OntologySource(path=path))
    assert onto.version == "2026-01-02"
    heart = onto.terms["X:2"]
    assert (heart.name, heart.parents, heart.relations) == ("heart", ["X:1"], [("part_of", "X:3")])
    assert heart.synonyms[0].text == "cor"
    assert onto.terms["X:1"].parents == []
    assert onto.terms["X:3"].obsolete


def test_download_falls_back_to_github_and_caches(monkeypatch):
    calls = []
    good = (FIXTURES / "hp.obo").as_uri()

    def purls(*_):
        calls.append("purl")
        return ["file:///does/not/exist.obo"]

    monkeypatch.setattr(download, "_purls", purls)
    monkeypatch.setattr(download, "_github", lambda *_: [good])
    source = OntologySource(id="hp")
    first = load_ontology("hp", source)
    assert first.version == "2026-12-09"
    assert first.path.endswith("hp/2026-12-09/hp.obo")
    assert len(first.sha256) == 64
    load_ontology("hp", source)
    assert calls == ["purl"]  # the second load came from the cache


def test_failed_download_lists_what_was_tried(monkeypatch):
    monkeypatch.setattr(download, "_purls", lambda *_: ["file:///no/where.obo"])
    monkeypatch.setattr(download, "_github", lambda *_: [])
    with pytest.raises(DownloadError, match=r"no/where\.obo"):
        load_ontology("hp", OntologySource(id="hp"))
    assert not list(download.cache_dir().rglob("*.part"))


def test_explicit_url():
    source = OntologySource(id="hp", url=(FIXTURES / "hp.obo").as_uri())
    assert "HP:0002094" in load_ontology("hp", source).terms


def test_missing_and_empty_local_files(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_ontology("x", OntologySource(path=tmp_path / "no.obo"))
    empty = tmp_path / "e.obo"
    empty.write_text("format-version: 1.2\n")
    with pytest.raises(ConfigError, match="no ontology terms"):
        load_ontology("x", OntologySource(path=empty))


def test_registry(monkeypatch):
    from ontoslice.registry import load_registry

    path = download.cache_dir() / "ontologies.jsonld"
    path.parent.mkdir(parents=True)
    entry = {"id": "hp", "title": "HPO", "domain": "phenotype", "activity_status": "active",
             "repository": "https://github.com/o/r", "products": [{"id": "hp.obo"}]}  # fmt: skip
    path.write_text(json.dumps({"ontologies": [entry]}))
    assert load_registry()[0].files == ("hp.obo",)
    assert download._github("hp", "hp.obo", "2026-01-01")[0] == (
        "https://github.com/o/r/releases/download/v2026-01-01/hp.obo"
    )
