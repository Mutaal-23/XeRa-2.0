"""Voice input: recorder plumbing and the ASR endpoints.

The real transcriber is replaced with a fake so no model download is needed in
tests, and the recorder is replaced with one that returns a known WAV file.
"""

import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hera import asr
from hera.api import speech as speech_api
from hera.main import app
from hera.recorder import RecordingError, Recorder

client = TestClient(app)


def _wav(tmp: Path) -> Path:
    target = tmp / "clip.wav"
    with wave.open(str(target), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16_000)
        handle.writeframes(b"\x00\x00" * 1600)
    return target


def test_recorder_rejects_stop_without_start() -> None:
    with pytest.raises(RecordingError):
        Recorder().stop()


def test_recorder_wraps_raw_pcm(tmp_path, monkeypatch) -> None:
    import subprocess

    class FakeProc:
        def __init__(self) -> None:
            self.stdout = _Pipe(b"\x00\x00" * 8000)
            self.returncode = None

        def poll(self):
            return None

        def terminate(self) -> None:
            self.returncode = 0

        def wait(self, timeout=None):
            return 0

        def kill(self) -> None:
            self.returncode = -9

    class _Pipe:
        def __init__(self, data: bytes) -> None:
            self._data = data

        def read(self, _n: int) -> bytes:
            data, self._data = self._data, b""
            return data

        def close(self) -> None:
            pass

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: FakeProc())
    monkeypatch.setattr("hera.recorder._command", lambda: ["fake-recorder"])
    monkeypatch.setattr("hera.recorder.time.monotonic", _clock([0.0, 1.0]))

    rec = Recorder()
    rec.start()
    path = rec.stop()
    try:
        with wave.open(str(path), "rb") as handle:
            assert handle.getnchannels() == 1
            assert handle.getframerate() == 16_000
            assert handle.getnframes() == 8000
    finally:
        path.unlink(missing_ok=True)


def _clock(values):
    iterator = iter(values)

    def now() -> float:
        try:
            return next(iterator)
        except StopIteration:
            return 999.0

    return now


def test_transcribe_endpoint_returns_text(tmp_path, monkeypatch) -> None:
    sample = _wav(tmp_path)
    monkeypatch.setattr(speech_api.asr, "transcribe", lambda path: "hello there")
    response = client.post(
        "/api/v1/speech/transcribe",
        content=sample.read_bytes(),
        headers={"content-type": "audio/wav", "x-filename": "clip.wav"},
    )
    assert response.status_code == 200
    assert response.json() == {"text": "hello there"}


def test_transcribe_endpoint_rejects_empty_audio() -> None:
    response = client.post(
        "/api/v1/speech/transcribe",
        content=b"",
        headers={"content-type": "audio/wav"},
    )
    assert response.status_code == 400


def test_status_reports_asr(monkeypatch) -> None:
    monkeypatch.setattr(speech_api.asr, "available", lambda: True)
    body = client.get("/api/v1/speech/status").json()
    assert body["asr"] == "ready"


def test_listen_start_stop_round_trip(tmp_path, monkeypatch) -> None:
    sample = _wav(tmp_path)
    monkeypatch.setattr(speech_api.asr, "available", lambda: True)
    monkeypatch.setattr(speech_api.recorder, "start", lambda: None)
    monkeypatch.setattr(speech_api.recorder, "stop", lambda: sample)
    monkeypatch.setattr(speech_api.asr, "transcribe", lambda path: "hi hera")

    assert client.post("/api/v1/speech/listen/start").json() == {"recording": True}
    assert client.post("/api/v1/speech/listen/stop").json() == {"text": "hi hera"}
    assert not sample.exists(), "the temporary recording is cleaned up"


def test_listen_stop_without_audio_is_a_conflict(monkeypatch) -> None:
    def boom() -> Path:
        raise RecordingError("nothing was recorded")

    monkeypatch.setattr(speech_api.recorder, "stop", boom)
    assert client.post("/api/v1/speech/listen/stop").status_code == 409


def test_asr_unavailable_is_reported_not_raised(monkeypatch) -> None:
    monkeypatch.setattr(asr, "_import_faster_whisper", lambda: None)
    assert asr.available() is False
    assert client.post("/api/v1/speech/listen/start").status_code == 503
