# Persona and memory

This closes the two gaps the architecture plan left open: where personality
lives, and who owns memory. Both are Hera-owned. Hermes supplies the loop, not
the identity.

## 1. Persona is a subsystem, not a file

The old project learned that persona written as prose is read as "gist" and
becomes a stock character. The fix is a pipeline, not a better YAML.

```
examples (owner-written) → rules (mined, source-quoted) → behaviour
                              → fidelity ruler (blind score) → release
```

| Part | What it is | Rule |
| --- | --- | --- |
| `identity` | who she is, stable | never rebuilt mid-conversation |
| `directives` | hard constraints | two sentences, blunt, no refusal-washing |
| `examples` | owner-written exchanges | the actual voice |
| `rules` | `trigger → meaning → behaviour`, each with a source quote | no quote, no rule |
| `mood` | volatile emotional state | outside the cached prompt |
| `release` | a versioned persona | reviewed, tested, rollback-able |

### The fidelity ruler

The test that decides whether a rule is worth keeping:

1. Hold back real examples the model never sees.
2. Make her reproduce them.
3. Score word overlap, n-gram likelihood, sentence-length distribution, emotion.
4. Delete any rule that does not move the score.

A persona is only as good as this score. The four-bar sets it at `>= 12 / 15`
blind.

### The example set

Format, method and capture prompts live in `../persona/`. The short version:

- real exchanges, not ideal ones,
- cover greeting, recall, correction, pushback, refusal, yes/no, idle,
  emotional, unknown, apology, technical,
- split into a working set and a hold-out set the model never sees,
- no clock and no mood inside examples.

## 2. Memory has one owner: Hera

Hermes brings its own memory, but running two stores means two sources of truth
and conflicting facts. The rule:

```
Hera SQLite  →  source of truth (facts, aliases, journal, audit, approvals)
Hermes       →  reads and writes through the adapter
```

The adapter presents Hera's memory to the runtime through a `MemoryStore`
contract, so the runtime never owns its own copy of personal facts. Export,
backup and deletion live in the Hera store, not inside a framework-specific
format.

### Schema (SQLite + FTS5)

```
entities(id, kind, name, created_at)
aliases(alias, entity_id)                 -- merged at read time
facts(id, entity_id, attribute, value,
      valid_from, valid_to, source, confidence)   -- retired, never edited
journal(id, agent_id, entry, created_at)
events(at, kind, summary, people, weight)
outbound(at, lane, model, question_sha, answer_chars, ok, seconds)
approvals(id, action, payload, status, expires_at)
relations(id, source_entity_id, target_entity_id, relation_type,
          attributes, confidence, origin, agent_id, valid_from, valid_to)
audit(id, ts, actor, action, subject, prev_hash, hash)   -- hash-chained
```

### Write paths

| path | when | what |
| --- | --- | --- |
| explicit | "remember that …" | fact with source and confidence |
| turn | every exchange | journal row |
| nightly | off-peak, behind a cursor | extracted facts and events |
| correction | "that's wrong" | old fact retired, new one written |

Explicit requests are handled deterministically before inference: common facts
are written immediately, conflicting values are retired, and credential-like
content is rejected. Keyword and semantic recall return owner-local dates and
are scoped to the speaking agent. A new Hera chat receives a compact dated
summary of earlier sessions; reopening a chat restores its full transcript.

### Reset runtime memory

To return Hera to a fresh runtime state without touching persona training:

```bash
./scripts/reset-memory.py --delete-images
```

The command backs up SQLite first, then clears chats, journal, facts, documents,
media records, reminders, approvals and audit rows. Persona/example YAML files
stay intact. Backups live under `server/data/reset-backups/`.

### Honesty rules

- Never claim a memory she does not have.
- Never invent a date to sound specific.
- Show what was recalled this turn.
- The owner can correct or delete anything.
- Every learned item carries a source.

A companion that invents shared history is worse than one that forgets.

## 3. Why not a hosted database

See the decision log. The short form: personal memory on a third-party server
violates the privacy rule and the cost rule at once. SQLite is ACID, has FTS5,
and is the correct size for one user. Postgres is considered only if semantic
search or multi-device sync is measured as a real need.
