# Tools and the approval gate

Tools are how Hera acts on the world — capture the camera, generate an image,
read the screen. Every tool declares its permissions and runs behind a gate
(`D-014` / `D-029`). The gate is pure local logic; no model call decides it.

## Permission model

| Permission | Meaning |
| --- | --- |
| `read` | observes without changing state |
| `change` | writes state or files |
| `network` | sends or receives over the network |
| `execute` | runs code or a subprocess |

A tool also declares `requires_approval` and `reversible`.

## Built-in tools

| Tool | Permissions | Approval | Notes |
| --- | --- | --- | --- |
| `screen.read` | `read` | no | local OCR, never leaves the device |
| `camera.capture` | `read` | **yes** | one frame via `ffmpeg`, saved under `data/captures/` |
| `image.generate` | `network`, `change` | **yes** | free Pollinations API, saved under `data/images/` |

## Flow

```
POST /api/v1/tools/{name}/run        {"args": …, "session_id": …}
    ├─ no approval needed  → runs, returns {"status":"ok", …}, emits tool.ran
    └─ approval needed     → returns {"status":"pending","approval_id":N}, emits approval.requested

POST /api/v1/approvals/{id}/resolve  {"decision":"approve"|"deny"}
    → sets status, emits approval.resolved

POST /api/v1/tools/{name}/run        {"args": …, "approval_id": N}
    → approved → runs; denied/expired → returns {"status":"denied"|"expired"}
```

Approvals expire after `HERA_APPROVAL_TTL_SECONDS` (default 300). A resolved or
expired approval cannot be re-used.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/v1/tools` | list tools and their declarations |
| POST | `/api/v1/tools/{name}/run` | run a tool behind the gate |
| POST | `/api/v1/approvals/{id}/resolve` | approve or deny a pending approval |

## Guarantees

- A tool's declaration is enforced before it runs, not after.
- Every tool run writes an audit entry; approvals write an entry on resolve.
- The gate never calls a model — it is deterministic and free.
- Camera and network are approval-gated by default; the owner is always asked.
