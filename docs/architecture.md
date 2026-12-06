# Architecture

## Containers

Docker Compose project `garmin-coach`, four services. Only Grafana publishes a port, and only on localhost (plus an optional private mesh address).

```mermaid
flowchart TB
    subgraph compose["docker compose: garmin-coach"]
        direction TB
        pg[("postgres<br/>image postgres:16<br/>volume pgdata")]
        sync["garmin-sync<br/>built from sync/Dockerfile<br/>runs migrations, sync, scoring"]
        bot["telegram-bot<br/>built from bot/Dockerfile<br/>journal, coach, scheduled messages"]
        gf["grafana<br/>image grafana/grafana-oss<br/>port 127.0.0.1:3001"]
    end
    key["Garmin key file<br/>(outside the repo, read-only mount)"] -.-> sync
    env[".env"] -.-> sync
    env -.-> bot
    env -.-> gf
    prov["grafana/provisioning<br/>grafana/dashboards<br/>(read-only mounts)"] -.-> gf
    data["data/<br/>(probe output, values.yaml)"] -.-> sync
    data -.-> bot
    sync --> pg
    bot --> pg
    gf --> pg
```

| Service | Starts after | Restart policy | Talks to the internet |
| --- | --- | --- | --- |
| `postgres` | | `unless-stopped` | No |
| `garmin-sync` | postgres healthy | `unless-stopped` | Garmin only |
| `telegram-bot` | postgres healthy, garmin-sync started | `unless-stopped` | Telegram and Anthropic only |
| `grafana` | postgres healthy | `unless-stopped` | No (analytics and update checks are disabled) |

`garmin-sync` owns the schema: it applies the SQL files in `db/migrations/` in filename order at every start and records them in `schema_migrations`. `telegram-bot` waits until the journal tables exist before it starts polling.

## Flow 1: Garmin sync and scoring

```mermaid
sequenceDiagram
    participant S as garmin-sync
    participant G as Garmin Personal API
    participant D as Postgres
    Note over S: on start, every 15 min 06:00-12:00, hourly otherwise
    S->>D: take advisory lock, read last stored date
    S->>G: API key -> access token (valid up to 24 h)
    loop daily summaries, HRV, sleep, activities
        S->>G: GET one date window (28-90 days)
        G-->>S: JSON
        S->>D: upsert columns + raw JSON
    end
    S->>D: read all days and activities
    Note over S: scoring.py: recovery, strain, load ratio
    S->>D: rewrite daily_scores, set last_sync_at
```

Details that matter:

- **Range.** With an empty database the range is today minus `BACKFILL_DAYS`. Afterwards every run fetches from (last stored date − 2 days) to today, so days missed while the machine was off are picked up and late-arriving data for recent days is corrected.
- **Idempotent.** Every write is an upsert keyed on the date or the activity ID. Running the sync twice changes nothing.
- **Window limits.** Garmin caps the date range per request (28 days for HRV and activities, 31 for sleep, 90 used for daily summaries). `api.chunks()` splits longer ranges.
- **Errors.** One forced token refresh on HTTP 401; exponential backoff from 5 s to 5 min on 429, 5xx and network errors, up to 6 attempts. A failed run never stops the scheduler.
- **Sleepy laptops.** Scheduler jobs use `coalesce` with no misfire limit: a job missed during sleep runs once on wake.
- **Partial upserts.** Daily summaries, HRV and sleep come from three endpoints and each updates only its own columns of the same `daily_health` row. The three raw payloads are merged into one JSONB column.
- **Scores are derived data.** `daily_scores` is rebuilt completely after each sync, so changing a formula rewrites history consistently.

## Flow 2: a journal message

```mermaid
sequenceDiagram
    participant U as You (Telegram)
    participant B as telegram-bot
    participant A as Anthropic API
    participant D as Postgres
    U->>B: "4 beers and a late dinner, feeling 2/5"
    Note over B: ignored unless the chat ID matches
    B->>A: message text + local clock time (Haiku, JSON schema)
    A-->>B: behaviours, feeling, applies_to, skill
    Note over B: names mapped onto the fixed vocabulary<br/>entry date: before 05:00 = previous day
    B->>D: insert journal_entries (text + tags)
    B-->>U: "Logged for Tue 1 Dec: alcohol (4 drinks), late meal · feeling 2/5"
    opt skill is not "none"
        B->>A: method + values + recent exchange (Sonnet)
        A-->>B: reply of at most 4 lines
        B-->>U: coaching reply
    end
```

