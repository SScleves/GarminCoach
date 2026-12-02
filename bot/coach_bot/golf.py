"""Golf rounds typed (or photographed) into Telegram -> one row in golf_rounds."""

from __future__ import annotations

import base64
import json
import logging
from datetime import date, timedelta
from typing import Any

import anthropic

from . import config
from .tagger import client

log = logging.getLogger(__name__)

_INT = {"type": ["integer", "null"]}
SCHEMA = {
    "type": "object",
    "properties": {
        "is_golf_round": {"type": "boolean"},
        "days_ago": {"type": "integer"},
        "course": {"type": "string"},
        "holes": {"type": "integer", "enum": [9, 18]},
        "score": _INT, "par": _INT, "putts": _INT,
        "fairways_hit": _INT, "fairways_possible": _INT, "greens_in_reg": _INT,
        "penalties": _INT, "three_putts": _INT, "up_and_downs": _INT, "up_and_down_tries": _INT,
        "course_rating": {"type": ["number", "null"]}, "slope": _INT,
        "hole_scores": {"type": "array", "items": {"type": "integer"}},
        "hole_pars": {"type": "array", "items": {"type": "integer"}},
        "hole_putts": {"type": "array", "items": {"type": "integer"}},
        "notes": {"type": "string"},
    },
    "additionalProperties": False,
}
# The API allows at most 16 nullable fields per schema, so text and list fields use
# "" and [] for "not given" instead of null; to_row() turns those back into None.
SCHEMA["required"] = list(SCHEMA["properties"])

SYSTEM = """You turn a golfer's own description of one round (text, or a photo of a scorecard) \
into numbers. English, Spanish or Dutch.

- Record only what is stated or clearly readable. Anything not given is null (for "course", \
"notes" and the three per-hole lists: an empty string or an empty list). Never estimate.
- "score" is total strokes for the holes played. If only a score relative to par is given \
("+20", "20 over") and par is known, add them; if par is unknown leave score null.
- "holes" is 9 or 18 (default 18 unless the text says 9 or only 9 hole scores are given).
- "fairways_hit" out of "fairways_possible": "6/14 fairways" -> 6 and 14. If only "6 \
fairways" is given, fairways_possible stays null.
- "greens_in_reg": greens reached in par minus 2 strokes or fewer ("GIR").
- "up_and_downs" out of "up_and_down_tries" when given as "3/8 up and downs" or "scrambling 3 of 8".
- "hole_scores": strokes per hole in order, only if every hole played is given. Likewise \
"hole_pars" (par of each hole) and "hole_putts" (putts on each hole), each only when complete.
- "course_rating" and "slope" only if stated (e.g. "CR 70.3, slope 128").
- "days_ago": 0 if played today or not said, 1 for yesterday, and so on.
- "notes": anything else useful in one short sentence (weather, what went wrong), or null.
- "is_golf_round" is false when the input is not about a played round with a score."""


async def parse(text: str, image: bytes | None = None, media_type: str = "image/jpeg"
                ) -> dict[str, Any] | None:
    content: list[dict[str, Any]] = []
    if image is not None:
        content.append({"type": "image", "source": {
            "type": "base64", "media_type": media_type, "data": base64.b64encode(image).decode()}})
    content.append({"type": "text", "text": text or "(scorecard photo, no caption)"})
    try:
        response = await client().messages.create(
            model=config.MODEL_COACH if image is not None else config.MODEL_TAGS,
            max_tokens=3000, system=SYSTEM, messages=[{"role": "user", "content": content}],
            output_config={"format": {"type": "json_schema", "schema": SCHEMA}})
        if response.stop_reason != "end_turn":
            return None
        return json.loads(next(b.text for b in response.content if b.type == "text"))
    except (anthropic.APIError, StopIteration, json.JSONDecodeError) as exc:
        log.warning("Golf parsing failed: %s", type(exc).__name__)
        return None


