"""The coach: morning brief, /ask, weekly report and the short coaching replies.

Every text the model writes is built from a `facts` dict assembled here in Python from
the database. The model words the facts; it does not supply them.
"""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import anthropic

from . import config, queries, store, vocabulary
from .tagger import client

log = logging.getLogger(__name__)

CRISIS_TEXT = (
    "That sounds heavy, and I'm a habit bot, not the right help for this.\n"
    "Please talk to a person now: 113 Zelfmoordpreventie, call 113 or 0800-0113 (free, 24/7), "
    "or chat at 113.nl. In immediate danger call 112.\n"
    "Your huisarts can also see you quickly if you say it is urgent."
)
LOW_MOOD_LINE = (
    "Your mood has been low on {n} of the last 14 days. That is the point to book your "
    "huisarts and ask for the POH-GGZ; you can ask for ACT or behavioural activation."
)


def _text(response: Any) -> str:
    return "\n".join(b.text for b in response.content if b.type == "text").strip()


def profile() -> str:
    return store.get_state("profile") or ""


def values_text() -> str:
    path = Path(config.VALUES_FILE)
    try:
        return path.read_text(encoding="utf-8").strip()[:6000] if path.is_file() else ""
    except OSError:
        return ""


# ------------------------------------------------------------------------------ brief

def rhr_alert(days: list[dict[str, Any]], threshold: float = 5, run: int = 3) -> bool:
    """True when resting HR was `threshold`+ bpm above the usual on each of the last `run` days."""
    last = [d for d in days if d.get("resting_hr") is not None and d.get("resting_hr_usual") is not None][-run:]
    return len(last) == run and all(d["resting_hr"] - d["resting_hr_usual"] >= threshold for d in last)


def low_mood_days(journal: list[dict[str, Any]]) -> int:
    """Days with low mood logged yes, or a feeling of 2 or lower."""
    return sum(1 for j in journal
               if "low_mood" in (j.get("yes") or "").split(", ") or (j.get("feeling") or 5) <= 2)


def brief_facts(today: date, days: list[dict[str, Any]], journal: list[dict[str, Any]],
                last_sync: str | None) -> dict[str, Any]:
    """Everything the brief may mention. `days` and `journal` cover the last 14 days."""
    by_date = {d["date"]: d for d in days}
    t = by_date.get(today.isoformat(), {})
    y = by_date.get((today - timedelta(days=1)).isoformat(), {})
    missing = []
    if t.get("hrv_ms") is None and t.get("sleep_hours") is None:
        missing.append("no overnight data for last night (watch not worn, or not synced to the phone yet)")
    elif t.get("recovery") is None:
        missing.append("overnight data is there but there is not enough history for a recovery score")
    if y.get("strain") is None:
        missing.append("no strain for yesterday")
    recent = [j for j in journal if j["date"] >= (today - timedelta(days=2)).isoformat()]
    if not recent:
        missing.append("no journal entries for the last 2 days")
    facts: dict[str, Any] = {
        "date": today.isoformat(), "weekday": today.strftime("%A"), "last_sync": last_sync,
        "today": {k: t[k] for k in ("recovery", "recovery_band", "hrv_ms", "hrv_usual_ms", "resting_hr",
                                    "resting_hr_usual", "sleep_hours", "sleep_usual_hours",
                                    "sleep_deep_min", "sleep_rem_min", "sleep_score") if k in t},
        "yesterday": {k: y[k] for k in ("strain", "load_ratio", "steps", "stress_avg") if k in y},
        "journal_last_2_days": recent,
        "missing": missing,
    }
    if "load_ratio" in t:
        facts["today"]["load_ratio"] = t["load_ratio"]
    if rhr_alert([d for d in days if d["date"] <= today.isoformat()]):
        facts["alert"] = "resting HR has been 5+ bpm above usual for 3 days in a row"
    return facts


def plain_brief(f: dict[str, Any]) -> str:
    """The brief without a model: used when the API is down, and as the reference for tests."""
    t, y = f["today"], f["yesterday"]
    lines = []
    if "recovery" in t:
        lines.append(f"Recovery {t['recovery']} ({t['recovery_band']})")
    if "hrv_ms" in t:
        usual = f" (usual {t['hrv_usual_ms']:.0f})" if "hrv_usual_ms" in t else ""
        rhr = f", resting HR {t['resting_hr']}" if "resting_hr" in t else ""
        if rhr and "resting_hr_usual" in t:
            rhr += f" (usual {t['resting_hr_usual']:.0f})"
        lines.append(f"HRV {t['hrv_ms']} ms{usual}{rhr}")
    if "sleep_hours" in t:
        usual = f" (usual {t['sleep_usual_hours']})" if "sleep_usual_hours" in t else ""
        lines.append(f"Sleep {t['sleep_hours']} h{usual}")
    if "strain" in y:
        lines.append(f"Strain yesterday {y['strain']}")
    if f.get("alert"):
        lines.append("Alert: " + f["alert"])
    lines += ["Missing: " + m for m in f["missing"]]
    return "\n".join(lines) or "No data yet today."


