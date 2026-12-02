"""Settings, all from environment variables (see .env.example)."""

from __future__ import annotations

import os
from zoneinfo import ZoneInfo

KEY_FILE = os.environ.get("GARMIN_KEY_PATH", "/run/secrets/garmin_personal_api_key")
TOKEN_CACHE_FILE = os.environ.get("GARMIN_TOKEN_CACHE", "/tmp/garmin-bearer-token.json")
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://garmin:garmin@postgres:5432/garmin"
)
BACKFILL_DAYS = int(os.environ.get("BACKFILL_DAYS", "365"))
TZ = ZoneInfo(os.environ.get("TZ", "Europe/Amsterdam"))
MIGRATIONS_DIR = os.environ.get("MIGRATIONS_DIR", "/app/db/migrations")