def to_row(parsed: dict[str, Any], today: date, source_text: str) -> dict[str, Any] | None:
    """Checked and cleaned row for golf_rounds, or None when there is no usable score."""
    if not parsed.get("is_golf_round") or not parsed.get("score"):
        return None
    holes = 9 if parsed.get("holes") == 9 else 18
    row = {k: parsed.get(k) or None if k in ("course", "notes", "hole_scores", "hole_pars", "hole_putts")
           else parsed.get(k) for k in SCHEMA["properties"] if k not in ("is_golf_round", "days_ago")}
    row["holes"] = holes
    row["played_on"] = today - timedelta(days=max(0, min(int(parsed.get("days_ago") or 0), 60)))
    row["source_text"] = source_text[:1000]
    scores = row.get("hole_scores")
    if scores and (len(scores) != holes or sum(scores) != row["score"]):
        scores = row["hole_scores"] = None      # incomplete or inconsistent: keep the total only
    for key in ("hole_pars", "hole_putts"):
        if row.get(key) and len(row[key]) != holes:
            row[key] = None
    row.update({k: v for k, v in derive(scores, row.get("hole_pars"), row.get("hole_putts")).items()
                if row.get(k) is None})
    # Drop numbers that cannot be right, rather than store them.
    limits = {"score": (holes, holes * 10), "par": (27, 80), "putts": (0, holes * 5),
              "fairways_hit": (0, holes), "fairways_possible": (0, holes), "greens_in_reg": (0, holes),
              "penalties": (0, 40), "three_putts": (0, holes), "up_and_downs": (0, holes),
              "up_and_down_tries": (0, holes), "slope": (55, 155)}
    for key, (lo, hi) in limits.items():
        if row.get(key) is not None and not lo <= row[key] <= hi:
            row[key] = None
    if row.get("course_rating") is not None and not 25 <= row["course_rating"] <= 85:
        row["course_rating"] = None
    if row["score"] is None:
        return None
    for made, tries in (("fairways_hit", "fairways_possible"), ("up_and_downs", "up_and_down_tries")):
        if row.get(made) is not None and row.get(tries) is not None and row[made] > row[tries]:
            row[made] = row[tries] = None
    return row


def derive(scores: list[int] | None, pars: list[int] | None, putts: list[int] | None
           ) -> dict[str, int]:
    """Round totals that follow from per-hole numbers.

    A green was hit in regulation when (strokes - putts) <= par - 2, so per-hole score,
    par and putts give greens in regulation without anything extra being typed.
    """
    out: dict[str, int] = {}
    if pars:
        out["par"] = sum(pars)
    if putts:
        out["putts"] = sum(putts)
        out["three_putts"] = sum(p >= 3 for p in putts)
    if scores and pars and putts:
        gir = [s - p <= par - 2 for s, par, p in zip(scores, pars, putts)]
        out["greens_in_reg"] = sum(gir)
        # Scrambling: par or better on holes where the green was missed.
        out["up_and_down_tries"] = sum(not g for g in gir)
        out["up_and_downs"] = sum(s <= par for s, par, g in zip(scores, pars, gir) if not g)
    return out


# World Handicap System, Rule 5.2a: scores on record -> (lowest N used, adjustment).
WHS_TABLE = {3: (1, -2.0), 4: (1, -1.0), 5: (1, 0), 6: (2, -1.0), 7: (2, 0), 8: (2, 0),
             9: (3, 0), 10: (3, 0), 11: (3, 0), 12: (4, 0), 13: (4, 0), 14: (4, 0),
             15: (5, 0), 16: (5, 0), 17: (6, 0), 18: (6, 0), 19: (7, 0), 20: (8, 0)}


def handicap_index(differentials: list[float]) -> float | None:
    """Index estimate from 18-hole differentials, oldest first. Needs at least 3.

    An estimate only: it uses gross scores as typed (no net-double-bogey cap, no
    playing-conditions adjustment, no caps on increases).
    """
    last = differentials[-20:]
    if len(last) < 3:
        return None
    use, adjust = WHS_TABLE[len(last)]
    lowest = sorted(last)[:use]
    return round(sum(lowest) / use + adjust, 1)


def differential(score: int, course_rating: float | None, slope: int | None) -> float | None:
    """World Handicap System score differential: (113 / slope) x (score - course rating).

    Uses the gross score as typed. The official figure caps each hole at net double bogey
    and may apply a playing-conditions adjustment, so this is an approximation.
    """
    if course_rating is None or not slope or score is None:
        return None
    return round(113 / slope * (score - float(course_rating)), 1)


def describe(row: dict[str, Any]) -> str:
    parts = [f"{row['score']}"]
    if row.get("par"):
        diff = row["score"] - row["par"]
        parts[0] += f" ({'+' if diff > 0 else ''}{diff})" if diff else " (level par)"
    if row.get("putts") is not None:
        parts.append(f"{row['putts']} putts")
    if row.get("fairways_hit") is not None:
        of = f"/{row['fairways_possible']}" if row.get("fairways_possible") else ""
        parts.append(f"{row['fairways_hit']}{of} fairways")
    if row.get("greens_in_reg") is not None:
        parts.append(f"{row['greens_in_reg']} greens in regulation")
    if row.get("penalties") is not None:
        parts.append(f"{row['penalties']} penalties")
    if row.get("three_putts") is not None:
        parts.append(f"{row['three_putts']} three-putts")
    d = differential(row["score"], row.get("course_rating"), row.get("slope"))
    if d is not None:
        parts.append(f"differential {d}")
    head = f"{row['holes']} holes" + (f" at {row['course']}" if row.get("course") else "")
    return f"{head}: " + ", ".join(parts)


WANTED = (("par", "par"), ("putts", "putts"), ("fairways_hit", "fairways hit (e.g. 6/14)"),
          ("greens_in_reg", "greens in regulation"), ("penalties", "penalty strokes"))


def missing(row: dict[str, Any]) -> list[str]:
    return [label for key, label in WANTED if row.get(key) is None]
