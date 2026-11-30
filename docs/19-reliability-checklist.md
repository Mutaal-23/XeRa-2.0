# Reliability checklist

Every audit finding, the fix, and the check that proves it. Run the whole set
with:

```bash
scripts/check-docs.sh
scripts/ops-selftest.sh
cd server && .venv/bin/pytest -q
cd app && npm run build
```

## Findings to checks

| # | Finding | Fix | Check | State |
| --- | --- | --- | --- | --- |
| 1 | Deploy could copy `.env`, keys and VM state | `--exclude '.env'`, `*.key`, `data/`, `*.db`, `backups`, `images`; seeds only when absent | `ops-selftest.sh` deploy invariants; `server/tests/test_db_maintenance.py` | pass |
| 2 | Deploy ignored the configured destination | `XERA_DEST` and `XERA_REMOTE` drive every remote path; renders systemd units with the real path | `ops-selftest.sh`; live deploy to `/home/ubuntu/xera` | pass |
| 3 | Deploy installed unpinned packages | `server/constraints.txt` + `pip install -e . -c`; `scripts/lock-deps.sh` regenerates | `ops-selftest.sh` dependency check; CI `-c` install | pass |
| 4 | Deploy assumed remote tools existed | Preflight reports required (fatal) and optional (warning) tools; voice extras report unsupported instead of failing | live deploy capability report; `/health` | pass; VM honestly lacks host recorder/screen tools |
| 5 | Deploy could overwrite VM memory | State excluded, seed via `prepare_database`, backup before reuse | `test_db_maintenance.py::test_prepare_preserves_vm_database_and_backs_it_up` | pass |
| 6 | Reinstall lost generated media | `install.sh` migrates DB, `images/` and `avatar/` into `xera-state` with no-clobber | `ops-selftest.sh` installer migration | pass |
| 7 | Installed `.env` kept the owner's absolute voice paths | Installer rewrites `HERA_TTS_VOICE`, `HERA_XENO_TTS_VOICE`, `HERA_GEMINI_KEY_FILE` | `ops-selftest.sh` `.env` rewrite | pass |
| 8 | Clean checkout built Tauri before the sidecar existed | `package.sh` creates the venv, builds UI, assembles the sidecar, then runs Tauri | `ops-selftest.sh`; full package build and reinstall | pass |
| 9 | No scheduled backup or retention | `scripts/backup-db.sh`, `xera-backup.service`/`.timer`, deploy enables the timer | `ops-selftest.sh` retention (keep=2) | pass |
| 10 | Restore was undocumented and untested | `scripts/restore-db.sh` verifies, snapshots current DB, refuses while live; drill documented | `ops-selftest.sh` restore round-trip | pass (script), VM drill pending |
| 11 | Voice/embedding deps were undeclared | `pyproject.toml` `voice` extra: `piper-tts`, `fastembed`, `numpy`, `faster-whisper`; constraints pin them | `ops-selftest.sh` dependency check | pass |
| 12 | No CI | `.github/workflows/ci.yml`: backend, web, Flutter, cargo, gitleaks, docs/ops | `ops-selftest.sh` CI job check | configured, not yet run |
| 13 | Docs described retired providers and phases | README, architecture, roadmap, agents, avatar, API, cost, sources, open questions rewritten | `scripts/check-docs.sh` retired-provider scan and link check | pass |
| 14 | D-021..D-023 were missing | Restored from git history with superseded/closed notes | `check-docs.sh` contiguous decision IDs | pass |
| 15 | Rotation, signing, acceptance and cost limits undocumented | `docs/18-operations.md`, `docs/05-cost-model.md`, `docs/03-roadmap.md` | `check-docs.sh` required file list | pass |
| 16 | Backend suite had approval/resume/status failures | Tests now approve the exact bound arguments; status follows the actual host | full `pytest -q` | pass |
| 17 | Provider fallback ignored cancellation | Cancellation is checked before primary/fallback and after provider failures | `test_fallback.py` | pass |
| 18 | Approval could be replayed or reused for different arguments | Tool+canonical arguments are checked; approval is atomically consumed before execution | `test_resume.py::test_approval_is_bound_to_arguments_and_consumed_once` | pass |
| 19 | Resumed turns could not be cancelled | Resume registers the original turn id and cleans up on disconnect/failure | `test_resume.py::test_resumed_turn_is_registered_for_cancellation` | pass |
| 20 | Turn failures left clients generating | Error is followed by terminal `turn.ended`; client reducer clears activity | `test_turns.py::test_turn_stream_emits_terminal_error_and_end` | pass |
| 21 | Current user text appeared twice in model context | History is captured before the new user row is persisted | `test_turns.py::test_current_user_message_is_not_duplicated_in_model_history` | pass |
| 22 | Explicit selfies could be answered verbally | Recognized phrases force `avatar.selfie` through normal approval/media flow | `test_turns.py::test_explicit_selfie_forces_voice_tool_route_even_when_brain_requested` | pass |
| 23 | No admission or request-size limits | Per-session sliding window, concurrency slots and bounded turn text | `test_limits.py`; `test_turns.py::test_turn_rate_limit_returns_429` | pass |
| 24 | Health/readiness and system status made static claims | Actual lanes, voice file, ASR, recorder and avatar paths are inspected | `test_health.py`; `test_tools.py` | pass |
| 25 | Slow SSE subscribers could block producers; reconnects lost events | Bounded replay with `Last-Event-ID`; full queues drop oldest events | `test_events.py` | pass |
| 26 | Session close emitted duplicate terminal events; reopen replayed stale end | One terminal event; reopening a closed session clears old in-memory replay | `test_events.py::test_close_emits_one_terminal_event_and_reopen_clears_old_replay` | pass |
| 27 | Scheduler failure stopped reminders/embeddings | Nightly, reminder, embedding and compaction tasks fail independently; blocking work uses threads | `test_scheduler.py` | pass |
| 28 | Brain prompts omitted available tool definitions | Tool context is included for Hera/Xeno, not only workers | `test_orchestration.py` | pass |
| 29 | Nightly extraction could leak scratch notes or overwrite stronger facts | Scratch rows excluded; malformed output does not advance cursor; confidence guard | `test_nightly.py`; `test_memory.py` | pass |
| 30 | Audit/fact writes could race | Hash-chain append and fact replacement use immediate transactions | `test_memory.py` concurrency tests | pass |
| 31 | Old databases missed FTS rows | Idempotent schema migration and one-shot journal/document FTS backfill | `test_memory.py` migration tests | pass |
| 32 | Document writes were partial and PDF extraction unbounded | Atomic document+chunks; capped PDF collector; truncation reported | `test_documents.py` | pass |
| 33 | Document follow-ups lacked identity/title | Retrieval context includes document id, title, filename and chunk | `test_documents.py::test_document_context_is_labelled_untrusted` | pass |
| 34 | Owner could not export/delete/compact memory | Audited export, fact/message/chat deletion and protected journal compaction | `test_inspect.py`; `test_memory.py` | pass |
| 35 | Journal retention was manual only | Nightly scheduler applies bounded 30-day compaction after extraction | `test_scheduler.py::test_compact_journal_applies_configured_retention` | pass |
| 36 | Desktop chat switch kept stale timeline/history | Timeline resets by session; server transcript replaces cache while preserving live entries | web build; installed desktop browser smoke | pass |
| 37 | Desktop Stop did not cover resumed approvals | Resume uses the same abort/cancel path and registers server turn id | `test_resume.py`; web build | pass |
| 38 | Pending approval appeared in the wrong desktop chat | Approval API includes session/agent; recovery filters by session | `test_inspect.py::test_approvals_list_and_resolve` | pass |
| 39 | Android denied approvals could resume | Deny and approve are separate; deny never opens the resume stream | Flutter analyze/test | pass |
| 40 | Android session/history restore was local-authoritative | Server last session is checked first; cached transcript is offline fallback | Flutter analyze/test; live pending | pass (build), live pending |
| 41 | Android approvals vanished after restart and lacked expiry | Pending approvals are restored by session; expired approvals cannot authorize resume | `mobile/test/widget_test.dart` | pass |
| 42 | Voice races/background audio and mic leaks | Preview tokens, mute/unmount cleanup, AEC/noise/AGC and lifecycle stop | Flutter analyze/test | pass |
| 43 | Floating avatar could target the wrong chat or kill backend on close | URL/title bind session+agent; only main-window destruction stops backend | `cargo check --locked` | pass |
| 44 | VRM setup failure could crash rendering | Renderer construction falls back to portrait; failed state resets on model change | web build | pass |
| 45 | Offline clients lost drafts/transcripts and had no retry | Bounded local cache, per-chat drafts and retry bars on web/Android | web build; Flutter test | pass |
| 46 | Clean-checkout packaging used the wrong pip path | Package installs through `server/.venv`; regression assertion added | `ops-selftest.sh` | pass |
| 47 | Installer left migrated state readable by others | State directory is `0700`; database is `0600` | `ops-selftest.sh` | pass |
| 48 | Avatar readiness checked the wrong package root | Health resolves source, VM and installed sidecar layouts | `test_health.py` | pass |
| 49 | CI did not lint backend | Backend job runs Ruff before pytest | `.github/workflows/ci.yml`; local Ruff | pass |
| 50 | Shared Groq worker setting replaced Lens's vision model | Lens has an independent vision lane; only Xeno/Forge/Sage share Groq | `test_lanes.py`; live synthetic-image request | pass |
| 51 | VM deploy flattened `app/dist` and public UI returned 404 | UI is copied to the server's real `app/dist` path; regression assertion added | live `/` and VRM requests | pass |
| 52 | API relied only on network perimeter | Optional `HERA_API_TOKEN`, signed HttpOnly cookie, bearer auth and login throttling | `test_auth.py`, `test_limits.py`; live cookie/bearer/web-login smoke | pass (code); owner token enablement pending |
| 53 | Desktop and Android kept separate conversation databases | Optional same-origin Shared VM proxy for sessions/turns/events/memory/media/approvals | `test_upstream.py`; installed desktop proxied the real VM, replayed SSE and loaded shared history | pass (code); host-tool bridge remains open |
| 54 | Voice doubled/echoed across tabs, avatar WebViews and playback tails | One playback owner per client/engine, silent avatar views, pre-synthesis mute, unique temp files and replay dedupe | `app/tests/*`; `mobile/test/speech_ownership_test.dart`; backend speech tests | pass (code); physical acoustic acceptance pending |
| 55 | First voice/audio start waited for warmup and a full sentence | Immediate Piper warmup, early first-clause synthesis and a faster measured NanoGPT voice model | `test_speech.py`; `app/tests/speech-text.test.ts`; live VM/browser smoke | pass; 1.591s text TTFT and exactly-once synthesis observed |
| 56 | Document retrieval was lexical only | Hybrid FTS5 + local vector retrieval with agent scope and safe fallback | `test_document_embeddings.py` | pass |
| 57 | Memory had no relationship graph | Local transactional graph memory with confidence, provenance, owner APIs and bounded lexical recall | `test_relations.py` | pass |

## Validation snapshot

The integrated tree passes backend pytest and Ruff, web production build,
Flutter tests (`flutter analyze --no-fatal-infos` reports only existing framework
deprecation/style infos), `cargo check --locked`, documentation checks and the
ops self-test. Live VM deploy, public UI/VRM, vision, chat, selfie approval,
image history, backup/restore, desktop reinstall and Android install/launch were
also exercised; details and measurements are in `docs/18-operations.md`.

## Remaining owner-only actions

1. Set provider spend caps and choose an off-box encrypted backup destination.
2. Generate and store the Android upload keystore; wire release signing.
3. Measure phone first-token latency and ASR accuracy with an owner speech sample.
4. Run gitleaks on the full history once and rotate anything it finds.
