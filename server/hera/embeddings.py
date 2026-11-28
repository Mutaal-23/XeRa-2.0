"""Local embeddings for semantic recall.

Runs on-device through ``fastembed`` (ONNX, CPU). No embedding request leaves
the machine. It is optional: without fastembed, semantic recall is off and
keyword recall still works.
"""

from __future__ import annotations

import threading
from pathlib import Path

from hera.settings import settings

__all__ = ["EmbeddingUnavailable", "LocalEmbedder", "from_settings", "reset_cache"]

_cached: LocalEmbedder | None = None
_cached_key: tuple[str, str] | None = None
_lock = threading.Lock()


class EmbeddingUnavailable(RuntimeError):
    """The local embedding runtime is not installed."""


class LocalEmbedder:
    def __init__(self, model: str | None = None, cache_dir: str | None = None) -> None:
        self.model = model or settings.embedding_model
        self.cache_dir = cache_dir or settings.embedding_cache_dir or str(
            Path(settings.data_dir) / "models"
        )
        self._impl = None
        self._lock = threading.Lock()

    def _load(self):
        if self._impl is None:
            with self._lock:
                if self._impl is None:
                    try:
                        from fastembed import TextEmbedding
                    except ImportError as exc:  # pragma: no cover - depends on install
                        raise EmbeddingUnavailable("fastembed is not installed") from exc
                    self._impl = TextEmbedding(model_name=self.model, cache_dir=self.cache_dir)
        return self._impl

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        impl = self._load()
        return [[float(x) for x in vector] for vector in impl.embed(texts)]


def from_settings() -> LocalEmbedder | None:
    """One process-wide embedder shared by warm-up, indexing and recall."""
    global _cached, _cached_key
    if not settings.embedding_enabled:
        return None
    cache_dir = settings.embedding_cache_dir or str(Path(settings.data_dir) / "models")
    key = (settings.embedding_model, cache_dir)
    with _lock:
        if _cached is None or _cached_key != key:
            _cached = LocalEmbedder(model=key[0], cache_dir=key[1])
            _cached_key = key
        return _cached


def reset_cache() -> None:
    """Drop the process-wide instance (tests or explicit configuration reload)."""
    global _cached, _cached_key
    with _lock:
        _cached = None
        _cached_key = None
