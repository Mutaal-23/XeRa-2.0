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
import shutil
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path

from hera.settings import settings

__all__ = ["RecordingError", "Recorder"]

SAMPLE_RATE = 16_000
CHANNELS = 1
SAMPLE_WIDTH = 2  # s16le
MIN_BYTES = SAMPLE_RATE * SAMPLE_WIDTH // 5  # 0.2s of audio
MAX_SECONDS = 180


class RecordingError(RuntimeError):
    """The microphone could not be opened or nothing was said."""


def _command() -> list[str]:
    """Pick the best available recorder and record raw PCM to stdout."""
    if settings.record_command:
        return [settings.record_command, "--format", "s16", "--rate", str(SAMPLE_RATE), "-"]

    if shutil.which("pw-record"):
        return [
            "pw-record",
            "--format",
            "s16",
            "--rate",
            str(SAMPLE_RATE),
            "--channels",
            str(CHANNELS),
            "-",
        ]
    if shutil.which("parecord"):
        return [
            "parecord",
            "--format=s16le",
            f"--rate={SAMPLE_RATE}",
            f"--channels={CHANNELS}",
            "--raw",
        ]
    if shutil.which("arecord"):
        return [
            "arecord",
            "-q",
            "-t",
            "raw",
            "-f",
            "S16_LE",
            f"-r{SAMPLE_RATE}",
            f"-c{CHANNELS}",
        ]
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
            except Exception:  # noqa: BLE001 - closing a closed pipe is fine
                pass


recorder = Recorder()
