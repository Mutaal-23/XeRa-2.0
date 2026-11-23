# Scheduler

Two ways to run the background work: in-process (default) or OS-level cron.

## In-process (default)

The server runs a scheduler in its lifespan. It:

- checks due reminders every `HERA_SCHEDULER_INTERVAL` seconds (default 60),
  rolling recurring reminders forward and broadcasting `reminder.due`;
- runs nightly extraction once a day after `HERA_NIGHTLY_HOUR` (default 3),
  broadcasting `nightly.extracted`.

The "once a day, after the hour" guard means: if the server was off at 3am, the
first tick after startup catches up, and it never runs twice in one day.

Delivery (the nudge, notification or voice line) is the frontend's job. The
frontend consumes `reminder.due` events on the timeline and/or polls
`GET /api/v1/reminders/due`.

## OS-level cron (alternative)

For owners who prefer OS scheduling instead of the in-process loop, the
standalone scripts do one pass and exit:

```cron
# check reminders every minute
* * * * *  cd /path/to/XeRa-2.0 && server/.venv/bin/python scripts/scheduler.py

# nightly extraction at 03:10
10 3 * * *  cd /path/to/XeRa-2.0 && server/.venv/bin/python scripts/nightly.py
```

If cron drives the scripts, set `HERA_SCHEDULER_INTERVAL=0` to leave the
in-process loop idle (or run without the lifespan).

## Rules

- Nightly extraction is idempotent (cursor), safe to run repeatedly.
- Recurring reminders roll forward, so they never fire twice in one interval.
- A failed tick is logged, never fatal.
