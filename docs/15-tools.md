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
| `browser.tabs` | `read` | no | list the owner's open desktop Chromium tabs over CDP |
| `browser.read` | `read` | no | visible text of a tab, or of one CSS selector |
| `browser.open` | `network` | **yes** | open an http(s) URL in a new tab and wait for load |
| `browser.navigate` | `network` | **yes** | send an existing tab to an http(s) URL |
| `browser.click` | `change` | **yes** | click the first element matching a CSS selector |
| `browser.type` | `change` | **yes** | type into an input, textarea or contenteditable |
| `browser.screenshot` | `read` | **yes** | capture the tab as generated media |
| `opencode.status` | `read` | no | local OpenCode CLI version, default model, allowed directories |
| `opencode.run` | `execute`, `change` | **yes** | delegates a coding task to the local OpenCode agent in one allowed directory |

## Desktop browser control

`server/hera/browser.py` drives the owner's **already-running Chromium** through
the DevTools Protocol on `HERA_CDP_URL` (default `http://127.0.0.1:9222`). This
is not a bundled browser: the owner starts Chromium with
`--remote-debugging-port=9222`, and Hera only attaches to it. That keeps the
owner's cookies and logins where they already are and avoids a second browser
profile or any paid automation service.

- Reads (`browser.tabs`, `browser.read`) run without an approval prompt, because
  they change nothing.
- Anything that changes the browser (`open`, `navigate`, `click`, `type`) is
  approval-gated and audited like every other tool. `browser.screenshot` is
  approval-gated because it saves an artifact.
- Only `http`/`https` URLs are accepted. JavaScript/`file:`/`chrome:` URLs are
  rejected before any browser call.
- Selectors are page-scoped CSS; the action fails with `selector not found`
  rather than guessing. There is no OCR-and-click coordinate path.
- Failures are reported as `{"error": …}` tool results, so she can tell the
  owner the browser is unavailable instead of raising.
- The `websockets` client (pinned in `server/constraints.txt`) is the only new
  dependency; it is needed for the CDP WebSocket.

### Why she used to answer "I can't"

The tool catalog was only injected when the message matched a keyword list.
Every other turn saw no tools at all, so a small model could only talk: "I am
an AI, not a magic wand", "I don't have a Render Video button". Three changes
close that gap:

1. **The catalog is always present.** One line per tool with its required
   argument names (~2.9k characters). The full schemas and permissions are
   still added only for tool-shaped requests.
2. **A vague "just do it" reads her capability state first.** A request like
   "do everything" or "gimme a clip" names no target, so `system.status` runs
   before the answer and she reports what she actually can and cannot do.
3. **One tool-first retry.** If an action request produces prose with no tool
   call, the prose is cleared and the model is asked for exactly one JSON call
   before the turn ends.

### Reliable tool use with small models

The voice lane is a small, fast model, so three guards keep browser work honest:

1. **Deterministic open.** A message containing an explicit `http(s)` URL plus
   an open verb ("open", "go to", "visit", "navigate", "pull up") becomes a
   `browser.open` call without asking the model. It still stops at the approval
   prompt, so the owner always sees the destination first.
2. **Native call tags are parsed.** Besides the documented
   `{"tool": …, "args": {…}}` JSON, `<|tool_call>call:name{…}<tool_call|>` is
   accepted, and a guessed operation suffix (`browser.tabs.list`) resolves to
   the registered tool.
3. **Malformed calls are retried, not fatal.** A `missing required argument`
   rejection is fed back to the model inside the same turn; the assistant turn
   that requested the tool is kept in the transcript so the follow-up answer is
   never silently empty.

## Projects and tasks

`task.create`, `task.update` and `task.list` keep the record that makes progress
honest. A task stores a goal, one status, the single next step and every
artifact produced.

- Any progress question forces `task.list` before the answer. An empty record
  reads as "nothing is recorded", which is the truth, instead of an improvised
  update.
- `opencode.run` accepts `task_id`; when the job finishes its result is appended
  to that task's artifacts.
