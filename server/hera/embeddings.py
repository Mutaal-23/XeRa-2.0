"""Local embeddings for semantic recall.

Runs on-device through ``fastembed`` (ONNX, CPU). No embedding request leaves
the machine. It is optional: without fastembed, semantic recall is off and
keyword recall still works.
"""

from __future__ import annotations

from hera.settings import settings

__all__ = ["EmbeddingUnavailable", "LocalEmbedder", "from_settings"]


class EmbeddingUnavailable(RuntimeError):
    """The local embedding runtime is not installed."""


class LocalEmbedder:
    def __init__(self, model: str | None = None) -> None:
        self.model = model or settings.embedding_model
        self._impl = None

    def _load(self):
        if self._impl is None:
            try:
                from fastembed import TextEmbedding
            except ImportError as exc:  # pragma: no cover - depends on install
                raise EmbeddingUnavailable("fastembed is not installed") from exc
            self._impl = TextEmbedding(model_name=self.model)
        return self._impl

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        impl = self._load()
        return [[float(x) for x in vector] for vector in impl.embed(texts)]


def from_settings() -> LocalEmbedder | None:
    """The configured embedder, or ``None`` when semantic recall is disabled."""
    return LocalEmbedder() if settings.embedding_enabled else None
