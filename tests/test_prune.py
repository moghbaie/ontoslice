import json

import pytest
from conftest import FIXTURES, ROOT
from typer.testing import CliRunner

from ontoslice import ConfigError, Pipeline, load_config
from ontoslice.cli import app
from ontoslice.ontologies.model import Ontology, Term
from ontoslice.subset.build import Branch, Subset
from ontoslice.subset.prune import collapse_chains

NOTE = ROOT / "examples" / "discharge_note.txt"
CONFIG = str(FIXTURES / "test.yaml")
ORTHOPNEA, DYSPNEA, RESP = "HP:0012764", "HP:0002094", "HP:0002086"
cli = CliRunner()


def pruned(edges, seeds, root="R", parents=()):
    """A one-branch subset made of `edges`, with its chains collapsed."""
    terms = {t for s, _, o in edges for t in (s, o)}
    roles = {t: "seed" if t in seeds else "parent" if t in parents else "branch" for t in terms}
    branch = Branch("x", root, root, roles, list(edges))
    onto = Ontology("x", "1", {t: Term(t, t) for t in terms})
    subset = Subset(onto, set(seeds), set(terms), [branch])
    collapse_chains(subset)
    return subset, branch


def test_a_chain_becomes_one_inferred_edge():
    subset, b = pruned([("S", "is_a", "A"), ("A", "is_a", "B"), ("B", "is_a", "R")], {"S"})
    assert b.edges == [("S", "is_a", "R")]
    assert b.inferred == {("S", "is_a", "R"): [("A", "B")]}
    assert subset.terms == {"S", "R"}
    assert subset.pruned == {"A", "B"}
    assert b.hops()["R"] == 3  # still counted in the ontology's steps


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [("is_a", "part_of", "part_of"), ("part_of", "is_a", "part_of"), ("part_of", "part_of", "part_of")],
)
def test_part_of_anywhere_makes_the_link_part_of(first, second, expected):
    _, b = pruned([("S", first, "A"), ("A", second, "R")], {"S"})
    assert b.edges == [("S", expected, "R")]


def test_relations_without_a_known_combination_are_left_alone():
    edges = [("S", "is_a", "A"), ("A", "regulates", "R")]
    _, b = pruned(edges, {"S"})
    assert b.edges == edges
    assert not b.inferred


def test_seeds_forks_and_parents_stay():
    edges = [
        ("S1", "is_a", "S2"), ("S2", "is_a", "J"), ("S3", "is_a", "C"), ("C", "is_a", "J"),
        ("J", "is_a", "D"), ("D", "is_a", "R"), ("R", "is_a", "P"), ("P", "is_a", "Q"),
    ]  # fmt: skip
    _, b = pruned(edges, {"S1", "S2", "S3"}, parents={"P", "Q"})
    assert set(b.roles) == {"S1", "S2", "S3", "J", "R", "P", "Q"}
    assert set(b.inferred) == {("S3", "is_a", "J"), ("J", "is_a", "R")}


def test_parallel_paths_and_stated_edges():
    diamond = [("S", "is_a", "A"), ("S", "is_a", "B"), ("A", "is_a", "R"), ("B", "is_a", "R")]
    _, b = pruned(diamond, {"S"})
    assert b.edges == [("S", "is_a", "R")]
    assert b.inferred == {("S", "is_a", "R"): [("A",), ("B",)]}
    # The same link stated by the ontology is not called inferred.
    _, b = pruned([*diamond, ("S", "is_a", "R")], {"S"})
    assert b.edges == [("S", "is_a", "R")]
    assert not b.inferred


def test_off_by_default_and_chosen_by_config_or_call(config):
    plain = Pipeline(config).from_ids([ORTHOPNEA])
    assert len(plain.triples) == 2
    assert not plain.triples.inferred.any()
    config.prune = "chains"
    pipeline = Pipeline(config)
    (row,) = pipeline.from_ids([ORTHOPNEA]).triples.itertuples()
    assert (row.subject, row.predicate, row.object) == (ORTHOPNEA, "is_a", RESP)
    assert (row.inferred, row.via, row.hop, row.status) == (True, DYSPNEA, 2, "complete")
    assert len(pipeline.from_ids([ORTHOPNEA], prune="none").triples) == 2
    with pytest.raises(ConfigError, match="prune"):
        pipeline.from_ids([ORTHOPNEA], prune="leaves")


def test_a_pruned_term_does_not_return_sideways(pipeline):
    triples = pipeline.from_ids(["UBERON:0002084"], prune="chains").triples
    assert list(triples.predicate) == ["part_of"]
    assert list(triples.object) == ["UBERON:0004535"]


def test_nothing_from_the_text_is_lost(pipeline, note):
    plain, short = pipeline.run(note), pipeline.run(note, prune="chains")
    assert [(b.root_id, b.seeds) for b in plain.branches] == [(b.root_id, b.seeds) for b in short.branches]
    assert len(short.triples) < len(plain.triples)
    for b in short.branches:
        onto = short.ontologies[b.ontology]
        for s, _, o in b.inferred:
            assert o in onto.ancestors([s], ("is_a", "part_of"))


@pytest.mark.parametrize("parents", ["0", "1", "root"])
@pytest.mark.parametrize("merge", ["--merge-branches", "--no-merge-branches"])
def test_pruned_output(tmp_path, parents, merge):
    out = tmp_path / "o"
    args = ["run", str(NOTE), "-c", CONFIG, "-o", str(out), "--shacl", "--prune", "chains", merge]
    done = cli.invoke(app, [*args, "--branch-parents", parents])
    assert done.exit_code == 0, done.output
    run = json.loads((out / "run.json").read_text())
    assert run["options"]["prune"] == "chains"
    assert run["pruned_terms"]
    assert "(inferred, skips 1 term)" in (out / "REPORT.md").read_text()
    assert "os:InferredLink" in (out / "triples.ttl").read_text()


def test_explain_a_pruned_term(tmp_path):
    ids, out = tmp_path / "ids.txt", tmp_path / "o"
    ids.write_text(ORTHOPNEA)
    assert (
        cli.invoke(app, ["subset", str(ids), "-c", CONFIG, "-o", str(out), "--prune", "chains"]).exit_code
        == 0
    )
    shown = cli.invoke(app, ["explain", str(out), "--term", DYSPNEA])
    assert shown.exit_code == 0
    assert "left out by pruning" in shown.output
    assert f"{ORTHOPNEA} Orthopnea" in cli.invoke(app, ["explain", str(out), "--term", RESP]).output


def test_bad_prune_values(tmp_path):
    with pytest.raises(ConfigError):
        load_config({"extends": CONFIG, "prune": "leaves"})
    done = cli.invoke(app, ["run", str(NOTE), "-c", CONFIG, "-o", str(tmp_path / "o"), "--prune", "leaves"])
    assert done.exit_code == 2
