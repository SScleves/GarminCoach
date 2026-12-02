"""Postgres access: migrations, upserts, sync state."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

import psycopg
import psycopg.rows
from psycopg import sql
from psycopg.types.json import Jsonb

from . import config

log = logging.getLogger(__name__)

# Arbitrary constant: one sync at a time across all containers.
SYNC_LOCK_ID = 7305001


def connect() -> psycopg.Connection:
    return psycopg.connect(config.DATABASE_URL, autocommit=True)


def migrate(conn: psycopg.Connection, migrations_dir: str = config.MIGRATIONS_DIR) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
    )
    done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
    for path in sorted(Path(migrations_dir).glob("*.sql")):
        if path.name in done:
            continue
        log.info("Applying migration %s", path.name)
        with conn.transaction():
            conn.execute(path.read_text(encoding="utf-8"))  # type: ignore[arg-type]
            conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))


@contextmanager
def sync_lock(conn: psycopg.Connection):
    """Session-level advisory lock so a manual backfill and the scheduler never overlap."""
    conn.execute("SELECT pg_advisory_lock(%s)", (SYNC_LOCK_ID,))
    try:
        yield
    finally:
        conn.execute("SELECT pg_advisory_unlock(%s)", (SYNC_LOCK_ID,))


def upsert_daily(
    conn: psycopg.Connection,
    day: str,
    columns: dict[str, Any],
    raw_key: str,
    raw_value: Any,
) -> None:
    """Upsert one source's columns for a day. Other sources' columns are left alone."""
    names = list(columns)
    query = sql.SQL(
        "INSERT INTO daily_health (date, {cols}, raw) VALUES (%s, {vals}, %s) "
        "ON CONFLICT (date) DO UPDATE SET {sets}, "
        "raw = daily_health.raw || EXCLUDED.raw, updated_at = now()"
    ).format(
        cols=sql.SQL(", ").join(map(sql.Identifier, names)),
        vals=sql.SQL(", ").join(sql.Placeholder() * len(names)),
        sets=sql.SQL(", ").join(
            sql.SQL("{c} = EXCLUDED.{c}").format(c=sql.Identifier(n)) for n in names
        ),
    )
    conn.execute(query, [day, *columns.values(), Jsonb({raw_key: raw_value})])


def upsert_activity(conn: psycopg.Connection, row: dict[str, Any], raw: Any) -> None:
    conn.execute(
        """
        INSERT INTO activities (activity_id, start_time, name, type, duration_s, distance_m,
                                avg_hr, max_hr, kcal, hr_zone_seconds, raw)
        VALUES (%(activity_id)s, %(start_time)s, %(name)s, %(type)s, %(duration_s)s,
                %(distance_m)s, %(avg_hr)s, %(max_hr)s, %(kcal)s, %(hr_zone_seconds)s, %(raw)s)
        ON CONFLICT (activity_id) DO UPDATE SET
            start_time = EXCLUDED.start_time, name = EXCLUDED.name, type = EXCLUDED.type,
            duration_s = EXCLUDED.duration_s, distance_m = EXCLUDED.distance_m,
            avg_hr = EXCLUDED.avg_hr, max_hr = EXCLUDED.max_hr, kcal = EXCLUDED.kcal,
            hr_zone_seconds = EXCLUDED.hr_zone_seconds, raw = EXCLUDED.raw, updated_at = now()
        """,
        {
            **row,
            "hr_zone_seconds": Jsonb(row["hr_zone_seconds"]) if row["hr_zone_seconds"] else None,
            "raw": Jsonb(raw),
        },
    )


def last_stored_date(conn: psycopg.Connection) -> date | None:
    return conn.execute("SELECT max(date) FROM daily_health").fetchone()[0]  # type: ignore[index]


def get_state(conn: psycopg.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM sync_state WHERE key = %s", (key,)).fetchone()
    return row[0] if row else None


def set_state(conn: psycopg.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO sync_state (key, value) VALUES (%s, %s) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        (key, value),
    )


def load_for_scoring(conn: psycopg.Connection, tz: str) -> tuple[list[dict], list[dict]]:
    """(daily_health rows, activities) as dicts, in the shape scoring.compute_all expects."""
    with conn.cursor(row_factory=psycopg.rows.dict_row) as cur:
        days = cur.execute(
            "SELECT date, resting_hr, hrv_overnight_avg, sleep_duration_min, sleep_deep_min, "
            "sleep_rem_min, steps FROM daily_health ORDER BY date"
        ).fetchall()
        acts = cur.execute(
            "SELECT (start_time AT TIME ZONE %s)::date AS local_date, hr_zone_seconds, avg_hr, "
            "duration_s, (raw->>'steps')::numeric::int AS steps FROM activities",
            (tz,),
        ).fetchall()
    return days, acts


SCORE_COLUMNS = (
    "date", "recovery", "recovery_band", "recovery_method", "baseline_days", "z_hrv", "z_rhr",
    "z_sleep", "hrv_baseline", "rhr_baseline", "sleep_baseline_min", "strain", "strain_load",
    "strain_method", "acwr",
)


def replace_scores(conn: psycopg.Connection, scores: list[dict]) -> None:
    """Rewrite daily_scores in one transaction, so a formula change applies to every day."""
    query = sql.SQL("INSERT INTO daily_scores ({}) VALUES ({})").format(
        sql.SQL(", ").join(map(sql.Identifier, SCORE_COLUMNS)),
        sql.SQL(", ").join(sql.Placeholder(c) for c in SCORE_COLUMNS),
    )
    with conn.transaction():
        conn.execute("DELETE FROM daily_scores")
        with conn.cursor() as cur:
            cur.executemany(query, scores)
