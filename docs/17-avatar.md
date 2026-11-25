# Avatar: the isolation test and the chosen path

Status: **decided** (D-017). Persona Engine rejected; Cubism Web SDK chosen.

## What was tested

`Arcevalis/persona-engine` — the candidate named in D-005. Inspected only
(metadata, project files, README); it was not built or run.

| Check | Finding |
| --- | --- |
| Language / stack | **C# / .NET 9** desktop, Silk.NET (OpenGL), ImGui, PortAudio, Spout |
| Licence | **None** — no licence file, GitHub reports no licence |
| Hardware | README: **"Mandatory NVIDIA GPU with CUDA support is required"** |
| Scope | Live2D **plus** LLM, ASR (Whisper), TTS, RVC in one app |
| Renderer boundaries | A real `Live2D/` module with its own Cubism framework port and `ILive2DAnimationService`, but C#-only |
| Last activity | April 2025 |

## Why it fails

1. **No licence.** All rights reserved by default. It cannot be adopted,
   copied or distributed.
2. **CUDA-mandatory.** The target machine has Intel Iris Xe and no NVIDIA GPU.
3. **Wrong shape.** It is a C# desktop overlay made for OBS via Spout, not a
   web renderer. It cannot be embedded in the React UI; using it would mean a
   second native window and a capture path that does not fit Linux/Hyprland.
4. **Not separable for us.** The Live2D layer is modular *inside* C#, but
   consuming it from Python/React needs a C# host process — a new runtime, not
   a subsystem borrow. D-005 forbids that.

D-005's stated fallback applies: **a small Cubism Web SDK renderer**.

## Chosen path

A Cubism Web SDK renderer inside the React app:

- `pixi-live2d-display` + PixiJS, WebGL — works on Iris Xe, no GPU server.
- It subscribes to the existing session timeline only:
  - `avatar.state` → idle / thinking / speaking / error
  - `emotion.changed` → expression preset
  - `speech.started` / `speech.ended` → lip-sync window (mouth parameter from
    the TTS audio amplitude)
- It never talks to the model, memory or tools.

The current `Presence` panel is the fallback renderer and already consumes the
same events, so the swap is a component change, not a contract change.

## Prototype (running now)

Two renderers, chosen at build time:

**Default — vector anime avatar.** `app/src/assets/hera.svg`, inlined so state
can drive it: a slow sway, a blink every ~5.6s, a talking mouth while
`speaking`, pupils that look up while `thinking`, and a smile on happy moods.
No rigging, no licence, no network.

**Optional — Live2D.** Set `VITE_AVATAR_MODEL=/models/<name>/<name>.model3.json`
and the Cubism renderer takes over.

| Piece | Where |
| --- | --- |
| Vector avatar | `app/src/assets/hera.svg` + `PortraitAvatar.tsx` |
| Cubism Core | `app/public/assets/live2dcubismcore.min.js`, loaded by `<script>` before the bundle |
| Live2D renderer | `app/src/components/AvatarStage.tsx` (`pixi.js` 6 + `pixi-live2d-display` 0.4) |

Live2D behaviour, when enabled:

- `idle` → Idle motion
- `speaking` / `listening` → TapBody motion
- `emotion.changed` → `F01`–`F08` expressions (map in `AvatarStage.tsx`)
- `speaking` → `ParamMouthOpenY` animation (placeholder for real audio amplitude)

If a renderer fails the panel falls back to the portrait, then to the monogram.

The Cubism sample model is not committed: sample data has its own terms and is
not redistributed here. Any model you drop in must be licence-cleared.

The service worker is network-first for navigations, so a rebuild never serves
a cached `index.html` pointing at deleted asset hashes.

## Before shipping

- **Cubism SDK licence** — free tier exists, but terms must be read and met.
- **Model licence** — every Live2D model carries its own; personal use is
  usually fine, redistribution is not.
- Keep our event names as the only interface, so the renderer stays replaceable.

## Open

- Which model (licence-cleared) to rig.
- Lip-sync source: analyse the Piper WAV, or emit amplitude from the server.
- D-018 (desktop shell) still waits on avatar and audio integration.
