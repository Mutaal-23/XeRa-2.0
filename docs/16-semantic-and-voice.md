# Semantic recall and audible voice

Both run **on this machine**. Neither sends personal data to a paid service.

## Semantic recall (D-031)

Keyword recall (FTS5) still runs; semantic recall sits beside it and the two
results merge into the same turn.

| Piece | Where |
| --- | --- |
| embedder | `hera/embeddings.py` — `fastembed`, ONNX, CPU |
| index + search | `hera/semantic.py` |
| storage | `journal_embeddings` table in `hera/memory.py` |
| indexing | scheduler tick embeds new journal rows |
| recall | `turns.py` merges semantic hits into `build_plan` |

Default model: `BAAI/bge-small-en-v1.5` (~130 MB, downloaded once).

```
cd server && .venv/bin/pip install fastembed
```

Without `fastembed`, or with `HERA_EMBEDDING_ENABLED=false`, recall is
keyword-only. A failure never breaks a turn.

## Audible voice (D-032)

| Piece | Where |
| --- | --- |
| renderer | `hera/speech.py` — Piper CLI |
| endpoint | `POST /api/v1/speech/synthesize` → `audio/wav` |

```
cd server && .venv/bin/pip install piper-tts
# download a voice .onnx, then:
HERA_TTS_VOICE=/path/to/en_US-lessac-medium.onnx
```

The voice is off until `HERA_TTS_VOICE` is set; the endpoint then returns 503
with a reason. Audio is generated per request and never stored by default.

## Why local

- Cost rule: only the intelligence API may be paid.
- Privacy rule: memory and voice are the most personal data in the system;
  neither leaves the device.
