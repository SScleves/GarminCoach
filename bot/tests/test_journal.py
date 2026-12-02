from datetime import date, datetime
from zoneinfo import ZoneInfo

from coach_bot import tagger, vocabulary
from coach_bot.dates import entry_date

AMS = ZoneInfo("Europe/Amsterdam")


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=AMS)


def test_before_five_counts_as_previous_day():
    assert entry_date(at(5, 4, 59)) == date(2026, 12, 4)
    assert entry_date(at(5, 0, 0)) == date(2026, 12, 4)


def test_five_o_clock_and_later_is_the_same_day():
    assert entry_date(at(5, 5, 0)) == date(2026, 12, 5)
    assert entry_date(at(5, 23, 59)) == date(2026, 12, 5)


def test_previous_day_crosses_month_boundary():
    assert entry_date(at(1, 2)) == date(2026, 11, 30)


def test_message_about_yesterday_moves_one_more_day_back():
    assert entry_date(at(5, 9), applies_to="yesterday") == date(2026, 12, 4)
    assert entry_date(at(5, 2), applies_to="yesterday") == date(2026, 12, 3)


def test_cutoff_is_configurable():
    assert entry_date(at(5, 3), cutoff_hour=3) == date(2026, 12, 5)


def test_utc_timestamp_must_be_converted_first():
    # 23:30 UTC on the 4th is 00:30 on the 5th in Amsterdam -> belongs to the 4th.
    utc = datetime(2026, 12, 4, 23, 30, tzinfo=ZoneInfo("UTC"))
    assert entry_date(utc.astimezone(AMS)) == date(2026, 12, 4)


def test_synonyms_map_to_one_name():
    assert {vocabulary.canonical(x) for x in ("Beer", "wine", "drinks", "alcohol")} == {"alcohol"}
    assert vocabulary.canonical("dog in bed") == "pet_in_bed"
    assert vocabulary.canonical("Depressed") == "low_mood"
    assert vocabulary.canonical("Kite surfing") == "kite_surfing"   # unknown: kept as a slug


def test_no_synonym_is_claimed_by_two_behaviours():
    seen = {}
    for name, (_, syns) in vocabulary.VOCABULARY.items():
        for s in syns:
            assert s not in vocabulary.VOCABULARY, f"{s} is both a name and a synonym"
            assert seen.setdefault(s, name) == name, f"{s} is under {seen[s]} and {name}"


def test_normalise_and_describe():
    tags = tagger.normalise({
        "behaviors": [
            {"name": "beer", "present": True, "amount": 4.0, "unit": "drinks"},
            {"name": "late_dinner", "present": True, "amount": None, "unit": None},
            {"name": "coffee", "present": False, "amount": None, "unit": None},
        ],
        "feeling": 2, "applies_to": "today", "notes": None,
    })
    assert list(tags["behaviors"]) == ["alcohol", "late_meal", "caffeine"]
    assert tagger.describe(tags) == "alcohol (4 drinks), late meal, no caffeine · feeling 2/5"


def test_feeling_outside_one_to_five_is_dropped():
    tags = tagger.normalise({"behaviors": [], "feeling": 9, "applies_to": "x", "notes": ""})
    assert tags["feeling"] is None and tags["applies_to"] == "today" and tags["notes"] is None
