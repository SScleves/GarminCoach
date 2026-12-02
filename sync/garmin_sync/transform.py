"""Garmin JSON -> table columns. Field names are the ones the probe confirmed."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


def _get(obj: Any, *path: str) -> Any:
    for key in path:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


def _minutes(seconds: Any) -> int | None:
    return None if seconds is None else round(seconds / 60)


def _non_negative(value: Any) -> Any:
    """Garmin uses negative numbers (-1, -2) for 'no measurement'."""
    return None if value is None or value < 0 else value


def daily_summary(e: dict[str, Any]) -> dict[str, Any]:
    return {
        "resting_hr": _non_negative(_get(e, "heartRate", "restingValue")),
        "stress_avg": _non_negative(_get(e, "stress", "avgLevel")),
        "body_battery_high": _get(e, "bodyBattery", "maxValue"),
        "body_battery_low": _get(e, "bodyBattery", "minValue"),
        "body_battery_charged": _get(e, "bodyBattery", "chargedValue"),
        "body_battery_drained": _get(e, "bodyBattery", "drainedValue"),
        "steps": _get(e, "movement", "steps", "value"),
        "active_kcal": _get(e, "calories", "burnedActive"),
    }


def hrv_summary(e: dict[str, Any]) -> dict[str, Any]:
    return {
        "hrv_overnight_avg": e.get("lastNightAvg"),
        "hrv_weekly_avg": e.get("weeklyAvg"),
        "hrv_baseline_low": _get(e, "baseline", "balancedLow"),
        "hrv_baseline_high": _get(e, "baseline", "balancedUpper"),
        "hrv_status": e.get("status"),
    }


def sleep_summary(e: dict[str, Any]) -> dict[str, Any]:
    return {
        "sleep_duration_min": _minutes(e.get("sleepTimeSeconds")),
        "sleep_deep_min": _minutes(e.get("deepSleepSeconds")),
        "sleep_light_min": _minutes(e.get("lightSleepSeconds")),
        "sleep_rem_min": _minutes(e.get("remSleepSeconds")),
        "sleep_awake_min": _minutes(e.get("awakeSleepSeconds")),
        "sleep_score": _get(e, "sleepScores", "overall", "value"),
    }


def activity(a: dict[str, Any]) -> dict[str, Any]:
    zones = {
        f"z{i}": a[f"hrTimeInZone_{i}"]
        for i in range(1, 6)
        if a.get(f"hrTimeInZone_{i}") is not None
    }
    # startTimeGMT looks like '2026-11-24 16:16:50' (UTC, no offset).
    start = datetime.strptime(a["startTimeGMT"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    return {
        "activity_id": a["activityId"],
        "start_time": start,
        "name": a.get("activityName"),
        "type": _get(a, "activityType", "typeKey"),
        "duration_s": a.get("duration"),
        "distance_m": a.get("distance"),
        "avg_hr": a.get("averageHR"),
        "max_hr": a.get("maxHR"),
        "kcal": a.get("calories"),
        "hr_zone_seconds": zones or None,
    }
