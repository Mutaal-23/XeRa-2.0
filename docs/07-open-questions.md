# Open questions

Owner decisions. Each blocks a specific phase.

## Blocking Phase 0

1. **Target hardware.** Which machine is the build and test target: this laptop,
   the Oracle ARM VM, or both? CPU, RAM, GPU and audio devices need to be
   recorded.
2. **Hermes access.** Is the runtime run locally, or is it inspected first from
   source only?

## Blocking Phase 1

3. **Intelligence API.** Which provider and plan? Only the intelligence API may
   be paid.
4. **Secret storage.** OS keychain, a local vault, or an `.env` file with
   restricted permissions for early development?

## Blocking Phase 2

5. **Voice languages.** English only at launch, or English plus Urdu code-
   switching? Accuracy must be measured, not assumed.
6. **Microphone and speaker setup.** Which devices are used for the latency and
   echo measurements?

## Blocking Phase 3

7. **Avatar model.** Which Live2D model, and is its licence clear for personal
   and, later, distributed use?
8. **Persona Engine separation.** If its renderer cannot be driven externally,
   approve the Cubism Web SDK fallback.

## Blocking Phase 4+

9. **Desktop shell.** Tauri overlay, or PWA plus a thin always-on-top window?
10. **Android.** PWA first, or a native wrapper from the start?
11. **Memory ownership.** Runtime-native memory as the source of truth, or a
    Hera-owned store that the runtime reads through the adapter? One owner only.

## Waiting on the owner

- Owner-written persona examples for the style test (at least ten exchanges).
- A device in the loop for every client change.
- Licence review for any avatar asset before distribution.
