"""The fixed list of behaviour names.

Every journal tag is stored under one of these names, so "beer", "wine" and "drinks" all
count as `alcohol` and add up over time. The model is given this list; `canonical()` then
maps whatever it returns (or what you type after /track) onto it. A behaviour that is not
in the list is kept under its own snake_case name.

Loosely modelled on the WHOOP Journal categories. Add lines freely.
"""

from __future__ import annotations

import re

# name: (label shown in Telegram, [other words for the same thing])
VOCABULARY: dict[str, tuple[str, list[str]]] = {
    # substances
    "alcohol": ("Alcohol", ["beer", "beers", "wine", "drinks", "drink", "cocktail", "booze", "drunk"]),
    "caffeine": ("Caffeine", ["coffee", "espresso", "energy_drink", "tea"]),
    "late_caffeine": ("Caffeine after 14:00", ["afternoon_coffee", "late_coffee", "evening_coffee"]),
    "nicotine": ("Nicotine", ["smoking", "cigarette", "cigarettes", "vape", "vaping"]),
    "marijuana": ("Marijuana", ["weed", "cannabis", "joint", "edible"]),
    "sleep_medication": ("Sleep medication", ["sleeping_pill", "melatonin", "zolpidem"]),
    "anti_anxiety_medication": ("Anti-anxiety medication", ["benzo", "xanax", "lorazepam"]),
    "painkiller": ("Painkiller", ["ibuprofen", "paracetamol", "nsaid", "aspirin"]),
    "medication_other": ("Other medication", ["medication", "meds", "antibiotics"]),
    # food and drink
    "late_meal": ("Late meal", ["late_dinner", "ate_late", "late_food", "late_snack"]),
    "heavy_meal": ("Heavy meal", ["big_dinner", "overate", "big_meal"]),
    "added_sugar": ("Added sugar", ["sugar", "dessert", "sweets", "candy"]),
    "takeout": ("Takeout or restaurant", ["restaurant", "fast_food", "ate_out", "delivery"]),
    "fasting": ("Fasting", ["intermittent_fasting", "skipped_meals", "skipped_breakfast"]),
    "low_hydration": ("Drank little water", ["dehydrated", "dehydration"]),
    "good_hydration": ("Drank plenty of water", ["hydration", "hydrated"]),
    # mind
    "stress": ("Stress", ["stressed", "stressful_day"]),
    "work_stress": ("Stress at work", ["stressful_work", "work_pressure", "deadline"]),
    "anxiety": ("Anxiety", ["anxious", "worry", "worried", "panic"]),
    "low_mood": ("Low mood / depressed", ["depression", "depressed", "sad", "down", "low"]),
    "irritability": ("Irritable", ["irritable", "angry", "short_tempered"]),
    "low_motivation": ("Low motivation", ["unmotivated", "no_motivation"]),
    "brain_fog": ("Brain fog", ["foggy", "cant_focus"]),
    "therapy": ("Therapy session", ["therapist", "psychologist"]),
    "meditation": ("Meditation", ["mindfulness", "breathwork", "breathing_exercise"]),
    "social_time": ("Time with family or friends", ["friends", "family", "social", "party"]),
    "socially_drained": ("Socially drained", ["drained", "peopled_out"]),
    # body
    "sick": ("Sick", ["ill", "cold", "flu", "fever", "sickness"]),
    "headache": ("Headache", ["migraine"]),
    "pain": ("Pain", ["back_pain", "sore", "soreness", "muscle_pain", "neck_pain"]),
    "injury": ("Injury", ["injured"]),
    "fatigue": ("Fatigue", ["tired", "exhausted", "low_energy"]),
    "high_libido": ("High libido", ["increased_libido", "horny"]),
    "low_libido": ("Low libido", ["decreased_libido", "no_libido"]),
    "sexual_activity": ("Sex", ["sex", "had_sex"]),
    "masturbation": ("Masturbation", []),
    # day
    "worked_late": ("Worked late", ["work_late", "late_work", "overtime"]),
    "remote_work": ("Worked from home", ["wfh", "home_office"]),
    "commute": ("Commute", ["office_day", "work_commute"]),
    "travel": ("Travel", ["air_travel", "flight", "flew", "jet_lag", "long_drive"]),
    "day_off": ("Day off / vacation", ["vacation", "holiday", "free_day"]),
    "outdoor_time": ("Time outdoors", ["outside", "nature", "walk_outside"]),
    "morning_sunlight": ("Morning sunlight", ["sunlight"]),
    # recovery
    "sauna": ("Sauna", []),
    "cold_exposure": ("Cold shower / ice bath", ["cold_shower", "ice_bath", "cold_plunge"]),
    "massage": ("Massage", ["foam_rolling"]),
    "stretching": ("Stretching", ["yoga", "mobility"]),
    "nap": ("Nap", ["napped", "siesta"]),
    # sleep
    "pet_in_bed": ("Pet in the bed", ["dog_in_bed", "cat_in_bed", "dog_in_bedroom", "cat_in_bedroom",
                                      "animal_in_bed", "slept_with_dog", "slept_with_cat"]),
    "shared_bed": ("Shared the bed", ["partner_in_bed", "slept_with_partner"]),
    "not_own_bed": ("Did not sleep in own bed", ["hotel", "slept_elsewhere", "couch"]),
    "screen_in_bed": ("Screen in bed", ["device_in_bed", "phone_in_bed", "tv_in_bed", "scrolling_in_bed"]),
    "read_in_bed": ("Read in bed", ["reading"]),
    "poor_sleep": ("Slept badly (own impression)", ["slept_badly", "bad_sleep", "bad_night", "slept_poorly", "terrible_sleep"]),
    "good_sleep": ("Slept well (own impression)", ["slept_well", "great_sleep", "good_night"]),
    "late_bedtime": ("Went to bed late", ["late_night", "up_late", "bed_late"]),
    "bad_dream": ("Nightmare", ["nightmare", "bad_dreams"]),
    "woke_at_night": ("Woke up during the night", ["woke_up", "interrupted_sleep", "insomnia"]),
    "noise_at_night": ("Noise at night", ["snoring", "partner_snoring", "noisy"]),
    # supplements
    "magnesium": ("Magnesium", []),
    "creatine": ("Creatine", []),
    "supplement_other": ("Other supplement", ["supplement", "vitamins", "fish_oil", "electrolytes", "cbd"]),
}

_SYNONYMS = {syn: name for name, (_, syns) in VOCABULARY.items() for syn in syns}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.strip().lower()).strip("_")


def canonical(name: str) -> str:
    """Map any spelling onto a vocabulary name; unknown names come back as a slug."""
    s = slug(name)
    if s in VOCABULARY:
        return s
    return _SYNONYMS.get(s, s)


def label(name: str) -> str:
    return VOCABULARY[name][0] if name in VOCABULARY else name.replace("_", " ").capitalize()


def prompt_list() -> str:
    """The vocabulary as the model sees it."""
    return "\n".join(
        f"- {name}: {lbl}" + (f" (also: {', '.join(s.replace('_', ' ') for s in syns)})" if syns else "")
        for name, (lbl, syns) in VOCABULARY.items()
    )
