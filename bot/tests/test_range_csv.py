from datetime import date

from coach_bot.range import from_csv

CSV = """Date,Player,Club Name,Brand/Model,Club Type,Spin Rate Type,Tag,Backswing Time,Downswing Time,Target Backswing Time,Target Downswing Time,Tempo,Target Tempo,Backswing Length,Hand Plane (back),Hand Plane (down),Wrist Rotation (top),Wrist Rotation,Max Hand Speed,Max Hand Speed At,Hand Transition
,,,,,,,[sec],[sec],[sec],[sec],,,[clock position],[deg],[deg],[deg],[deg],[mph],[clock position],[deg]
"12/06/26 11:50:25 AM","A B",,,"7 Iron","Estimated","",1.0,0.26,1.2,0.4,3.85,3.0,"12:00",66.0,60.0,112.0,-20.0,15.0,"7:00",5.0
"12/06/26 11:51:01 AM","A B",,,"7 Iron","Estimated","",1.2,0.28,1.2,0.4,4.05,3.0,"12:30",68.0,58.0,122.0,-10.0,16.0,"7:00",7.0
"12/06/26 11:50:25 AM","A B",,,0.005,"",,1.0,0.26,1.2,0.4,3.85,3.0,"12:00",66.0,60.0,112.0,-20.0,15.0,"7:00",5.0
"12/06/26 11:50:25 AM","A B",,,0.0,"",,1.0,0.26,1.2,0.4,3.85,3.0,"12:00",66.0,60.0,112.0,-20.0,15.0,"7:00",5.0
"12/06/26 12:10:00 PM","A B",,,"Driver","Estimated","",1.1,0.30,1.2,0.4,3.60,3.0,"11:00",50.0,45.0,100.0,5.0,18.0,"7:00",5.0
"""


def test_per_club_means():
    rows = {r["club"]: r for r in from_csv(CSV)}
    assert set(rows) == {"7i", "driver"}
    seven = rows["7i"]
    assert seven["session_date"] == date(2026, 12, 6) and seven["shots"] == 2
    assert seven["hand_speed"] == 15.5 and seven["hand_speed_unit"] == "mph"
    assert seven["backswing_clock"] == 12.25 and seven["tempo_ratio"] == 3.95
    assert seven["wrist_impact_deg"] == -15.0 and seven["plane_backswing_deg"] == 67.0
    assert rows["driver"]["shots"] == 1 and rows["driver"]["backswing_clock"] == 11.0


def test_other_files_are_not_range_sessions():
    assert from_csv("a,b\n1,2\n") == []
