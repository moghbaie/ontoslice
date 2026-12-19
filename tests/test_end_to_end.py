import json

import pandas as pd
import pytest
from conftest import FIXTURES, ROOT
from typer.testing import CliRunner

from ontoslice import MissingExtraError, Pipeline, load_config, run
from ontoslice.cli import app
from ontoslice.extract.gliner_ner import GlinerExtractor

NOTE = ROOT / "examples" / "discharge_note.txt"
CONFIG = str(FIXTURES / "test.yaml")
cli = CliRunner()


@pytest.fixture
def result(pipeline, note):
    return pipeline.run(note)


@pytest.fixture
def out(tmp_path):
    folder = tmp_path / "out"
    done = cli.invoke(app, ["run", str(NOTE), "-c", CONFIG, "-o", str(folder), "--shacl"])
    assert done.exit_code == 0, done.output
    assert "SHACL: conforms" in done.output
    return folder


def rows(result, text):
    table = result.mentions
    return table[table.text.str.lower() == text.lower()]


def test_discharge_note(result, note):
    for m in result.mentions.itertuples():
        assert note[m.start : m.end] == m.text
    assert set(rows(result, "T2DM").term_id) == {"MONDO:0005148"}
    assert set(rows(result, "SOB").term_id) == {"HP:0002094"}
    assert set(rows(result, "fever").context) == {"negated"}
    assert set(rows(result, "breast cancer").context) == {"other_person"}
    assert set(rows(result, "HFrEF").match_type) == {"broader"}
    hypokinesis = rows(result, "hypokinesis")
    assert list(hypokinesis.term_id) == [""]  # reported as unmapped, not dropped


def test_excluded_contexts_are_not_seeds(result):
    table = result.mentions
    out = table[table.context.isin(["negated", "hypothetical", "other_person"])]
    assert len(out) >= 5
    assert not out.used_as_seed.any()
    seeds = {s for b in result.branches for s in b.seeds}
    assert "HP:0001945" not in seeds
    assert "MONDO:0007254" not in seeds


def test_empty_and_unrelated_text(pipeline, tmp_path):
    for text in ("", "   \n", "Nothing to see."):
        result = pipeline.run(text, shacl=True)
        assert len(result.mentions) == len(result.branches) == len(result.triples) == 0
        assert result.validation.conforms
        result.to_dir(tmp_path / "empty")


def test_usage_across_texts(pipeline):
    result = pipeline.run({"a": "Heart failure and edema.", "b": "Edema.", "c": "No edema."})
    branches, terms = result.usage
    assert dict(zip(branches.root_name, branches.texts, strict=True)) == {
        "cardiovascular disorder": 1,
        "Abnormality of the cardiovascular system": 2,
    }
    edema = terms[terms.term_id == "HP:0000118"].iloc[0]
    assert (edema.texts_direct, edema.texts) == (0, 2)


class FakeGliner:
    def __init__(self, found, max_len=384):
        self.found = found
        self.config = type("C", (), {"max_len": max_len})()
        self.longest = 0

    def predict_entities(self, text, labels, threshold):
        self.longest = max(self.longest, len(text.split()))
        return [
            {"start": text.index(s), "end": text.index(s) + len(s), "text": s, "label": label, "score": 0.9}
            for s, label in self.found
            if s in text and label in labels
        ]


def test_both_extractors_are_combined(config):
    config.extraction.mode = "both"
    found = [
        ("global hypokinesis", "sign or symptom"),
        ("severe orthopnea", "sign or symptom"),
        ("sarcoid", "disease"),
    ]
    pipeline = Pipeline(config, gliner=GlinerExtractor("fake", 0.4, FakeGliner(found)))
    result = pipeline.run("Echo: global hypokinesis. She has severe orthopnea, edema and sarcoid.")
    got = {m.text: (m.term_id, m.source) for m in result.mentions.itertuples()}
    assert got == {
        "global hypokinesis": ("", "gliner"),
        "orthopnea": ("HP:0012764", "dictionary"),  # known exactly, so it beats the longer span
        "edema": ("HP:0000969", "dictionary"),
        "sarcoid": ("", "gliner"),
    }


def test_text_past_the_gliner_limit_is_not_lost(config):
    config.extraction.mode = "gliner"
    model = FakeGliner([("edema", "sign or symptom")], max_len=20)
    text = "word " * 100 + "edema"
    result = Pipeline(config, gliner=GlinerExtractor("fake", 0.4, model)).run(text)
    assert list(result.mentions.start) == [500]
    assert model.longest <= 20


def test_missing_gliner_is_explained(config, monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "gliner", None)
    config.extraction.mode = "both"
    with pytest.raises(MissingExtraError, match=r"ontoslice\[gliner\]"):
        Pipeline(config)


def test_public_run():
    result = run("Edema.", load_config(CONFIG), branch_parents=1, shacl=True)
    assert result.branches[0].parents == ["HP:0000118"]
    assert result.validation.conforms


# --- output folder and command line ---


def test_output_folder(out):
    manifest = json.loads((out / "run.json").read_text())
    assert manifest["ontologies"]["hp"]["version"] == "2026-12-09"
    for name in manifest["files"]:
        assert (out / name).is_file(), name
    table = pd.read_csv(out / "mentions.csv", keep_default_na=False)
    assert "HP:0002094" in set(table.term_id)
    report = (out / "REPORT.md").read_text()
    for text in (
        "**Dyspnea** `HP:0002094` ●",
        "## Unmapped mentions",
        "## Links to check",
        "## SHACL validation",
    ):
        assert text in report


