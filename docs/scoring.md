# Scoring

All formulas are in `sync/garmin_sync/scoring.py`. It has no database or network code, every tunable number is in the `ScoringConfig` class at the top, and `sync/tests/test_scoring.py` covers it with 19 tests.

These are home-made scores in the style of commercial wearables. They are useful for comparing your days with each other. They are not medical measurements and they are not the same numbers WHOOP or Garmin would show.

```mermaid
flowchart LR
    hrv["Last night's HRV"] --> zh["z-score vs<br/>own baseline"]
    rhr["Resting HR"] --> zr["z-score, inverted"]
    sl["Sleep duration<br/>+ deep and REM share"] --> zs["z-score"]
    zh -->|"0.50"| sum["weighted sum"]
    zr -->|"0.25"| sum
    zs -->|"0.25"| sum
    sum --> log["logistic curve"] --> rec["Recovery 0-100<br/>green / yellow / red"]

    zones["Minutes per HR zone<br/>x zone weight 1-5"] --> load["load"]
    steps["Steps outside<br/>activities"] --> load
    load --> ln["log curve"] --> strain["Strain 0-21"]
    strain --> acwr["Load ratio<br/>7-day / 28-day"]
```

## Recovery (0–100)

Each input is compared with your own recent history and expressed as a z-score: how many standard deviations today is from your baseline mean.

| Input | z-score | Weight |
| --- | --- | --- |
| HRV | (last night's HRV − baseline mean) / baseline SD | 0.50 |
| Resting HR | −(resting HR − baseline mean) / baseline SD. Inverted: lower is better | 0.25 |
| Sleep | 0.7 × z(duration) + 0.3 × z(share of deep + REM) | 0.25 |

Each z is clamped to ±3 so one odd reading cannot dominate. The weighted sum goes through a logistic curve:

```
recovery = 100 / (1 + exp(−1.2 × z))
```

| Combined z | Recovery | Band |
| --- | --- | --- |
| +0.6 or more | 67 or more | green |
| between | 34–66 | yellow |
| −0.6 or less | 33 or less | red |

An average day scores 50.

**Baseline.** The 30 days before the day being scored; the day itself is excluded. An input needs at least 14 readings in that window. If the watch was not worn on enough nights, the window widens to 90 days, and `baseline_days` records which was used. With fewer than 14 readings in 90 days the input counts as missing. The standard deviation has a floor of 3% of the mean so that a very flat month cannot inflate the z-score.

**Missing inputs.** The remaining weights are rescaled to sum to 1 and `recovery_method` says which inputs were used (for example `rhr+sleep`). At least two inputs are needed; resting HR alone gives no score. In practice Garmin delivers HRV and sleep together, so a night without the watch has no recovery score.

## Strain (0–21)

```
load   = sum over the day's activities of (minutes in zone × zone weight)
         + 1.5 per 1000 steps taken outside recorded activities
strain = min(21, 6.5 × ln(1 + load / 20))
```

Zone weights are z1 = 1 up to z5 = 5. The logarithm makes each extra point harder to earn.

| Day | Load | Strain |
| --- | --- | --- |
| 10,000 steps, no activity | 15 | 3.6 |
| 30-minute easy walk in zone 1 | 30 | 6.0 |
| Hard hour: 10 min z1, 10 z2, 15 z3, 20 z4, 5 z5 | 180 | 15.0 |
| Maximum | about 490 | 21 |

Steps recorded inside an activity are subtracted from the day's steps so they are not counted twice.

If an activity has no zone data, its load is its duration times the weight of the zone its average heart rate falls in, using the zone floors in `ScoringConfig.zone_floors`. `strain_method` records which path was used: `hr_zones`, `avg_hr`, `mixed`, or `steps_only`.

## Load ratio (ACWR)

Mean strain of the last 7 days divided by mean strain of the last 28 days, both including the day itself. It needs at least 4 days with data in the 7 and 14 in the 28.

| Ratio | Reading |
| --- | --- |
| Below 0.8 | Doing less than usual |
| 0.8–1.3 | The usual safe range |
| Above 1.5 | Load is rising fast |

## Tuning

1. Edit a value in `ScoringConfig` in `sync/garmin_sync/scoring.py`. Set `zone_floors` to the lower bound of each of your own heart-rate zones.
2. `make test`. Some tests assert the documented calibration (a hard hour lands between 14 and 16) and will tell you if a change breaks it.
3. `make up` to rebuild the image, then `make score`.

`make score` recomputes every stored day from the database without calling Garmin, so history always reflects the current formula.

## Differences from the original specification

| Spec | Built | Why |
| --- | --- | --- |
| At least 14 days of history, otherwise NULL | 14 readings in 30 days, else 14 in 90 days, else NULL | With the watch worn on some nights only, the strict rule left most days without a score |
| Not specified | Missing input: rescale the other weights and record the method | Same reason |
| Fall back to Garmin training load | Not possible | The Personal API does not return training load |
