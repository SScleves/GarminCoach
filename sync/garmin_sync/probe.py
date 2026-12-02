"""Probe: fetch one recent day of every data type and report which fields exist.

Usage: python -m garmin_sync.probe [YYYY-MM-DD] [--out DIR]
Raw responses are written to DIR (default /data/probe) so they can be inspected.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from garmin_personal_api import HttpError

from .api import Garmin


def flatten(value: Any, prefix: str = "", out: dict[str, str] | None = None) -> dict[str, str]:
    """Map every leaf path to a short 'type = sample' description."""
    if out is None:
        out = {}
    if isinstance(value, dict):
        if not value:
            out[prefix] = "{} (empty)"
        for k, v in value.items():
            flatten(v, f"{prefix}.{k}" if prefix else k, out)
    elif isinstance(value, list):
        if not value:
            out[prefix + "[]"] = "(empty list)"
        else:
            # Describe the first element; note the length.
            flatten(value[0], f"{prefix}[{len(value)}]", out)
    else:
        sample = repr(value)
        if len(sample) > 60:
            sample = sample[:57] + "..."
        out[prefix] = "NULL" if value is None else f"{type(value).__name__} = {sample}"
    return out


def main() -> int:
    logging.basicConfig(level=logging.WARNING)
    args = [a for a in sys.argv[1:]]
    out_dir = Path("/data/probe")
    if "--out" in args:
        i = args.index("--out")
        out_dir = Path(args[i + 1])
        del args[i : i + 2]
    day = date.fromisoformat(args[0]) if args else date.today() - timedelta(days=1)
    d = day.isoformat()
    week_ago = (day - timedelta(days=6)).isoformat()
    month_ago = (day - timedelta(days=27)).isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)

    probes: list[tuple[str, Any]] = [
        ("profile_settings", lambda c: c.get_user_profile_settings()),
        ("daily_summaries", lambda c: c.get_daily_summaries(d, d)),
        ("usersummary_daily", lambda c: c.get(
            "/usersummary-service/usersummary/daily", params={"calendarDate": d})),
        ("hrv_day", lambda c: c.get_daily_hrv(d)),
        ("hrv_summaries_7d", lambda c: c.get_daily_hrv_summaries(week_ago, d)),
        ("sleep_day", lambda c: c.get_daily_sleep(d)),
        ("sleep_summaries_7d", lambda c: c.get_daily_sleep_summaries(week_ago, d)),
        ("body_battery_7d", lambda c: c.get_daily_body_battery(week_ago, d)),
        ("stress_7d", lambda c: c.get_daily_stress(week_ago, d)),
        ("steps_7d", lambda c: c.get_daily_steps(week_ago, d)),
        ("heart_rate_day", lambda c: c.get_daily_heart_rate(d)),
        ("heart_rate_zones", lambda c: c.get_heart_rate_zones()),
        ("vo2max_28d", lambda c: c.get_daily_vo2_max(month_ago, d)),
        ("spo2_day", lambda c: c.get_daily_spo2(d)),
        ("fitness_age", lambda c: c.get_fitness_age(d)),
        ("wellness_activity_7d", lambda c: c.get_wellness_activity_summaries(week_ago, d)),
        ("activities_28d", lambda c: c.search_activities(
            start=0, limit=5, start_date=month_ago, end_date=d)),
    ]

    print(f"Probe day: {d}\n")
    results: dict[str, Any] = {}
    with Garmin() as g:
        for name, fn in probes:
            try:
                data = g.call(fn)
            except HttpError as exc:
                print(f"=== {name}: HTTP {exc.status_code} {exc.response_text[:200]!r}\n")
                continue
            results[name] = data
            (out_dir / f"{name}.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
            print(f"=== {name}")
            if data is None:
                print("  (no content)\n")
                continue
            for path, desc in flatten(data).items():
                print(f"  {path}: {desc}")
            print()

        # Detail of the most recent activity (HR zones live here, if anywhere).
        acts = results.get("activities_28d")
        if isinstance(acts, dict):
            acts = next((v for v in acts.values() if isinstance(v, list)), [])
        if acts:
            aid = acts[0].get("activityId")
            for name, fn in [
                ("activity_detail", lambda c: c.get_activity(aid)),
                ("activity_workouts", lambda c: c.get_activity_workouts(aid)),
            ]:
                try:
                    data = g.call(fn)
                except HttpError as exc:
                    print(f"=== {name}: HTTP {exc.status_code} {exc.response_text[:200]!r}\n")
                    continue
                (out_dir / f"{name}.json").write_text(
                    json.dumps(data, indent=1), encoding="utf-8")
                print(f"=== {name} (activity {aid})")
                if data is None:
                    print("  (no content)\n")
                    continue
                for path, desc in flatten(data).items():
                    print(f"  {path}: {desc}")
                print()
        else:
            print("No activities in the last 28 days; activity detail not probed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
