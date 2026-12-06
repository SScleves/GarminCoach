# Setup from zero

This takes about 30 minutes. You need a Garmin watch that syncs to Garmin Connect, and a computer that stays on (Linux, macOS or Windows with WSL).

```mermaid
flowchart TD
    a["1. Install Docker"] --> b["2. Garmin API key"]
    b --> c["3. Anthropic API key"]
    c --> d["4. Telegram bot token"]
    d --> e["5. Fill in .env"]
    e --> f["6. make up"]
    f --> g["7. Set your chat ID"]
    g --> h["8. Check it works"]
    h --> i["9. Optional: phone access, profile, values"]
```

## 1. Prerequisites

| Need | Check with | Notes |
| --- | --- | --- |
| Docker Engine with the Compose plugin | `docker compose version` | Version 2.20 or newer |
| `make` and `git` | `make --version` | On Ubuntu: `sudo apt install make git` |
| About 1 GB of disk | | Images, plus a few MB of data per year |

You do not need Python on the host. Everything, including the tests, runs in containers.

```bash
git clone https://github.com/SScleves/GarminCoach.git garmin-coach
cd garmin-coach
cp .env.example .env
chmod 600 .env
```

## 2. Garmin Personal API key

1. Open <https://connect.garmin.com/app/settings/personalApiToken> and sign in.
2. Create a key. Pick the longest expiry offered and note the date.
3. Garmin shows the key once. Save it in a file outside this repository that contains only the key:

```bash
mkdir -p ~/.config/garmin
nano ~/.config/garmin/personal-api-key     # paste, save
chmod 700 ~/.config/garmin
chmod 600 ~/.config/garmin/personal-api-key
```

The file is mounted read-only into the `garmin-sync` container. The key never goes into `.env` or git.

## 3. Anthropic API key

1. Open <https://console.anthropic.com> and sign in or create an account. This is separate from a Claude chat subscription, although some plans include API credit; the Billing page shows your balance.
2. If the balance is zero, buy the minimum amount of credits. Leave auto-reload off. Typical use of this project costs well under one dollar a month.
3. Go to **API Keys**, choose **Create key**, and when asked where the code runs choose **Somewhere else** (you need an actual key). Name it `garmin-coach`.
4. Copy the key (it starts with `sk-ant-`). It is shown once.

## 4. Telegram bot

1. In Telegram, open a chat with **@BotFather** (blue check mark) and send `/newbot`.
2. Give a display name, then a username ending in `bot`.
3. BotFather replies with a token like `1234567890:AAH...`. Copy it.
4. Open your new bot from BotFather's link and press **Start**. You will need this chat in step 7.

Using <https://web.telegram.org> on the computer makes copying the token easier.

## 5. Fill in `.env`

Open `.env` in an editor. Every setting:

| Setting | What to put |
| --- | --- |
| `GARMIN_PERSONAL_API_KEY_FILE` | Full path of the key file from step 2 |
| `POSTGRES_USER`, `POSTGRES_DB` | Leave as `garmin` |
| `POSTGRES_PASSWORD` | Any long random string, e.g. the output of `openssl rand -hex 24` |
| `GRAFANA_PORT` | Port for Grafana on this machine. Default 3001 |
| `GRAFANA_MESHNET_IP` | Leave empty for now (step 9) |
| `GRAFANA_ADMIN_USER`, `GRAFANA_ADMIN_PASSWORD` | Your Grafana login |
| `BACKFILL_DAYS` | How much history to fetch on first start. Default 365 |
| `TZ` | Your timezone, e.g. `Europe/Amsterdam`. Used for "today", the 05:00 rule and all schedules |
| `TELEGRAM_BOT_TOKEN` | The token from step 4 |
| `TELEGRAM_ALLOWED_CHAT_ID` | Leave empty for now (step 7) |
| `ANTHROPIC_API_KEY` | The key from step 3 |
| `ANTHROPIC_MODEL_TAGS` | Model for journal tagging. Default `claude-haiku-5-5` |
| `ANTHROPIC_MODEL_COACH` | Model for the brief, `/ask`, weekly review, coaching replies and photos. Default `claude-sonnet-5-5` |
| `CHECKIN_TIME` | When the morning check-in is sent. Default `08:30` |
| `GARMIN_KEY_EXPIRES` | The expiry date from step 2 as `YYYY-MM-DD`. The bot warns you 14, 7, 3 and 1 days before |

Write values without quotes and without spaces around `=`.

## 6. Start

```bash
make up
make logs
```

The first start builds two images, creates the database, applies the migrations and backfills `BACKFILL_DAYS` of history. Wait for these two lines, then press Ctrl+C:

```
Sync done: {'daily': ..., 'hrv': ..., 'sleep': ..., 'activities': ...}
Scheduler started: every 15 min 06-12, hourly otherwise (Europe/Amsterdam)
```

## 7. Lock the bot to your chat

With `TELEGRAM_ALLOWED_CHAT_ID` empty the bot answers nobody. It only logs the chat ID of whoever writes to it.

1. Send your bot any message.
2. Read the ID from the log:

```bash
docker compose logs telegram-bot | grep "Setup mode"
```

3. Put that number in `.env` as `TELEGRAM_ALLOWED_CHAT_ID`, then run `docker compose up -d telegram-bot`.

From now on the bot ignores every other chat.

## 8. Check that it works

| Check | Expected |
| --- | --- |
| `make test` | `25 passed` for the sync, `26 passed` for the bot |
| <http://localhost:3001> | Login page; the "Garmin — Daily" dashboard is the home page and shows your history |
| Send the bot "2 coffees, feeling 4/5" | "Logged for ...: caffeine (2 cups) · feeling 4/5" |
| `/checkin` | A message with Yes/No buttons |
| `/brief` | Up to 6 lines with today's numbers |
| `make sync` twice, then `make psql` and `SELECT count(*) FROM daily_health;` | The count does not change between runs |

## 9. Optional

**Grafana on your phone.** Grafana listens on localhost only. To reach it from your phone without exposing it to the internet, use a private mesh network (Nord Meshnet, Tailscale, WireGuard). Put this machine's mesh address in `GRAFANA_MESHNET_IP` and run `docker compose up -d grafana`. Grafana is then also at `http://<that address>:<GRAFANA_PORT>` from your own mesh devices. If the mesh interface is not up when Docker starts, Grafana fails to start; run `make up` again.

**Profile.** One message with background the coach should take into account:

```
/profile 38, train BJJ three times a week and play golf. Goal: sleep 7.5 hours and lose 4 kg. Bad left knee.
```

**Values.** `data/values.yaml` lists what matters to you and small activities under each. When you write that you feel flat, the coach offers two of those activities. Create the file with a few values and 20-minute activities; the format is free text and an example is in [bot.md](bot.md#coaching-replies).

**Keep the machine awake.** On a laptop, disable suspend on lid close, or the sync and the bot stop while it sleeps. All containers restart automatically after a reboot.

**More history.** `make backfill DAYS=730`.
