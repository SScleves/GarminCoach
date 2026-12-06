"""Driving-range swing metrics typed (or photographed) into Telegram -> range_entries.

The watch shows hand speed, backswing length, wrist rotation, swing plane and tempo per
shot and per club. Garmin's API does not return them, so you send the averages after a
session, one club per line or all in one message.
"""

from __future__ import annotations

import base64
import csv
import io
import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

import anthropic

from . import config
from .tagger import client

log = logging.getLogger(__name__)

_NUM = {"type": ["number", "null"]}
SCHEMA = {
    "type": "object",
    "properties": {
        "is_range_session": {"type": "boolean"},
        "days_ago": {"type": "integer"},
        "notes": {"type": "string"},
        "clubs": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "club": {"type": "string"},
                    "shots": {"type": ["integer", "null"]},
                    "hand_speed": _NUM,
                    "hand_speed_unit": {"type": "string"},
                    "backswing_clock": _NUM,
                    "wrist_top_deg": _NUM,
                    "wrist_impact_deg": _NUM,
                    "plane_backswing_deg": _NUM,
                    "plane_downswing_deg": _NUM,
                    "plane_transition_deg": _NUM,
                    "tempo_ratio": _NUM,
                    "backswing_s": _NUM,
                    "downswing_s": _NUM,
                },
                "additionalProperties": False,
            },
        },
    },
    "additionalProperties": False,
}
SCHEMA["required"] = list(SCHEMA["properties"])
SCHEMA["properties"]["clubs"]["items"]["required"] = list(SCHEMA["properties"]["clubs"]["items"]["properties"])

SYSTEM = """You turn a golfer's notes (or a screenshot) from a driving-range session into numbers. \
The numbers come from a Garmin watch's range mode. English, Spanish or Dutch.

- One item in "clubs" per club mentioned. If no club is named, use "unknown".
- Record only what is stated or clearly readable. Anything not given is null (or "" for text). \
Never estimate, and never copy one club's value to another.
- "club": as written, e.g. "driver", "7 iron", "pitching wedge", "3 wood", "hybrid".
- "shots": number of swings with that club, if given.
- "hand_speed": peak hand speed as a number; "hand_speed_unit" as written (mph, km/h, m/s) or "".
- "backswing_clock": backswing length as a clock position in decimal hours: "10:30" -> 10.5, \
"11 o'clock" -> 11, "9:45" -> 9.75.
- "wrist_top_deg" / "wrist_impact_deg": lead-wrist rotation in degrees at the top of the \
backswing and at impact. Keep the sign if one is given.
- "plane_backswing_deg" / "plane_downswing_deg": swing-plane angle to the ground in degrees for \
the backswing and the downswing; "plane_transition_deg": the transition angle between them. \
"plane 45/52" means backswing 45, downswing 52.
- "tempo_ratio": backswing-to-downswing ratio as one number: "3.1:1" or "tempo 3.1" -> 3.1. \
"backswing_s" and "downswing_s": the two times in seconds if given ("0.9 / 0.3").
- "days_ago": 0 if the session was today or not said, 1 for yesterday, and so on.
- "notes": anything else useful in one short sentence, or "".
- "is_range_session" is false when the input contains no swing numbers at all."""

FIELDS = ("shots", "hand_speed", "backswing_clock", "wrist_top_deg", "wrist_impact_deg",
          "plane_backswing_deg", "plane_downswing_deg", "plane_transition_deg", "tempo_ratio",
          "backswing_s", "downswing_s")
# Values outside these bounds cannot be right and are dropped.
LIMITS = {"shots": (1, 500), "hand_speed": (1, 150), "backswing_clock": (6, 14),
          "wrist_top_deg": (-180, 180), "wrist_impact_deg": (-180, 180),
          "plane_backswing_deg": (0, 90), "plane_downswing_deg": (0, 90),
          "plane_transition_deg": (-90, 90), "tempo_ratio": (1, 6),
          "backswing_s": (0.2, 3), "downswing_s": (0.1, 1.5)}

