# Operations

## Day to day

| Task | Command |
| --- | --- |
| See that everything is running | `docker compose ps` (four services, all "Up") |
| Follow the sync | `make logs` |
| Follow the bot | `make bot-logs` |
| Sync now | `make sync` |
| Stop / start | `make down` / `make up` |

All containers have the restart policy `unless-stopped`: they come back after a reboot, and stay down only if you stopped them yourself.

## Backups

Your data is in the Docker volume `garmin-coach_pgdata`. Health data can be refetched from Garmin; the journal, meals and golf rounds cannot.

```bash
make backup          # writes data/backup-YYYY-MM-DD.sql.gz
```

`data/` is gitignored, so copy the file somewhere else (another disk, a NAS). To restore into an empty database:

```bash
make down
docker volume rm garmin-coach_pgdata
docker compose up -d postgres
gunzip -c data/backup-2026-12-02.sql.gz | docker compose exec -T postgres sh -c 'psql -U $POSTGRES_USER $POSTGRES_DB'
make up
```

Also keep a copy of `.env` and of the Garmin key file somewhere safe. Neither is in git.

## Rotating the Garmin key

The key expires on the date you chose when creating it. The bot warns you beforehand if `GARMIN_KEY_EXPIRES` is set, and after 30 hours without a successful sync in any case. In the sync log an expired key shows as repeated `HTTP 401` or `403` on the token request.

1. Create a new key at <https://connect.garmin.com/app/settings/personalApiToken>.
2. Replace the contents of the key file (the path in `GARMIN_PERSONAL_API_KEY_FILE`) and keep `chmod 600`.
3. Update `GARMIN_KEY_EXPIRES` in `.env`.
4. `docker compose up -d garmin-sync telegram-bot`

The next sync catches up on the days that were missed.

## Rotating the other secrets

| Secret | Where to replace it | Then |
| --- | --- | --- |
| Anthropic key | Create a new key in the Anthropic Console, set `ANTHROPIC_API_KEY`, delete the old key | `docker compose up -d telegram-bot` |
| Telegram token | `/revoke` in @BotFather, set `TELEGRAM_BOT_TOKEN` | `docker compose up -d telegram-bot` |
| Grafana password | Set `GRAFANA_ADMIN_PASSWORD`. Grafana only reads it on first start, so also run `docker compose exec grafana grafana cli admin reset-admin-password <new>` | |
| Postgres password | Changing it needs `ALTER USER` in `make psql` as well as `.env`; simplest is backup, recreate the volume, restore | |

## Updating

```bash
git pull
make up        # rebuilds the images and applies new migrations
make test
```

To change the code yourself: edit, `make up`, `make test`. A schema change goes in a new file `db/migrations/005_<name>.sql`; files that have been applied are never run again, so do not edit old ones on a database that already has them.

## Changing behaviour without code

| Want | Change |
| --- | --- |
| Different check-in time | `CHECKIN_TIME` in `.env` |
| Different check-in questions | `/track add`, `/track remove` in Telegram |
| Fewer or more days before a pattern is reported | `MIN_PATTERN_DAYS` in `.env` |
| A cheaper or stronger model | `ANTHROPIC_MODEL_TAGS`, `ANTHROPIC_MODEL_COACH` in `.env` |
| More history | `make backfill DAYS=730` |
| Other score weights | `ScoringConfig` in `sync/garmin_sync/scoring.py`, then `make up` and `make score` |
| A new journal behaviour | A line in `bot/coach_bot/vocabulary.py`, then `make up` |

After editing `.env`, run `make up`.

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| The bot does not answer at all | `TELEGRAM_ALLOWED_CHAT_ID` is empty or wrong | `make bot-logs`; in setup mode it logs your chat ID. See [setup.md](setup.md#7-lock-the-bot-to-your-chat) |
| "Saved ... I could not tag it right now" | Anthropic unreachable or out of credit | Check the balance in the Anthropic Console. Entries are retagged automatically every 5 minutes |
| No morning brief | The machine was off between 07:00 and 14:00 | `/brief` sends it on demand; `make logs` shows whether the sync ran |
| Brief arrives late, or says there is no overnight data | The brief waits for last night's data. At 09:30 the bot asks you to open the Garmin Connect app; at 13:30 it sends the brief without the night | Open the Garmin Connect app; the brief follows within 15 minutes |
| Recovery gauge is empty | Same, or fewer than 14 nights of history in 90 days | See [scoring.md](scoring.md#recovery-0100) |
| Sync log shows 401 or 403 | Garmin key expired or mistyped | Rotate the key (above). The key file must contain only the key |
| Sync log shows 429 | Garmin rate limit | Nothing; it backs off and retries |
| Grafana does not start after a reboot | `GRAFANA_MESHNET_IP` is set and the mesh network was not up yet | `make up` once the network is connected |
| Grafana port already in use | Another program on that port | Change `GRAFANA_PORT` in `.env`, `make up` |
| A dashboard panel says "No data" | No rows in the selected time range | Widen the range at the top right |
| Wrong day on entries or charts | `TZ` does not match where you live | Set `TZ` in `.env`, `make up` |
| `make test` fails after an edit | The change broke a documented behaviour | The test name says which one |

To see exactly which fields Garmin returns for your account, run `make probe`. It prints the field names per endpoint and writes the raw JSON to `data/probe/`.
