from datetime import date

from coach_bot import coach, golf

T = date(2026, 12, 2)


def day(d, **kw):
    return {"date": d, **kw}


FULL = day("2026-12-02", recovery=27, recovery_band="red", hrv_ms=46, hrv_usual_ms=54.0,
           resting_hr=52, resting_hr_usual=54.0, sleep_hours=7.7, sleep_usual_hours=7.3)


def test_brief_facts_with_full_data():
    f = coach.brief_facts(T, [day("2026-12-01", strain=2.7), FULL],
                          [{"date": "2026-12-01", "yes": "late_meal, anxiety"}], "2026-12-02T07:30:05+01:00")
    assert f["today"]["recovery"] == 27 and f["yesterday"]["strain"] == 2.7
    assert f["missing"] == [] and f["journal_last_2_days"][0]["yes"] == "late_meal, anxiety"


def test_brief_says_what_is_missing_and_invents_nothing():
    f = coach.brief_facts(T, [day("2026-12-02", resting_hr=52)], [], None)
    assert f["today"] == {"resting_hr": 52}
    assert len(f["missing"]) == 3 and "no overnight data" in f["missing"][0]
    text = coach.plain_brief(f)
    assert "Recovery" not in text and "HRV" not in text and text.count("Missing:") == 3


def test_brief_with_no_rows_at_all():
    f = coach.brief_facts(T, [], [], None)
    assert f["today"] == {} and f["yesterday"] == {}
    assert coach.plain_brief(f).startswith("Missing:")


def test_old_journal_entries_are_not_used_as_cause():
    f = coach.brief_facts(T, [FULL], [{"date": "2026-11-28", "yes": "alcohol 4 drinks"}], None)
    assert f["journal_last_2_days"] == [] and "no journal entries" in f["missing"][-1]


def test_plain_brief_lines():
    f = coach.brief_facts(T, [day("2026-12-01", strain=2.7), FULL], [{"date": "2026-12-02"}], None)
    assert coach.plain_brief(f).splitlines() == [
        "Recovery 27 (red)", "HRV 46 ms (usual 54), resting HR 52 (usual 54)",
        "Sleep 7.7 h (usual 7.3)", "Strain yesterday 2.7"]


def test_resting_hr_alert_needs_three_days_in_a_row():
    high = [day(f"2026-11-{d}", resting_hr=60, resting_hr_usual=54.0) for d in (28, 29, 30)]
    assert coach.rhr_alert(high)
    assert not coach.rhr_alert(high[:2])
    assert not coach.rhr_alert(high[:2] + [day("2026-11-30", resting_hr=57, resting_hr_usual=54.0)])


def test_low_mood_days_counts_tag_or_low_feeling():
    journal = [{"date": "a", "yes": "anxiety, low_mood"}, {"date": "b", "feeling": 2},
               {"date": "c", "yes": "alcohol", "feeling": 4}, {"date": "d"}]
    assert coach.low_mood_days(journal) == 2


def test_week_summary_counts_days():
    days = [day(f"2026-11-{d:02d}", recovery=50) for d in range(1, 26)]
    days += [day("2026-11-26", recovery=70), day("2026-11-27", recovery=60), day("2026-11-28")]
    s = coach.week_summary(days, date(2026, 11, 26))
    assert s["recovery"]["this_week"] == {"average": 65.0, "days": 2}
    assert s["recovery"]["previous_4_weeks"] == {"average": 50.0, "days": 25}
    assert s["strain"] == {"this_week": None, "previous_4_weeks": None}


# -------------------------------------------------------------------------------- golf

def test_golf_row_keeps_only_what_was_given():
    row = golf.to_row({"is_golf_round": True, "days_ago": 1, "course": "Rotterdam", "holes": 18,
                       "score": 92, "par": 72, "putts": 34, "fairways_hit": 6, "fairways_possible": 14,
                       "greens_in_reg": None, "penalties": 3}, T, "golf 92 ...")
    assert row["played_on"] == date(2026, 12, 1) and row["greens_in_reg"] is None
    assert golf.describe(row) == "18 holes at Rotterdam: 92 (+20), 34 putts, 6/14 fairways, 3 penalties"
    assert golf.missing(row) == ["greens in regulation"]


