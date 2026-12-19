"""Zero-shot NER with GLiNER, using the config's entity types as labels. Runs locally."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import Any

from ..errors import MissingExtraError
from ..text.split import Sentence
from .mention import Mention

_WORD = re.compile(r"\w+(?:[-_]\w+)*|\S")  # how GLiNER counts its input


class GlinerExtractor:
    def __init__(self, model_name: str, threshold: float, model: Any = None) -> None:
        if model is None:
            try:
                from gliner import GLiNER
            except ImportError as e:
                raise MissingExtraError(
                    "extraction with GLiNER (or use mode `dictionary`, which needs no model)", "gliner"
                ) from e
            model = GLiNER.from_pretrained(model_name)
        self.model = model
        self.threshold = threshold
        self.max_words = int(getattr(getattr(model, "config", None), "max_len", 0) or 384)

    def find_mentions(self, sentences: Iterable[Sentence], labels: list[str]) -> list[Mention]:
        mentions = []
        for sentence in sentences:
            for offset, piece in self._pieces(sentence.text):
                for e in self.model.predict_entities(piece, labels, threshold=self.threshold):
                    start = sentence.start + offset + e["start"]
                    end = sentence.start + offset + e["end"]
                    mentions.append(Mention(start, end, e["text"], e["label"], sentence, "gliner"))
        return mentions

    def _pieces(self, text: str) -> Iterator[tuple[int, str]]:
        """GLiNER silently drops what is past its limit, so over-long sentences are cut up."""
        words = list(_WORD.finditer(text))
        for i in range(0, len(words), self.max_words):
            chunk = words[i : i + self.max_words]
            yield chunk[0].start(), text[chunk[0].start() : chunk[-1].end()]
