from hera import embeddings
from hera.settings import settings


def test_from_settings_reuses_one_embedder(monkeypatch) -> None:
    created = []

    class FakeEmbedder:
        def __init__(self, model=None, cache_dir=None):
            created.append((model, cache_dir))

    monkeypatch.setattr(embeddings, "LocalEmbedder", FakeEmbedder)
    monkeypatch.setattr(settings, "embedding_enabled", True)
    monkeypatch.setattr(settings, "embedding_model", "fake-model")
    monkeypatch.setattr(settings, "embedding_cache_dir", "/tmp/fake-cache")
    embeddings.reset_cache()

    first = embeddings.from_settings()
    second = embeddings.from_settings()

    assert first is second
    assert created == [("fake-model", "/tmp/fake-cache")]
    embeddings.reset_cache()


def test_from_settings_returns_none_when_disabled(monkeypatch) -> None:
    monkeypatch.setattr(settings, "embedding_enabled", False)
    embeddings.reset_cache()
    assert embeddings.from_settings() is None
