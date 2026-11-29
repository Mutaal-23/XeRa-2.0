"""Microphone capture, server side.

The desktop window is WebKitGTK, which has no permission handler in the Tauri
shell, so the browser never sees the microphone. Recording happens here on the
host instead: a PipeWire/Pulse/ALSA recorder writes raw 16 kHz mono PCM to a
pipe, and ``Recorder.stop`` wraps it in a proper WAV container for the
transcriber.

Only one recording can be live at a time. Starting again replaces the old one.
"""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
import wave
from collections import deque
from pathlib import Path

from hera.settings import settings

__all__ = ["LiveListener", "Recorder", "RecordingError", "live"]

SAMPLE_RATE = 16_000
CHANNELS = 1
SAMPLE_WIDTH = 2  # s16le
MIN_BYTES = SAMPLE_RATE * SAMPLE_WIDTH // 5  # 0.2s of audio
MAX_SECONDS = 180


class RecordingError(RuntimeError):
    """The microphone could not be opened or nothing was said."""


def _input_source() -> str | None:
    """Pick a live audio input source, preferring a real mic over the default.

    PipeWire's default source may be a monitor, a suspended device, or
    something that isn't the microphone the owner speaks into. Enumerate
    sources and grab the first ``Audio/Source`` that isn't a ``.monitor``
    and isn't ``SUSPENDED``; fall back to the default otherwise.
    """
    pactl = shutil.which("pactl")
    if not pactl:
        return None
    try:
        out = subprocess.run(
            [pactl, "list", "short", "sources"],
            capture_output=True,
            check=False,
            text=True,
            timeout=5,
        )
    except Exception:  # noqa: BLE001 - fall back to the default source
        return None

    candidates: list[str] = []
    for line in out.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 5:
            continue
        _index, name, _klass, _fmt, state = parts[:5]
        if "monitor" in name:
            continue
        if "SUSPENDED" in state:
            continue
        candidates.append(name)

    return candidates[0] if candidates else None


def _command() -> list[str]:
    """Pick the best available recorder and record raw PCM to stdout."""
    if settings.record_command:
        return [settings.record_command, "--format", "s16", "--rate", str(SAMPLE_RATE), "-"]

    source = _input_source()

    if shutil.which("pw-record"):
        command = [
            "pw-record",
            "--format",
            "s16",
            "--rate",
            str(SAMPLE_RATE),
            "--channels",
            str(CHANNELS),
            "-",
        ]
        if source:
            command[1:1] = ["--target", source]
        return command
    if shutil.which("parecord"):
        command = [
            "parecord",
            "--format=s16le",
            f"--rate={SAMPLE_RATE}",
            f"--channels={CHANNELS}",
            "--raw",
        ]
        if source:
            command[1:1] = ["--device", source]
        return command
    if shutil.which("arecord"):
        command = [
            "arecord",
            "-q",
            "-t",
            "raw",
            "-f",
            "S16_LE",
            f"-r{SAMPLE_RATE}",
            f"-c{CHANNELS}",
        ]
        if source:
            command[1:1] = ["-D", source]
        return command
    return []


