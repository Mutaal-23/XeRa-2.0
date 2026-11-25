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

**Default — VRM.** Hera is the VRoid model from `/models/hera/*.vrm`, rendered
with `three` + `@pixiv/three-vrm`:

- camera frames a bust; the scene sways gently and breathes
- `blink` on a 2.4–5.6s random timer
- `aa` lip-sync while `speaking`
- `emotion.changed` → `happy` / `sad` / `angry` / `relaxed` / `surprised`
- `lookAt` keeps her eyes on the viewer
- `avatar.outfit` swaps the model live, no reload

**Wardrobe (server-side, `hera/wardrobe.py`).** She chooses; the UI only renders:

- night (22:00–07:00) → **casual**
- day default → **blue dress**
- about one day in seven → a special outfit (red, formal pink, white shirt),
  deterministic per date so it never flickers
- an explicit request ("wear the red dress") overrides the rest of that day
- the chosen label is injected into her voice prompt, so she knows what she has on

`GET /api/v1/avatar` returns `{outfit, label, url, night}`.

| Piece | Where |
| --- | --- |
| VRMs | `app/public/models/hera/*.vrm` (gitignored) |
| VRM renderer | `app/src/components/VrmAvatar.tsx` |
| Wardrobe | `server/hera/wardrobe.py`, `server/hera/api/avatar.py` |

**Fallbacks:** optional Live2D via `VITE_AVATAR_MODEL`, then the vector avatar,
then the monogram.

## Before shipping

- **Cubism SDK licence** — free tier exists, but terms must be read and met.
- **Model licence** — every Live2D model carries its own; personal use is
  usually fine, redistribution is not.
- Keep our event names as the only interface, so the renderer stays replaceable.

## Open

- Which model (licence-cleared) to rig.
- Lip-sync source: analyse the Piper WAV, or emit amplitude from the server.
- D-018 (desktop shell) still waits on avatar and audio integration.
