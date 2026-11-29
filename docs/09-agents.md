# Agents

XeRa is the project. It is one companion with a small family of agents.

| Agent | Relation | Role | Privacy scope |
| --- | --- | --- | --- |
| **Hera** | main agent | companion and final voice | full |
| **Xeno** | younger brother | technical specialist | task |
| **Forge** | intern | coding | scratch |
| **Sage** | intern | reasoning | scratch |
| **Lens** | intern | vision | scratch |

The roster is data, not decoration: it lives in `config/agents.yaml` and the
adapter enforces its scopes. Lanes are built in `server/hera/lanes.py`.

## Why the family exists

Hera is the relationship and the final voice. She stays warm and personal.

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

Recall is scoped by agent in `memory.py`, so Xeno cannot read Hera's journal.
A sensitive job routed to a scratch-scoped agent is a bug, not a choice.

## Authority is directional

- Hera may direct Xeno and spawn interns.
- Xeno cannot command anyone; he may appeal to Hera.
- Interns cannot persist, spawn or direct.

## Provider lanes (current)

| Agent | Lane | Provider | Default model | Duty |
| --- | --- | --- | --- | --- |
| Hera (voice) | `hera` | NanoGPT | `gemma-4-12b-it-starry-ocean` | feelings, tone, the reply you read and hear |
| Hera (brain) | `hera-brain` | Gemini | `gemini-3.5-flash-lite` | reasoning, decisions, task work, memory extraction |
| Hera (fallback) | `hera-brain-fallback` | NanoGPT | `deepseek/deepseek-v4.1-flash` | after Gemini quota/rate exhaustion, latched for the local day |
| Xeno | `xeno` | Groq | `openai/gpt-oss-120b` | long technical work, stack traces, deep coding |
| Forge | `forge` | Groq | `openai/gpt-oss-120b` | fast coding and fixes |
| Sage | `sage` | Groq | `openai/gpt-oss-120b` | reasoning and analysis |
| Lens | `lens` | Groq | `openai/gpt-oss-120b` | image reading and description |

Notes:

- Hera is two minds: the brain reasons, the voice renders. The brain never
  speaks; the voice never decides facts. See `docs/13-two-mind-hera.md`.
- Every worker can fall back to Gemini when Groq is unavailable.
- Groq/OpenRouter configs remain supported for explicit setups; they are not
  the default.
- `HERA_LLM_*` can override the brain independently of the voice key.
- `GET /health` and `GET /api/v1/agents` report the models actually in use.
  `server/scripts/verify_lanes.py` sends one tiny live prompt per configured
  lane and prints pass/fail without printing a key.

The roster is primarily a persona and authority distinction. Separate lanes
also make each duty cheap and concurrency-safe instead of rate-limited by one
provider.
