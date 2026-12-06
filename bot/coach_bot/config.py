"""Settings, all from environment variables (see .env.example)."""

from __future__ import annotations

import os
from datetime import time
from zoneinfo import ZoneInfo

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
_chat = os.environ.get("TELEGRAM_ALLOWED_CHAT_ID", "").strip()
ALLOWED_CHAT_ID: int | None = int(_chat) if _chat else None
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
MODEL_TAGS = os.environ.get("ANTHROPIC_MODEL_TAGS", "claude-haiku-5-5")
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://garmin:garmin@postgres:5432/garmin")
TZ = ZoneInfo(os.environ.get("TZ", "Europe/Amsterdam"))

# Messages before this hour belong to the previous day.
DAY_CUTOFF_HOUR = int(os.environ.get("JOURNAL_DAY_CUTOFF_HOUR", "5"))
# The morning check-in (about yesterday) is sent at the first tick after this time,
# and not after CHECKIN_LATEST: if the laptop wakes up in the evening it is skipped.
_h, _m = os.environ.get("CHECKIN_TIME", "08:30").split(":")
CHECKIN_TIME = time(int(_h), int(_m))
CHECKIN_LATEST = time(14, 0)

# ---- coach (Phase 4/5)
MODEL_COACH = os.environ.get("ANTHROPIC_MODEL_COACH", "claude-sonnet-5-5")
# The brief goes out as soon as last night's data has arrived, from BRIEF_TIME on. If the watch
# has not uploaded by BRIEF_NUDGE the bot says so once; at BRIEF_FALLBACK it sends the brief
# with whatever there is.
BRIEF_TIME = time(7, 0)
BRIEF_NUDGE = time(9, 30)
BRIEF_FALLBACK = time(13, 30)
BRIEF_LATEST = time(14, 0)
WEEKLY_WEEKDAY = 6                # Sunday
WEEKLY_TIME = time(19, 0)
# A pattern claim needs at least this many yes-days and this many no-days.
MIN_PATTERN_DAYS = int(os.environ.get("MIN_PATTERN_DAYS", "5"))
# Optional file with your values and activities, used by the coaching replies.
VALUES_FILE = os.environ.get("VALUES_FILE", "/data/values.yaml")
# Optional: the day the Garmin key expires (YYYY-MM-DD). The bot warns you a week before.
GARMIN_KEY_EXPIRES = os.environ.get("GARMIN_KEY_EXPIRES", "").strip()
