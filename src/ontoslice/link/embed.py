"""Optional embedding match (SapBERT or any sentence-transformers model). Runs locally."""

from __future__ import annotations

import hashlib
import logging
from typing import Any

from ..errors import MissingExtraError
from ..ontologies.download import cache_dir
from ..ontologies.index import BranchIndex
from .model import Link

log = logging.getLogger(__name__)


class EmbeddingMatcher:
    def __init__(self, model_name: str, model: Any = None) -> None:
        if model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as e:
                raise MissingExtraError("embedding match", "embed") from e
            model = SentenceTransformer(model_name)
        self.model_name = model_name
        self.model = model
        self._vectors: dict[int, Any] = {}

    def _names(self, index: BranchIndex) -> Any:
        import numpy as np

        if id(index) not in self._vectors:
            digest = hashlib.sha256("\n".join([self.model_name, *index.keys]).encode()).hexdigest()[:24]
            path = cache_dir() / "embeddings" / f"{digest}.npy"
            if path.is_file():
                vectors = np.load(path, allow_pickle=False)
            else:
                log.info("embedding %d names from %s (once per version)", len(index.keys), index.onto.key)
                vectors = np.asarray(self.model.encode(index.keys, normalize_embeddings=True))
                path.parent.mkdir(parents=True, exist_ok=True)
                np.save(path, vectors)
            self._vectors[id(index)] = vectors
        return self._vectors[id(index)]

    def candidates(self, index: BranchIndex, surface: str, cutoff: float, limit: int = 10) -> list[Link]:
        import numpy as np

        if not index.keys:
            return []
        query = np.asarray(self.model.encode([surface.lower()], normalize_embeddings=True))[0]
        scores = self._names(index) @ query
        best: dict[str, Link] = {}
        for i in np.argsort(-scores)[: limit * 5]:
            if scores[i] < cutoff or len(best) >= limit:
                break
            for entry in index.names[index.keys[i]]:
                score = round(min(float(scores[i]), 1.0), 3)
                link = Link(entry.term_id, "embedding", "close", score, f"matched {entry.text!r}")
                best.setdefault(entry.term_id, link)
        return list(best.values())
