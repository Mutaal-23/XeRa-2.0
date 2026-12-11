# HANDOFF — XeRa 2.0 / Hera

Written 2026-12-11 at commit `dd73798`. If you are a fresh session, read this
file first, then follow "Read in this order" below. Everything here is checkable
from the repository; each claim names the file or command that proves it.

---

## 1. What this project is

Two names, one thing:

- **XeRa** is the project (repo `XeRa-2.0`).
- **Hera** is the main agent: a persistent desktop/Android companion with her
  own persona, memory, voice, avatar and tools. **Xeno** is the technical
  sibling; **Forge**, **Sage** and **Lens** are short-lived interns.

Architecture in one sentence: one Python service owns identity, memory, tools
and provider lanes; web, Tauri desktop and Flutter Android are replaceable
clients over the same HTTP + SSE contract.

Rules of the house (`README.md`):

1. Only the intelligence API may cost money. Voice, avatar, UI, storage,
   orchestration stay local/free.
2. Hera owns experience, identity, permissions and continuity.
3. No single third-party repo owns the product.
4. Measure on real hardware before promising a number.
5. Nothing sensitive leaves the machine except what is deliberately sent.

---

## 2. Read in this order

| # | File | Why |
| --- | --- | --- |
| 1 | `docs/HANDOFF.md` (this file) | current state, map, models, traps |
| 2 | `AGENTS.md` | coding rules, routing, context discipline |
| 3 | `README.md` | install, configure, quick start |
| 4 | `docs/02-decisions.md` | the *why*; D-001…D-074 are binding |
| 5 | `docs/15-tools.md` | every tool, the approval gate, OpenCode delegation |
| 6 | `docs/13-two-mind-hera.md` | voice lane vs brain lane (the core design) |
| 7 | `docs/20-capability-status.md` | honest 100-row status matrix |
| 8 | `git log --oneline -12` | what the last sessions changed |

`docs/00-vision.md` and `docs/01-architecture.md` give the long form. The rest
of `docs/` is reference; jump to a section when you touch that subsystem.

---

## 3. Repository map

Top level:

| Path | Purpose |
| --- | --- |
| `server/` | Python 3.11+ FastAPI service (`hera-server`). All behaviour lives here. |
| `app/` | React + TypeScript + Vite UI, wrapped by Tauri 2 as the desktop app. Version 0.1.0. |
| `mobile/` | Flutter Android client (`mobile/lib/*.dart`). |
| `config/` | Owner-editable YAML: agents, lanes-free setup, skills, workspaces, voices, OpenCode, systemd units. |
| `persona/` | Hera's identity: example dialogues (training/voice anchors), README. |
| `contracts/` | Published wire contract: `events.schema.json` (SSE event shape), `README.md`. |
| `docs/` | 21 numbered docs, 00–20, plus this handoff. |
| `scripts/` | dev, build, package, deploy, backup/restore, doc checks, ops self-test. |
| `data/` | Seed/static data used by the service. |
| `dist/` | Build output (`XeRa-<version>-x86_64.tar.zst`); not source. |
| `XeRa.desktop` | Desktop entry installed into the app menu. |

### `server/hera/` — module purpose (one line each)