If the Anthropic call fails, the text is still saved with empty tags and a job retries the tagging every 5 minutes.

Check-in buttons take a different path: a tap goes from Telegram to the bot to the database and is never sent to the model.

## Flow 3: the morning brief

```mermaid
sequenceDiagram
    participant B as telegram-bot
    participant D as Postgres
    participant A as Anthropic API
    participant U as You (Telegram)
    Note over B: every 5 minutes: is it past 07:00,<br/>is last night's data in,<br/>and was no brief sent today?
    B->>D: last 14 days of health, scores and journal (read-only)
    Note over B: brief_facts(): today's numbers, yesterday's strain,<br/>journal of the last 2 days, list of what is missing
    B->>A: facts as JSON + rules (Sonnet)
    A-->>B: at most 6 lines
    B-->>U: brief
    Note over B: API down -> plain_brief() sends the same facts unworded
```

The model is given a closed set of facts and a `missing` list; the prompt forbids estimating anything outside it. The weekly review works the same way with a larger fact set.

## Flow 4: `/ask`

```mermaid
sequenceDiagram
    participant U as You (Telegram)
    participant B as telegram-bot
    participant A as Anthropic API
    participant D as Postgres
    U->>B: /ask how do I sleep after alcohol?
    B->>A: question + 8 tool definitions
    loop until the model answers (max 8 rounds)
        A-->>B: tool call, e.g. behavior_effect(alcohol, sleep_hours)
        B->>D: fixed SQL on a read-only connection
        D-->>B: rows
        B->>A: tool result
    end
    A-->>B: answer with day counts
    B-->>U: answer
```

The model chooses which function to call and with which arguments. It never writes SQL, and the connection is opened with `default_transaction_read_only=on`.

## Scheduled jobs

| Job | Service | When | Catch-up after sleep |
| --- | --- | --- | --- |
| Sync + scoring | garmin-sync | Start, every 15 min 06:00-12:00, hourly otherwise | Runs once on wake |
| Morning brief | telegram-bot | First 5-minute tick after last night's data arrives (nudge 09:30, without the night at 13:30) | Until 14:00, then skipped |
| Morning check-in | telegram-bot | First tick after `CHECKIN_TIME` | Until 14:00, then skipped |
| Weekly review | telegram-bot | Sunday from 19:00 | Monday before 12:00 |
| Key-expiry and stale-sync warning | telegram-bot | Once a day after 09:00 | Next tick |
| Retry untagged entries | telegram-bot | Every 5 minutes | Next tick |

The bot's jobs are driven by one repeating 5-minute tick that compares the clock with "already done today" markers in the `sync_state` table. Fixed-time alarms would be lost while a laptop sleeps.

## Design decisions

| Decision | Reason |
| --- | --- |
| Official Garmin Personal API only | The unofficial libraries log in with your password and break when Garmin changes its login. The cost is no golf scorecards and no training load |
| Postgres, not a time-series database | Daily rows, a journal and joins between them are relational; volume is a few hundred rows a year |
| Raw JSON kept next to typed columns | New columns can be filled from stored data without refetching |
| Scores computed in Python, not SQL | One documented, unit-tested module with tunable weights |
| Long polling, not webhooks | No public URL, no open port, works behind any router |
| The model words facts; code supplies them | Keeps invented numbers out of the brief |
| Fixed query functions for `/ask` | The model cannot read or change anything outside what the functions expose |
| Buttons for the daily check-in | "Not mentioned" is not "no"; pattern statistics need explicit no-days |
| Fixed tag vocabulary with synonyms | "beer" and "wine" must add up as one behaviour over months |
| Two models | A cheap one for every message, a stronger one where judgement matters |
| Config as code for Grafana | Dashboards are reviewable, versioned and reproducible |
