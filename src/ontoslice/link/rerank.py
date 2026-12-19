"""Optional LLM step: pick one term from a shortlist, or none. Never invents an ID."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import urllib.error
import urllib.request
from urllib.parse import urlparse

from ..config import Rerank
from ..errors import ConfigError, OntosliceError
from ..ontologies.model import Ontology
from .model import Link

PROMPT = """Link a mention in a text to an ontology term.

Sentence: {sentence}
Mention: {mention}
Type: {etype}

Candidates:
{options}

Reply with the number of the candidate that means the same as the mention in this sentence,
or 0 if none does. Reply with the number only."""


def is_local(url: str) -> bool:
    host = urlparse(url).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class Reranker:
    def __init__(self, config: Rerank) -> None:
        if not config.model:
            raise ConfigError("linking.rerank: set `model` to the name your endpoint serves")
        if urlparse(config.base_url).scheme not in ("http", "https"):
            raise ConfigError(f"linking.rerank: base_url must be http(s), not {config.base_url!r}")
        if not config.allow_remote and not is_local(config.base_url):
            raise ConfigError(
                f"linking.rerank: {config.base_url} is not on this machine, and sentences from your text "
                "would be sent to it. Set `allow_remote: true` to accept that."
            )
        self.config = config

    def _ask(self, prompt: str) -> str:
        headers = {"Content-Type": "application/json"}
        if self.config.api_key_env:
            headers["Authorization"] = f"Bearer {os.environ.get(self.config.api_key_env, '')}"
        body = {"model": self.config.model, "messages": [{"role": "user", "content": prompt}]}
        url = self.config.base_url.rstrip("/") + "/chat/completions"
        request = urllib.request.Request(url, json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return str(json.load(response)["choices"][0]["message"]["content"])
        except (OSError, urllib.error.URLError, KeyError, IndexError, ValueError) as e:
            raise OntosliceError(f"re-ranker request to {url} failed: {e}") from e

    def pick(
        self, onto: Ontology, mention: str, etype: str, sentence: str, candidates: list[Link]
    ) -> Link | None:
        shortlist = candidates[: self.config.top_k]
        options = []
        for number, link in enumerate(shortlist, 1):
            exact = [s.text for s in onto.terms[link.term_id].synonyms if s.scope == "EXACT"][:4]
            also = f" (also: {'; '.join(exact)})" if exact else ""
            options.append(f"{number}. {onto.name(link.term_id)}{also}")
        prompt = PROMPT.format(sentence=sentence, mention=mention, etype=etype, options="\n".join(options))
        # Reasoning models may think aloud first; the answer is the last number.
        numbers = re.findall(r"\d+", self._ask(prompt))
        choice = int(numbers[-1]) if numbers else 0
        if not 1 <= choice <= len(shortlist):
            return None
        link = shortlist[choice - 1]
        return Link(link.term_id, f"{link.method}+rerank", link.match_type, link.score, link.note)
