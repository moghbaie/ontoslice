"""Against the real, pinned ontologies. Run with `pytest -m network`; the first run downloads ~330 MB."""

import pytest

from ontoslice import Pipeline, load_config
from ontoslice.config import builtin_names
from ontoslice.registry import load_registry

pytestmark = pytest.mark.network


@pytest.mark.parametrize("name", builtin_names())
def test_builtin_config_ids_exist(name):
    config = load_config(name)
    config.extraction.mode = "dictionary"
    Pipeline(config)  # checks every ID in the config


def test_discharge_note(note):
    config = load_config("clinical")
    config.extraction.mode = "dictionary"
    result = Pipeline(config).run(note, shacl=True)
    assert result.validation.conforms
    links = {(m.text, m.context, m.term_id) for m in result.mentions.itertuples()}
    assert {
        ("T2DM", "affirmed", "MONDO:0005148"),
        ("SOB", "affirmed", "HP:0002094"),
        ("HFrEF", "affirmed", "MONDO:0005252"),
        ("fever", "negated", "HP:0001945"),
        ("furosemide", "affirmed", "NCIT:C515"),
    } <= links
    assert "HP:0002375" not in set(result.mentions.term_id)
    assert sum("MONDO:0005148" in b.seeds for b in result.branches) >= 2


def test_sideways_links():
    config = load_config("clinical")
    config.extraction.mode = "dictionary"
    relations = ["disease_has_location", "disease_has_feature", "BFO:0000050"]
    result = Pipeline(config).run("Heart failure and T2DM.", lateral_relations=relations, shacl=True)
    assert result.validation.conforms
    t = result.triples
    links = set(zip(t.subject, t.predicate, t.object, t.object_label, t.status, strict=True))
    assert (
        "MONDO:0005252",
        "disease_has_location",
        "UBERON:0000948",
        "heart",
        "object_outside_subset",
    ) in links
    assert any(s == "MONDO:0005148" and o == "HP:0000855" for s, _, o, _, _ in links)


def test_registry():
    active = [e for e in load_registry() if e.status == "active"]
    assert len(active) > 150