def test_rerun_leaves_no_stale_files_but_keeps_others(out, tmp_path):
    (out / "my_notes.txt").write_text("mine")
    text = tmp_path / "t.txt"
    text.write_text("Edema.")
    assert cli.invoke(app, ["run", str(text), "-c", CONFIG, "-o", str(out)]).exit_code == 0
    assert (out / "hp_seeds.txt").is_file()
    assert not (out / "mondo_seeds.txt").exists()
    assert not (out / "validation.ttl").exists()
    assert (out / "my_notes.txt").read_text() == "mine"


@pytest.mark.parametrize("parents", ["0", "1", "root"])
@pytest.mark.parametrize("merge", ["--merge-branches", "--no-merge-branches"])
def test_output_conforms_with_any_parents(tmp_path, parents, merge):
    args = ["run", str(NOTE), "-c", CONFIG, "-o", str(tmp_path / "o"), "--shacl", "--branch-parents", parents]
    done = cli.invoke(app, [*args, merge])
    assert done.exit_code == 0, done.output


@pytest.mark.parametrize(
    ("file", "old", "new", "message"),
    [
        ("mentions.ttl", 'os:context "negated"', 'os:context "maybe"', "exactly one context"),
        ("mentions.ttl", "os:usedAsSeed false", "os:usedAsSeed true", "used as a seed"),
        ("mentions.ttl", "os:matchMethod", "os:other", "needs a match method"),
        (
            "triples.ttl",
            "rdfs:subClassOf obo:HP_0002086",
            "os:gone obo:HP_0002086",
            "does not reach the root",
        ),
        ("triples.ttl", 'os:role "seed"', 'os:role "parent"', "not above the branch root"),
        (
            "triples.ttl",
            "os:root obo:HP_0002086",
            "os:root obo:HP_0002086, obo:HP_0000118",
            "exactly one root",
        ),
    ],
)
def test_broken_output_fails_validation(out, file, old, new, message):
    path = out / file
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))
    done = cli.invoke(app, ["validate", str(out)])
    assert done.exit_code == 1
    assert message in done.output
    assert message in (out / "REPORT.md").read_text()
    assert cli.invoke(app, ["validate", str(out), "--fail-on", "never"]).exit_code == 0


def test_clinical_shapes(out):
    args = ["validate", str(out), "--shapes", "core,clinical"]
    assert cli.invoke(app, args).exit_code == 0
    path = out / "mentions.ttl"
    path.write_text(path.read_text().replace('os:entityType "disease"', 'os:entityType "sign or symptom"'))
    done = cli.invoke(app, args)
    assert done.exit_code == 1
    assert "under HP:0000118" in done.output


def test_a_folder_of_texts(tmp_path):
    notes = tmp_path / "notes"
    (notes / "sub").mkdir(parents=True)
    (notes / "a.txt").write_text("Edema.")
    (notes / "sub" / "a.txt").write_text("Heart failure.")
    separate, merged = tmp_path / "separate", tmp_path / "merged"
    assert cli.invoke(app, ["run", str(notes), "-c", CONFIG, "-o", str(separate)]).exit_code == 0
    assert (separate / "sub" / "a.txt" / "REPORT.md").is_file()
    assert cli.invoke(app, ["run", str(notes), "-c", CONFIG, "-o", str(merged), "--merge"]).exit_code == 0
    assert set(pd.read_csv(merged / "mentions.csv").doc) == {"a.txt", "sub/a.txt"}
    assert (merged / "term_usage.csv").is_file()


def test_explain(out):
    direct = cli.invoke(app, ["explain", str(out), "--term", "HP:0002094"])
    assert "'SOB' -> HP:0002094 Dyspnea" in direct.output
    above = cli.invoke(app, ["explain", str(out), "--term", "HP:0002086"])
    assert "HP:0012764 Orthopnea" in above.output
    assert cli.invoke(app, ["explain", str(out), "--term", "HP:9"]).exit_code == 1


def test_subset_command(tmp_path):
    ids = tmp_path / "ids.txt"
    ids.write_text("# terms\nHP:0002094 # Dyspnea\n\nMONDO:0005148\n")
    done = cli.invoke(app, ["subset", str(ids), "-c", CONFIG, "-o", str(tmp_path / "o")])
    assert done.exit_code == 0, done.output
    assert "3 branches in 2 ontologies" in done.output
    assert cli.invoke(app, ["validate", str(tmp_path / "o")]).exit_code == 0
    shown = cli.invoke(app, ["explain", str(tmp_path / "o"), "--term", "HP:0002094"])
    assert "one of the term IDs" in shown.output


@pytest.mark.parametrize(
    "args",
    [
        ["run", "missing.txt", "-c", CONFIG],
        ["run", str(NOTE), "-c", "missing"],
        ["run", str(NOTE), "-c", CONFIG, "--mode", "magic"],
        ["run", str(NOTE), "-c", CONFIG, "--branch-parents", "-1"],
        ["run", str(NOTE), "-c", CONFIG, "--shapes", "missing"],
        ["validate", "missing"],
    ],
)
def test_user_errors_exit_2_without_a_traceback(args, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    done = cli.invoke(app, args)
    assert done.exit_code == 2, done.output
    assert isinstance(done.exception, SystemExit)
