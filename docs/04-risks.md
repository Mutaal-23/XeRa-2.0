# Risks

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Provider quota or outage | Turn degrades or stalls | Daily fallback latch, `turn.ended.degraded`, `/health` lane report |
| Provider price change | Cost rule violated silently | Prices recorded in D-033/D-038/D-039; re-measure before switching |
| No token-level cost accounting | Spend surprises | Provider consoles are the source of truth; ledger records lane/model/latency |
| No authentication | Anyone on the LAN/tailnet can use her | Bind localhost by default; Tailscale Serve only; never expose port 8787 publicly |
| Backup lives on the same disk | Host loss loses memory | Daily timer, integrity check, `restore-db.sh`; off-box copy still open |
| Restore script never drilled on the VM | Backup exists but restore fails | Documented drill in `docs/18-operations.md`; run it next |
| Reinstall deletes conversations | Total memory loss | State lives in `xera-state`; installer migrates DB, images and avatar reference |
| Deploy overwrites VM memory | Total memory loss | Deploy excludes `data/`, `.env`, `*.key`, `*.db`; seeds only when absent; backs up before reuse |
| Unpinned dependency drift | Build or runtime breaks later | `server/constraints.txt`, `scripts/lock-deps.sh`, CI installs with `-c` |
| Free image provider fails | Selfie delay or no image | AI Horde fallback, bounded timeout, no prompt in logs |
| Local model lacks an ARM wheel | Voice/recall silently off on the VM | Deploy reports unsupported extras; `/health` shows ASR and voice state |
| Echo triggers false interruption | She cuts herself off | Live mode stays half-duplex/muted while speaking (D-057) |
| WebKitGTK audio crash | Desktop window dies | `gst-plugins-good` and `gst-libav` are documented runtime requirements (D-042) |
| Prompt injection from pages/docs | Unwanted tool action | Web content marked untrusted; side-effect tools need approval |
| Memory duplication between clients | Conflicting facts | Server is authoritative; clients restore its session, never own memory |
| VRM/Live2D licence | Cannot distribute | Personal use only until terms are checked; no third-party assets committed |
| Android release unsigned | Cannot update a release build | Debug-only today; production signing is an open owner action |
| SQLite single writer under load | Busy errors | One service process, WAL mode, short transactions; measure before changing |
| Owner-only blockers (keys, devices, licence) | Work stalls | Listed in `docs/07-open-questions.md` |

## Standing rule

When something is slow or broken, measure each stage from the client. The model
is the last suspect, not the first.