_WORDS = {"driver": "driver", "dr": "driver", "1w": "driver", "putter": "putter", "hybrid": "hybrid",
          "rescue": "hybrid", "pitching": "pw", "pw": "pw", "gap": "gw", "gw": "gw", "aw": "gw",
          "approach": "gw", "sand": "sw", "sw": "sw", "lob": "lw", "lw": "lw", "unknown": "unknown"}


def club_name(text: str) -> str:
    """'7 iron', '7i', 'Iron 7' -> '7i'; '3 wood' -> '3w'; 'pitching wedge' -> 'pw'; '56' -> '56deg'."""
    s = text.strip().lower()
    number = re.search(r"\d+", s)
    if number and re.search(r"iron|ijzer|hierro|\d\s*i\b|\bi\s*\d", s):
        return f"{number.group()}i"
    if number and re.search(r"wood|hout|madera|\d\s*w\b", s):
        return "driver" if number.group() == "1" else f"{number.group()}w"
    if number and re.search(r"hybrid|rescue|\d\s*h\b", s):
        return f"{number.group()}h"
    for word, name in _WORDS.items():
        if re.search(rf"\b{word}\b", s):
            return name
    if number and 40 <= int(number.group()) <= 64:
        return f"{number.group()}deg"
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_") or "unknown"


async def parse(text: str, image: bytes | None = None, media_type: str = "image/jpeg"
                ) -> dict[str, Any] | None:
    content: list[dict[str, Any]] = []
    if image is not None:
        content.append({"type": "image", "source": {
            "type": "base64", "media_type": media_type, "data": base64.b64encode(image).decode()}})
    content.append({"type": "text", "text": text or "(screenshot, no caption)"})
    try:
        response = await client().messages.create(
            model=config.MODEL_COACH if image is not None else config.MODEL_TAGS,
            max_tokens=4000, system=SYSTEM, messages=[{"role": "user", "content": content}],
            output_config={"format": {"type": "json_schema", "schema": SCHEMA}})
        if response.stop_reason != "end_turn":
            return None
        return json.loads(next(b.text for b in response.content if b.type == "text"))
    except (anthropic.APIError, StopIteration, json.JSONDecodeError) as exc:
        log.warning("Range parsing failed: %s", type(exc).__name__)
        return None


def to_rows(parsed: dict[str, Any], today: date, source_text: str) -> list[dict[str, Any]]:
    """Checked rows for range_entries. Clubs without a single usable number are left out."""
    if not parsed.get("is_range_session"):
        return []
    day = today - timedelta(days=max(0, min(int(parsed.get("days_ago") or 0), 60)))
    rows = []
    for c in parsed.get("clubs") or []:
        row: dict[str, Any] = {"session_date": day, "club": club_name(c.get("club") or "unknown"),
                               "hand_speed_unit": (c.get("hand_speed_unit") or "").strip() or None,
                               "notes": (parsed.get("notes") or "").strip() or None,
                               "source_text": source_text[:1000]}
        for key in FIELDS:
            value = c.get(key)
            lo, hi = LIMITS[key]
            row[key] = value if value is not None and lo <= value <= hi else None
        if any(row[k] is not None for k in FIELDS if k != "shots"):
            rows.append(row)
    return rows


def clock(value: float) -> str:
    """10.5 -> '10:30'"""
    hours = int(value)
    return f"{hours}:{round((value - hours) * 60):02d}"


def describe(row: dict[str, Any]) -> str:
    parts = []
    if row.get("hand_speed") is not None:
        parts.append(f"hand speed {float(row['hand_speed']):g}" + (f" {row['hand_speed_unit']}" if row.get("hand_speed_unit") else ""))
    if row.get("backswing_clock") is not None:
        parts.append(f"backswing {clock(float(row['backswing_clock']))}")
    if row.get("tempo_ratio") is not None:
        parts.append(f"tempo {float(row['tempo_ratio']):g}:1")
    if row.get("plane_backswing_deg") is not None or row.get("plane_downswing_deg") is not None:
        back, down = row.get("plane_backswing_deg"), row.get("plane_downswing_deg")
        parts.append("plane " + "/".join(f"{float(v):g}°" for v in (back, down) if v is not None))
    if row.get("plane_transition_deg") is not None:
        parts.append(f"transition {float(row['plane_transition_deg']):g}°")
    if row.get("wrist_top_deg") is not None or row.get("wrist_impact_deg") is not None:
        top, imp = row.get("wrist_top_deg"), row.get("wrist_impact_deg")
        parts.append("wrist " + ", ".join(f"{label} {float(v):g}°" for label, v in (("top", top), ("impact", imp)) if v is not None))
    shots = f" ({row['shots']} shots)" if row.get("shots") else ""
    return f"{row['club']}{shots}: " + ", ".join(parts)


