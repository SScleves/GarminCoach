"""The fixed, read-only questions the coach can ask the database.

The model never writes SQL. For /ask it may only call the functions in TOOLS below, and
the connection is opened read-only, so nothing here can change data.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.rows import dict_row

from . import config, vocabulary

MAX_RANGE_DAYS = 400


def _conn() -> psycopg.Connection:
    return psycopg.connect(config.DATABASE_URL, autocommit=True, row_factory=dict_row,
                           options="-c default_transaction_read_only=on")


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return round(value, 2)
    if hasattr(value, "isoformat"):
        return value.isoformat(timespec="minutes")
    return value


def _rows(sql: str, params: tuple | dict = ()) -> list[dict[str, Any]]:
    with _conn() as c:
        return [{k: _plain(v) for k, v in r.items() if v is not None} for r in c.execute(sql, params)]


def _range(start: str, end: str) -> tuple[date, date]:
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    if b < a:
        a, b = b, a
    if (b - a).days > MAX_RANGE_DAYS:
        a = b - timedelta(days=MAX_RANGE_DAYS)
    return a, b


DAY_SQL = """
SELECT h.date, s.recovery, s.recovery_band, s.strain, s.acwr AS load_ratio,
       h.hrv_overnight_avg AS hrv_ms, round(s.hrv_baseline::numeric, 1) AS hrv_usual_ms,
       h.resting_hr, round(s.rhr_baseline::numeric, 1) AS resting_hr_usual,
       round(h.sleep_duration_min / 60.0, 1) AS sleep_hours,
       round((s.sleep_baseline_min / 60.0)::numeric, 1) AS sleep_usual_hours,
       h.sleep_deep_min, h.sleep_rem_min, h.sleep_score, h.steps, h.stress_avg,
       h.body_battery_high, h.body_battery_low
FROM daily_health h LEFT JOIN daily_scores s USING (date)
"""


def get_days(start: str, end: str) -> list[dict[str, Any]]:
    """Health numbers and scores per day."""
    a, b = _range(start, end)
    return _rows(DAY_SQL + "WHERE h.date BETWEEN %s AND %s ORDER BY h.date", (a, b))


def get_activities(start: str, end: str) -> list[dict[str, Any]]:
    a, b = _range(start, end)
    return _rows(
        "SELECT (start_time AT TIME ZONE %s)::date AS date, type, name, "
        "round((duration_s / 60)::numeric) AS minutes, round((distance_m / 1000)::numeric, 1) AS km, "
        "round(avg_hr::numeric) AS avg_hr, round(max_hr::numeric) AS max_hr, round(kcal::numeric) AS kcal "
        "FROM activities WHERE (start_time AT TIME ZONE %s)::date BETWEEN %s AND %s ORDER BY start_time",
        (str(config.TZ), str(config.TZ), a, b))


def get_journal(start: str, end: str) -> list[dict[str, Any]]:
    """Per day: behaviours said yes / no, feeling 1-5, and the typed notes."""
    a, b = _range(start, end)
    return _rows(
        """
        SELECT d.entry_date AS date,
          (SELECT string_agg(behavior || coalesce(' ' || trim(to_char(amount, 'FM990.#'), '.') ||
                  coalesce(' ' || unit, ''), ''), ', ' ORDER BY behavior)
             FROM journal_behaviors b WHERE b.entry_date = d.entry_date AND b.present) AS yes,
          (SELECT string_agg(behavior, ', ' ORDER BY behavior)
             FROM journal_behaviors b WHERE b.entry_date = d.entry_date AND NOT b.present) AS no,
          round(avg((e.tags->>'feeling')::numeric), 1) AS feeling,
          string_agg(left(e.text, 200), ' | ' ORDER BY e.ts) FILTER (WHERE e.source = 'text') AS notes
        FROM (SELECT DISTINCT entry_date FROM journal_entries WHERE entry_date BETWEEN %s AND %s) d
        JOIN journal_entries e ON e.entry_date = d.entry_date
        GROUP BY d.entry_date ORDER BY d.entry_date
        """, (a, b))


def list_behaviors() -> list[dict[str, Any]]:
    """Every behaviour logged so far with the number of yes-days and no-days."""
    return _rows(
        "SELECT behavior, count(*) FILTER (WHERE present) AS yes_days, "
        "count(*) FILTER (WHERE NOT present) AS no_days, min(entry_date) AS first, max(entry_date) AS last "
        "FROM journal_behaviors GROUP BY behavior ORDER BY count(*) DESC")


# metric name -> SQL expression over the `m` row (one row per date)
METRICS = {
    "recovery": "m.recovery",
    "hrv": "m.hrv",
    "resting_hr": "m.resting_hr",
    "sleep_hours": "m.sleep_min / 60.0",
    "sleep_score": "m.sleep_score",
    "strain": "m.strain",
    "stress": "m.stress_avg",
    "feeling": "m.feeling",
}
METRIC_CTE = """
WITH m AS (
  SELECT h.date, s.recovery, h.hrv_overnight_avg AS hrv, h.resting_hr,
         h.sleep_duration_min AS sleep_min, h.sleep_score, s.strain, h.stress_avg,
         (SELECT avg((e.tags->>'feeling')::numeric) FROM journal_entries e
           WHERE e.entry_date = h.date) AS feeling
  FROM daily_health h LEFT JOIN daily_scores s USING (date))
