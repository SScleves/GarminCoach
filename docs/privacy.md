# Privacy and security

## What is stored where

| Data | Location | In git |
| --- | --- | --- |
| Health data, scores, journal, meals, golf, chat log, profile | Docker volume `garmin-coach_pgdata` on your machine | No |
| Garmin API key | A file outside the repository, mounted read-only into `garmin-sync` | No |
| Telegram token, Anthropic key, database and Grafana passwords, your chat ID | `.env` | No (`.gitignore`) |
| Probe output, backups, `values.yaml` | `data/` | No (`.gitignore`) |
| Code, dashboards, documentation | The repository | Yes |

Nothing in the repository identifies you or contains your data.

## What leaves the machine

```mermaid
flowchart LR
    subgraph local["Stays on your machine"]
        db[("Postgres:<br/>all health and journal data")]
        gf["Grafana"]
    end
    sync["garmin-sync"] -->|"API key, date ranges"| garmin["Garmin"]
    garmin -->|"your health data"| sync
    bot["telegram-bot"] <-->|"every message you send<br/>and every reply"| tg["Telegram"]
    bot -->|"see table below"| an["Anthropic"]
    sync --> db
    bot <--> db
    gf --> db
```

| Service | Receives | Does not receive |
| --- | --- | --- |
| Garmin | Your API key and the date ranges requested | Anything from the journal or the scores |
| Telegram | Every message you send the bot and every reply, including briefs and photos. Bot chats are not end-to-end encrypted | The database |
| Anthropic | See the next table | Your name, your chat ID, any key or password |

What each feature sends to Anthropic:

| Feature | Sent |
| --- | --- |
| Journal tagging | The text of that one message and the local clock time |
| Check-in buttons | Nothing |
| Morning brief | Today's and yesterday's numbers, the journal of the last 2 days (tags and the first 200 characters of each note), your profile |
| Weekly review | Weekly averages, activity list, behaviour statistics, your profile |
| `/ask` | Your question, and whatever the query functions return for it (health rows, journal rows) |
| Coaching reply | The message, your profile, your values file, today's recovery band, the last 45 minutes of the exchange |
| Meal or scorecard photo | The photo and its caption |
| `/golf` text | The text |

If you would rather not send a topic to a model at all, log it with the check-in buttons: add it with `/track add <name>` and answer by tapping.

## Access control

- **Bot.** Only the chat in `TELEGRAM_ALLOWED_CHAT_ID` is answered. Messages from any other chat are dropped without a reply. Anyone who finds the bot's username can write to it, but nothing happens.
- **Grafana.** Listens on localhost, and optionally on one private mesh address. It is not reachable from the internet or the local network unless you change the port binding.
- **Postgres.** Publishes no port; only the other containers can reach it.
- **`/ask`.** The model can only call fixed functions on a read-only connection.

## Secrets

- The Garmin key is a file with mode 600, mounted read-only.
- `.env` should be mode 600.
- Logs never contain keys. The HTTP client's request logging is turned down in the bot because Telegram URLs contain the bot token.
- If a key leaks, rotate it: [operations.md](operations.md#rotating-the-other-secrets).

## What this is not

The recovery and strain scores are home-made formulas, the calorie numbers are estimates from a photo, and the coach is a habit coach working from scripted methods. None of it is medical advice, diagnosis or treatment. For symptoms, medication or a low mood that lasts, see a doctor.
