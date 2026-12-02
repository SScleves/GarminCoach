# Data model

Everything lives in one Postgres database. Migrations are in `db/migrations/` and are applied in filename order when `garmin-sync` starts.

```mermaid
erDiagram
    daily_health ||--o| daily_scores : "same date"
    daily_health ||--o{ activities : "local date of start_time"
    daily_health ||--o{ journal_entries : "entry_date"
    journal_entries ||--o{ journal_behaviors : "view: one row per day and behaviour"
    journal_tracked }o--|| journal_behaviors : "names asked each morning"
    daily_health ||--o{ meals : "entry_date"
    daily_health ||--o{ golf_rounds : "played_on"

    daily_health {
        date date PK
        int resting_hr
        int hrv_overnight_avg
        int sleep_duration_min
        int steps
        jsonb raw
    }
    daily_scores {
        date date PK
        int recovery
        text recovery_band
        float strain
        float acwr
    }
    activities {
        bigint activity_id PK
        timestamptz start_time
        text type
        jsonb hr_zone_seconds
        jsonb raw
    }
    journal_entries {
        bigserial id PK
        date entry_date
        text source
        text text
        jsonb tags
    }
    journal_behaviors {
        date entry_date
        text behavior
        bool present
        numeric amount
    }
    journal_tracked {
        text behavior PK
    }
    meals {
        bigserial id PK
        date entry_date
        int kcal
    }
    golf_rounds {
        bigserial id PK
        date played_on
        int score
    }
```

The relations are by date, not foreign keys: a journal entry or a golf round may exist for a day on which the watch recorded nothing.

## Tables written by `garmin-sync`

### `daily_health` (one row per calendar day)

