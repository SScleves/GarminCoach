from datetime import date, timedelta

import pytest

from garmin_sync import scoring
from garmin_sync.scoring import DEFAULT, ScoringConfig

D0 = date(2026, 9, 1)


def history(n=30, hrv=(50, 56), rhr=(50, 54), sleep=(420, 480)):
    """n days alternating between two values per metric, ending the day before D0."""
    rows = []
    for i in range(n):
        k = i % 2
        rows.append({
            "date": D0 - timedelta(days=n - i),
            "hrv_overnight_avg": hrv[k], "resting_hr": rhr[k],
            "sleep_duration_min": sleep[k], "sleep_deep_min": sleep[k] * 0.2,
            "sleep_rem_min": sleep[k] * 0.2, "steps": 5000,
        })
    return rows


def score_day(today, rows=None, cfg=DEFAULT):
    rows = (rows if rows is not None else history()) + [{"date": D0, **today}]
    return scoring.compute_all(rows, [], cfg)[-1]


AVERAGE = {"hrv_overnight_avg": 53, "resting_hr": 52, "sleep_duration_min": 450,
           "sleep_deep_min": 90, "sleep_rem_min": 90}


def test_average_day_scores_50_yellow():
    s = score_day(AVERAGE)
    assert s["recovery"] == 50 and s["recovery_band"] == "yellow"
    assert s["recovery_method"] == "hrv+rhr+sleep" and s["baseline_days"] == 30
    assert s["hrv_baseline"] == pytest.approx(53) and s["rhr_baseline"] == pytest.approx(52)


def test_good_day_is_green_and_bad_day_is_red():
    good = score_day({**AVERAGE, "hrv_overnight_avg": 60, "resting_hr": 48, "sleep_duration_min": 510})
    bad = score_day({**AVERAGE, "hrv_overnight_avg": 44, "resting_hr": 58, "sleep_duration_min": 300})
    assert good["recovery_band"] == "green" and good["recovery"] >= 67
    assert bad["recovery_band"] == "red" and bad["recovery"] <= 33


def test_lower_resting_hr_is_better():
    low = score_day({**AVERAGE, "resting_hr": 48})
    high = score_day({**AVERAGE, "resting_hr": 56})
    assert low["z_rhr"] > 0 > high["z_rhr"] and low["recovery"] > high["recovery"]


def test_less_than_14_days_of_history_gives_null():
    s = score_day(AVERAGE, rows=history(n=13))
    assert s["recovery"] is None and s["recovery_band"] is None and s["recovery_method"] is None


def test_today_is_not_part_of_its_own_baseline():
    # 13 days of history + today = 14 readings, still not enough.
    assert score_day(AVERAGE, rows=history(n=13))["recovery"] is None
    assert score_day(AVERAGE, rows=history(n=14))["recovery"] is not None


def test_missing_hrv_falls_back_to_rhr_and_sleep():
    s = score_day({**AVERAGE, "hrv_overnight_avg": None})
    assert s["recovery_method"] == "rhr+sleep" and s["recovery"] == 50 and s["z_hrv"] is None


def test_resting_hr_alone_gives_no_score():
    s = score_day({"resting_hr": 52})
    assert s["recovery"] is None and s["z_rhr"] is not None


def test_sparse_month_uses_the_90_day_window():
    rows = history(n=20)
    for r in rows:  # push the history back so only 5 readings fall in the last 30 days
        r["date"] -= timedelta(days=25)
    s = score_day(AVERAGE, rows=rows)
    assert s["recovery"] is not None and s["baseline_days"] == 90


def test_z_scores_are_clamped():
    s = score_day({**AVERAGE, "hrv_overnight_avg": 500})
    assert s["z_hrv"] == DEFAULT.z_clamp


def test_bands():
    assert [scoring.band(x) for x in (100, 67, 66, 34, 33, 0, None)] == [
        "green", "green", "yellow", "yellow", "red", "red", None]


def test_weights_come_from_config():
    today = {**AVERAGE, "hrv_overnight_avg": 60, "resting_hr": 58}
    hrv_heavy = score_day(today, cfg=ScoringConfig(w_hrv=0.9, w_rhr=0.05, w_sleep=0.05))
    rhr_heavy = score_day(today, cfg=ScoringConfig(w_hrv=0.05, w_rhr=0.9, w_sleep=0.05))
    assert hrv_heavy["recovery"] > 50 > rhr_heavy["recovery"]


# ------------------------------------------------------------------------------ strain

HARD_HOUR = {"hr_zone_seconds": {"z1": 600, "z2": 600, "z3": 900, "z4": 1200, "z5": 300}}


def test_hard_hour_lands_between_14_and_16():
    s = scoring.strain_for_day(0, [HARD_HOUR])
    assert 14 <= s["strain"] <= 16 and s["strain_method"] == "hr_zones"


def test_strain_is_capped_at_21_and_grows_slower_at_the_top():
    assert scoring.strain_from_load(100000) == 21
    assert (scoring.strain_from_load(60) - scoring.strain_from_load(0)
            > scoring.strain_from_load(240) - scoring.strain_from_load(180))


def test_steps_only_day():
    s = scoring.strain_for_day(10000, [])
    assert 2 < s["strain"] < 5 and s["strain_method"] == "steps_only"


def test_activity_steps_are_not_counted_twice():
    walk = {"hr_zone_seconds": {"z1": 1800}, "steps": 4000}
    with_walk = scoring.strain_for_day(10000, [walk])
    assert with_walk["strain_load"] == pytest.approx(30 + 6 * 1.5)


def test_fallback_to_average_hr_when_zones_are_missing():
    act = {"hr_zone_seconds": None, "avg_hr": 150, "duration_s": 3600}   # zone 4
    s = scoring.strain_for_day(0, [act])
    assert s["strain_method"] == "avg_hr" and s["strain_load"] == 240
    assert scoring.strain_for_day(0, [act, HARD_HOUR])["strain_method"] == "mixed"


def test_no_steps_and_no_activities_is_null():
    assert scoring.strain_for_day(None, [])["strain"] is None


def test_acwr():
    strain = {D0 - timedelta(days=i): 10.0 for i in range(28)}
    assert scoring.acwr_for_day(D0, strain) == 1.0
    for i in range(7):
        strain[D0 - timedelta(days=i)] = 15.0
    assert scoring.acwr_for_day(D0, strain) == pytest.approx(15 / 11.25, abs=0.01)
    assert scoring.acwr_for_day(D0, {D0: 10.0}) is None


def test_activity_on_a_day_without_health_row_still_scores_strain():
    out = scoring.compute_all([], [{"local_date": D0, **HARD_HOUR}])
    assert out[0]["date"] == D0 and out[0]["strain"] >= 14 and out[0]["recovery"] is None
