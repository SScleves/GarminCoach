from datetime import date

from coach_bot.range import from_csv

HEADER = """Date,Player,Club Name,Brand/Model,Club Type,Spin Rate Type,Tag,Backswing Time,Downswing Time,Target Backswing Time,Target Downswing Time,Tempo,Target Tempo,Backswing Length,Hand Plane (back),Hand Plane (down),Wrist Rotation (top),Wrist Rotation,Max Hand Speed,Max Hand Speed At,Hand Transition
,,,,,,,[sec],[sec],[sec],[sec],,,[clock position],[deg],[deg],[deg],[deg],[mph],[clock position],[deg]
"""
SWINGS = """"12/06/26 11:50:25 AM","A B",,,"7 Iron","Estimated","",1.0,0.26,1.2,0.4,3.85,3.0,"12:00",66.0,60.0,112.0,-20.0,15.0,"7:00",5.0
"12/06/26 11:51:01 AM","A B",,,"7 Iron","Estimated","",1.2,0.28,1.2,0.4,4.05,3.0,"12:30",68.0,58.0,122.0,-10.0,16.0,"7:00",7.0
"12/06/26 13:15:38 PM","A B",,,"Driver","Estimated","",1.1,0.30,1.2,0.4,3.60,3.0,"1:30",50.0,45.0,100.0,5.0,18.0,"7:00",5.0
"12/06/26 13:20:00 PM","A B",,,"","Estimated","",1.1,0.30,1.2,0.4,3.60,3.0,"11:00",50.0,45.0,100.0,5.0,12.0,"7:00",5.0
"""
# The export continues, after a blank line, with a table of wrist samples for every swing.
SAMPLES = """
Wrist Based Swing Path Metrics
Date,Player,Shot,Swing Phase,Time from Start of Swing,Wrist Rotation,Hand Speed
"12/06/26 11:50:25 AM","A B",1,"Backswing",0.0,10.0,1.0
"12/06/26 11:50:25 AM","A B",1,"Backswing",0.005,11.0,1.2
"""
CSV = HEADER + SWINGS + SAMPLES


def test_per_club_means():
    rows = {r["club"]: r for r in from_csv(CSV)}
    assert set(rows) == {"7i", "driver", "unknown"}
    seven = rows["7i"]
    assert seven["session_date"] == date(2026, 12, 6) and seven["shots"] == 2
    assert seven["hand_speed"] == 15.5 and seven["hand_speed_unit"] == "mph"
    assert seven["backswing_clock"] == 12.25 and seven["tempo_ratio"] == 3.95
    assert seven["wrist_impact_deg"] == -15.0 and seven["plane_backswing_deg"] == 67.0


def test_afternoon_swings_and_backswing_past_twelve():
    """Garmin writes "13:15:38 PM"; a backswing past 12 o'clock is written "1:30"."""
    driver = {r["club"]: r for r in from_csv(CSV)}["driver"]
    assert driver["shots"] == 1 and driver["backswing_clock"] == 13.5


def test_wrist_sample_table_is_not_read_as_swings():
    assert sum(r["shots"] for r in from_csv(CSV)) == 4
    assert sum(r["shots"] for r in from_csv(HEADER + SWINGS)) == 4


def test_other_files_are_not_range_sessions():
    assert from_csv("a,b\n1,2\n") == []
