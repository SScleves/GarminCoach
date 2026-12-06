# The Telegram bot

One service, `telegram-bot`, does the journal, the coach, meals and golf. It answers one chat only (`TELEGRAM_ALLOWED_CHAT_ID`) and ignores everyone else without replying.

## All commands

| Command | What it does |
| --- | --- |
| *(any text)* | Journal entry: saved, tagged, confirmed. A question, or a message with nothing to log, gets an answer instead |
| `/checkin` | Yes/no buttons for the tracked behaviours, about yesterday. `/checkin today` asks about today |
| `/track` | Show the tracked behaviours. `/track add sauna`, `/track remove pet_in_bed` |
| `/today` | Everything logged for today |
| `/undo` | Delete the last journal entry |
| `/brief` | The morning brief, now |
| `/ask <question>` | A question about your own data |
| `/weekly` | The weekly review, now |
| `/patterns` | Yes-days and no-days logged per behaviour |
| `/review` | Three evening questions |
| `/profile` | Show your profile. `/profile <text>` replaces it |
| `/golf <round>` | Store a golf round. `/golf delete` removes the last one |
| `/range <numbers per club>` | Store driving-range swing averages. `/range delete` removes the last entry |
| *(a photo)* | Meal estimate. With the caption "golf": a scorecard. A range-session screenshot is recognised with or without the caption "range" |
| `/meal <description>` | Meal estimate from text. `/meal delete` removes the last one |
| `/help` | The command list |

## Journal

### Free text

Write as you would to a friend, in English, Spanish or Dutch. One model call (`ANTHROPIC_MODEL_TAGS`, structured output) returns:

| Field | Meaning |
| --- | --- |
| `behaviors` | A list of name, present (true/false), and an amount with unit when a number was given |
| `feeling` | 1–5, only when you say how you feel |
| `applies_to` | `yesterday` only when the message says so |
| `notes` | One sentence for anything not covered by a tag |
| `skill` | Whether the coach should say more than "logged" (see below) |

Rules given to the model: record only what the message states; use `present: false` only when you explicitly deny something ("no coffee today"); do not tag workouts, because the watch records those.

### Vocabulary

Tags only add up over months if the same thing always gets the same name. `bot/coach_bot/vocabulary.py` holds about 60 behaviour names with synonyms, loosely following the WHOOP Journal categories:

| Group | Names |
| --- | --- |
| Substances | alcohol, caffeine, late_caffeine, nicotine, marijuana, sleep_medication, anti_anxiety_medication, painkiller, medication_other |
| Food and drink | late_meal, heavy_meal, added_sugar, takeout, fasting, low_hydration, good_hydration |
| Mind | stress, work_stress, anxiety, low_mood, irritability, low_motivation, brain_fog, therapy, meditation, social_time, socially_drained |
| Body | sick, headache, pain, injury, fatigue, high_libido, low_libido, sexual_activity, masturbation |
| Day | worked_late, remote_work, commute, travel, day_off, outdoor_time, morning_sunlight |
| Recovery | sauna, cold_exposure, massage, stretching, nap |
| Sleep | pet_in_bed, shared_bed, not_own_bed, screen_in_bed, read_in_bed, poor_sleep, good_sleep, late_bedtime, bad_dream, woke_at_night, noise_at_night |
| Supplements | magnesium, creatine, supplement_other |

The model is shown this list. Whatever it returns is then mapped by `vocabulary.canonical()`: "beer", "wine" and "drinks" become `alcohol`. Something not on the list is kept under its own snake_case name. To add a behaviour, add a line to the file and run `make up`.

### Which day an entry belongs to

| Situation | Entry date |
| --- | --- |
| Sent at 05:00 or later | That day |
| Sent before 05:00 | The previous day ("4 beers" at 01:30 on Saturday is about Friday) |
| The message says "yesterday" | One day earlier than the rule above gives |
| A message that mixes yesterday and today | All of it goes to yesterday. Send two messages instead |

