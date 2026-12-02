"""Meal photo or description -> a rough calorie and macro estimate.

These are estimates from a picture: portion size, oil and sauces are invisible, so the
real value can easily be 30% off. Every reply and every stored row carries a range.
"""

from __future__ import annotations

import base64
import json
import logging
from typing import Any

import anthropic

from . import config
from .tagger import client

log = logging.getLogger(__name__)

_INT = {"type": ["integer", "null"]}
SCHEMA = {
    "type": "object",
    "properties": {
        "is_food": {"type": "boolean"},
        "description": {"type": ["string", "null"]},
        "kcal": _INT, "kcal_low": _INT, "kcal_high": _INT,
        "protein_g": _INT, "carbs_g": _INT, "fat_g": _INT,
    },
    "additionalProperties": False,
}
SCHEMA["required"] = list(SCHEMA["properties"])

SYSTEM = """You estimate the energy and macronutrients of one meal from a photo and/or a short \
description, for a personal food log.

- "description": what the meal is, in under 12 words.
- "kcal" is your best single estimate for the whole portion shown or described; "kcal_low" and \
"kcal_high" are an honest range. Make the range wide when portion size, cooking fat or sauces \
cannot be seen. If the caption gives weights or amounts, use them and narrow the range.
- protein_g, carbs_g, fat_g for the same portion.
- "is_food" is false if this is not food or drink; then every other field is null."""


async def estimate(text: str, image: bytes | None = None, media_type: str = "image/jpeg"
                   ) -> dict[str, Any] | None:
    content: list[dict[str, Any]] = []
    if image is not None:
        content.append({"type": "image", "source": {
            "type": "base64", "media_type": media_type, "data": base64.b64encode(image).decode()}})
    content.append({"type": "text", "text": text or "(no caption)"})
    try:
        response = await client().messages.create(
            model=config.MODEL_COACH, max_tokens=3000, system=SYSTEM,
            messages=[{"role": "user", "content": content}],
            output_config={"format": {"type": "json_schema", "schema": SCHEMA}})
        if response.stop_reason != "end_turn":
            return None
        return json.loads(next(b.text for b in response.content if b.type == "text"))
    except (anthropic.APIError, StopIteration, json.JSONDecodeError) as exc:
        log.warning("Meal estimate failed: %s", type(exc).__name__)
        return None


def describe(m: dict[str, Any]) -> str:
    rng = f" (range {m['kcal_low']}–{m['kcal_high']})" if m.get("kcal_low") and m.get("kcal_high") else ""
    macros = ", ".join(f"{label} ~{m[key]} g" for key, label in
                       (("protein_g", "protein"), ("carbs_g", "carbs"), ("fat_g", "fat"))
                       if m.get(key) is not None)
    return f"{m.get('description') or 'Meal'}: about {m.get('kcal')} kcal{rng}. {macros}. Estimate from the photo, not a measurement."
