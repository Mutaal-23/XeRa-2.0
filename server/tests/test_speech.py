import os

import pytest
from fastapi.testclient import TestClient

from hera.main import app
from hera.speech import SpeechUnavailable, spoken_text, synthesize

client = TestClient(app)


def test_tts_warmup_does_not_delay_voice_loading(monkeypatch) -> None:
    import asyncio

    from hera import main

    called = []
    monkeypatch.setattr("hera.speech.warm", lambda: called.append(True) or True)

    async def forbidden_sleep(_seconds):
        raise AssertionError("TTS warmup must not wait before loading")

    monkeypatch.setattr(main.asyncio, "sleep", forbidden_sleep)
    asyncio.run(main._warm_tts())
    assert called == [True]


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


def test_spoken_text_removes_stage_directions() -> None:
    assert spoken_text("(soft smile.)\n\nI missed you too.") == "I missed you too."
    assert spoken_text("*go cold. now.* nah. that's not a thing you say to me.") == (
        "nah. that's not a thing you say to me."
    )
    assert spoken_text("(thinking...)") == ""


def test_synthesize_never_speaks_stage_directions() -> None:
    seen: dict[str, str] = {}

    def fake(text: str, voice: str) -> bytes:
        seen["text"] = text
        return b"RIFF"

    synthesize("(go cold. now.)\n\nNah. Not a chance.", voice="en.onnx", runner=fake)
    assert seen["text"] == "Nah. Not a chance."


def test_oversized_text_is_rejected(monkeypatch) -> None:
    called: list[str] = []
    monkeypatch.setattr("hera.api.speech.settings.tts_max_chars", 10)
    monkeypatch.setattr(
        "hera.api.speech.synthesize",
        lambda text, voice=None: called.append(text) or b"RIFF",
    )
    response = client.post("/api/v1/speech/synthesize", json={"text": "a" * 11})
    assert response.status_code == 413
    assert called == []


def test_unknown_voice_id_is_rejected(monkeypatch) -> None:
    called: list[str | None] = []
    monkeypatch.setattr(
        "hera.api.speech.synthesize",
        lambda text, voice=None: called.append(voice) or b"RIFF",
    )
    response = client.post(
        "/api/v1/speech/synthesize", json={"text": "hi", "voice": "../../etc/passwd"}
    )
    assert response.status_code == 422
    assert called == []


def test_transcribe_rejects_oversized_upload(monkeypatch) -> None:
    monkeypatch.setattr("hera.api.speech.settings.transcribe_max_bytes", 4)
    response = client.post("/api/v1/speech/transcribe", content=b"0123456789")
    assert response.status_code == 413


def test_transcribe_cleans_temp_file_on_error(monkeypatch, tmp_path) -> None:
    from hera import asr

    target = tmp_path / "clip.wav"
    fd = os.open(target, os.O_CREAT | os.O_WRONLY, 0o600)
    monkeypatch.setattr(
        "hera.api.speech.tempfile.mkstemp", lambda suffix="": (fd, str(target))
    )

    def boom(path):
        raise asr.AsrUnavailable("no model")

    monkeypatch.setattr("hera.api.speech.asr.transcribe", boom)
    response = client.post("/api/v1/speech/transcribe", content=b"data")
    assert response.status_code == 503
    assert not target.exists()