The rule is in `bot/coach_bot/dates.py`, with tests in `bot/tests/test_journal.py`.

A behaviour logged for day D is compared with the recovery of day D + 1, the morning after.

### Morning check-in

If you never mention alcohol, the bot cannot tell "none" from "forgot to say". The check-in closes that gap: at `CHECKIN_TIME` it sends one message with a Yes and a No button for each tracked behaviour, dated yesterday. Each tap is saved at once and can be changed by tapping the other button. Taps are written straight to the database and are never sent to the model.

It starts with eight behaviours: alcohol, late meal, caffeine after 14:00, stress at work, anxiety, low mood, sex, pet in the bed. Change them with `/track`.

## Coach

### Morning brief

Sent once a day as soon as last night's data has arrived (from 07:00). If it has not arrived by 09:30 the bot asks you to open the Garmin Connect app; at 13:30 it sends the brief without the night. At most 6 lines:

1. Recovery score and band
2. HRV and resting HR against your usual values
3. Sleep
4. Yesterday's strain
5. The likely cause when recovery is red or yellow, taken only from your journal of the last 2 days or from the numbers
6. A suggestion for today's training intensity

`coach.brief_facts()` builds the facts in Python, including a `missing` list ("no overnight data for last night"). The model words them and is told never to estimate a value. If the API is unreachable, `coach.plain_brief()` sends the same facts as plain lines. A further fact is added when resting HR has been 5 or more beats above your usual for 3 days in a row.

### `/ask`

The model answers with the help of eight fixed functions in `bot/coach_bot/queries.py`:

| Function | Returns |
| --- | --- |
| `get_days(start, end)` | Health numbers and scores per day |
| `get_activities(start, end)` | Recorded workouts |
| `get_journal(start, end)` | Per day: behaviours logged yes, logged no, feeling, notes |
| `get_meals(start, end)` | Meal estimates |
| `get_golf_rounds(start, end)` | Rounds with that morning's recovery and sleep |
| `get_range_sessions(start, end)` | Driving-range swing averages per club |
| `list_behaviors()` | Every behaviour with its yes-day and no-day counts |
| `behavior_effect(behavior, metric, lag_days)` | Average of a metric on days after a behaviour was logged yes against logged no, with day counts and a `reliable` flag |

Ranges are capped at 400 days. The connection is read-only. The model is told to state the day counts behind every comparison and to say so when there are too few.

### Weekly review

Sunday at 19:00. It compares this week's averages with the previous 4 weeks, each with the number of days behind it, and lists behaviour patterns. A behaviour is only considered once it has `MIN_PATTERN_DAYS` (default 5) yes-days and the same number of no-days with data for the metric. Until then the review says which behaviours are closest. `/patterns` shows the counts at any time.

A difference between two averages is not proof of cause, and the review is told to say "on those days", not "because".

### Warnings

Once a day after 09:00 the bot warns when the Garmin key is 14, 7, 3 or 1 days from the date in `GARMIN_KEY_EXPIRES`, and when no sync has succeeded for 30 hours.

## Coaching replies

The tagging call also sets a `skill` field. Almost every message gets `none` and only the "Logged" line. Four methods have a fixed script (`SKILLS` in `bot/coach_bot/coach.py`):

| Skill | Triggered by | The reply |
| --- | --- | --- |
| `activate` (behavioural activation) | Feeling low, flat or unmotivated right now | Offers two small activities from your values file and asks you to pick one and a time. Gentle options when today's recovery is red |
| `defuse` (Acceptance and Commitment Therapy) | A harsh judgement about yourself stated as fact | "You're having the thought that ...", then asks what you would do if that thought had no vote |
| `control` (Stoic) | A worry about an outcome or decision | Splits it into what is up to you and what is not, and asks for one action from the first list |
| `meaning` (Frankl) | Questioning the point of things | One question: what did you make, who did you show up for, what hard thing did you face well |

