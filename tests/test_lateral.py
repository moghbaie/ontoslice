import pandas as pd
import pytest
from conftest import FIXTURES
from typer.testing import CliRunner

from ontoslice import ConfigError
from ontoslice.cli import app

HF = "MONDO:0005252"
ALL = ["disease_has_location", "disease_has_feature", "disease_disrupts", "caused_by", "see_old", "has_part"]


def lateral(result):
    t = result.triples
    return t[t.scope == "lateral"]


def by_object(result):
    return {r.object: r for r in lateral(result).itertuples()}


def test_on_by_default_without_bookkeeping(pipeline):
    rows = by_object(pipeline.from_ids([HF]))
    assert len(rows) == 9
    assert rows["UBERON:0000948"].predicate_label == "disease has location"
    assert "MONDO:7770006" not in rows  # excluded_subClassOf: heart failure is NOT one of these


def test_branches_never_change(pipeline, note):
    plain = pipeline.run(note, lateral_relations=[]).triples
    assert plain.equals(pipeline.run(note, lateral_relations="none").triples)
    assert set(plain.scope) == {"branch"}
    assert set(plain.status) == {"complete"}
    with_links = pipeline.run(note, lateral_relations=ALL, complete_lateral="ancestors").triples
    branch = with_links[with_links.scope == "branch"].reset_index(drop=True)
    pd.testing.assert_frame_equal(branch, plain)


def test_every_kind_of_object_is_labelled(pipeline):
    rows = by_object(pipeline.from_ids([HF, "HP:0000969"], lateral_relations=ALL))
    got = {k: (r.status, r.object_role, r.object_label, r.object_prefix) for k, r in rows.items()}
    assert got == {
        "UBERON:0000948": ("object_outside_subset", "outside", "heart", "UBERON"),
        "HP:0000969": ("complete", "seed", "Edema", "HP"),  # also in the text
        "GO:0008015": ("object_not_loaded", "outside", "blood circulation", "GO"),  # named in mondo.obo
        "http://identifiers.org/hgnc/28403": ("object_external", "outside", "GENE1", "HGNC"),
        "HGNC:99": ("object_external", "outside", "", "HGNC"),
        "MONDO:0000002": ("object_obsolete", "outside", "obsolete old heart failure", "MONDO"),
        "MONDO:9999999": ("object_obsolete", "outside", "", "MONDO"),
        "MONDO:5555555": ("object_missing", "outside", "", "MONDO"),
        "MONDO:0005044": ("object_outside_subset", "outside", "hypertensive disorder", "MONDO"),
    }
    assert rows["MONDO:0000002"].object_replacement == HF
    assert rows["MONDO:9999999"].object_replacement == "MONDO:0005148"
    assert rows["MONDO:0005044"].direction == "down"
    assert rows["UBERON:0000948"].direction == "sideways"
    assert {r.hop for r in rows.values()} == {1}


def test_unloaded_ontology_is_labelled_so(config):
    from ontoslice import Pipeline

    del config.ontologies["uberon"], config.entity_types["anatomical structure"], config.branches["uberon"]
    rows = by_object(Pipeline(config).from_ids([HF], lateral_relations=["disease_has_location"]))
    heart = rows["UBERON:0000948"]
    assert (heart.status, heart.object_label) == ("object_not_loaded", "")


def test_incomplete_rows_can_be_dropped(pipeline):
    result = pipeline.from_ids([HF], lateral_relations=ALL, keep_incomplete=False)
    assert set(lateral(result).status) == {"object_outside_subset"}


def test_only_terms_in_the_text_are_followed(pipeline):
    # Heart failure is not a seed here, though its branch is in the subset.
    assert lateral(pipeline.from_ids(["MONDO:0005044"], lateral_relations=["disease_has_location"])).empty


