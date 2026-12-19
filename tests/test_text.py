import pytest

from ontoslice.config import ContextConfig, Trigger
from ontoslice.errors import ConfigError
from ontoslice.text.abbrev import Abbreviations
from ontoslice.text.context import ContextTagger
from ontoslice.text.split import split_text


@pytest.fixture(scope="module")
def tagger():
    return ContextTagger(ContextConfig(rules="clinical"))


def context(tagger, text, mention):
    start = text.index(mention)
    end = start + len(mention)
    sentence = next(s for s in split_text(text, tagger.known_section) if s.start <= start and end <= s.end)
    return tagger.tag(sentence, start, end)


def test_offsets_point_into_the_original_text(note, tagger):
    sentences = split_text(note, tagger.known_section)
    assert len(sentences) > 20
    for s in sentences:
        assert note[s.start : s.end] == s.text


def test_windows_line_endings_keep_offsets(tagger):
    text = "Plan:\r\nRest.\r\n\r\nHistory of asthma.\r\n"
    for s in split_text(text, tagger.known_section):
        assert text[s.start : s.end] == s.text


def test_sections_and_wrapped_lines(tagger):
    text = (
        "Family history: Mother had gout.\n\n"
        "Physical exam:\n- Edema\n- No fever\n\n"
        "The patient has been unwell for several weeks and denies any recent\n"
        "Chest pain or fever. Dr. Lee agreed."
    )
    got = [(s.section, s.text) for s in split_text(text, tagger.known_section)]
    assert got[0] == ("Family history", "Mother had gout.")
    assert got[1:3] == [("Physical exam", "Edema"), ("Physical exam", "No fever")]
    assert got[3][1].endswith("denies any recent\nChest pain or fever.")
    assert got[4][1] == "Dr. Lee agreed."


@pytest.mark.parametrize(
    ("text", "mention", "expected"),
    [
        ("The patient denies fever, cough or chest pain.", "chest pain", "negated"),
        ("The patient denies fever but has edema.", "edema", "affirmed"),
        ("Edema, but no fever.", "Edema", "affirmed"),
        ("Pneumonia was ruled out.", "Pneumonia", "negated"),
        ("No history of stroke.", "stroke", "negated"),
        ("History of stroke.", "stroke", "historical"),
        ("Her mother had breast cancer.", "breast cancer", "other_person"),
        ("Breast cancer in her mother.", "Breast cancer", "other_person"),
        ("Family history:\nNo diabetes.", "diabetes", "other_person"),
        ("Past medical history:\n- Hypertension", "Hypertension", "historical"),
        ("Return for fever.", "fever", "hypothetical"),
        ("Scheduled for colonoscopy.", "colonoscopy", "planned"),
        ("Fever. No edema.", "Fever", "affirmed"),
        ("No increase in edema.", "edema", "affirmed"),
        ("Family history: none.\nAssessment: heart failure", "heart failure", "affirmed"),
    ],
)
def test_context(tagger, text, mention, expected):
    assert context(tagger, text, mention) == expected


def test_custom_triggers_override_the_built_in_ones():
    trigger = Trigger(text="no", category="affirmed")
    tagger = ContextTagger(ContextConfig(rules="clinical", triggers=[trigger]))
    assert context(tagger, "No fever.", "fever") == "affirmed"


def test_unknown_rule_set():
    with pytest.raises(ConfigError, match="general"):
        ContextTagger(ContextConfig(rules="legal"))


def test_abbreviations(tmp_path):
    path = tmp_path / "a.tsv"
    path.write_text("# comment\nHFrEF\theart failure\tbroader\nSOB\tdyspnea\n")
    abbreviations = Abbreviations.load(path)
    assert abbreviations.expand("SOB").text == "dyspnea"
    assert abbreviations.expand("sob") is None  # crying, not breathing
    path.write_text("echo\techocardiography\n")
    assert Abbreviations.load(path).expand("Echo").text == "echocardiography"
    partial = abbreviations.expand("decompensated HFrEF")
    assert (partial.text, partial.broader) == ("decompensated heart failure", True)
    path.write_text("SOB dyspnea\n")
    with pytest.raises(ConfigError, match=":1:"):
        Abbreviations.load(path)
