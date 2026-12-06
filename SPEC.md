# Garmin Coach — build spec for Claude Code

Personal, self-hosted, Whoop-style health stack: Garmin data → Postgres → Grafana dashboards, plus a Telegram bot for journaling and a daily AI morning brief. Runs in Docker on my laptop. Single user (me). Private data: nothing leaves the machine except calls to Garmin, Telegram and the Anthropic API.

Build it in phases. Finish and verify each phase before starting the next. Stop after each phase and tell me how to test it.

---

## Ground rules

- **Garmin access: ONLY the official Garmin Connect Personal API.** Use Garmin's official Python client `garmin-connect-personal-api-python` (repo: https://github.com/garmin/connect-personal-api-python, import name `garmin_personal_api`, Python 3.12+). Do NOT use `garminconnect`, `python-garminconnect` or `garth` (unofficial, broken by Garmin's 2026 auth changes).
- **Don't guess endpoints or field names.** Read the client's source and Garmin's Swagger docs (https://developer.garmin.com/gc-developer-program/personal/swagger-docs/) first. Before building scoring, run a probe script that fetches one recent day of every data type and prints which fields actually exist (especially HRV, Body Battery, resting HR, sleep stages, stress, activity HR zones). Report the results to me. Some Garmin-derived metrics may be missing from the Personal API.
- **Auth model:** Personal API key (file) → access token (lasts up to 24h, no refresh token) → bearer token on data calls. Get a new token per sync run. On a premature 401, re-obtain with `force_refresh=True` once. Back off and retry on 429.
- **Date-window limits per request:** steps/stress 28 days, sleep/Body Battery 31 days. Check the others in Swagger. Chunk longer ranges.
- **Secrets:** API key is a file mounted read-only into the container (path from `.env`: `GARMIN_PERSONAL_API_KEY_FILE`). Telegram token and Anthropic key in `.env`. Add `.env`, `secrets/` and `data/` to `.gitignore`. Never log secrets.
- **Config as code:** Grafana datasource and dashboards are provisioned from files in the repo (no click-ops). Dashboards as JSON under `grafana/dashboards/`.
- **Laptop reality:** the laptop is often closed. Sync must be idempotent (upserts) and catch up: on every start and every scheduled run, fetch from (last stored date − 2 days) to today.
- Keep it simple: Python 3.12, Postgres 16, Grafana OSS (latest), docker compose. No Kubernetes, no extra queues.

---

## Phase 1 — Data pipeline + Grafana

**Services (docker-compose.yml):**
1. `postgres` — Postgres 16, named volume, healthcheck.
2. `garmin-sync` — Python container. On start: backfill (default 365 days, configurable via `BACKFILL_DAYS`), then run every 15 minutes 06:00-12:00 Europe/Amsterdam and hourly otherwise. Use a simple in-process scheduler (APScheduler), not system cron.
3. `grafana` — Grafana OSS on `localhost:3000`, Postgres datasource provisioned, admin password from `.env`.

**Schema (migrations in `db/migrations/`):**
- `daily_health` (date PK): resting_hr, hrv_overnight_avg, hrv_baseline_low/high (if provided), sleep_duration_min, sleep_deep/light/rem/awake_min, sleep_score, body_battery_high/low/charged/drained, stress_avg, steps, active_kcal, raw JSONB.
- `activities` (activity_id PK): start_time, type, duration_s, distance_m, avg_hr, max_hr, kcal, training_load (if present), hr_zone_seconds JSONB, raw JSONB.
- Always keep the raw JSON so I can add columns later without refetching.
- Only create columns for fields the probe confirmed. Leave the rest in raw.

**Dashboard v1 ("Garmin — Daily"):** HRV trend with 7-day and 30-day rolling average, resting HR trend, sleep duration + stages (stacked), Body Battery high/low, stress, steps, activity table. Default range 90 days.

**Done when:** `docker compose up -d` → after backfill I can open Grafana and see a year of data.

---

## Phase 2 — Recovery & Strain scores

Create a `daily_scores` table (date PK) computed by `garmin-sync` after each sync. Put the formulas in one documented module (`scoring.py`) with weights in config so I can tune them.

- **Recovery (0–100):** based on my own baselines, not population norms.
  - HRV: z-score of last night's HRV vs my rolling 30-day mean/SD (weight 0.5).
  - Resting HR: inverted z-score vs 30-day baseline (weight 0.25).
  - Sleep: duration vs my 30-day average, plus deep+REM share (weight 0.25).
  - Map the combined z-score to 0–100 with a logistic curve. Bands: green ≥67, yellow 34–66, red ≤33.
  - Need ≥14 days of history before scoring. Otherwise NULL.
- **Strain (0–21):** logarithmic, Whoop-like, from time in HR zones across all activities that day (zone-weighted: z1=1 … z5=5). Plus a smaller contribution from non-workout steps. Calibrate so a typical hard 60-minute session lands around 14–16.
- **Load ratio:** 7-day acute / 28-day chronic strain (ACWR).
- If HR zone data isn't available, fall back to Garmin training load or duration × avg HR, and note which method was used in a `strain_method` column.

**Dashboard v2 ("Garmin — Recovery"):** today's recovery as a big gauge (colored by band), strain today, recovery vs strain over time, ACWR with 0.8–1.3 shaded as the safe zone.

---

## Phase 3 — Telegram journal bot

New service `telegram-bot` (python-telegram-bot, long polling, no webhook, so it needs no public URL).

- Only responds to my chat ID (`TELEGRAM_ALLOWED_CHAT_ID` in `.env`). Ignore everyone else.
- Any free-text message → saved to `journal_entries` (id, ts, entry_date, text, tags JSONB).
- Tag extraction via Anthropic API (model from `.env`, default `claude-haiku-4-5` or the current cheapest Haiku model). Return strict JSON, e.g. `{"alcohol_units": 4, "feeling": 2, "caffeine": null, "stress": "high", "late_meal": true, "sick": false, "notes": "..."}`. Feeling is on a 1–5 scale. Unknown fields are null.
- Entry date rule: messages before 05:00 count as the previous day.
- Bot confirms what it parsed ("Logged: 4 drinks, feeling 2/5"). `/undo` deletes the last entry.
- Grafana: show journal entries as annotations on the HRV and Recovery panels (Postgres annotation query).

---

## Phase 4 — Morning brief (AI coach)

- As soon as last night's data has arrived, the bot sends me a brief on Telegram. Maximum 6 lines: recovery score + band, HRV and RHR vs baseline, sleep, yesterday's strain, the likely cause if recovery is low (using journal tags from the last 2 days), and a concrete suggestion for today's training intensity.
- The prompt must only use data in the DB. If data is missing (watch not synced), say so plainly and don't invent anything.
- `/ask <question>` — answers questions about my data. Give the model read-only SQL access via a fixed set of query functions (tool use), not free SQL.
- Weekly (Sunday 19:00): patterns found, e.g. alcohol vs next-day HRV, with the number of days behind each claim.

---

## Deliverables

- `docker-compose.yml`, `.env.example`, `.gitignore`, `README.md` (setup, test, how to rotate the Garmin key when it expires).
- `Makefile` or simple scripts: `make up`, `make logs`, `make backfill DAYS=730`, `make probe`.
- Basic tests for `scoring.py` and the entry-date rule.