def test_depth_and_ancestors(pipeline):
    relations = ["disease_has_location", "BFO:0000050"]
    one = lateral(pipeline.from_ids([HF], lateral_relations=relations))
    assert list(one.object) == ["UBERON:0000948"]
    two = lateral(pipeline.from_ids([HF], lateral_relations=relations, lateral_depth=2))
    assert list(zip(two.subject, two.predicate, two.object, two.hop, two.ontology, strict=True))[1] == (
        "UBERON:0000948", "part_of", "UBERON:0004535", 2, "uberon",
    )  # fmt: skip
    up = pipeline.from_ids([HF], lateral_relations=relations, complete_lateral="ancestors")
    path = [(r.subject, r.object, r.hop) for r in lateral(up).itertuples() if r.predicate == "is_a"]
    assert path == [("UBERON:0000948", "UBERON:0000061", 2), ("UBERON:0000061", "UBERON:0001062", 3)]
    assert set(up.subsets) == {"mondo"}  # the heart did not become a branch of the text
    bare = lateral(pipeline.from_ids([HF], lateral_relations=relations, complete_lateral="none"))
    assert list(bare.object_label) == [""]


def test_home_prefix_is_the_registered_one(tmp_path):
    from ontoslice.config import OntologySource
    from ontoslice.ontologies.download import load_ontology

    path = tmp_path / "cl.obo"  # like the real file, it holds more GO terms than CL terms
    terms = ["CL:1", "GO:1", "GO:2"]
    path.write_text("".join(f"[Term]\nid: {t}\nname: n{i}\n\n" for i, t in enumerate(terms)))
    assert load_ontology("cl", OntologySource(path=path)).prefix == "CL"


def test_hops_in_the_branch(pipeline):
    triples = pipeline.from_ids(["HP:0012764"], branch_parents=1).triples
    assert dict(zip(triples.object, triples.hop, strict=True)) == {
        "HP:0002094": 1, "HP:0002086": 2, "HP:0000118": 3,
    }  # fmt: skip


def test_relations_by_name_direction_and_mistakes(pipeline):
    named = pipeline.from_ids([HF], lateral_relations=["has genetic cause"])
    assert set(lateral(named).predicate) == {"caused_by"}
    pipeline.config.lateral.directions = {"caused_by": "up"}
    assert set(lateral(pipeline.from_ids([HF], lateral_relations=["caused_by"])).direction) == {"up"}
    with pytest.raises(ConfigError, match="disease_has_location"):
        pipeline.from_ids([HF], lateral_relations=["disease_has_locaton"])
    for bad in ({"lateral_relations": ["is_a"]}, {"lateral_depth": 0}, {"complete_lateral": "all"}):
        with pytest.raises(ConfigError, match="lateral options"):
            pipeline.from_ids([HF], **bad)


@pytest.mark.parametrize("complete", ["none", "label", "ancestors"])
def test_output_folder_and_validation(tmp_path, complete):
    cli, out = CliRunner(), tmp_path / "out"
    text = tmp_path / "t.txt"
    text.write_text("Heart failure and edema.")
    args = ["run", str(text), "-c", str(FIXTURES / "test.yaml"), "-o", str(out), "--shacl"]
    done = cli.invoke(app, [*args, "--lateral", ",".join(ALL), "--complete-lateral", complete])
    assert done.exit_code == 0, done.output
    turtle = (out / "triples.ttl").read_text()
    assert "https://identifiers.org/HGNC:99" in turtle  # not an OBO address
    report = (out / "REPORT.md").read_text()
    assert "Linked to:" in report
    assert "(obsolete; now `MONDO:0005252`)" in report
    shown = cli.invoke(app, ["explain", str(out), "--term", "UBERON:0000948"])
    assert "heart failure (disease_has_location)" in shown.output
    (out / "triples.ttl").write_text(turtle.replace('os:status "object_external"', 'os:other "x"'))
    broken = cli.invoke(app, ["validate", str(out)])
    assert broken.exit_code == 1
    assert "exactly one status" in broken.output