BRIEF_SYSTEM = """You write a personal morning health brief for one person, sent on Telegram.

Hard rules
- Use only the numbers and journal items in the JSON you are given. Never invent or estimate a \
value. If something is listed under "missing", say so plainly in a few words and do not guess it.
- Maximum 6 short lines. Plain text, no markdown, no emoji, no greeting, no sign-off.
- Line order: recovery score and band; HRV and resting HR against the usual values; sleep; \
yesterday's strain; the likely cause if recovery is red or yellow; one concrete suggestion for \
today's training intensity.
- The likely cause may only come from "journal_last_2_days" or from the numbers (short sleep, \
high strain yesterday). Word it as likely, not certain. If nothing in the data explains it, \
say that nothing logged explains it. Skip the cause line when recovery is green.
- Training suggestion: red -> rest or easy movement only; yellow -> moderate, keep intensity \
down; green -> fine to train hard. If load_ratio is above 1.3, lean easier and say why. With \
no recovery score, say you cannot judge and suggest going by feel.
- If "alert" is present, mention it in the cause line.
- You are a habit coach, not a doctor. No diagnoses.
- The profile, if given, is background about the person's goals; use it only to make the \
suggestion fit (for example name their sport)."""


async def morning_brief(today: date) -> tuple[str, dict[str, Any]]:
    start = (today - timedelta(days=14)).isoformat()
    days = queries.get_days(start, today.isoformat())
    journal = queries.get_journal(start, today.isoformat())
    facts = brief_facts(today, days, journal, store.get_state("last_sync_at"))
    text = plain_brief(facts)
    try:
        response = await client().messages.create(
            model=config.MODEL_COACH, max_tokens=4000, system=BRIEF_SYSTEM,
            messages=[{"role": "user", "content":
                       f"Profile: {profile() or '(none)'}\n\nData:\n{json.dumps(facts, ensure_ascii=False)}"}])
        if response.stop_reason == "end_turn" and _text(response):
            text = "\n".join(_text(response).splitlines()[:6])
    except anthropic.APIError as exc:
        log.warning("Brief fell back to the plain version: %s", type(exc).__name__)
    low = low_mood_days(journal)
    if low >= 10 and store.get_state("low_mood_notice") != str(today.isocalendar().week):
        store.set_state("low_mood_notice", str(today.isocalendar().week))
        text += "\n\n" + LOW_MOOD_LINE.format(n=low)
    return text, facts


# -------------------------------------------------------------------------------- ask

ASK_SYSTEM = """You answer one person's questions about their own health data on Telegram.

- Get every number from the tools. Never answer from memory or invent a value. If the tools \
return nothing for what was asked, say the data is not there.
- For "does X affect Y" questions use behavior_effect and always state the day counts \
("5 days with, 9 without"). If `reliable` is false, say clearly that it is too few days to \
conclude anything, and give the numbers only as a first impression.
- A difference between two averages is not proof of cause. Say "on those days", not "because".
- Meal numbers are rough estimates; say so when you use them.
- Keep it short: at most 8 lines, plain text, no markdown tables, no emoji.
- You are a habit coach, not a doctor. For symptoms or medication questions, say to ask a GP.
- Today's date and the state of the Garmin sync are given in the question. If the person asks \
whether the watch has synced, answer from that.
- The person may write casually or with typos; answer what they mean.
- Messages are not always data questions. Greetings, complaints and "did you get X" deserve a \
direct, friendly answer in one to three lines. Check the tools before saying something is or \
is not there (a range or golf session shows up in get_activities once the watch has uploaded).
- What you can do, when asked or when it helps: any plain message about the day is logged as \
a journal entry; /brief, /weekly, /today, /checkin, /patterns, /review, /undo; a meal photo is \
estimated; /golf or a scorecard photo with the caption "golf" stores a round; /range or a \
screenshot of the Garmin Golf range session stores swing numbers.
- Swing numbers (hand speed, tempo, backswing, plane, wrist) do not come from Garmin to this \
server: Garmin only sends the session's time, heart rate and calories. They are stored only \
when the person sends them, by screenshot or by typing them after "range"."""


