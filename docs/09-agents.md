# Agents

XeRa is the project. It is one companion with a small family of agents.

| Agent | Relation | Role | Privacy scope |
| --- | --- | --- | --- |
| **Hera** | main agent | chief of staff / companion | full |
| **Xeno** | younger brother | technical specialist | task |
| **Forge** | intern | coding | scratch |
| **Sage** | intern | reasoning | scratch |
| **Lens** | intern | vision | scratch |

The authority is encoded in `config/agents.yaml` and enforced by the adapter,
not by hope.

## Why the family exists

Hera is the relationship and the final voice. She stays short and personal.

Xeno is the part that reads a stack trace for twenty minutes without getting
bored. Separating him from Hera means:

- Hera's prompt stays short and personal,
- Xeno's context can be technical and large,
- a Xeno failure does not corrupt Hera's memory,
- you can talk to Hera while Xeno works.

The interns are short-lived workers. They do one task and end.

## Privacy scope is per role

- Hera may read the personal journal.
- Xeno sees a task-scoped slice.
- Interns see scratch context only, and expire at task end.

A sensitive job routed to a scratch-scoped agent is a bug, not a choice.

## Authority is directional

- Hera may direct Xeno and spawn interns.
- Xeno cannot command anyone; he may appeal to Hera.
- Interns cannot persist, spawn, or direct.

## Provider lanes (current)

Every agent has its own model, on its own lane. Each model handles a different
duty. Lanes live in `server/hera/lanes.py`; the mapping lives in
`config/agents.yaml`.

| Agent | Lane | Model | Duty |
| --- | --- | --- | --- |
| Hera (voice) | Infermatic | `TheDrummer/Cydonia-24B-v4.3` | feelings, tone, the reply you read and hear |
| Hera (brain) | OpenCode Go | `deepseek-v4.1-flash` | reasoning, decisions, task work, memory extraction |
| Xeno | Groq | `openai/gpt-oss-120b` | long technical work, stack traces, deep coding |
| Forge | OpenRouter | `particle-ai/particle-1:free` | fast coding and fixes |
| Sage | OpenRouter | `nvidia/nemotron-3-ultra-550b-a55b:free` | reasoning and analysis |
| Lens | OpenRouter | `nvidia/nemotron-3.5-super-vl:free` | image reading and description |

Notes:

- Hera is two minds: the brain reasons (`hera-brain`), the voice renders
  (`hera`). The brain never speaks; the voice never decides facts. See
  `docs/13-two-mind-hera.md`.
- OpenRouter free tier uses one account-wide key for all three interns.
- Sage is a reasoning model; its lane sends `reasoning: {enabled: false}` so it
  answers instead of spending the whole token cap thinking.
- Hera's brain lane carries an `x-opencode-session` header and reasoning effort
  low by default, high for complex topics.
- The roster is still primarily a persona and authority distinction; the lanes
  make each duty cheap and concurrency-safe rather than rate-limited by one
  provider.
