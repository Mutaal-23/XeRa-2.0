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
| `system.status` | `read` | no | reports actual server/model/voice capability state |
| `screen.read` | `read` | no | local OCR; needs a host display, `grim` and `tesseract` |
| `camera.capture` | `read` | **yes** | one local frame via `ffmpeg`; needs a host camera |
| `image.generate` | `network`, `change` | **yes** | free Pollinations with AI Horde fallback |
| `avatar.selfie` | `network`, `change` | **yes** | face-reference-conditioned Hera portrait; never replaces the VRM |
| `web.search` | `network` | no | key-free DuckDuckGo search with untrusted-source labeling |
| `web.fetch` | `network` | no | bounded public HTTP(S) fetch with private-address/redirect guards |
| `workspace.launch` | `change`, `execute` | **yes** | owner presets from `config/workspaces.yaml`; exact argv, no shell |
| `avatar.set` | `change` | no | server-selected outfit, emotion or pose |
| `code.list` | `read` | no | scoped project listing |
| `code.read` | `read` | no | scoped project file read |
| `code.edit` | `change` | **yes** | exact-once find/replace inside the project scope |
| `code.run` | `execute` | **yes** | exact read-only diagnostic allowlist; arbitrary interpreter/package scripts are rejected |
| `skill.list` | `read` | no | list owner-defined skills with permissions, args and approval |
| `skill.run` | `execute`, `change` | **per skill** | exact argv from `config/skills.yaml`; approval unless the owner marked the skill safe |

## Local skills

`config/skills.yaml` defines owner-written skills. A skill is data, not code:
it names an exact argv list, a working directory (`cwd`), a `timeout` and a
permission subset. The runtime loads and validates each row, then runs the argv
directly — there is no shell, no command from the model and no download.

| Field | Meaning |
| --- | --- |
| `id` | `[a-z0-9][a-z0-9_-]{0,40}`, unique |
| `command` | exact argv list; `{name}` placeholders come from `args` and never split |
| `cwd` | working directory; `~` expands; must be a directory to run |
| `timeout` | integer seconds, `1..600` (default `60`) |
| `permissions` | subset of `read`/`change`/`network`/`execute` (default `execute`) |
| `safe` | explicit opt-in to skip approval; only for `read`/`execute` skills |
| `approval` | `true` forces approval even when `safe: true` |
| `args` | `name → {type, required, description}`; types are string/integer/number/boolean |
| `enabled` | `false` keeps the skill listed but un-runnable |

Approval is the default. A skill runs without asking only when the owner marks
it `safe: true` and its permissions are `read` and/or `execute`; any `change` or
`network` skill always asks. `skill.run` is bound to the full `{id, args}`
payload, so an approval cannot be replayed with different arguments. Invalid
rows (bad id, string command, unknown permission, bad timeout, undeclared
placeholder) are skipped at load time; unknown or disabled skills are rejected
before an approval is created. Every run is audited by the normal gate.

This foundation does not add external MCP clients, network skill downloads,
sandboxing beyond the declared argv, or automatic delegation beyond exposing the
tool. A read-only `hera.api.skills` router exists but is not mounted yet; the
`skill.list` tool is the current listing surface.


## Current workspace presets

`config/workspaces.yaml` ships two desktop presets verified against this owner's
installed applications: **XeRa Focus** opens Chromium and Foot in the project,
and **Files and Terminal** opens the home directory, Nautilus and Foot. Presets
remain owner-editable; IDs are validated and launches never use a shell.

## Flow

```
POST /api/v1/tools/{name}/run        {"args": …, "session_id": …}
    ├─ no approval needed  → runs, returns {"status":"ok", …}, emits tool.ran
    └─ approval needed     → returns {"status":"pending","approval_id":N}, emits approval.requested

POST /api/v1/approvals/{id}/resolve  {"decision":"approve"|"deny"}
    → sets status, emits approval.resolved

POST /api/v1/approvals/{id}/resume
    → approved → runs the bound tool once and continues the saved turn
    → denied/expired/consumed → refused

POST /api/v1/tools/{name}/run        {"args": …, "approval_id": N}
    → direct clients may run the exact approved tool+arguments once
```

Approvals expire after `HERA_APPROVAL_TTL_SECONDS` (default 300). A resolved or
expired approval cannot be re-used.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/v1/tools` | list tools and their declarations |
| POST | `/api/v1/tools/{name}/enable` | enable or disable a registered tool |
| POST | `/api/v1/tools/{name}/run` | run a tool behind the gate |
| GET | `/api/v1/approvals` | list pending approvals with session/expiry metadata |
| POST | `/api/v1/approvals/{id}/resolve` | approve or deny a pending approval |
| POST | `/api/v1/approvals/{id}/resume` | execute the approved tool and continue its saved turn |

## Guarantees

- Tool schema, approval state and exact bound arguments are checked before execution.
- Every tool run writes an audit entry; approvals write an entry on resolve.
- The gate never calls a model — it is deterministic and free.
- Camera, network image generation, workspace launch and code changes are approval-gated.
- Permission labels are currently descriptive; application authentication and caller-role enforcement are still missing.