def sync_status(today: date) -> str:
    """One line on how fresh the data is, so questions about syncing get a real answer."""
    rows = queries.get_days(today.isoformat(), today.isoformat())
    night = any(r.get("hrv_ms") is not None or r.get("sleep_hours") is not None for r in rows)
    return (f"Last successful Garmin sync: {store.get_state('last_sync_at') or 'never'}. "
            f"Last night's sleep and HRV are {'in the database' if night else 'not in the database yet'}. "
            "The server asks Garmin every 15 minutes in the morning and hourly after that; the watch "
            "itself uploads through the Garmin Connect phone app.")


async def ask(question: str, today: date) -> str:
    messages: list[dict[str, Any]] = [{"role": "user", "content":
                                       f"Today is {today:%A} {today.isoformat()}. {sync_status(today)}"
                                       f"\n\n{question}"}]
    try:
        for _ in range(8):
            response = await client().messages.create(
                model=config.MODEL_COACH, max_tokens=4000, system=ASK_SYSTEM,
                tools=queries.TOOLS, messages=messages)
            if response.stop_reason != "tool_use":
                return _text(response) or "I could not produce an answer."
            messages.append({"role": "assistant", "content": response.content})
            results = []
            for block in response.content:
                if block.type == "tool_use":
                    out = json.dumps(queries.run_tool(block.name, dict(block.input)), ensure_ascii=False)
                    results.append({"type": "tool_result", "tool_use_id": block.id, "content": out[:60000]})
            messages.append({"role": "user", "content": results})
        return "That took too many lookups. Try a narrower question."
    except anthropic.APIError as exc:
        log.warning("/ask failed: %s", type(exc).__name__)
        return "I could not reach the model just now. Try again in a minute."


# ----------------------------------------------------------------------------- weekly

WEEKLY_METRICS = ("recovery", "hrv", "sleep_hours", "feeling")


