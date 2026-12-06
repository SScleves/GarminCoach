# Garmin Coach

A private, self-hosted health coach built on a Garmin watch. It copies your Garmin data into a database on your own machine, computes a daily recovery and strain score from your own baselines, shows everything in Grafana, and talks to you through a Telegram bot that keeps a journal, sends a morning brief and answers questions about your data.

It is for one person and runs with Docker Compose on a laptop or home server.

## What it does

| You get | How |
| --- | --- |
| A year of Garmin history in your own Postgres database | `garmin-sync` pulls from Garmin's official Personal API every 15 minutes in the morning and hourly after that |
| Recovery (0–100), strain (0–21) and a load ratio per day | Computed from your own 30-day baselines, not population norms |
| Dashboards for daily metrics, recovery, golf rounds and driving-range progress | Grafana, provisioned from files in this repo |
| A journal you write in Telegram | Free text is turned into tags; a morning check-in asks yes/no questions with buttons |
| A morning brief, a weekly review and `/ask` | The coach words facts taken from the database; it cannot invent numbers or write SQL |
| Short coaching replies, meal estimates and golf rounds | Optional extras in the same bot |

## How it fits together

```mermaid
flowchart LR
    watch["Garmin watch"] --> phone["Garmin Connect app"]
    phone --> garmin["Garmin Connect<br/>Personal API"]

    subgraph machine["Your machine (Docker Compose)"]
        sync["garmin-sync<br/>Python, APScheduler"]
        db[("postgres<br/>Postgres 16")]
        bot["telegram-bot<br/>python-telegram-bot"]
        grafana["grafana<br/>Grafana OSS"]
        sync -->|"upserts + scores"| db
        bot <-->|"journal, queries"| db
        grafana -->|"SQL"| db
    end

    garmin -->|"HTTPS, API key"| sync
    bot <-->|"long polling"| telegram["Telegram"]
    bot -->|"message text,<br/>facts for the brief"| anthropic["Anthropic API"]
    telegram <--> you["You, on your phone"]
    you -->|"browser"| grafana
```

Three outside services are contacted and nothing else: Garmin (to read your data), Telegram (to deliver messages) and Anthropic (to tag journal text and word the coach's replies). [docs/privacy.md](docs/privacy.md) lists exactly what each one receives.

## Technology

| Part | Technology | Why |
| --- | --- | --- |
| Garmin access | [garmin-connect-personal-api-python](https://github.com/garmin/connect-personal-api-python) 1.1.0 | Garmin's official client. No password login, no scraping |
| Database | PostgreSQL 16 | One relational store for health data, journal and scores; raw JSON kept in JSONB |
| Sync service | Python 3.12, psycopg 3, APScheduler | Small scheduled job, idempotent upserts |
| Bot | Python 3.12, python-telegram-bot 22 (long polling) | Needs no public URL or open port |
| Language model | Anthropic API: Claude Haiku 5.5 for tagging, Claude Sonnet 5.5 for the coach | Structured outputs for tags, tool use for `/ask` |
| Dashboards | Grafana OSS, provisioned from JSON | No click-ops; dashboards live in git |
| Packaging | Docker Compose, one `.env` file | One command to start everything |
| Tests | pytest, run inside the containers | No Python needed on the host |

## Quick start

The full walk-through, including how to get each key, is in [docs/setup.md](docs/setup.md). In short:

```bash
git clone https://github.com/SScleves/GarminCoach.git garmin-coach
cd garmin-coach
cp .env.example .env        # then fill it in, see docs/setup.md
make up                     # build and start the four containers
make logs                   # wait for "Sync done" and "Scheduler started"
```

Then open <http://localhost:3001> and send your bot a message.

On my own setup this runs on a NAS; the addresses I use at home and outside are kept in my private notes (repo `media-stack`, file `nas/README.md`).

## Daily use

**Telegram**

| Send | What happens |
| --- | --- |
| Any text, e.g. "4 beers and a late dinner, feeling 2/5" | Saved, tagged and confirmed |
| `/checkin` | Yes/no buttons about yesterday (also sent every morning) |
| `/today`, `/undo`, `/track` | See today's entries, delete the last one, change the check-in questions |
| `/brief`, `/weekly`, `/ask <question>`, `/patterns` | The coach |
| `/review`, `/profile <text>` | Evening questions; background about your goals |
| `/golf 92, par 72, 34 putts, 6/14 fairways` | Store a golf round |
| `/range driver: hand speed 62, backswing 10:30, tempo 3.1` | Store driving-range swing averages per club |
| A photo | Rough calorie estimate for a meal (caption "golf" for a scorecard) |

**Terminal**

| Command | What it does |
| --- | --- |
| `make up` / `make down` | Start (and rebuild) or stop everything |
| `make logs` / `make bot-logs` | Follow the sync log or the bot log |
| `make sync` | Run one catch-up sync now |
| `make backfill DAYS=730` | Fetch a longer history |
| `make score` | Recompute all scores after changing a weight |
| `make probe` | Print which fields Garmin returns for your account |
| `make test` | Run all tests |
| `make backup` | Dump the database to `data/backup-YYYY-MM-DD.sql.gz` |
| `make psql` | Open a SQL prompt |

## Documentation

| Document | Contents |
| --- | --- |
| [docs/setup.md](docs/setup.md) | Installation from zero: prerequisites, the three keys, `.env`, first start, phone access |
| [docs/architecture.md](docs/architecture.md) | Containers, data flows and sequence diagrams, design decisions |
| [docs/data-model.md](docs/data-model.md) | Every table and view, with an entity diagram |
| [docs/scoring.md](docs/scoring.md) | Recovery, strain and load ratio formulas, and how to tune them |
| [docs/bot.md](docs/bot.md) | Journal, tagging vocabulary, check-in, coach, coaching replies, meals, golf |
| [docs/dashboards.md](docs/dashboards.md) | The four dashboards, panel by panel |
| [docs/operations.md](docs/operations.md) | Backups, key rotation, updating, troubleshooting |
| [docs/privacy.md](docs/privacy.md) | What is stored where and what leaves the machine |
| [SPEC.md](SPEC.md) | The original build specification |

## Repository layout

```
docker-compose.yml        the four services
.env.example              every setting, with comments
Makefile                  the commands in the table above
db/migrations/            SQL, applied in filename order when garmin-sync starts
sync/garmin_sync/         api.py (auth, retry, chunking), sync.py, transform.py,
                          scoring.py, db.py, probe.py, main.py
sync/tests/
bot/coach_bot/            main.py (Telegram handlers, scheduled jobs), tagger.py,
                          vocabulary.py, dates.py, store.py, coach.py, queries.py,
                          golf.py, range.py, meals.py
bot/tests/
grafana/provisioning/     datasource and dashboard provider
grafana/dashboards/       garmin-daily.json, garmin-recovery.json, garmin-golf.json,
                          garmin-range.json
docs/                     the documents listed above
data/                     probe output, backups, values.yaml (gitignored)
```

## Limits worth knowing

- **Not medical advice.** The scores are home-made formulas and the coach is a habit coach. See [docs/scoring.md](docs/scoring.md) for what the numbers do and do not mean.
- **The machine must be on.** Nothing runs while it sleeps. Syncs catch up on wake, and Telegram holds your messages for about a day.
- **Recovery needs the watch at night.** Garmin delivers HRV and sleep together, so a night without the watch has no recovery score.
- **Garmin's official API has no golf scorecards, range sessions or per-activity training load.** Golf rounds are typed in; strain is computed from heart-rate zones.
- **The Garmin key expires** on the date you chose when creating it. [docs/operations.md](docs/operations.md) explains the rotation.
