import pytest

from ontoslice import ConfigError
from ontoslice.export.robot import robot_files
from ontoslice.subset.build import parents_above

CARDIO, RESP = "HP:0001626", "HP:0002086"


def roots(result, key):
    return {b.root_id for b in result.branches if b.ontology == key}


def test_a_term_with_several_parents_is_in_every_branch(pipeline):
    result = pipeline.from_ids(["MONDO:0005148"])
    branches = {b.root_id: b for b in result.branches}
    assert set(branches) == {"MONDO:0005151", "MONDO:0005066"}
    for b in branches.values():
        assert b.seeds == ["MONDO:0005148"]
        assert set(b.terms) == {"MONDO:0005148", "MONDO:0005015", b.root_id}
    # The subset itself goes up to the ontology root.
    assert "MONDO:0000001" in result.subsets["mondo"].terms


def test_seeds_outside_the_split_nodes_are_kept(pipeline):
    (branch,) = pipeline.from_ids(["MONDO:0007254"]).branches
    assert (branch.root_id, branch.kind) == ("MONDO:0000001", "other")
    assert branch.seeds == ["MONDO:0007254"]


def test_every_seed_is_in_a_branch_whatever_it_is(pipeline):
    for onto in pipeline.ontologies.values():
        for term in onto.terms.values():
            if not term.obsolete:
                result = pipeline.from_ids([term.id])
                assert any(term.id in b.seeds for b in result.branches), term.id


def test_body_systems_follow_part_of(pipeline):
    result = pipeline.from_ids(["UBERON:0002084", "UBERON:0001465"])
    system, other = result.branches
    assert (system.root_id, system.kind) == ("UBERON:0004535", "system")
    assert system.edges == [
        ("UBERON:0000948", "part_of", "UBERON:0004535"),
        ("UBERON:0002084", "part_of", "UBERON:0000948"),
    ]
    assert (other.root_id, other.seeds) == ("UBERON:0001062", ["UBERON:0001465"])


def test_branch_parents(pipeline):
    ids = ["HP:0000969"]

    def parents(n):
        (b,) = pipeline.from_ids(ids, branch_parents=n).branches
        return b.parents

    assert parents(0) == []
    assert parents(1) == ["HP:0000118"]
    assert parents(2) == parents("root") == ["HP:0000001", "HP:0000118"]
    with pytest.raises(ConfigError):
        parents(-1)


def test_every_parent_of_a_multi_parent_root_is_added(pipeline):
    mondo = pipeline.ontologies["mondo"]
    assert parents_above(mondo, "MONDO:0005015", 1) == {"MONDO:0005151", "MONDO:0005066"}


def test_roles_in_the_triples(pipeline):
    triples = pipeline.from_ids(["HP:0012764"], branch_parents=1).triples
    roles = dict(zip(triples.object, triples.object_role, strict=True))
    assert roles == {"HP:0002094": "branch", RESP: "branch", "HP:0000118": "parent"}
    assert set(triples.subject_role) == {"seed", "branch"}


def test_merging_branches(pipeline):
    ids = ["HP:0000969", "HP:0002094"]
    assert roots(pipeline.from_ids(ids, branch_parents=1), "hp") == {CARDIO, RESP}
    (merged,) = pipeline.from_ids(ids, branch_parents="root", merge_branches=True).branches
    assert (merged.root_id, merged.kind) == ("HP:0000118", "merged")  # the closest shared parent
    assert merged.seeds == sorted(ids)
    assert merged.roles[CARDIO] == "branch"
    assert merged.parents == ["HP:0000001"]
    # Without added parents there is nothing to join them under.
    assert len(pipeline.from_ids(ids, merge_branches=True).branches) == 2


def test_robot_files(pipeline):
    plain = robot_files(pipeline.from_ids(["HP:0000969"]))
    assert "--method BOT --term-file hp_seeds.txt" in plain["robot_commands.sh"]
    assert plain["hp_seeds.txt"] == "HP:0000969 # Edema\n"
    assert "hp_upper.txt" not in plain
    upper = robot_files(pipeline.from_ids(["HP:0000969"], branch_parents=1))
    assert "--method MIREOT --upper-terms hp_upper.txt" in upper["robot_commands.sh"]
    assert upper["hp_upper.txt"].startswith("HP:0000118 ")
    top = robot_files(pipeline.from_ids(["HP:0000969"], branch_parents="root"))
    assert top["hp_upper.txt"].startswith("HP:0000001 ")


def test_unknown_ids_are_reported(pipeline):
    with pytest.raises(ConfigError, match="HP:1234567"):
        pipeline.from_ids(["HP:1234567"])