| Column | Source field | Notes |
| --- | --- | --- |
| `date` | `calendarDate` | Primary key |
| `resting_hr` | daily summary `heartRate.restingValue` | Negative values (Garmin's "no measurement") become NULL |
| `stress_avg` | `stress.avgLevel` | Same |
| `body_battery_high`, `_low`, `_charged`, `_drained` | `bodyBattery.maxValue`, `minValue`, `chargedValue`, `drainedValue` | |
| `steps`, `active_kcal` | `movement.steps.value`, `calories.burnedActive` | |
| `hrv_overnight_avg`, `hrv_weekly_avg` | HRV `lastNightAvg`, `weeklyAvg` | Milliseconds |
| `hrv_baseline_low`, `hrv_baseline_high`, `hrv_status` | `baseline.balancedLow`, `balancedUpper`, `status` | Garmin's own "balanced" range |
| `sleep_duration_min`, `sleep_deep_min`, `sleep_light_min`, `sleep_rem_min`, `sleep_awake_min` | sleep `sleepTimeSeconds`, `deepSleepSeconds`, ... | The date is the morning you woke up |
| `sleep_score` | `sleepScores.overall.value` | |
| `raw` | | `{"daily_summary": {...}, "hrv": {...}, "sleep": {...}}` exactly as returned |

Endpoints: `/usersummary-service/v2/dailysummaries`, `/hrv-service/hrv/daily/{from}/{to}`, `/sleep-service/sleep/dailySleepSummariesByDate`.

### `activities` (one row per recorded activity)

`activity_id` (primary key), `start_time` (UTC), `name`, `type`, `duration_s`, `distance_m`, `avg_hr`, `max_hr`, `kcal`, `hr_zone_seconds` (`{"z1": seconds, ..., "z5": seconds}` from `hrTimeInZone_1..5`), `raw`.

Endpoint: `/activitylist-service/activities/search/activities`. Per-activity training load is not in the Personal API.

### `daily_scores` (rebuilt after every sync)

| Column | Meaning |
| --- | --- |
| `recovery`, `recovery_band` | 0–100 and green / yellow / red. NULL without enough data |
| `recovery_method` | Which inputs were used, e.g. `hrv+rhr+sleep` |
| `baseline_days` | 30, or 90 when the last 30 days had fewer than 14 readings |
| `z_hrv`, `z_rhr`, `z_sleep` | Each input in standard deviations from your baseline. `z_rhr` is inverted so positive is good |
| `hrv_baseline`, `rhr_baseline`, `sleep_baseline_min` | The baseline means, used for "usual" values in the brief |
| `strain`, `strain_load`, `strain_method` | 0–21, the load before the log curve, and `hr_zones` / `avg_hr` / `mixed` / `steps_only` |
| `acwr` | 7-day mean strain divided by 28-day mean strain |

Formulas: [scoring.md](scoring.md).

### `sync_state` (key/value)

| Key | Written by | Meaning |
| --- | --- | --- |
| `backfilled_days`, `last_sync_at` | garmin-sync | Largest backfill done; time of the last successful sync |
| `brief_sent_for`, `checkin_prompted_for`, `weekly_sent_for`, `health_checked_for` | telegram-bot | "Already done" markers for the scheduled jobs |
| `profile` | telegram-bot | The text set with `/profile` |
| `low_mood_notice` | telegram-bot | ISO week in which the huisarts line was last added |

`schema_migrations` records which migration files have been applied.

## Tables written by `telegram-bot`

### `journal_entries`

| Column | Meaning |
| --- | --- |
| `ts` | When the message was sent |
| `entry_date` | The day the entry is about. Before 05:00 local time it is the previous day; "yesterday" in the text moves it one more day back |
| `source` | `text` (typed, tagged by the model) or `checkin` (buttons; one row per day, updated on each tap) |
| `text` | The message as typed |
| `tags` | See below. NULL means not tagged yet |

```json
{
  "behaviors": {
    "alcohol":   {"present": true,  "amount": 4, "unit": "drinks"},
    "late_meal": {"present": true,  "amount": null, "unit": null},
    "caffeine":  {"present": false, "amount": null, "unit": null}
  },
  "feeling": 2,
  "notes": null
}
```

### `journal_behaviors` (view)

One row per day and behaviour: `entry_date`, `behavior`, `present`, `amount`, `unit`, `source`. When a day has several entries for the same behaviour, one that carries an amount wins ("4 beers" over a yes tap); otherwise the latest. Use this view for dashboards and analysis.

### `journal_tracked`

The behaviours asked by the morning check-in, in order. Changed with `/track add` and `/track remove`.

### `chat_log`

What the bot sent and what triggered it: `ts`, `role` (`user` / `bot`), `kind` (`journal`, `brief`, `weekly`, `ask`, `skill:<name>`, `meal`, `golf`), `text`. The coaching replies read the last 45 minutes of it for context.

### `meals`

`entry_date`, `source` (`photo` / `text`), `description`, `kcal`, `kcal_low`, `kcal_high`, `protein_g`, `carbs_g`, `fat_g`. Every number is a model estimate.

### `golf_rounds`

| Column | Meaning |
| --- | --- |
| `played_on`, `course`, `holes` (9 or 18) | |
| `score`, `par` | Total strokes; the only required number is `score` |
| `putts`, `fairways_hit`, `fairways_possible`, `greens_in_reg`, `penalties`, `three_putts` | Round totals, NULL when not given |
| `up_and_downs`, `up_and_down_tries` | Par or better on holes where the green was missed, out of greens missed |
| `course_rating`, `slope` | From the scorecard |
| `hole_scores`, `hole_pars`, `hole_putts` | JSON arrays when every hole was given |
| `differential` | `(113 / slope) × (score − course rating)` |
| `index_estimate` | Handicap index estimate after this round |
| `notes`, `source_text` | |

### `range_entries`

One row per club per driving-range session: `session_date`, `club`, `shots`, `hand_speed`, `hand_speed_unit`, `backswing_clock` (10:30 stored as 10.5), `wrist_top_deg`, `wrist_impact_deg`, `plane_backswing_deg`, `plane_downswing_deg`, `plane_transition_deg`, `tempo_ratio`, `backswing_s`, `downswing_s`, `notes`, `source_text`. Rows saved from the same message share a `batch` number, which is what `/range delete` removes.

### `golf_benchmarks`

Six rows of typical numbers per handicap level (0, 5, 10, 15, 20, 25) from Shot Scope's "Strokes Gained" ebook, used by the golf dashboard.

## Useful queries

```sql
-- Last 10 days at a glance
SELECT h.date, s.recovery, s.recovery_band, s.strain, h.hrv_overnight_avg, h.resting_hr,
       round(h.sleep_duration_min / 60.0, 1) AS sleep_h
FROM daily_health h LEFT JOIN daily_scores s USING (date)
ORDER BY h.date DESC LIMIT 10;

-- Next-day recovery after alcohol: yes-days against no-days
SELECT b.present, count(*) AS days, round(avg(s.recovery)) AS next_day_recovery
FROM journal_behaviors b JOIN daily_scores s ON s.date = b.entry_date + 1
WHERE b.behavior = 'alcohol' AND s.recovery IS NOT NULL
GROUP BY b.present;

-- A field that has no column yet, read from the stored raw JSON
SELECT date, raw->'sleep'->>'avgSleepStress' FROM daily_health ORDER BY date DESC LIMIT 5;
```
