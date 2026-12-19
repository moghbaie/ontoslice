import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import pytest

from ontoslice import ConfigError
from ontoslice.config import Rerank
from ontoslice.link.embed import EmbeddingMatcher
from ontoslice.link.fuzzy import compatible
from ontoslice.link.linker import Linker
from ontoslice.link.model import Link
from ontoslice.link.rerank import Reranker, is_local


@pytest.fixture
def linker(pipeline):
    return pipeline.linker


@pytest.mark.parametrize(
    ("surface", "etype", "term", "method", "match_type"),
    [
        ("type 2 diabetes mellitus", "disease", "MONDO:0005148", "label", "exact"),
        ("Type-2 diabetes", "disease", "MONDO:0005148", "exact_synonym", "exact"),
        ("T2DM", "disease", "MONDO:0005148", "abbreviation+label", "exact"),
        ("heart attacks", "disease", "MONDO:0005068", "exact_synonym", "exact"),
        ("SOB", "sign or symptom", "HP:0002094", "abbreviation+label", "exact"),
        ("HFrEF", "disease", "MONDO:0005252", "abbreviation+label", "broader"),
        ("myocardal infarction", "disease", "MONDO:0005068", "fuzzy", "close"),
        ("severe orthopnea", "sign or symptom", "HP:0012764", "broader+label", "broader"),
        (
            "heart failure with reduced ejection fraction",
            "disease",
            "MONDO:0005252",
            "broader+label",
            "broader",
        ),
    ],
)
def test_links(linker, surface, etype, term, method, match_type):
    link = linker.link(surface, etype)
    assert (link.term_id, link.method, link.match_type) == (term, method, match_type)
    assert 0 < link.score <= 1


def test_global_hypokinesis_is_not_the_movement_disorder(linker):
    assert linker.link("hypokinesis", "sign or symptom", "Hypokinesis and rigidity.").term_id == "HP:0002375"
    sentence = "Echo showed global hypokinesis."
    for surface in ("hypokinesis", "global hypokinesis", "hypokinesia"):
        assert linker.link(surface, "sign or symptom", sentence) is None


def test_search_stays_in_the_branch_of_the_entity_type(linker):
    assert linker.link("heart failure", "sign or symptom") is None
    assert linker.link("feline diabetes", "disease") is None  # excluded branch
    assert linker.link("disease", "disease") is None  # the root is a category, not a finding
    assert linker.link("old heart failure thing", "anatomical structure") is None


def test_acronyms_need_capitals(linker):
    assert linker.link("AIDS", "disease").term_id == "MONDO:0012268"
    assert linker.link("aids", "disease") is None


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("type 1 diabetes mellitus", "type 2 diabetes mellitus", False),
        ("hypokinesia", "hyperkinesia", False),
        ("left lung", "right lung", False),
        ("acute kidney injury", "chronic kidney injury", False),
        ("myocardal infarction", "myocardial infarction", True),
    ],
)
def test_look_alikes_are_not_fuzzy_matches(a, b, same):
    assert compatible(a, b) is same


def test_embedding_match(config, pipeline):
    class Model:
        """Stands in for SapBERT: "breathlessness" lands on "dyspnea"."""

        def encode(self, texts, normalize_embeddings):
            hot = {"dyspnea", "breathlessness"}
            return np.array([[1.0, 0.0] if t in hot else [0.0, 1.0] for t in texts])

    linker = Linker(config, pipeline.ontologies, embedder=EmbeddingMatcher("fake", Model()))
    link = linker.link("breathlessness", "sign or symptom")
    assert (link.term_id, link.method, link.match_type) == ("HP:0002094", "embedding", "close")


def test_reranker_refuses_remote_endpoints_unless_allowed():
    assert is_local("http://127.0.0.1:8000/v1")
    assert not is_local("http://localhost.evil.example/v1")
    remote = {"model": "m", "base_url": "https://api.example.com/v1"}
    with pytest.raises(ConfigError, match="allow_remote"):
        Reranker(Rerank(**remote))
    Reranker(Rerank(**remote, allow_remote=True))


@pytest.mark.parametrize(
    ("reply", "expected"), [("2", "MONDO:0005148"), ("0", None), ("99", None), ("?", None)]
)
def test_reranker_picks_from_the_shortlist_or_nothing(pipeline, reply, expected):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            body = json.dumps({"choices": [{"message": {"content": reply}}]}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        config = Rerank(model="m", base_url=f"http://127.0.0.1:{server.server_port}/v1")
        options = [Link(i, "fuzzy", "close", 0.9) for i in ("MONDO:0005147", "MONDO:0005148")]
        got = Reranker(config).pick(pipeline.ontologies["mondo"], "diabetes", "disease", "x", options)
    finally:
        server.shutdown()
        server.server_close()
    assert (got and got.term_id) == expected
    assert "type 2 diabetes mellitus" in seen[0]["messages"][0]["content"]
