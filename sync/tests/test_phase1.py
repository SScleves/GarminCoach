from datetime import UTC, date, datetime

from garmin_sync import transform
from garmin_sync.api import chunks


def test_chunks_cover_range_without_overlap():
    out = list(chunks(date(2026, 1, 1), date(2026, 3, 1), 28))
    assert out[0] == (date(2026, 1, 1), date(2026, 1, 28))
    assert out[1][0] == date(2026, 1, 29)
    assert out[-1][1] == date(2026, 3, 1)
    assert all((b - a).days + 1 <= 28 for a, b in out)


def test_chunks_single_day():
    assert list(chunks(date(2026, 1, 1), date(2026, 1, 1), 28)) == [
        (date(2026, 1, 1), date(2026, 1, 1))
    ]


def test_daily_summary_maps_fields_and_drops_negative_sentinels():
    row = transform.daily_summary({
        "heartRate": {"restingValue": 50},
        "stress": {"avgLevel": -1},
        "bodyBattery": {"maxValue": 100, "minValue": 33, "chargedValue": 87, "drainedValue": 83},
        "movement": {"steps": {"value": 6836}},
        "calories": {"burnedActive": 425},
    })
    assert row["resting_hr"] == 50
    assert row["stress_avg"] is None
    assert row["body_battery_high"] == 100 and row["body_battery_low"] == 33
    assert row["steps"] == 6836 and row["active_kcal"] == 425


def test_missing_sections_become_null():
    assert set(transform.daily_summary({}).values()) == {None}
    assert set(transform.sleep_summary({}).values()) == {None}


def test_sleep_seconds_to_minutes():
    row = transform.sleep_summary({
        "sleepTimeSeconds": 27120, "deepSleepSeconds": 5220,
        "sleepScores": {"overall": {"value": 61}},
    })
    assert row["sleep_duration_min"] == 452 and row["sleep_deep_min"] == 87
    assert row["sleep_score"] == 61


def test_activity_zones_and_utc_start():
    row = transform.activity({
        "activityId": 1, "startTimeGMT": "2026-11-24 16:16:50",
        "activityType": {"typeKey": "walking"}, "duration": 853.9,
        "hrTimeInZone_1": 2.0, "hrTimeInZone_2": 0.0,
    })
    assert row["start_time"] == datetime(2026, 11, 24, 16, 16, 50, tzinfo=UTC)
    assert row["hr_zone_seconds"] == {"z1": 2.0, "z2": 0.0}
    assert row["type"] == "walking"
