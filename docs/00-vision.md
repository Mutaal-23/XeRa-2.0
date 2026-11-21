# Vision

Hera is a persistent personal companion, not a chatbot with an avatar.

Four things define her:

1. She remembers a life, not a session.
2. She sounds like herself, in her own voice.
3. She answers fast enough to feel present.
4. Nothing sensitive leaves the hardware the owner controls, except what is
   deliberately sent.

Everything else is machinery serving those four sentences.

## Product priorities

1. A polished, responsive companion experience, not an agent dashboard.
2. Natural voice turn-taking: continuous capture, immediate interruption.
3. A persistent animated avatar with expressions and synchronised speech.
4. A capable assistant runtime: tools, tasks, automation, skills.
5. Owner-held memory and identity with export, backup and deletion.
6. Desktop first, then Android and other clients.
7. Privacy, permissions, reliability, recoverability.
8. A replaceable paid intelligence API.

## Non-goals for the first release

- Training or hosting a foundation model.
- Writing a new agent framework.
- Running two full agent runtimes at once.
- Full duplex overlapping speech at launch.
- Every client platform at once.
- Autonomous self-modification without review and approval.

## The bar

Four measured tests, not a feature count.

| # | Test | Pass |
| --- | --- | --- |
| 1 | Style: owner-written examples, blind-scored | >= 12 / 15 |
| 2 | Latency: end of speech to first text / first audio | < 2 s / < 1.5 s |
| 3 | Memory: a fact from days ago, unprompted | 1 clean hit |
| 4 | Reliability: ten consecutive turns | zero errors |

Targets are set as goals; the pass thresholds for voice are re-baselined after
the first measurement on real hardware. A number that was not measured is not a
promise.

## Design principles

- Privacy is code, not prose.
- The client never owns behaviour.
- Measure from the client, not from inside the suspected component.
- A ceiling is not a target.
- Facts are retired, not edited.
- Aliases are merged at read time.
- The model is the last suspect, not the first.
- Replace the layer, not the system.
- Queue model calls; parallelise deterministic tools.
- A silent failure is a bug.