def test_golf_rejects_non_rounds_and_impossible_numbers():
    assert golf.to_row({"is_golf_round": False, "score": 90}, T, "") is None
    assert golf.to_row({"is_golf_round": True, "score": None}, T, "") is None
    row = golf.to_row({"is_golf_round": True, "holes": 18, "score": 92, "putts": 200,
                       "fairways_hit": 15, "fairways_possible": 14}, T, "")
    assert row["putts"] is None and row["fairways_hit"] is None and row["fairways_possible"] is None


def test_golf_per_hole_numbers_give_gir_and_scrambling():
    pars = [4, 3, 5, 4, 4, 3, 4, 5, 4]
    scores = [5, 3, 5, 6, 4, 4, 4, 7, 5]
    putts = [2, 2, 2, 3, 1, 2, 2, 3, 2]
    d = golf.derive(scores, pars, putts)
    # on in regulation: holes 2, 3 and 7 (strokes - putts <= par - 2)
    assert d["greens_in_reg"] == 3 and d["par"] == 36 and d["putts"] == 19 and d["three_putts"] == 2
    assert d["up_and_down_tries"] == 6 and d["up_and_downs"] == 1   # hole 5: missed green, made par
    row = golf.to_row({"is_golf_round": True, "holes": 9, "score": 43, "hole_scores": scores,
                       "hole_pars": pars, "hole_putts": putts}, T, "")
    assert row["greens_in_reg"] == 3 and row["par"] == 36


def test_golf_hole_scores_must_add_up():
    row = golf.to_row({"is_golf_round": True, "holes": 9, "score": 45, "hole_scores": [5] * 8}, T, "")
    assert row["hole_scores"] is None and row["score"] == 45


def test_handicap_differential_and_index():
    assert golf.differential(92, 70.3, 128) == 19.2
    assert golf.differential(92, None, 128) is None
    assert golf.handicap_index([20.0, 18.0]) is None
    assert golf.handicap_index([20.0, 18.0, 22.0]) == 16.0            # lowest 1, minus 2.0
    assert golf.handicap_index([20.0, 18.0, 22.0, 19.0, 25.0, 21.0]) == 17.5   # lowest 2 avg, minus 1.0
    assert golf.handicap_index([float(x) for x in range(10, 40)]) == 23.5   # last 20: 20..39, lowest 8


# ------------------------------------------------------------------------------- range

from coach_bot import range as range_mode  # noqa: E402


def test_club_names_are_normalised():
    names = {"Driver": "driver", "7 iron": "7i", "7i": "7i", "Iron 7": "7i", "3 wood": "3w",
             "pitching wedge": "pw", "PW": "pw", "sand wedge": "sw", "4 hybrid": "4h",
             "56 degree": "56deg", "ijzer 8": "8i", "": "unknown"}
    assert {k: range_mode.club_name(k) for k in names} == names


def test_range_rows_keep_only_plausible_numbers():
    parsed = {"is_range_session": True, "days_ago": 1, "notes": "windy", "clubs": [
        {"club": "driver", "shots": 25, "hand_speed": 62, "hand_speed_unit": "mph",
         "backswing_clock": 10.5, "tempo_ratio": 3.1, "plane_backswing_deg": 45,
         "plane_downswing_deg": 52, "wrist_top_deg": 70, "wrist_impact_deg": 5},
        {"club": "7 iron", "hand_speed": 900, "tempo_ratio": 2.9},
        {"club": "putter", "shots": 10}]}
    rows = range_mode.to_rows(parsed, T, "range ...")
    assert [r["club"] for r in rows] == ["driver", "7i"]            # putter had no swing numbers
    assert rows[0]["session_date"] == date(2026, 12, 1) and rows[0]["notes"] == "windy"
    assert rows[1]["hand_speed"] is None and rows[1]["tempo_ratio"] == 2.9
    assert range_mode.describe(rows[0]) == (
        "driver (25 shots): hand speed 62 mph, backswing 10:30, tempo 3.1:1, plane 45°/52°, "
        "wrist top 70°, impact 5°")


def test_range_rejects_text_without_numbers():
    assert range_mode.to_rows({"is_range_session": False, "clubs": []}, T, "") == []
    assert range_mode.clock(9.75) == "9:45"
