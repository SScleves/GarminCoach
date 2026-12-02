"""Fetch a date range from Garmin and upsert it. Safe to run repeatedly."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

import psycopg

from . import config, db, scoring, transform
from .api import WINDOW_DAYS, Garmin, chunks

log = logging.getLogger(__name__)

ACTIVITY_PAGE = 100


def today() -> date:
    return datetime.now(config.TZ).date()


def sync_range(conn: psycopg.Connection, g: Garmin, start: date, end: date) -> dict[str, int]:
    counts = {"daily": 0, "hrv": 0, "sleep": 0, "activities": 0}

    for a, b in chunks(start, end, WINDOW_DAYS["daily_summaries"]):
        resp = g.call(lambda c, a=a, b=b: c.get_daily_summaries(a, b)) or {}
        for e in resp.get("data") or []:
            if e.get("calendarDate"):
                db.upsert_daily(conn, e["calendarDate"], transform.daily_summary(e),
                                "daily_summary", e)
                counts["daily"] += 1

    for a, b in chunks(start, end, WINDOW_DAYS["hrv_summaries"]):
        resp = g.call(lambda c, a=a, b=b: c.get_daily_hrv_summaries(a, b)) or {}
        for e in resp.get("hrvSummaries") or []:
            if e.get("calendarDate"):
                db.upsert_daily(conn, e["calendarDate"], transform.hrv_summary(e), "hrv", e)
                counts["hrv"] += 1

    for a, b in chunks(start, end, WINDOW_DAYS["sleep_summaries"]):
        resp = g.call(lambda c, a=a, b=b: c.get_daily_sleep_summaries(a, b)) or []
        for e in resp:
            if e.get("calendarDate"):
                db.upsert_daily(conn, e["calendarDate"], transform.sleep_summary(e), "sleep", e)
                counts["sleep"] += 1

    for a, b in chunks(start, end, WINDOW_DAYS["activities"]):
        offset = 0
        while True:
            page = g.call(lambda c, a=a, b=b, o=offset: c.search_activities(
                start=o, limit=ACTIVITY_PAGE, start_date=a, end_date=b)) or []
            for act in page:
                db.upsert_activity(conn, transform.activity(act), act)
                counts["activities"] += 1
            if len(page) < ACTIVITY_PAGE:
                break
            offset += ACTIVITY_PAGE
    return counts


def run_sync(days: int | None = None) -> None:
    """Catch-up sync, or a forced backfill of `days` days when given.

    Catch-up range: (last stored date - 2 days) .. today. With an empty database, or when
    BACKFILL_DAYS was raised above what has been backfilled before, the range is
    (today - BACKFILL_DAYS) .. today.
    """
    with db.connect() as conn, db.sync_lock(conn):
        end = today()
        done = int(db.get_state(conn, "backfilled_days") or 0)
        last = db.last_stored_date(conn)
        if days is None and (last is None or done < config.BACKFILL_DAYS):
            days = config.BACKFILL_DAYS
        if days is not None:
            start = end - timedelta(days=days)
            log.info("Backfill: %s .. %s (%d days)", start, end, days)
        else:
            start = min(last, end) - timedelta(days=2)  # type: ignore[type-var]
            log.info("Catch-up: %s .. %s", start, end)
        with Garmin() as g:
            counts = sync_range(conn, g, start, end)
        if days is not None and days > done:
            db.set_state(conn, "backfilled_days", str(days))
        db.set_state(conn, "last_sync_at", datetime.now(config.TZ).isoformat(timespec="seconds"))
        log.info("Sync done: %s", counts)
        run_scoring(conn)


def run_scoring(conn: psycopg.Connection) -> None:
    """Recompute daily_scores for every stored day (cheap: a few hundred rows)."""
    days, acts = db.load_for_scoring(conn, str(config.TZ))
    scores = scoring.compute_all(days, acts)
    db.replace_scores(conn, scores)
    log.info("Scores: %d days, %d with recovery", len(scores),
             sum(s["recovery"] is not None for s in scores))