"""


def behavior_effect(behavior: str, metric: str, lag_days: int = 1, since_days: int = 180
                    ) -> dict[str, Any]:
    """Average of `metric` on days after a behaviour was logged yes versus logged no.

    lag_days=1 compares the NEXT day (alcohol today -> recovery tomorrow morning);
    lag_days=0 compares the same day. Days where the behaviour was not logged at all are
    left out: not mentioned is not the same as no.
    """
    if metric not in METRICS:
        return {"error": f"unknown metric; use one of {sorted(METRICS)}"}
    name = vocabulary.canonical(behavior)
    lag = max(0, min(int(lag_days), 3))
    since = max(7, min(int(since_days), MAX_RANGE_DAYS))
    rows = _rows(
        METRIC_CTE + f"""
        SELECT b.present, count(v.x) AS days, round(avg(v.x)::numeric, 1) AS average,
               round(min(v.x)::numeric, 1) AS lowest, round(max(v.x)::numeric, 1) AS highest
        FROM journal_behaviors b
        JOIN m ON m.date = b.entry_date + %s
        CROSS JOIN LATERAL (SELECT ({METRICS[metric]})::numeric AS x) v
        WHERE b.behavior = %s AND b.entry_date >= current_date - %s AND v.x IS NOT NULL
        GROUP BY b.present""", (lag, name, since))
    out: dict[str, Any] = {"behavior": name, "metric": metric, "lag_days": lag,
                           "yes": {"days": 0}, "no": {"days": 0}}
    for r in rows:
        out["yes" if r.pop("present") else "no"] = r
    if out["yes"]["days"] and out["no"]["days"]:
        out["difference_yes_minus_no"] = round(out["yes"]["average"] - out["no"]["average"], 1)
    out["reliable"] = out["yes"]["days"] >= config.MIN_PATTERN_DAYS and out["no"]["days"] >= config.MIN_PATTERN_DAYS
    return out


def get_meals(start: str, end: str) -> list[dict[str, Any]]:
    a, b = _range(start, end)
    return _rows("SELECT entry_date AS date, description, kcal, kcal_low, kcal_high, protein_g, carbs_g, "
                 "fat_g FROM meals WHERE entry_date BETWEEN %s AND %s ORDER BY ts", (a, b))


def get_golf_rounds(start: str, end: str) -> list[dict[str, Any]]:
    a, b = _range(start, end)
    return _rows(
        "SELECT g.played_on AS date, g.course, g.holes, g.score, g.par, g.score - g.par AS to_par, g.putts, "
        "g.fairways_hit, g.fairways_possible, g.greens_in_reg, g.penalties, g.three_putts, "
        "s.recovery AS recovery_that_morning, round(h.sleep_duration_min / 60.0, 1) AS sleep_hours_before "
        "FROM golf_rounds g LEFT JOIN daily_scores s ON s.date = g.played_on "
        "LEFT JOIN daily_health h ON h.date = g.played_on "
        "WHERE g.played_on BETWEEN %s AND %s ORDER BY g.played_on", (a, b))


def get_range_sessions(start: str, end: str) -> list[dict[str, Any]]:
    a, b = _range(start, end)
    return _rows(
        "SELECT session_date AS date, club, shots, hand_speed, hand_speed_unit, backswing_clock, "
        "tempo_ratio, plane_backswing_deg, plane_downswing_deg, plane_transition_deg, wrist_top_deg, "
        "wrist_impact_deg FROM range_entries WHERE session_date BETWEEN %s AND %s "
        "ORDER BY session_date, club", (a, b))


_DATES = {"start": {"type": "string", "description": "First day, YYYY-MM-DD"},
          "end": {"type": "string", "description": "Last day, YYYY-MM-DD"}}


def _range_tool(name: str, description: str) -> dict[str, Any]:
    return {"name": name, "description": description,
            "input_schema": {"type": "object", "properties": _DATES, "required": ["start", "end"]}}


TOOLS = [
    _range_tool("get_days", "Per-day health numbers and scores: recovery (0-100) and band, strain "
                "(0-21), load ratio, HRV and resting HR with the usual value, sleep hours and stages, "
                "sleep score, steps, stress, Body Battery. Missing fields mean no data for that day."),
    _range_tool("get_activities", "Recorded workouts: date, type, minutes, km, average and max HR, kcal."),
    _range_tool("get_journal", "Journal per day: behaviours logged yes, behaviours logged no, feeling "
                "1-5 and the typed notes. A behaviour in neither list was not logged that day."),
    _range_tool("get_meals", "Meal estimates (kcal, protein, carbs, fat). All values are rough estimates."),
    _range_tool("get_golf_rounds", "Golf rounds with score, putts, fairways, greens in regulation, and "
                "that morning's recovery and the night's sleep."),
    _range_tool("get_range_sessions", "Driving-range swing averages per club and session: hand speed, "
                "backswing length as a clock position (10.5 = 10:30), tempo ratio, swing-plane angles, "
                "wrist rotation."),
    {"name": "list_behaviors", "description": "All journal behaviours logged so far with yes-day and "
     "no-day counts. Call this first when unsure what a behaviour is called.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "behavior_effect",
     "description": "Compare a metric on days after a behaviour was logged yes versus logged no. "
     "Returns the day counts behind each average and `reliable` (false when either side has too few days).",
     "input_schema": {"type": "object", "properties": {
         "behavior": {"type": "string", "description": "Behaviour name, e.g. alcohol, late_meal, anxiety"},
         "metric": {"type": "string", "enum": sorted(METRICS)},
         "lag_days": {"type": "integer", "description": "1 = the next day (default), 0 = the same day"},
         "since_days": {"type": "integer", "description": "How far back to look, default 180"}},
         "required": ["behavior", "metric"]}},
]

_FUNCTIONS = {"get_days": get_days, "get_activities": get_activities, "get_journal": get_journal,
              "get_meals": get_meals, "get_golf_rounds": get_golf_rounds,
              "get_range_sessions": get_range_sessions,
              "list_behaviors": list_behaviors, "behavior_effect": behavior_effect}


def run_tool(name: str, args: dict[str, Any]) -> Any:
    fn = _FUNCTIONS.get(name)
    if fn is None:
        return {"error": f"unknown tool {name}"}
    try:
        return fn(**args)
    except (TypeError, ValueError) as exc:
        return {"error": str(exc)}
