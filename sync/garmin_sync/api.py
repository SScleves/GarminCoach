"""Thin wrapper around Garmin's official Personal API client.

Adds what the official client leaves to the caller:
  * one forced token refresh when a data call returns 401 before the token expires
  * backoff and retry on 429 (honours Retry-After) and on 5xx / network errors
  * date-range chunking for endpoints with a per-request window limit

The API key is read from a file and never logged.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import requests
from garmin_personal_api import (
    GarminPersonalApiClient,
    HttpError,
    PersonalApiAuthenticator,
)

from . import config

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 6

# Maximum inclusive days per request, from Garmin's Swagger docs.
WINDOW_DAYS = {
    "steps": 28,
    "stress": 28,
    "sleep_summaries": 31,
    "body_battery": 31,
    "hydration": 31,
    # Swagger says "up to 1 year"; stay well below it.
    "daily_summaries": 90,
    # No limit documented for these; use a conservative window.
    "hrv_summaries": 28,
    "activities": 28,
}


def chunks(start: date, end: date, days: int) -> Iterator[tuple[date, date]]:
    """Split an inclusive date range into inclusive windows of at most `days` days."""
    cur = start
    while cur <= end:
        stop = min(cur + timedelta(days=days - 1), end)
        yield cur, stop
        cur = stop + timedelta(days=1)


class Garmin:
    def __init__(
        self,
        key_file: str = config.KEY_FILE,
        token_cache_file: str = config.TOKEN_CACHE_FILE,
    ) -> None:
        self._key_file = Path(key_file)
        self._auth = PersonalApiAuthenticator(bearer_token_cache_file=token_cache_file)
        self._client: GarminPersonalApiClient | None = None

    def _key(self) -> str:
        return self._key_file.read_text(encoding="utf-8").strip()

    def connect(self, force_refresh: bool = False) -> None:
        token = self._auth.obtain_token(self._key(), force_refresh=force_refresh)
        if self._client is None:
            self._client = GarminPersonalApiClient(token.access_token)
        else:
            self._client.update_bearer_token(token.access_token)

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
        self._auth.close()

    def __enter__(self) -> Garmin:
        self.connect()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def client(self) -> GarminPersonalApiClient:
        if self._client is None:
            self.connect()
        assert self._client is not None
        return self._client

    def call(self, fn: Callable[[GarminPersonalApiClient], Any]) -> Any:
        """Run fn(client) with the retry policy. Returns None for 'no data' responses."""
        refreshed = False
        delay = 5.0
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                return fn(self.client)
            except HttpError as exc:
                code = exc.status_code
                if code == 401 and not refreshed:
                    log.warning("401 from Garmin; obtaining a new token once")
                    refreshed = True
                    self.connect(force_refresh=True)
                    continue
                if code == 429 or 500 <= code < 600:
                    if attempt == MAX_ATTEMPTS:
                        raise
                    wait = delay
                    log.warning("HTTP %s from Garmin; retrying in %.0fs", code, wait)
                    time.sleep(wait)
                    delay = min(delay * 2, 300)
                    continue
                raise
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt == MAX_ATTEMPTS:
                    raise
                log.warning("Network error (%s); retrying in %.0fs", type(exc).__name__, delay)
                time.sleep(delay)
                delay = min(delay * 2, 300)
        return None
