# Perception — screen OCR

Reading the screen as text, locally. No model, no network, no cost.

## What it is

`POST /api/v1/perception/screen` captures the current frame with `grim` and
reads it with `tesseract`, returning the text:

```json
{ "text": "…", "chars": 123 }
```

Request body (all optional):

```json
{ "region": "0,0 800x600", "session_id": "ses_…" }
```

- `region` is grim geometry (e.g. from `slurp` region selection).
- `session_id` publishes a `perception.captured` event on the timeline with
  `{kind: "screen", chars: N}` so every surface sees the capture happen.

## Boundaries

- **Local only.** The frame and the text stay on this machine (D-011).
- **Explicit only.** No background capture; the endpoint is called on demand.
- **Text only.** This is OCR, not vision. Understanding a *diagram or layout*
  needs the Lens lane behind the multimodal `Message` change — a later path.
- **Timeout.** `HERA_CAPTURE_TIMEOUT` (default 15s) bounds each call so a
  compositor consent prompt cannot hang the server.

## Language

`HERA_OCR_LANG` (default `eng`). For Urdu install `tesseract-data-urd` and set
`HERA_OCR_LANG=urd` (or `urd+eng` for mixed).

## Known caveat on this machine

`grim` can block behind a Wayland screen-share consent prompt. If a capture
hangs, grant the prompt (or pre-authorise the portal) once; the timeout in
`hera/perception.py` prevents the server from stalling regardless.

## Describing an image (vision)

`POST /api/v1/perception/describe` sends one image to the Lens lane and returns
its description. This is the one path where raw pixels leave the device.

```json
{ "image_b64": "…", "prompt": "what is this" }
```

or capture the screen first (needs the portal grant above):

```json
{ "region": "0,0 800x600", "prompt": "what does this screen show" }
```

Provide exactly one of `image_b64` or `region`. The reply is `{"text": "…"}`.
The lane is whatever `lens` resolves to in `hera.lanes`; the endpoint is
provider-agnostic.

## Fakes

`capture_png`, `ocr_text` and `read_screen` take injectable `runner`/`capture`/
`ocr` callables, so every path is tested without a display or tesseract.
