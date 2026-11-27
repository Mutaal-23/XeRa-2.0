import pytest
from fastapi.testclient import TestClient

from hera.main import app
from hera.speech import SpeechUnavailable, synthesize

client = TestClient(app)


def test_synthesize_passes_text_and_voice() -> None:
    seen: dict[str, str] = {}

    def fake(text: str, voice: str) -> bytes:
        seen["text"] = text
        seen["voice"] = voice
        return b"RIFFwav"

    assert synthesize("hello", voice="en.onnx", runner=fake) == b"RIFFwav"
    assert seen == {"text": "hello", "voice": "en.onnx"}


def test_empty_text_is_rejected() -> None:
    with pytest.raises(SpeechUnavailable):
        synthesize("   ", voice="en.onnx", runner=lambda t, v: b"")


def test_missing_voice_is_rejected(monkeypatch) -> None:
    monkeypatch.setattr("hera.settings.settings.tts_voice", "")
    with pytest.raises(SpeechUnavailable):
        synthesize("hello", runner=lambda t, v: b"")


def test_endpoint_returns_wav(monkeypatch) -> None:
    monkeypatch.setattr("hera.api.speech.synthesize", lambda text, voice=None: b"RIFF")
    response = client.post("/api/v1/speech/synthesize", json={"text": "hi"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.content == b"RIFF"


def test_endpoint_503_when_unavailable(monkeypatch) -> None:
    def boom(text: str, voice: str | None = None) -> bytes:
        raise SpeechUnavailable("piper is not installed")

    monkeypatch.setattr("hera.api.speech.synthesize", boom)
    response = client.post("/api/v1/speech/synthesize", json={"text": "hi"})
    assert response.status_code == 503


def test_voice_id_resolves_to_model_path(monkeypatch) -> None:
    seen = {}

    def fake(text, voice=None):
        seen["voice"] = voice
        return b"RIFF"

    monkeypatch.setattr("hera.api.speech.synthesize", fake)
    response = client.post(
        "/api/v1/speech/synthesize", json={"text": "hi", "voice": "amy"}
    )
    assert response.status_code == 200
    assert seen["voice"].endswith("en_US-amy-medium.onnx")
