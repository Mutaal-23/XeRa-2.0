# Semantic recall and audible voice

Both run **on this machine**. Neither sends personal data to a paid service.

## Semantic recall (D-031)

FTS5 BM25 and local vector candidates are ranked together. Reciprocal-rank
fusion combines the two sources, then bounded recency, importance and repetition
weights adjust the result before MMR removes near-duplicates.

| Piece | Where |
| --- | --- |
| embedder | `hera/embeddings.py` — one cached `fastembed` ONNX model, CPU |
| hybrid rank | `hera/semantic.py` — RRF, recency/importance/repetition, MMR |
| storage | `journal`, `journal_fts`, `journal_embeddings` in `hera/memory.py` |
| indexing | scheduler tick embeds new journal rows |
| recall | `turns.py` runs once, marks selected rows, shares with brain and voice |

Default model: `BAAI/bge-small-en-v1.5` (~130 MB, downloaded once).

```
cd server
.venv/bin/pip install -e ".[voice]" -c constraints.txt
```

Without `fastembed`, or with `HERA_EMBEDDING_ENABLED=false`, recall is
keyword-only. A failure never breaks a turn.

## Audible voice (D-032)

| Piece | Where |
| --- | --- |
| renderer | `hera/speech.py` — Piper CLI |
| endpoint | `POST /api/v1/speech/synthesize` → `audio/wav` |

```
cd server
.venv/bin/pip install -e ".[voice]" -c constraints.txt
# download a voice .onnx, then:
HERA_TTS_VOICE=/path/to/en_US-lessac-medium.onnx
```

The voice is off until `HERA_TTS_VOICE` is set; the endpoint then returns 503
with a reason. Audio is generated per request and never stored by default.

## Why local

- Cost rule: only the intelligence API may be paid.
- Privacy rule: memory and voice are the most personal data in the system;
  neither leaves the device.

## Voice input (D-035)

| Piece | Where |
| --- | --- |
| recogniser | `hera/asr.py` — `faster-whisper`, CTranslate2 int8, CPU |
| recorder | `hera/recorder.py` — `pw-record` / `parecord` / `arecord` to a pipe |
| endpoints | `listen/start`, `listen/stop`, `listen/cancel`, `transcribe` |

```
cd server
.venv/bin/pip install -e ".[voice]" -c constraints.txt
HERA_ASR_MODEL=base.en   # ~75 MB, downloaded once on first use
```

The desktop window is WebKitGTK, and the Tauri shell has no permission handler,
so the microphone is opened **on the host** instead of in the browser. The
recorder writes raw 16 kHz mono PCM; `Recorder.stop` wraps it in a WAV header
that `hera/asr.py` decodes directly (PyAV is bypassed because its API moved on),
falling back to `ffmpeg` for non-WAV uploads. Audio is deleted after
transcription and never stored.

Push-to-talk: the mic button starts a recording, the second press stops it,
transcribes, and sends the text as a normal turn. The model is warmed after
boot; when it is not installed the button is hidden/disabled rather than
failing a turn.

## Streaming speech

Her reply is spoken **sentence by sentence** as tokens arrive: the client
queues each finished sentence to Piper while the rest of the answer is still
being generated, and a WebAudio analyser drives the VRM mouth from the real
audio. Muting stops playback and discards the queue.