# ------------------------------------------------------------ Garmin Golf CSV export

CSV_NOTE = "Garmin Golf CSV"
# CSV column -> range_entries column. One CSV row is one swing; a club's row is the mean.
_CSV_COLUMNS = {"Max Hand Speed": "hand_speed", "Backswing Length": "backswing_clock",
                "Wrist Rotation (top)": "wrist_top_deg", "Wrist Rotation": "wrist_impact_deg",
                "Hand Plane (back)": "plane_backswing_deg", "Hand Plane (down)": "plane_downswing_deg",
                "Hand Transition": "plane_transition_deg", "Tempo": "tempo_ratio",
                "Backswing Time": "backswing_s", "Downswing Time": "downswing_s"}
_ROUND = {"backswing_clock": 2, "tempo_ratio": 2, "backswing_s": 2, "downswing_s": 2}


def _csv_number(key: str, raw: str) -> float | None:
    raw = (raw or "").strip()
    try:
        if key == "backswing_clock":
            hours, _, minutes = raw.partition(":")
            # The clock face wraps: a swing past 12:00 is written "1:00", stored as 13.0.
            return int(hours) + (12 if int(hours) < 6 else 0) + int(minutes or 0) / 60
        return float(raw)
    except ValueError:
        return None


def _csv_day(raw: str) -> date | None:
    """Garmin writes the hour on a 24-hour clock and still adds AM/PM ("13:15:38 PM")."""
    raw = raw.strip()
    for text, fmt in ((raw, "%m/%d/%y %I:%M:%S %p"), (raw.rsplit(" ", 1)[0], "%m/%d/%y %H:%M:%S")):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def from_csv(text: str) -> list[dict[str, Any]]:
    """Rows for range_entries from the Garmin Golf app's "Driving Range" CSV export: one row
    per day and club, each number the mean over that club's swings. [] when it is not that file."""
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or "Club Type" not in lines[0] or "Max Hand Speed" not in lines[0]:
        return []
    header = next(csv.reader([lines[0]]))
    units = dict(zip(header, next(csv.reader([lines[1]])))) if len(lines) > 1 else {}
    unit = units.get("Max Hand Speed", "").strip("[] ") or None
    groups: dict[tuple[date, str], dict[str, list[float]]] = {}
    # The swing table ends at the first blank line; a second table of wrist samples follows.
    end = next((i for i in range(2, len(lines)) if not lines[i].strip()), len(lines))
    for rec in csv.DictReader(io.StringIO("\n".join(lines[2:end])), fieldnames=header):
        day = _csv_day(rec.get("Date") or "")
        if day is None:
            continue
        raw_club = (rec.get("Club Type") or "").strip()
        if re.fullmatch(r"-?\d+(\.\d+)?", raw_club):
            continue  # the file continues with per-swing time samples; those rows carry a number here
        # A swing recorded without a club selected on the watch is kept, not dropped.
        club = club_name(raw_club) if raw_club else "unknown"
        values = groups.setdefault((day, club), {k: [] for k in FIELDS})
        values["shots"].append(1)
        for column, key in _CSV_COLUMNS.items():
            number = _csv_number(key, rec.get(column) or "")
            lo, hi = LIMITS[key]
            if number is not None and lo <= number <= hi:
                values[key].append(number)
    rows = []
    for (day, club), values in sorted(groups.items()):
        row: dict[str, Any] = {"session_date": day, "club": club, "hand_speed_unit": unit,
                               "notes": CSV_NOTE, "source_text": lines[0][:1000],
                               "shots": len(values["shots"])}
        for key in FIELDS[1:]:
            v = values[key]
            row[key] = round(sum(v) / len(v), _ROUND.get(key, 1)) if v else None
        rows.append(row)
    return rows