Replies are at most 4 lines. `/review` sends three fixed evening questions; your answer is logged like any other entry.

**Values file.** `data/values.yaml` is read on every reply. The format is free; this works:

```yaml
values:
  - name: Health
    why: energy for the people and work I care about
    activities:
      - 20 minute walk outside
      - 15 minutes of stretching
  - name: Creating
    activities:
      - write one page
```

**Limits.** This is a habit coach, not treatment. It gives no diagnoses and does not discuss medication. Two rules are hard-coded and involve no model text:

- A message about self-harm or not wanting to be here gets a fixed reply with the Dutch crisis line (113, or 0800-0113) and 112. Change `CRISIS_TEXT` in `coach.py` for another country.
- When mood was low on 10 of the last 14 days (the `low_mood` tag, or a feeling of 2 or lower), the brief adds a line suggesting an appointment with a GP, at most once a week.

Not built: checking back after an activity you planned, and asking why a planned action was skipped.

## Meals

A photo without a caption starting with "golf" is treated as a meal. The coach model returns a description, a best estimate in kcal with a low and high bound, and protein, carbohydrate and fat in grams; the reply also shows the day's running total. A caption with weights ("200 g chicken") narrows the range.

Portion size, cooking fat and sauces are invisible in a photo. Treat the numbers as rough: they can be 30% off.

## Golf

Garmin's official API returns a golf round only as a plain activity (duration, heart rate, steps). Scorecards are typed in:

```
/golf 92 at Rotterdam, par 72, 34 putts, 6/14 fairways, 5 greens, 3 penalties, CR 70.3 slope 128
```

A message starting with "golf" or a scorecard photo with the caption "golf" works the same way. Only the total score is required; anything not given stays empty and is left out of averages. "Yesterday" in the text dates the round to yesterday. Numbers that cannot be right (200 putts) are dropped, not stored.

**Per-hole entry.** If you give par, score and putts for every hole, the bot derives:

| Metric | Rule |
| --- | --- |
| Greens in regulation | strokes − putts ≤ par − 2 on that hole |
| Three-putts | holes with 3 or more putts |
| Scrambling (up and down) | par or better on holes where the green was missed |

**Handicap.** With course rating and slope the bot stores the score differential, `(113 / slope) × (score − course rating)`. From three 18-hole rounds with a differential it estimates a handicap index using the World Handicap System table (for example the lowest 8 of the last 20). It uses gross scores as typed, with no net-double-bogey cap and no playing-conditions adjustment, so it is an estimate and not your official index.

## Driving range

A Garmin watch in driving-range mode shows swing metrics per shot and per club, but Garmin's API does not return them. After a session, send the averages per club:

```
/range driver: 25 shots, hand speed 62 mph, backswing 10:30, tempo 3.1, plane 45/52, transition 7, wrist top 70 impact 5
7 iron: 30 shots, hand speed 55, backswing 10:00, tempo 2.9
```

A message starting with "range" works the same way, as does a screenshot of the session from the Garmin Golf app with the caption "range". Give as many or as few numbers as you like; each club becomes one row in `range_entries`. `/range delete` removes everything saved from the last message.

| Metric | Stored as |
| --- | --- |
| Hand speed | Peak value and the unit as you wrote it |
| Backswing length | Clock position in decimal hours: 10:30 becomes 10.5 |
| Tempo | Backswing-to-downswing ratio: "3.1:1" becomes 3.1. Optionally the two times in seconds |
| Swing plane | Backswing angle, downswing angle and transition angle, in degrees |
| Wrist rotation | Degrees at the top of the backswing and at impact |

Club names are normalised (`7 iron`, `7i` and `Iron 7` all become `7i`; `pitching wedge` becomes `pw`), so one club is one line on the dashboard. Values that cannot be right, such as a tempo of 30, are dropped. Keep one unit for hand speed; the dashboard does not convert.
