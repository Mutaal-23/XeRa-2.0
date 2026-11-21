# Risks

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Runtime cannot cancel a stream cleanly | Stale speech plays after interruption | Phase 1 cancellation test is a hard gate |
| Runtime tool permissions are advisory | Model acts without approval | Verify enforcement in code; wrap with the adapter if needed |
| Persona Engine cannot be separated | Avatar drags a whole voice/LLM stack in | Fallback to a small Cubism Web SDK renderer |
| Live2D / Cubism licensing | Cannot distribute | Check SDK and model terms before Phase 3 work |
| Persona Engine needs an NVIDIA GPU | Renderer unavailable on target hardware | Test early; fallback renderer |
| Voice latency not reached on target hardware | Companion feels slow | Baseline first, then optimise one stage at a time |
| Echo triggers false interruptions | She keeps cutting herself off | WebRTC AEC plus a confirmation window before barge-in |
| ASR accuracy on code-switched Urdu/English | Voice unusable for real speech | Measure early; fall back to English or a larger model |
| Mixed hardware and OS support | Desktop build works on one machine only | Tauri packaging gated after audio and avatar tests |
| Adapter grows into a second runtime | Duplicate state and policy | Hard ownership boundary; review each addition |
| Free dependency disappears or paywalls | Core feature breaks | Replaceable contracts; every provider has a fake |
| Memory duplication between runtime and Hera DB | Conflicting facts | One owner per data class, documented in the schema |
| Prompt injection from pages, docs or mail | Unwanted tool action | Untrusted data is labelled; approval required for side effects |
| Backup exists but restore is broken | Total loss | Restore is tested every release |
| Latency measured under load or with a toy prompt | Wrong optimisation target | Measure realistic turns from the client |
| Owner-only blockers (network, device, licence) | Phase stalls | Raised in `docs/07-open-questions.md` on day one |

## Standing rule

When something is slow or broken, measure each stage from the client. The model
is the last suspect, not the first.