class Recorder:
    """One microphone, one recording at a time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._thread: threading.Thread | None = None
        self._chunks: list[bytes] = []
        self._started = 0.0

    @property
    def recording(self) -> bool:
        proc = self._proc
        return proc is not None and proc.poll() is None

    def start(self) -> None:
        with self._lock:
            self._discard_locked()
            command = _command()
            if not command:
                raise RecordingError("no audio recorder installed (pw-record/parecord/arecord)")
            try:
                proc = subprocess.Popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    stdin=subprocess.DEVNULL,
                )
            except FileNotFoundError as exc:
                raise RecordingError("the audio recorder is not installed") from exc

            self._proc = proc
            self._chunks = []
            self._started = time.monotonic()

            def drain() -> None:
                stream = proc.stdout
                if stream is None:
                    return
                while True:
                    data = stream.read(4096)
                    if not data:
                        break
                    self._chunks.append(data)

            self._thread = threading.Thread(target=drain, daemon=True)
            self._thread.start()

    def stop(self) -> Path:
        """Stop recording and write a WAV file the transcriber can read."""
        with self._lock:
            proc = self._proc
            if proc is None:
                raise RecordingError("not recording")
            elapsed = time.monotonic() - self._started
            self._shutdown_locked(proc)
            self._proc = None
            chunks = self._chunks
            self._chunks = []

        pcm = b"".join(chunks)
        if elapsed < 0.3 or len(pcm) < MIN_BYTES:
            raise RecordingError("nothing was recorded")

        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        target = Path(path)
        with wave.open(str(target), "wb") as out:
            out.setnchannels(CHANNELS)
            out.setsampwidth(SAMPLE_WIDTH)
            out.setframerate(SAMPLE_RATE)
            out.writeframes(pcm[: SAMPLE_RATE * SAMPLE_WIDTH * MAX_SECONDS])
        return target

    def cancel(self) -> None:
        with self._lock:
            self._discard_locked()

    def _discard_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._chunks = []
        if proc is not None:
            self._shutdown_locked(proc)

    def _shutdown_locked(self, proc: subprocess.Popen[bytes]) -> None:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
        thread = self._thread
        if thread is not None:
            thread.join(timeout=2)
        self._thread = None
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except Exception:  # noqa: BLE001, S110 - closing a closed pipe is fine
                pass


recorder = Recorder()


class LiveListener:
    """Continuous microphone with voice-activity segmentation.

    The recorder runs from the moment live mode is enabled. A reader thread
    cuts the stream into utterances (speech followed by ~0.9s of silence) and
    a worker thread transcribes each one, so the microphone is never closed
    between turns. Results land on ``out`` for the client to consume.

    ``set_muted`` drops audio without restarting capture; the client mutes
    while her own voice is playing so the microphone cannot hear her.
    """

    CHUNK = 4096  # 128ms of 16kHz mono s16
    PRE_ROLL = 3  # chunks kept before speech is detected
    START_CHUNKS = 2  # ~256ms above threshold to count as speech
    END_CHUNKS = 7  # ~900ms of silence to end an utterance
    MAX_SECONDS = 30
    MIN_SECONDS = 0.8

    def __init__(self) -> None:
        self.out: queue.Queue[dict] = queue.Queue()
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._reader: threading.Thread | None = None
        self._worker: threading.Thread | None = None
        self._pending: queue.Queue[bytes | None] = queue.Queue()
        self._stop = threading.Event()
        self._muted = False
        self._noise = 0.006

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def set_muted(self, muted: bool) -> None:
        self._muted = muted

    def start(self) -> None:
        with self._lock:
            self._shutdown()
            command = _command()
            if not command:
                raise RecordingError("no audio recorder installed")
            try:
                proc = subprocess.Popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    stdin=subprocess.DEVNULL,
                )
            except FileNotFoundError as exc:
                raise RecordingError("the audio recorder is not installed") from exc

            self._proc = proc
            self._stop.clear()
            self._muted = False
            self._pending = queue.Queue()
            self.out = queue.Queue()
            self._reader = threading.Thread(target=self._read, args=(proc,), daemon=True)
            self._worker = threading.Thread(target=self._transcribe_loop, daemon=True)
            self._reader.start()
            self._worker.start()

    def stop(self) -> None:
        with self._lock:
            self._shutdown()

    def next_event(self, timeout: float) -> dict | None:
        try:
            return self.out.get(timeout=timeout)
        except queue.Empty:
            return None

    # -- internals ---------------------------------------------------------

    def _shutdown(self) -> None:
        self._stop.set()
        proc = self._proc
        self._proc = None
        if proc is not None:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
            if proc.stdout is not None:
                try:
                    proc.stdout.close()
                except Exception:  # noqa: BLE001, S110
                    pass
        self._pending.put(None)
        for thread in (self._reader, self._worker):
            if thread is not None:
                thread.join(timeout=2)
        self._reader = self._worker = None

    def _read(self, proc: subprocess.Popen[bytes]) -> None:
        import numpy as np

        stream = proc.stdout
        if stream is None:
            return

        pre: deque[bytes] = deque(maxlen=self.PRE_ROLL)
        buffer = bytearray()
        above = 0
        below = 0
        speaking = False
        calibrated: list[float] = []

        while not self._stop.is_set():
            chunk = stream.read(self.CHUNK)
            if not chunk:
                break
            if self._muted:
                # Discard completely: no VAD state, no echo of her own voice.
                pre.clear()
                buffer.clear()
                speaking = above = below = 0
                continue

            samples = np.frombuffer(chunk, dtype=np.int16).astype(np.float32) / 32768.0
            rms = float(np.sqrt(np.mean(samples * samples))) if samples.size else 0.0

            if len(calibrated) < 8:
                calibrated.append(rms)
                self._noise = max(0.003, float(np.median(calibrated)))
                continue

            threshold = max(self._noise * 3.2, 0.010)

            if not speaking:
                pre.append(chunk)
                if rms > threshold:
                    above += 1
                    if above >= self.START_CHUNKS:
                        speaking = True
                        below = 0
                        buffer = bytearray(b"".join(pre))
                        pre.clear()
                else:
                    above = 0
                continue

            buffer.extend(chunk)
            if rms > threshold:
                below = 0
            else:
                below += 1

            seconds = len(buffer) / (SAMPLE_RATE * SAMPLE_WIDTH)
            if below >= self.END_CHUNKS or seconds >= self.MAX_SECONDS:
                # Drop the trailing silence that ended the utterance: it is not
                # speech, and it only makes the transcriber slower.
                trim = min(len(buffer), below * self.CHUNK)
                data = bytes(buffer[: len(buffer) - trim])
                if len(data) / (SAMPLE_RATE * SAMPLE_WIDTH) >= self.MIN_SECONDS:
                    self._pending.put(data)
                buffer = bytearray()
                speaking = False
                above = below = 0

    def _transcribe_loop(self) -> None:
        while True:
            pcm = self._pending.get()
            if pcm is None:
                return
            try:
                from hera import asr

                path = self._write_wav(pcm)
                try:
                    text = asr.transcribe(path)
                finally:
                    try:
                        os.unlink(path)
                    except OSError:
                        pass
                if text:
                    self.out.put({"type": "text", "text": text})
            except Exception as exc:  # noqa: BLE001 - keep listening
                self.out.put({"type": "error", "text": str(exc)[:120]})

    @staticmethod
    def _write_wav(pcm: bytes) -> str:
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        with wave.open(path, "wb") as out:
            out.setnchannels(CHANNELS)
            out.setsampwidth(SAMPLE_WIDTH)
            out.setframerate(SAMPLE_RATE)
            out.writeframes(pcm)
        return path


live = LiveListener()
