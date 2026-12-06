"""Database access for the bot. Short synchronous calls: one user, tiny tables."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import config


def _conn() -> psycopg.Connection:
    return psycopg.connect(config.DATABASE_URL, autocommit=True, row_factory=dict_row)


def schema_ready() -> bool:
    with _conn() as c:
        return c.execute("SELECT to_regclass('journal_tracked') IS NOT NULL AS ok").fetchone()["ok"]


def stored_tags(tags: dict[str, Any] | None) -> Jsonb | None:
    if tags is None:
        return None
    return Jsonb({k: v for k, v in tags.items() if k not in ("applies_to", "skill")})


def add_text_entry(ts: datetime, day: date, text: str, tags: dict[str, Any] | None) -> int:
    with _conn() as c:
        return c.execute(
            "INSERT INTO journal_entries (ts, entry_date, source, text, tags) "
            "VALUES (%s, %s, 'text', %s, %s) RETURNING id",
            (ts, day, text, stored_tags(tags)),
        ).fetchone()["id"]


def set_tags(entry_id: int, day: date, tags: dict[str, Any]) -> None:
    with _conn() as c:
        c.execute("UPDATE journal_entries SET tags = %s, entry_date = %s WHERE id = %s",
                  (stored_tags(tags), day, entry_id))


def untagged(limit: int = 5) -> list[dict[str, Any]]:
    with _conn() as c:
        return c.execute(
            "SELECT id, ts, text FROM journal_entries WHERE source = 'text' AND tags IS NULL "
            "AND ts > now() - interval '7 days' ORDER BY id LIMIT %s", (limit,)).fetchall()


def delete_last() -> dict[str, Any] | None:
    with _conn() as c:
        return c.execute(
            "DELETE FROM journal_entries WHERE id = (SELECT id FROM journal_entries "
            "ORDER BY ts DESC, id DESC LIMIT 1) RETURNING entry_date, source, text").fetchone()


def entries_for(day: date) -> list[dict[str, Any]]:
    with _conn() as c:
        return c.execute(
            "SELECT ts, source, text, tags FROM journal_entries WHERE entry_date = %s ORDER BY ts",
            (day,)).fetchall()


def set_checkin_answer(day: date, behavior: str, present: bool) -> dict[str, Any]:
    """Upsert the day's check-in row and return all its answers so far."""
    answer = Jsonb({behavior: {"present": present, "amount": None, "unit": None}})
    with _conn() as c:
        row = c.execute(
            """
            INSERT INTO journal_entries (entry_date, source, text, tags)
            VALUES (%s, 'checkin', 'morning check-in', jsonb_build_object('behaviors', %s::jsonb))
            ON CONFLICT (entry_date) WHERE source = 'checkin' DO UPDATE
              SET tags = jsonb_set(journal_entries.tags, '{behaviors}',
                                   (journal_entries.tags->'behaviors') || %s::jsonb), ts = now()
            RETURNING tags
            """, (day, answer, answer)).fetchone()
    return row["tags"]["behaviors"]


def checkin_answers(day: date) -> dict[str, Any]:
    with _conn() as c:
        row = c.execute("SELECT tags FROM journal_entries WHERE entry_date = %s AND source = 'checkin'",
                        (day,)).fetchone()
    return row["tags"]["behaviors"] if row else {}


def tracked() -> list[str]:
    with _conn() as c:
        return [r["behavior"] for r in c.execute("SELECT behavior FROM journal_tracked ORDER BY position")]


def track(behavior: str) -> None:
    with _conn() as c:
        c.execute("INSERT INTO journal_tracked (behavior) VALUES (%s) ON CONFLICT DO NOTHING", (behavior,))


def untrack(behavior: str) -> bool:
    with _conn() as c:
        return c.execute("DELETE FROM journal_tracked WHERE behavior = %s", (behavior,)).rowcount > 0


def get_state(key: str) -> str | None:
    with _conn() as c:
        row = c.execute("SELECT value FROM sync_state WHERE key = %s", (key,)).fetchone()
    return row["value"] if row else None