| Module | Purpose |
| --- | --- |
| `main.py` | FastAPI app, lifespan, background warmups, job recovery at startup. |
| `settings.py` | All configuration via `HERA_*` env vars (pydantic-settings). |
| `api/` | Routers: `turns`, `sessions`, `events`, `tools`, `speech`, `perception`, `media`, `documents`, `reminders`, `skills`, `workspaces`, `avatar`, `behavior`, `reactions`, `inspect`, `health`, `auth`. |
| `orchestration.py` | Turn orchestration: plan → stream → tool rounds → finalize. Hot file. |
| `classify.py` | Mode/reasoning classification; deterministic intent overrides (browser open, selfie, capability scan, progress check). |
| `persona.py` | Native identity, directives, compiled system prompt, `Mode` enum. |
| `memory.py` | SQLite + FTS5 store: facts, journal, entities, relations, documents, audit, media, meta. |
| `semantic.py` | Hybrid recall: FTS + local vectors, RRF, recency, MMR. |
| `embeddings.py` | Local embedding model (fastembed). No network. |
| `llm.py` | One OpenAI-compatible client used by every lane; streaming + tool-call repair. |
| `lanes.py` | Provider lane map: which model serves which duty, with fallbacks. |
| `fallback.py` | Daily quota latch; same-day switch to the fallback lane. |
| `tools.py` | Tool registry, argument validation, permission gate, approval binding. |
| `tasks.py` | Durable projects: goal, status, one next step, artifacts (`task:` rows in `meta`). |
| `jobs.py` | Background delegation jobs: start, store, deliver result as a turn, recover after restart. |
| `opencode.py` | Delegate to the local `opencode` CLI: allowlists, argv, `--standalone`, cost parsing, model fallback. |
| `browser.py` | Desktop Chromium control over CDP at `127.0.0.1:9222`. |
| `perception.py` / `camera.py` / `vision.py` | Screen OCR, camera capture, Lens image description. |
| `speech.py` / `asr.py` / `recorder.py` / `voices.py` | Local Piper TTS, faster-whisper STT, mic capture, voice catalogue. |
| `selfie.py` / `wardrobe.py` / `behavior.py` / `mood.py` | Hera-specific portraits, outfit state, avatar behaviour, affect. |
| `events.py` | Event bus + SSE timeline (`EventType` enum, per-session seq, replay ring buffer). |
| `sessions.py` | Session identity and history. |
| `scheduler.py` / `reminders.py` / `nightly.py` | Due reminders, nightly extraction, in-process loops. |
| `reset.py` | Runtime reset that keeps schema, persona and training files. |
| `web.py` | Web search/fetch with SSRF and size guards. |
| `skills.py` | Owner-defined exact-argv local skills, approval-gated. |
| `workspaces.py` | Owner-defined workspace presets (shell-free). |
| `upstream.py` | Optional Shared VM mode (desktop proxies to the VM's service). |
| `auth.py` | Optional app auth: signed web cookie or native bearer token. |
| `limits.py` | In-process admission controls (single-owner service). |
| `state.py` | Shared runtime singletons (memory, bus). |

`server/tests/` — 54 test files, **588 tests**, all passing at `dd73798`.

### `config/` — owner-editable, no code changes needed

| File | Purpose |
| --- | --- |
| `agents.yaml` | Roster: agents, lanes, models, duties, authority scopes. |
| `opencode.yaml` | Delegation allowlists: models, agents, directories, timeouts, `allow_auto`. |
| `skills.yaml` | Exact-argv local skills (id, argv, cwd, permissions, timeout). |
| `workspaces.yaml` | Owner workspace presets for `workspace.launch`. |
| `voices.yaml` | Piper voice files per agent. |
| `systemd/` | Units for the always-on VM deployment. |

### Clients

- `app/src/App.tsx` — shell/routing. Nav = Home, Chats, Agents, Voice, Tools,
  Workspaces, Settings. Home is avatar-only; avatar left, chat right; slim icon
  rail above the drawer backdrop. Warm cream palette.
- `app/src/components/` — `VrmAvatar.tsx` (VRM 1.0 + three.js, WebXR opt-in),
  `ChatPanel.tsx`, `ChatsDrawer.tsx`, `IconRail.tsx`, `Presence.tsx`,
  `Sections.tsx`, `LoginScreen.tsx`.
- `mobile/lib/` — `api.dart`, `app_state.dart`, `chat_screen.dart`,
  `models.dart`, `settings_screen.dart`, `main.dart`.

---

## 4. Models, providers, and what they cost

Lane construction is `server/hera/lanes.py`; live values come from
`server/.env` (installed copy: `~/.local/share/xera/server/.env`). Check the
live values with:

```bash
grep -E '^HERA_(LLM|VOICE|WORKER|GEMINI|XENO|FORGE|SAGE|LENS|ASR)_MODEL' \
  ~/.local/share/xera/server/.env
curl -fsS http://127.0.0.1:8787/ready | python3 -m json.tool | head -40
```

| Duty | Lane | Live model | Provider | Cost |
| --- | --- | --- | --- | --- |
| Final spoken answer, feelings | `hera` (voice) | `google/gemma-4-26b-a4b-it` | NanoGPT | paid |
| Reasoning, decisions, tools, memory extraction | `hera-brain` | `gemini-3.5-flash-lite` | Gemini API | paid |
| Brain fallback after quota | `hera-brain-fallback` | `deepseek/deepseek-v4.1-flash` | NanoGPT | paid, same-day latch |
| Xeno / Forge / Sage workers | `groq` | `openai/gpt-oss-120b` (`HERA_WORKER_MODEL`) | Groq | paid |
| Intern fallbacks | `forge`, `sage`, `lens` | `particle-ai/particle-1:free`, `nvidia/nemotron-3-ultra-550b-a55b:free`, `nvidia/nemotron-3.5-super-vl:free` | OpenRouter | free tier |
| Hera delegating code work | OpenCode | `opencode-go/beam-free` → `deepseek-v4.1-flash` → `minimax-m3.1-flash` | OpenCode Go | free first |

Other local model settings:

- `HERA_LLM_MODEL=thinkingmachines/inkling-2-mini` is the legacy brain used
  **only** when no Gemini key is present. Do not treat it as the active brain.
- `HERA_ASR_MODEL=base.en` (faster-whisper, local).
- `HERA_TTS_VOICE=.../en_US-lessac-medium.onnx` (Piper, local).
- `HERA_RUNTIME=none`, `HERA_UPSTREAM_URL` unset locally → Local mode, tools run
  on this machine. **Do not switch to Shared VM mode for work tasks**: the VM
  has no Chromium, no OpenCode and no project files, so tool turns there can
  only talk.

Two-mind rule (`docs/13-two-mind-hera.md`): the brain decides, the voice speaks.
`Mode.WORK` goes to the brain lane; ordinary chat stays on the voice lane.
`detect_mode` precedence is GENTLE > WORK > NORMAL.

Cost reference (`docs/05-cost-model.md`): OpenCode `beam-free` measured $0.00
and ~12s for a real repo task; deepseek-v4.1-flash runs $0.0003–$0.001 for small
tasks. Nothing else in the stack is allowed to bill.

---

## 5. Tool catalog (28 registered)

Registered in `server/hera/tools.py::register_builtin`. `A` = requires approval.
The model sees a compact one-line catalog on **every** turn, and full schemas
only for tool-shaped requests (`orchestration.py::tool_system_block`).

```
   system.status          server brain/TTS/ASR readiness
   screen.read            local OCR of the screen
 A camera.capture         one camera frame
 A image.generate         image from prompt (network)
   web.search             DuckDuckGo search
   web.fetch              public http(s) page as text
 A workspace.launch       owner workspace preset
   avatar.set             outfit / emotion / pose
 A avatar.selfie          Hera portrait from her face reference
   code.list              list project files
   code.read              read a project file
 A code.edit              find-and-replace edit
 A code.run               allowlisted read-only diagnostic
   skill.list             owner skills
 A skill.run              run an owner skill by exact argv
   browser.tabs           list the owner's Chromium tabs
 A browser.open           open a URL in a new tab
 A browser.navigate       navigate a tab to http(s)
   browser.read           read page text
 A browser.click          click a CSS selector
 A browser.type           type into a CSS selector
 A browser.screenshot     screenshot a tab as media
   task.list              projects with state, next step, artifacts
   task.create            record a project/task
   task.update            change status/next step, attach artifact
   opencode.status        is the CLI installed, which model/agent/roots
   opencode.jobs          recent delegation jobs
 A opencode.run           start a background coding delegation
```

Approval model: reads are ungated, mutations are gated. An approval binds the
canonical arguments by SHA-256 and is consumed once (`test_tools.py`,
`test_resume.py`). Approval flow is `approval.requested` → `resolve` → `resume`.

### OpenCode delegation, in one paragraph

A WORK turn becomes `opencode.run` with the owner's text as the prompt
(`build` if the request asks for a change, `plan` otherwise). The tool validates
model/agent/directory against `config/opencode.yaml`, returns a job id
immediately, and the run happens in a worker thread. `opencode run --standalone
--format json --model … --agent … -- <prompt>` is invoked with `PWD` rewritten,
which is mandatory: without it, a shared background service resolves relative
paths from the wrong project. A blocked or timed-out model retries down
`fallback_models`; a real task failure is never retried. When the job finishes,
the result is published as a spontaneous turn in the same session and stored as
an assistant message; `task_id` appends it to that task's artifacts.

---

## 6. Run, test, verify

Backend dev:

```bash
cd server
.venv/bin/uvicorn hera.main:app --reload --port 8787
```

Frontend dev (proxies `/api` to :8787):

```bash
cd app && npm run dev        # http://localhost:5173
```

Checks (run before any commit):

```bash
cd server && .venv/bin/python -m pytest -q          # 588 tests
cd server && .venv/bin/python -m ruff check hera tests
scripts/check-docs.sh                              # 22 required files, D-IDs contiguous, links resolve, matrix = 100 rows
```

Build/install (desktop):

```bash
scripts/build-app.sh          # UI + Tauri binary (~5 min first time)
scripts/package.sh            # dist/XeRa-0.1.0-x86_64.tar.zst
tar --zstd -xf dist/XeRa-0.1.0-x86_64.tar.zst -C ~/.cache/xera-install
~/.cache/xera-install/XeRa-0.1.0-x86_64/install.sh
```

Deploy to the always-on VM:

```bash
scripts/deploy-oracle.sh      # ends with a public health check
```

Useful live endpoints: `GET /ready`, `GET /health`, `GET /api/v1/tools`,
`GET /api/v1/approvals`, `GET /api/v1/sessions/{id}/history`,
`GET /api/v1/memory/export?include_chats=true`, and
`GET /api/v1/sessions/{id}/events` (SSE).

---

## 7. Where state lives

| Path | Contents |
| --- | --- |
| `~/.local/share/xera/` | installed tree: `server/`, `config/`, `data/` |
| `~/.local/share/xera/server/.env` | live config (gitignored, never packaged) |
| `~/.local/share/xera-state/hera.db` | runtime DB: messages, facts, entities, relations, documents, audit, media, meta (`task:`, `job:`, `pending_turn:`) |
| `~/.local/share/xera-state/backups/` | local DB snapshots (e.g. before a history merge) |
| `~/.config/xera/` | secrets (Gemini key file, `xera.env`) |
| `/tmp/opencode/` | scratch logs from this session (`xera-*-app.log`, turn logs) |

Installed code is **not** symlinked. `install.sh` uses `cp -a -n`, so owner
edits survive a reinstall. After changing `server/hera/*`, copy the files into
`~/.local/share/xera/server/hera/` and restart `xera` for the live service to
pick them up (or reinstall).

Reset: `scripts/reset-memory.py` clears runtime chat/history/documents/media but
keeps facts, entities, aliases and persona files. Back up first.

---

## 8. Recent work (what the last 8 commits did)

| Commit | Meaning |
| --- | --- |
| `dd73798` | Projects are task records; a progress question forces `task.list`; up to 4 tool rounds; a job can name a task; no silent action turns. |
| `e00caa3` | `opencode.run` runs as a background job that reports back instead of holding the SSE stream. |
| `c9a03cf` | Docs for free-first OpenCode routing. |
| `99fd1c1` | WORK turns route to OpenCode; beam-free → deepseek → minimax chain. |
| `85ac500` | Tool catalog on every turn; `system.status` first on vague "do everything"; one tool-first retry. |
| `238640a` | OpenCode delegation tool (`opencode.status`/`run`). |
| `f6ccb5f` | Tool reliability: native `<|tool_call>` parsing, retry on malformed call, heartbeat, deterministic browser-open routing. |
| `939b457` | Approval-gated browser control over CDP. |

The failures that drove these: Hera kept saying "I am an AI, not a magic wand"
because the tool catalog was only injected on keyword matches; and she kept
promising work without a record, because nothing stored a project. Both are now
structural, not prompt text.

---

## 9. Honest gaps / next moves

From `docs/07-open-questions.md`, `docs/20-capability-status.md` and the last
sessions:

1. **Planning answers are still short.** "plan/roadmap/milestones" classifies as
   NORMAL and gets a ~120-word reply. Needs a long-answer lane (500–800 words).
2. **No autonomous continuation.** She starts when told, but a task with an
   active next step does not schedule its own job. Wire "continue" (or the
   scheduler) to `task.next_step` → `opencode.run`.
3. Capability matrix is 43 working / 48 partial / 3 broken / 6 missing.
4. Blocked on owner decisions: Android production signing (upload keystore),
   desktop signing, spend caps, off-box encrypted backup destination,
   full-duplex/AEC acceptance, camera face-tracking dependency approval.
5. Persona mining is unimplemented; `persona/` holds examples only.
6. External MCP client support is a draft (`/tmp/opencode/mcp.py.draft`), not
   integrated.
7. If the desktop window is closed when a background job finishes, the result is
   still saved to history but not streamed/spoken.

---

## 10. Traps that will waste your time

- **Shared VM mode kills tool turns.** Tools execute where the service runs. The
  VM has no Chromium/OpenCode/project. Keep Local mode for work.
- **`--standalone` + `PWD` is mandatory** for OpenCode, or runs write into the
  wrong project.
- **`cp -a -n`** means install never overwrites owner edits; a "fixed" file may
  be stale in the installed tree.
- **`docs/20-capability-status.md` must stay exactly 100 rows** with summary
  counts matching; `scripts/check-docs.sh` fails otherwise.
- **Decision IDs must be contiguous** D-001…D-NNN; add new ones in the open
  section, not the "closed" tail.
- Extracting large packages into `/tmp` can hit a disk quota; extract under
  `~/.cache/xera-install`.
- OpenCode does not prompt for permissions without a TTY. The XeRa approval is
  the only checkpoint — never set `allow_auto: true` casually.
- The chat model is small and roleplays. Prefer deterministic routing and
  structural fixes over longer prompt instructions.
- Separate DBs: laptop `~/.local/share/xera-state/hera.db`, VM
  `/home/ubuntu/xera/server/data/hera.db`. History does not sync itself.

---

## 11. Current session state (2026-12-11)

- Task open: `f84123eed8` — *TikTok Clip Project*, next step "research trending
  mystery sub-niches". Created by Hera, not yet advanced.
- Local DB: 143 messages / 31 sessions / 21 facts. The VM's Dec 1–2 TikTok
  conversation (31 messages) was merged in; backup at
  `~/.local/share/xera-state/backups/hera-before-history-merge.db`.
- This planning chat is OpenCode session `ses_e009ae8c2ffe1KbZZXfvDBqmSZ`
  ("ZeRa project planning documents"); export with
  `opencode session export --standalone ses_e009ae8c2ffe1KbZZXfvDBqmSZ`.
- CI green at `dd73798`; desktop reinstalled; VM healthy at
  `https://instance-20261110-1326.tail90e587.ts.net`.
