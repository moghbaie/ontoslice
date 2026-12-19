import pytest
import yaml
from conftest import FIXTURES

from ontoslice import ConfigError, Pipeline, load_config
from ontoslice.config import builtin_names


def edited(**changes):
    data = yaml.safe_load((FIXTURES / "test.yaml").read_text())
    for onto in data["ontologies"].values():
        onto["path"] = str(FIXTURES / onto["path"])
    data.update(changes)
    return data


@pytest.mark.parametrize("name", builtin_names())
def test_builtin_configs_are_valid(name):
    assert load_config(name).name == name
    assert load_config(f"{name}.yaml").name == name


def test_unknown_config_lists_the_builtin_ones():
    with pytest.raises(ConfigError, match="clinical"):
        load_config("nope.yaml")


def test_missing_path_is_not_replaced_by_a_builtin():
    with pytest.raises(ConfigError):
        load_config("some/dir/clinical.yaml")


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"entity_types": {"x": {"ontology": "go", "roots": ["GO:1"]}}}, "not declared"),
        ({"entity_types": {"x": {"ontology": "hp", "roots": ["HP0000118"]}}}, "PREFIX:NUMBER"),
        ({"branches": {"go": {}}}, "not declared"),
        ({"branch_parents": -1}, "branch_parents"),
        ({"relations": ["part_of"]}, "is_a"),
        ({"typo": 1}, "typo"),
        ({"linking": {"blocks": [{"term": "HP:1", "when": "("}]}}, "regular expression"),
    ],
)
def test_bad_configs_are_explained(changes, message):
    with pytest.raises(ConfigError, match=message):
        load_config(edited(**changes))


def test_rerank_accepts_a_plain_boolean():
    assert load_config(edited(linking={"rerank": False})).linking.rerank.enabled is False


def test_ids_missing_from_the_ontology_are_reported():
    bad = edited(entity_types={"x": {"ontology": "hp", "roots": ["HP:7777777"]}}, branches={})
    with pytest.raises(ConfigError, match="HP:7777777 does not exist in hp"):
        Pipeline(load_config(bad))


def test_obsolete_ids_name_their_replacement():
    bad = edited(branches={"mondo": {"split_at": ["MONDO:0000002"]}})
    with pytest.raises(ConfigError, match=r"is obsolete.*use MONDO:0005252"):
        Pipeline(load_config(bad))