def set_state(key: str, value: str) -> None:
    with _conn() as c:
        c.execute("INSERT INTO sync_state (key, value) VALUES (%s, %s) "
                  "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (key, value))


def log_chat(role: str, kind: str, text: str) -> None:
    with _conn() as c:
        c.execute("INSERT INTO chat_log (role, kind, text) VALUES (%s, %s, %s)", (role, kind, text[:4000]))


def recent_chat(minutes: int = 45, limit: int = 8) -> str:
    """The last few lines of the conversation, oldest first, for the coaching replies."""
    with _conn() as c:
        rows = c.execute(
            "SELECT role, text FROM chat_log WHERE ts > now() - make_interval(mins => %s) "
            "AND kind NOT IN ('brief', 'weekly', 'ask') ORDER BY id DESC LIMIT %s", (minutes, limit)).fetchall()
    return "\n".join(f"{r['role']}: {r['text'][:300]}" for r in reversed(rows)) or "(nothing)"


def add_meal(ts, day, source: str, m: dict) -> None:
    with _conn() as c:
        c.execute(
            "INSERT INTO meals (ts, entry_date, source, description, kcal, kcal_low, kcal_high, "
            "protein_g, carbs_g, fat_g) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (ts, day, source, m.get("description"), m.get("kcal"), m.get("kcal_low"), m.get("kcal_high"),
             m.get("protein_g"), m.get("carbs_g"), m.get("fat_g")))


def meal_total(day) -> dict:
    with _conn() as c:
        return c.execute("SELECT count(*) AS meals, coalesce(sum(kcal), 0) AS kcal, "
                         "coalesce(sum(protein_g), 0) AS protein_g FROM meals WHERE entry_date = %s",
                         (day,)).fetchone()


GOLF_COLUMNS = ("played_on", "course", "holes", "score", "par", "putts", "fairways_hit",
                "fairways_possible", "greens_in_reg", "penalties", "three_putts", "up_and_downs",
                "up_and_down_tries", "course_rating", "slope", "hole_scores", "hole_pars", "hole_putts",
                "differential", "index_estimate", "notes", "source_text")


def add_golf_round(r: dict) -> int:
    row = {k: r.get(k) for k in GOLF_COLUMNS}
    for key in ("hole_scores", "hole_pars", "hole_putts"):
        if row[key] is not None:
            row[key] = Jsonb(row[key])
    cols = ", ".join(GOLF_COLUMNS)
    vals = ", ".join(f"%({k})s" for k in GOLF_COLUMNS)
    with _conn() as c:
        return c.execute(f"INSERT INTO golf_rounds ({cols}) VALUES ({vals}) RETURNING id", row).fetchone()["id"]


def delete_last_golf_round() -> dict | None:
    with _conn() as c:
        return c.execute("DELETE FROM golf_rounds WHERE id = (SELECT max(id) FROM golf_rounds) "
                         "RETURNING played_on, course, score").fetchone()


def delete_last_meal() -> dict | None:
    with _conn() as c:
        return c.execute("DELETE FROM meals WHERE id = (SELECT max(id) FROM meals) "
                         "RETURNING entry_date, description").fetchone()


def golf_differentials() -> list[float]:
    """18-hole differentials on record, oldest first."""
    with _conn() as c:
        return [float(r["differential"]) for r in c.execute(
            "SELECT differential FROM golf_rounds WHERE differential IS NOT NULL AND holes = 18 "
            "ORDER BY played_on, id")]


RANGE_COLUMNS = ("batch", "session_date", "club", "shots", "hand_speed", "hand_speed_unit",
                 "backswing_clock", "wrist_top_deg", "wrist_impact_deg", "plane_backswing_deg",
                 "plane_downswing_deg", "plane_transition_deg", "tempo_ratio", "backswing_s",
                 "downswing_s", "notes", "source_text")


def add_range_rows(rows: list[dict]) -> None:
    cols = ", ".join(RANGE_COLUMNS)
    vals = ", ".join(f"%({k})s" for k in RANGE_COLUMNS)
    with _conn() as c:
        batch = c.execute("SELECT nextval('range_batch_seq') AS b").fetchone()["b"]
        with c.cursor() as cur:
            cur.executemany(f"INSERT INTO range_entries ({cols}) VALUES ({vals})",
                            [{**r, "batch": batch} for r in rows])


def replace_range_rows(rows: list[dict], note: str) -> None:
    """Store rows from a file export; sending the same file again replaces, not doubles."""
    with _conn() as c:
        for r in rows:
            c.execute("DELETE FROM range_entries WHERE session_date = %s AND club = %s AND notes = %s",
                      (r["session_date"], r["club"], note))
    add_range_rows(rows)


def delete_last_range_batch() -> list[dict]:
    with _conn() as c:
        return c.execute("DELETE FROM range_entries WHERE batch = (SELECT max(batch) FROM range_entries) "
                         "RETURNING session_date, club").fetchall()
