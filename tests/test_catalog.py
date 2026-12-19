import pytest
import yaml
from conftest import FIXTURES
from typer.testing import CliRunner

from ontoslice import ConfigError, Pipeline, load_config
from ontoslice.catalog import ask, catalog, categories, find_category, members
from ontoslice.cli import app


def test_catalog_covers_the_foundry():
    assert len(catalog()) > 150
    assert {i.status for i in catalog().values()} <= {"ok", "large", "fails"}
    assert all(i.prefix and i.category and i.title for i in catalog().values())
    assert all(i.file and i.terms for i in catalog().values() if i.status != "fails")


def test_every_category_gives_a_valid_config():
    for name in categories():
        config = load_config(categories=[name])
        assert {o.id for o in config.ontologies.values()} == {i.id for i in members(name)[0]}
        assert config.extraction.mode == "dictionary"


def test_category_names():
    assert find_category("Health") == "health"
    assert find_category("anatomy") == "anatomy and development"
    assert find_category("information") == "information"  # though "information technology" exists too
    for bad in ("biology", "sports"):
        with pytest.raises(ConfigError, match=r"Categories: .*health"):
            find_category(bad)


def test_adding_to_a_config_keeps_what_it_has():
    config = load_config("clinical", categories=["health"], add=["CL"])
    assert config.ontologies["ncit"].version != "latest"  # the pinned one, not added a second time
    assert config.ontologies["cl"].file == "cl.obo"
    assert list(config.entity_types)[:2] == ["disease", "sign or symptom"]  # still first in line
    assert "cell" in config.entity_types
    assert type(config).model_validate(config.model_dump()) == config


def test_bad_choices():
    with pytest.raises(ConfigError, match="not an active"):
        load_config(add=["snomed"])
    with pytest.raises(ConfigError, match="give a config"):
        load_config()


def test_extends(tmp_path):
    path = tmp_path / "mine.yaml"
    path.write_text("extends: clinical\nadd: [cl]\nbranch_parents: 1\n")
    config = load_config(path)
    assert (config.name, config.branch_parents, len(config.ontologies)) == ("clinical", 1, 6)
    path.write_text("extends: mine.yaml\n")
    with pytest.raises(ConfigError, match="circle"):
        load_config(path)


def answers(*lines):
    left = iter(lines)
    return lambda _: next(left)


def test_asking():
    out = []
    data = ask(answers("nope", "clinical", "99", "health, environment", "doid", ""), out.append)
    assert data == {"name": "custom", "categories": ["environment"], "add": ["doid"], "extends": "clinical"}
    text = "\n".join(out)
    assert "choose one of" in text
    assert "no category 99" in text
    assert {"mondo", "doid", "envo"} <= set(load_config(data).ontologies)
    assert ask(answers("", ""), out.append)["extends"] == "clinical"


def test_configure_command(tmp_path):
    path = tmp_path / "c.yaml"
    done = CliRunner().invoke(app, ["configure", str(path)], input="clinical\nanatomy\ncl\n")
    assert done.exit_code == 0, done.output
    assert yaml.safe_load(path.read_text())["add"] == ["cl"]
    assert "cl" in load_config(path).ontologies
    assert CliRunner().invoke(app, ["configure", str(path)]).exit_code == 2  # never overwrites


def test_nothing_chosen_and_nobody_to_ask(tmp_path):
    text = tmp_path / "t.txt"
    text.write_text("x")
    done = CliRunner().invoke(app, ["run", str(text)])
    assert done.exit_code == 2
    assert "--category" in done.output


def test_a_whole_ontology_is_searched_but_not_its_imports(tmp_path):
    path = tmp_path / "x.obo"
    path.write_text("""[Term]
id: X:1
name: vehicle

[Term]
id: X:2
name: red bicycle
is_a: X:1

[Term]
id: X:3
name: lonely kite

[Term]
id: Y:1
name: imported anchor
""")
    config = load_config(
        {"name": "x", "ontologies": {"x": {"path": str(path)}}, "entity_types": {"thing": {"ontology": "x"}},
         "extraction": {"mode": "dictionary"}}
    )  # fmt: skip
    result = Pipeline(config).run("A vehicle, red bicycle, lonely kite and imported anchor.", shacl=True)
    assert set(result.mentions.term_id) == {"X:2", "X:3"}  # "vehicle" only names the category
    assert {s for b in result.branches for s in b.seeds} == {"X:2", "X:3"}
    assert result.validation.conforms


def test_whole_ontologies_are_not_gliner_labels():
    config = load_config(FIXTURES / "test.yaml")
    config.entity_types["disease"].roots = []
    config.extraction.mode = "both"

    class Spy:
        def find_mentions(self, sentences, labels):
            self.labels = labels
            return []

    spy = Spy()
    Pipeline(config, gliner=spy).run("Edema.")
    assert spy.labels == ["sign or symptom", "anatomical structure"]
