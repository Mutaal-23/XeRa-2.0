"""Live listening: voice-activity segmentation without a button.

The reader is driven with synthetic PCM here, so the segmentation logic is
tested without a microphone or a model.
"""

import struct
import threading

from hera.recorder import LiveListener


class FakeStream:
    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = list(chunks)

    def read(self, _n: int) -> bytes:
        return self._chunks.pop(0) if self._chunks else b""

    def close(self) -> None:
        pass


class FakeProc:
    def __init__(self, chunks: list[bytes]) -> None:
        self.stdout = FakeStream(chunks)
        self.returncode = None

    def poll(self):
        return None

    def terminate(self) -> None:
        self.returncode = 0

    def wait(self, timeout=None):
        return 0

    def kill(self) -> None:
        self.returncode = -9


def _tone(frames: int, amplitude: int = 6000) -> bytes:
    # A steady block is enough for RMS-based detection.
    return struct.pack("<h", amplitude) * frames


def _silence(frames: int) -> bytes:
    return b"\x00\x00" * frames


def test_speech_ends_after_silence_and_is_queued() -> None:
    listener = LiveListener()
    chunks = (
        [_silence(2048)] * 8  # calibration
        + [_silence(2048)] * 2
        + [_tone(2048)] * 12  # ~0.75s of speech
        + [_silence(2048)] * 10  # ends the utterance
    )
    proc = FakeProc(chunks)

    listener._read(proc)  # type: ignore[arg-type]

    segment = listener._pending.get(timeout=1)
    # Trailing silence is trimmed; about 1.7s of voice remains, not 2.6s.
    assert segment is not None
    seconds = len(segment) / (16_000 * 2)
    assert 1.4 < seconds < 2.0


def test_short_blip_is_ignored() -> None:
    listener = LiveListener()
    chunks = [_silence(2048)] * 8 + [_tone(2048)] * 2 + [_silence(2048)] * 10
    listener._read(FakeProc(chunks))  # type: ignore[arg-type]
    assert listener._pending.empty()


def test_muted_audio_never_becomes_a_segment() -> None:
    listener = LiveListener()
    listener.set_muted(True)
    chunks = [_silence(2048)] * 8 + [_tone(2048)] * 12 + [_silence(2048)] * 10
    listener._read(FakeProc(chunks))  # type: ignore[arg-type]
    assert listener._pending.empty()


def test_errors_are_reported_not_raised() -> None:
    listener = LiveListener()
    listener._pending.put(_tone(4000))

    def boom(path):
        raise RuntimeError("model unavailable")

    import hera.asr as asr

    original = asr.transcribe
    asr.transcribe = boom
    worker = threading.Thread(target=listener._transcribe_loop, daemon=True)
    try:
        worker.start()
        event = listener.out.get(timeout=2)
    finally:
        listener._pending.put(None)
        worker.join(timeout=2)
        asr.transcribe = original
    assert event["type"] == "error"
    assert "model unavailable" in event["text"]


def test_next_event_times_out_quietly() -> None:
    listener = LiveListener()
    assert listener.next_event(0.01) is None


def test_reader_stops_on_closed_stream() -> None:
    listener = LiveListener()
    thread = threading.Thread(target=listener._read, args=(FakeProc([]),))  # type: ignore[arg-type]
    thread.start()
    thread.join(timeout=2)
    assert not thread.is_alive()