def week_summary(days: list[dict[str, Any]], week_start: date) -> dict[str, Any]:
    """Averages for the 7 days from week_start, next to the 28 days before it."""
    def avg(rows: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
        vals = [r[key] for r in rows if r.get(key) is not None]
        return {"average": round(sum(vals) / len(vals), 1), "days": len(vals)} if vals else None

    a, b = week_start.isoformat(), (week_start + timedelta(days=6)).isoformat()
    before = (week_start - timedelta(days=28)).isoformat()
    this = [d for d in days if a <= d["date"] <= b]
    prev = [d for d in days if before <= d["date"] < a]
    out = {}
    for key in ("recovery", "hrv_ms", "resting_hr", "sleep_hours", "strain", "steps"):
        out[key] = {"this_week": avg(this, key), "previous_4_weeks": avg(prev, key)}
    return out


def weekly_facts(today: date) -> dict[str, Any]:
    week_start = today - timedelta(days=6)
    days = queries.get_days((week_start - timedelta(days=28)).isoformat(), today.isoformat())
    patterns, waiting = [], []
    for b in queries.list_behaviors():
        if b.get("yes_days", 0) >= config.MIN_PATTERN_DAYS and b.get("no_days", 0) >= config.MIN_PATTERN_DAYS:
            for metric in WEEKLY_METRICS:
                effect = queries.behavior_effect(b["behavior"], metric, lag_days=0 if metric == "feeling" else 1)
                if effect["reliable"]:
                    patterns.append(effect)
        else:
            waiting.append({"behavior": b["behavior"], "yes_days": b.get("yes_days", 0),
                            "no_days": b.get("no_days", 0)})
    patterns.sort(key=lambda e: -abs(e.get("difference_yes_minus_no", 0)))
    return {
        "week": f"{week_start.isoformat()} to {today.isoformat()}",
        "summary": week_summary(days, week_start),
        "activities": queries.get_activities(week_start.isoformat(), today.isoformat()),
        "journal_days_this_week": len(queries.get_journal(week_start.isoformat(), today.isoformat())),
        "patterns": patterns[:12],
        "min_days_needed_per_side": config.MIN_PATTERN_DAYS,
        "behaviors_without_enough_days_yet": waiting[:15],
    }


WEEKLY_SYSTEM = """You write a weekly review for one person, sent on Telegram on Sunday evening.

- Use only the JSON you are given. Never invent a number.
- Part 1, "This week": 3-4 lines comparing this week's averages with the previous 4 weeks, each \
with the number of days it is based on. Skip a metric that has no data.
- Part 2, "Patterns": for each item in "patterns" worth mentioning (largest differences first, \
at most 5), one line in this form: "Alcohol: next-day recovery 41 vs 58 (6 days with, 11 \
without)". lag_days 1 means the next day, 0 the same day. Say "on those days", never "because". \
Small differences (under about 5% of the value) are not worth a line.
- If "patterns" is empty, say that no behaviour has enough days yet (each needs \
min_days_needed_per_side yes-days and no-days with data), and name the two or three closest \
from "behaviors_without_enough_days_yet" with their counts.
- Part 3: one suggestion for next week that follows from the data, or none if the data does \
not support one.
- At most 14 short lines in total. Plain text, no markdown, no emoji. Not a doctor; no diagnoses.
- If the profile mentions values or meaning, end with one reflective question about the \
week (what did you make, who did you show up for, what hard thing did you face well)."""


async def weekly_report(today: date) -> str:
    facts = weekly_facts(today)
    try:
        response = await client().messages.create(
            model=config.MODEL_COACH, max_tokens=6000, system=WEEKLY_SYSTEM,
            messages=[{"role": "user", "content":
                       f"Profile: {profile() or '(none)'}\n\nData:\n{json.dumps(facts, ensure_ascii=False)}"}])
        if _text(response):
            return _text(response)
    except anthropic.APIError as exc:
        log.warning("Weekly report failed: %s", type(exc).__name__)
    return "Weekly review: I could not reach the model. Use /weekly to try again."


# ----------------------------------------------------------------------------- skills

SKILLS = {
    "activate": """Behavioural activation. The person feels low, flat or unmotivated. Do not \
discuss the feeling. Offer exactly two small activities of about 20 minutes, taken from their \
values file if one is given (otherwise ask them to name one small thing they could do in the \
next hour). Ask them to pick one and a time today. If today's recovery band is red, offer \
gentle versions (a walk, stretching) rather than hard training.""",
    "defuse": """ACT defusion. The person stated a harsh thought about themselves as a fact. \
Restate it once as "You're having the thought that ...". Then ask what they would do in the \
next hour if that thought had no vote. Do not argue with the thought or reassure.""",
    "control": """Stoic dichotomy of control. The person is worried about an outcome or a \
decision. Split it into two short lists drawn only from what they wrote: what is up to them, \
and what is not. Then ask for one action today from the first list.""",
    "meaning": """Frankl. The person questions the point of things. Do not answer the question \
for them. Ask one of: what did you make this week, who did you show up for, or what hard thing \
did you face well. Refer to one of their values if a values file is given.""",
}

SKILL_SYSTEM = """You are a habit coach replying to one journal message on Telegram. You are \
not a therapist and this is not treatment: no diagnoses, no interpretation of their past, no \
medication talk.

Follow the method below exactly and nothing else. At most 4 short lines. Plain text, no \
markdown, no emoji. Direct and warm, no pep talk, no praise. Reply in the language the person \
wrote in.

Method:
{method}"""


async def skill_reply(skill: str, message: str, today: date) -> str | None:
    method = SKILLS.get(skill)
    if method is None:
        return None
    day = queries.get_days(today.isoformat(), today.isoformat())
    band = day[0].get("recovery_band", "unknown") if day else "unknown"
    context = (f"Profile: {profile() or '(none)'}\n\nValues file:\n{values_text() or '(none)'}\n\n"
               f"Today's recovery band: {band}\n\nRecent exchange:\n{store.recent_chat()}\n\n"
               f"Message to answer:\n{message}")
    try:
        response = await client().messages.create(
            model=config.MODEL_COACH, max_tokens=3000,
            system=SKILL_SYSTEM.format(method=method),
            messages=[{"role": "user", "content": context}])
        return "\n".join(_text(response).splitlines()[:5]) or None
    except anthropic.APIError as exc:
        log.warning("Skill reply failed: %s", type(exc).__name__)
        return None


REVIEW_TEXT = ("Evening review, three questions. Answer in one message:\n"
               "1. What did I do well today?\n"
               "2. Where did I fall short of what I control?\n"
               "3. What will I do differently tomorrow?")


def describe_behaviors_waiting() -> str:
    rows = queries.list_behaviors()
    if not rows:
        return "Nothing logged yet."
    need = config.MIN_PATTERN_DAYS
    return "\n".join(f"• {vocabulary.label(r['behavior'])}: {r.get('yes_days', 0)} yes, "
                     f"{r.get('no_days', 0)} no (needs {need} of each)" for r in rows[:20])