- A turn can chain up to four tool rounds, so "record the plan, then start the
  first step" happens without a second message from the owner.

## OpenCode delegation

`server/hera/opencode.py` lets Hera hand a whole coding task to the local
OpenCode CLI: it reads files, edits them and runs commands in one directory,
then reports what it did. This is deliberately a **separate capability from
`code.edit`**: one precise find/replace stays in XeRa, multi-file work is
delegated.

How a call is bounded:

| Control | Rule |
| --- | --- |
| Working directory | must resolve inside an allowed root; the first root in `config/opencode.yaml` is the default, and the XeRa project root is always allowed |
| Model | must be listed in `allowed_models`; an unlisted (possibly expensive) model is rejected before the approval prompt |
| Agent | must be listed in `allowed_agents` (default `build`, read-only `plan` available); the model asks for it as `mode`, because XeRa already uses `agent` for the speaking agent |
| Prompt | at most `max_prompt_chars` (4,000 by default) |
| Time | `30..max_timeout_seconds`, 300s by default; the process group is killed on timeout |
| Output | capped at `max_output_chars`, ANSI-free |
| Auto-approval | `--auto` is refused unless `allow_auto: true` in the config |

Every call is approval-gated and audited, and returns the answer text, the
tool calls OpenCode made, the session id (pass it back to continue the same
OpenCode conversation), and the measured `cost_usd` and token counts from its
own `step-finish` events.

Two operational facts, both found by testing rather than reading:

- OpenCode resolves relative paths from the **`PWD` environment variable**, not
  from the process working directory. XeRa rewrites `PWD` for the child, and
  runs `opencode run --standalone` so a private server owns that directory; the
  shared background service otherwise writes into whichever project it started
  in.
- OpenCode does **not** prompt for permission when it runs without a terminal.
  A `write` tool call succeeded unattended. The XeRa approval prompt is the only
  checkpoint, which is why `--auto` stays off and the directory allowlist is
  enforced before approval.

Long delegations re-emit `turn.status` with elapsed seconds every 20 seconds,
so the chat stream does not look frozen while OpenCode works.

### Work goes to OpenCode, free model first

A work-shaped turn ("fix", "add", "refactor", "find bugs", a failing build, a
deploy) is no longer answered by the chat model. It becomes an `opencode.run`
call with the owner's request as the prompt: `mode: build` when the request asks
for a change, `mode: plan` for read-only analysis. The owner still sees the
approval prompt, and Hera speaks the result in her own voice.

`config/opencode.yaml` runs a free-first chain:

| Order | Model | Why |
| --- | --- | --- |
| 1 | `opencode-go/beam-free` | free; measured 12.4s for a real repo listing at $0.00 |
| 2 | `opencode-go/deepseek-v4.1-flash` | paid fallback when the free model is blocked, unavailable or too slow |
| 3 | `opencode-go/minimax-m3.1-flash` | last resort |

A model-availability error or a timeout moves to the next model; a genuine task
failure is never retried. The result reports which model actually answered
(`fallback_from` names the one that was skipped), and the default timeout is
120s with a hard process-group kill.

### Delegations run in the background

Holding a chat's SSE connection open for a multi-minute run dropped the stream.
`opencode.run` now starts the run in the background and returns at once:

1. The tool returns `{"job_id": …}` and the turn ends, so the chat is free.
2. The job runs `opencode` in a worker thread, with its prompt, mode and model
   stored in `meta` (`job:<id>`) so it survives a restart.
3. When it finishes, the result is published as a spontaneous turn in the same
   session (`turn.started` → `turn.token` → `turn.ended`) and stored as an
   assistant message. The chat and voice pick it up with no further action from
   the owner.
4. `opencode.jobs` lists recent jobs and their state. A run that was in flight
   when the process stopped is marked `interrupted` at startup, never left
   `running` forever.

The delivered message names the model, duration and cost, for example
`Background job finished (opencode-go/beam-free, 12.4s, $0.0000):` followed by
the result.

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
