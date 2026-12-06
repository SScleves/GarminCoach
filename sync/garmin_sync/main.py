"""Entry point.

  python -m garmin_sync.main            migrate, sync now, then run the scheduler
  python -m garmin_sync.main sync       one catch-up sync, then exit
  python -m garmin_sync.main backfill --days N
  python -m garmin_sync.main score      recompute daily_scores from stored data (no Garmin call)
  python -m garmin_sync.main migrate
"""

from __future__ import annotations

import argparse
import logging

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from . import config, db
from .sync import run_scoring, run_sync

log = logging.getLogger("garmin_sync")


def safe_sync() -> None:
    try:
        run_sync()
    except Exception:
        # Never let one failed run kill the scheduler; the next run catches up.
        log.exception("Sync failed; will retry on the next scheduled run")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("garmin_personal_api").setLevel(logging.WARNING)
    logging.getLogger("apscheduler").setLevel(logging.WARNING)

    parser = argparse.ArgumentParser(prog="garmin_sync")
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("run")
    sub.add_parser("sync")
    sub.add_parser("migrate")
    sub.add_parser("score")
    bf = sub.add_parser("backfill")
    bf.add_argument("--days", type=int, required=True)
    args = parser.parse_args()

    with db.connect() as conn:
        db.migrate(conn)
    if args.cmd == "migrate":
        return 0
    if args.cmd == "score":
        with db.connect() as conn:
            run_scoring(conn)
        return 0
    if args.cmd == "sync":
        run_sync()
        return 0
    if args.cmd == "backfill":
        run_sync(days=args.days)
        return 0

    safe_sync()
    scheduler = BlockingScheduler(
        timezone=config.TZ,
        # The laptop sleeps a lot: run a missed job once on wake instead of skipping it.
        job_defaults={"coalesce": True, "misfire_grace_time": None, "max_instances": 1},
    )
    # The watch uploads last night's data some time after waking up: look often in the morning.
    scheduler.add_job(safe_sync, CronTrigger(hour="6-11", minute="*/15"), id="morning")
    scheduler.add_job(safe_sync, CronTrigger(hour="0-5,12-23", minute=17), id="hourly")
    log.info("Scheduler started: every 15 min 06-12, hourly otherwise (%s)", config.TZ)
    scheduler.start()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
