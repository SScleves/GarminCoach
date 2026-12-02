"""Free text -> tags, with one Anthropic API call per message.

Only the message text and the local clock time are sent. Nothing from the database is.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any

import anthropic

from . import config, vocabulary

log = logging.getLogger(__name__)

SCHEMA = {
    "type": "object",
    "properties": {
        "behaviors": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "present": {"type": "boolean"},
                    "amount": {"type": ["number", "null"]},
                    "unit": {"type": ["string", "null"]},
                },
                "required": ["name", "present", "amount", "unit"],
                "additionalProperties": False,
            },
        },
        "feeling": {"type": ["integer", "null"]},
        "applies_to": {"type": "string", "enum": ["today", "yesterday"]},
        "notes": {"type": ["string", "null"]},
        "skill": {"type": "string", "enum": ["none", "activate", "defuse", "control", "meaning", "crisis"]},
    },
    "required": ["behaviors", "feeling", "applies_to", "notes", "skill"],
    "additionalProperties": False,
}

SYSTEM = f"""You turn one personal health-journal message into structured tags. The message \
may be in English, Spanish or Dutch. You only extract; you never give advice.

Rules
- Record only what the message states. Never infer a behaviour that is not mentioned.
- "name" must be one of the names below whenever one fits. Only if nothing fits, invent a \
short snake_case English name.
- "present" is true when the person did or felt it. Use false only when the message \
explicitly denies that same thing ("no coffee today" -> caffeine, present false). Never add \
a behaviour with present false because something else or its opposite was mentioned: \
"went to bed early" produces no tag at all, and "exercised" does not produce "stretching".
- Workouts are recorded by the watch; do not tag exercise itself.
- "amount" and "unit" only when the message gives a number ("4 beers" -> amount 4, unit \
"drinks"; "2 coffees" -> amount 2, unit "cups"). Otherwise null.
- "feeling" is how the person says they feel overall, 1 (terrible) to 5 (great). Null \
unless the message says something about it.
- "applies_to" is "yesterday" only when the message explicitly talks about yesterday or \
last night's evening ("yesterday I had...", "last night we went out"). Otherwise "today".
- "notes": one short sentence with anything relevant that is not covered by a tag, or null.

- "skill" decides whether the coach should answer with more than "logged". Almost every \
message is "none". Choose another value only when the message clearly fits:
  - "activate": the person says they feel low, flat, empty or unmotivated right now.
  - "defuse": the person states a harsh judgement about themselves as a fact ("I'm useless").
  - "control": the person is worried about an outcome or a decision they are facing.
  - "meaning": the person questions the point of what they are doing ("what's the point").
  - "crisis": any mention of wanting to die, self-harm, or not wanting to be here.
  A plain report of yesterday ("slept badly, was stressed") is "none".

Behaviour names
{vocabulary.prompt_list()}"""

SKILL_NAMES = ("activate", "defuse", "control", "meaning", "crisis")

_client: anthropic.AsyncAnthropic | None = None


def client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic(api_key=config.ANTHROPIC_API_KEY)
    return _client


def normalise(parsed: dict[str, Any]) -> dict[str, Any]:
    """Model output -> the shape stored in journal_entries.tags (plus applies_to)."""
    behaviors: dict[str, dict[str, Any]] = {}
    for b in parsed.get("behaviors") or []:
        name = vocabulary.canonical(b.get("name") or "")
        if not name:
            continue
        behaviors[name] = {"present": bool(b.get("present")), "amount": b.get("amount"),
                           "unit": b.get("unit")}
    feeling = parsed.get("feeling")
    if not isinstance(feeling, int) or not 1 <= feeling <= 5:
        feeling = None
    return {
        "behaviors": behaviors,
        "feeling": feeling,
        "notes": parsed.get("notes") or None,
        "applies_to": "yesterday" if parsed.get("applies_to") == "yesterday" else "today",
        "skill": parsed.get("skill") if parsed.get("skill") in SKILL_NAMES else "none",
    }


async def extract(text: str, local_ts: datetime) -> dict[str, Any] | None:
    """Tags for one message, or None when the API call failed (the entry is retried later)."""
    try:
        response = await client().messages.create(
            model=config.MODEL_TAGS,
            max_tokens=1500,
            # Plain extraction: no thinking needed, which keeps it fast and cheap.
            thinking={"type": "disabled"},
            system=SYSTEM,
            messages=[{"role": "user", "content":
                       f"Local time: {local_ts:%A %H:%M}\n\nMessage:\n{text}"}],
            output_config={"format": {"type": "json_schema", "schema": SCHEMA}},
        )
        if response.stop_reason != "end_turn":
            log.warning("Tagging stopped with stop_reason=%s", response.stop_reason)
            return None
        raw = next(b.text for b in response.content if b.type == "text")
        return normalise(json.loads(raw))
    except (anthropic.APIError, StopIteration, json.JSONDecodeError) as exc:
        log.warning("Tagging failed: %s", type(exc).__name__)
        return None


def describe(tags: dict[str, Any]) -> str:
    """'alcohol (4 drinks), late meal, no caffeine · feeling 2/5'"""
    parts = []
    for name, b in tags.get("behaviors", {}).items():
        lbl = vocabulary.label(name).lower()
        if not b.get("present"):
            parts.append(f"no {lbl}")
        elif b.get("amount") is not None:
            amount = b["amount"]
            amount = int(amount) if float(amount).is_integer() else amount
            parts.append(f"{lbl} ({amount}{' ' + b['unit'] if b.get('unit') else ''})")
        else:
            parts.append(lbl)
    out = ", ".join(parts)
    if tags.get("feeling"):
        out += (" · " if out else "") + f"feeling {tags['feeling']}/5"
    return out
