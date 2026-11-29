# Avatar

Hera is a **VRM 1.0** model rendered in the client with `three` +
`@pixiv/three-vrm` (D-034). She is not a picture and not a separate native
window. The server decides what she wears and how she reacts; the renderer only
consumes events.

## What is rendered

- camera frames a bust; the scene sways and breathes
- `blink` on a 2.4–5.6s random timer
- `aa` lip-sync while `speaking`
- `emotion.changed` → `happy` / `sad` / `angry` / `relaxed` / `surprised`
- `lookAt` keeps her eyes on the viewer
- `avatar.outfit` swaps the model live, without a reload
- `behavior` snapshots drive state, gestures and touch reactions (D-053)

Pose offsets are reset each animation frame, so think/shy gestures cannot
accumulate arm rotation and spin (D-059).

## Wardrobe is server-owned

`server/hera/wardrobe.py` chooses; the UI only renders:

| When | Outfit |
| --- | --- |
| night, 22:00–07:00 owner-local | casual hoodie |
| day default | navy blue dress |
| about one day in seven, deterministic per date | a special outfit (red / formal pink / white shirt) |
| an explicit request ("wear the red dress") | that outfit for the rest of the day |

The chosen label is injected into the voice prompt, so she knows what she has
on. `GET /api/v1/avatar?agent=` returns `{outfit, label, url, night}`.

## Layout

| Piece | Where |
| --- | --- |
| VRMs | `app/public/models/hera/*.vrm` (gitignored) |
| VRM renderer | `app/src/components/VrmAvatar.tsx` |
| Avatar stage and loader | `app/src/components/AvatarStage.tsx`, `AvatarLoader.tsx` |
| Wardrobe | `server/hera/wardrobe.py`, `server/hera/api/avatar.py` |
| Behavior director | `server/hera/behavior.py` |
| Mobile avatar | avatar WebView bound to the native session and agent |

Fallback order is VRM, then the vector/portrait avatar, then a monogram. Live2D
remains available behind `VITE_AVATAR_MODEL` but is not the default.

## Selfies are media, not avatars

`avatar.selfie` generates a portrait from the current server-selected outfit or
an explicit request (D-050). When the canonical VRM face crop exists, AI Horde
img2img uses it at moderate denoising so face shape, hair, eyes and skin tone
survive while outfit and scene change (D-059). Without a reference it falls
back to text-only generation (D-051).

- The owner's VRM remains authoritative; generated images never replace it.
- Images are saved with opaque IDs, recorded in a small SQLite gallery, and
  served only through the allowlisted `/api/v1/media/{id}` route.
- Absolute server paths never leave tool results.
- The reference lives in `server/data/avatar/hera-reference.png` in a checkout
  and is packaged with desktop/VM deployments.

## Isolation history

Persona Engine was inspected and rejected before any adoption (D-005, D-017):
no licence, CUDA-mandatory, C#-only and not separable. Its bundled ASR/TTS/LLM
loop was out of scope regardless. That rejection is why the renderer is a small
web component driven only by the event contract.

## Before distributing models

- **Model licence.** Each VRoid/VRM asset carries its own terms. Personal use is
  usually fine; redistribution is not.
- **Live2D/Cubism.** If the optional path is enabled, its SDK terms apply.
- Keep event names as the only interface so the renderer stays replaceable.

## Open

- A second licence-cleared VRM for Xeno.
- Better lip-sync: analyse the Piper WAV or emit amplitude from the server.
- Gesture vocabulary is intentionally small; add only gestures the renderer can
  finish without looking mechanical.
