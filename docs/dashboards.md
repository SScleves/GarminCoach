# Dashboards

Grafana is provisioned entirely from files: the Postgres datasource from `grafana/provisioning/datasources/postgres.yml` and the dashboards from the JSON files in `grafana/dashboards/`. Nothing is configured by hand, and dashboards cannot be saved from the web interface. To change one, edit the JSON; Grafana reloads it within 30 seconds.

All four dashboards are in the "Garmin" folder and link to each other at the top right. Times are shown in the timezone from `TZ`.

## Garmin — Daily

Home page. Default range: 90 days. Address: `/d/garmin-daily`.

| Panel | Shows |
| --- | --- |
| Six tiles | Latest overnight HRV, resting HR, last night's sleep, sleep score, yesterday's steps, time of the last sync |
| HRV | Overnight average per night, 7-day and 30-day rolling averages, and Garmin's own "balanced" range as dashed lines |
| Resting heart rate | Daily value |
| Sleep | Stacked deep, light, REM and awake minutes per night |
| Body Battery | Daily high and low |
| Stress | Daily average |
| Steps | Per day |
| Activities | Table with type, duration, distance, heart rate and calories |

Rolling averages are computed over all stored days, not only the visible range, so the left edge of the chart is correct.

## Garmin — Recovery

Default range: 90 days. Address: `/d/garmin-recovery`.

| Panel | Shows |
| --- | --- |
| Recovery today | Gauge 0–100, coloured by band. Empty when the watch was not worn last night or has not synced |
| Strain today, strain yesterday | 0–21 |
| Load ratio | Latest 7-day / 28-day value, green between 0.8 and 1.3 |
| Last scored night | Date and score of the most recent recovery |
| What is behind the latest score | HRV, resting HR and sleep, each next to your usual value, the inputs used and the baseline window |
| Recovery and strain | Recovery as bars coloured by band, strain as a line on the right axis |
| Load ratio over time | With 0.8–1.3 shaded green and above 1.5 shaded red |
| Recovery inputs | The three z-scores; above 0 is better than your usual |
| Strain per day | Days with a recorded activity in dark, steps-only days in light |

## Garmin — Golf

Default range: 1 year. Address: `/d/garmin-golf`. Fills up as you log rounds with `/golf`.

| Panel | Shows |
| --- | --- |
| Six tiles | Rounds logged, score to par per 18 (last 5), handicap index estimate, putts per 18, greens in regulation, fairways hit |
| Score to par per 18 holes | Each round and the average of the last 5. Nine-hole rounds are doubled |
| Greens in regulation and fairways hit | Percent per round |
| Putts, three-putts and penalties | Per 18 holes |
| You against typical golfers | Your averages over the last 10 rounds next to Shot Scope's published averages for handicaps 0 to 25. The row closest to each of your numbers shows which part of your game is ahead of or behind your scoring |
| Rounds | Each round with that morning's recovery, the night's sleep and HRV, and the heart rate and duration of the Garmin golf activity of the same day |
| Score against recovery | Whether you score worse on low-recovery days, once there are enough rounds |

## Garmin — Range

Default range: 1 year. Address: `/d/garmin-range`. Fills up as you log sessions with `/range`. The **Club** selector at the top chooses which clubs are drawn; every chart has one line per club, with the first and latest value in the legend.

| Panel | Shows |
| --- | --- |
| Four tiles | Sessions, swings logged, clubs tracked, date of the last session |
| Hand speed | Peak hand speed per session |
| Tempo | Backswing-to-downswing ratio. A steady value matters more than the number |
| Backswing length | Clock position at the top (10.5 = 10:30) |
| Swing plane | Transition angle, backswing angle and downswing angle, in three charts |
| Wrist rotation | At the top and at impact |
| First session against latest | Change per club in hand speed, tempo, backswing length and transition angle |
| Sessions | Every stored row |

## Journal marks

Days with a journal entry are marked in purple on the HRV, resting HR and sleep panels of the Daily dashboard and on the two time-series panels of the Recovery dashboard. Hovering shows the text and the behaviours logged as yes. A check-in with only "no" answers does not create a mark.

## SQL conventions

Useful when adding a panel:

```sql
SELECT (date::timestamp AT TIME ZONE 'Europe/Amsterdam') AS time, resting_hr AS "Resting HR"
FROM daily_health
WHERE date BETWEEN $__timeFrom()::date AND $__timeTo()::date
ORDER BY date
```

- A `date` becomes a timestamp at local midnight, so points sit on the right day.
- Filter on the `date` column with the two macros shown, not on the timestamp.
- The datasource UID is `garmin-pg`.
