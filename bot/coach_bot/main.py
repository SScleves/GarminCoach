"""Telegram journal bot. Long polling, one allowed chat.

  free text   -> saved to journal_entries and tagged by the model
  /checkin    -> yes/no buttons for the tracked behaviours (also sent every morning)
  /track      -> list, add or remove tracked behaviours
  /today      -> what is logged for today
  /undo       -> delete the last entry
  /brief /ask /weekly /patterns /review /profile -> the coach (coach.py)
  /golf, a photo -> golf rounds and meal estimates
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import date, datetime, timedelta

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes,
                          MessageHandler, filters)

from . import coach, config, golf, meals, queries, range as range_mode, store, tagger, vocabulary
from .dates import entry_date

log = logging.getLogger("coach_bot")

HELP = (
    "Write anything about your day and I log it, for example:\n"
    "“4 beers and a late dinner, feeling 2/5”\n"
    "Before 05:00 a message counts for the previous day.\n\n"
    "Journal\n"
    "/checkin  yes/no questions about yesterday\n"
    "/track  show or change those questions\n"
    "/today  what is logged for today\n"
    "/undo  delete the last journal entry\n\n"
    "Coach\n"
    "/brief  the morning brief, now\n"
    "/ask how do I sleep after alcohol?\n"
    "/weekly  the weekly review, now\n"
    "/patterns  how many days each behaviour has\n"
    "/review  three evening questions\n"
    "/profile  what I know about your goals\n\n"
    "Golf and food\n"
    "/golf 92 at Rotterdam, par 72, 34 putts, 6/14 fairways, 5 greens, 3 penalties\n"
    "(or a scorecard photo with the caption “golf”)\n"
    "/golf delete  remove the last round\n"
    "/range driver: hand speed 62, backswing 10:30, tempo 3.1, plane 45/52\n"
    "(or a screenshot with the caption “range”); /range delete removes the last one\n"
    "A photo of a meal gives a rough calorie estimate. /meal delete removes the last one."
)


def now_local() -> datetime:
    return datetime.now(config.TZ)


def fmt_day(day: date) -> str:
    return f"{day:%a} {day.day} {day:%b}"


# ------------------------------------------------------------------------- free text

async def say(update: Update, kind: str, text: str) -> None:
    """Reply and keep a copy in chat_log."""
    await update.effective_message.reply_text(text[:4000])
    store.log_chat("bot", kind, text)


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    text = (msg.text or "").strip()
    if not text:
        return
    if text.lower().startswith("golf"):
        await handle_golf(update, text)
        return
    if text.lower().startswith("range"):
        await handle_range(update, text)
        return
    if "?" in text:
        # A question is answered, not filed as a journal note.
        store.log_chat("user", "ask", text)
        await context.bot.send_chat_action(config.ALLOWED_CHAT_ID, "typing")
        await say(update, "ask", await coach.ask(text, now_local().date()))
        return
    ts = msg.date.astimezone(config.TZ)
    store.log_chat("user", "journal", text)
    tags = await tagger.extract(text, ts)
    day = entry_date(ts, config.DAY_CUTOFF_HOUR, tags["applies_to"] if tags else "today")
    store.add_text_entry(ts, day, text, tags)
    if tags is None:
        await say(update, "journal", f"Saved for {fmt_day(day)}. I could not tag it right now and "
                  "will try again in a few minutes.")
        return
    summary = tagger.describe(tags)
    skill = tags.get("skill", "none")
    if not summary and skill == "none":
        # Nothing to log: the message is talk, not a journal entry. Answer it like a person would.
        await context.bot.send_chat_action(config.ALLOWED_CHAT_ID, "typing")
        await say(update, "ask", await coach.ask(text, now_local().date()))
        return
    await say(update, "journal", f"Logged for {fmt_day(day)}: {summary}" if summary
              else f"Saved for {fmt_day(day)} as a note.")
    if skill == "crisis":
        await say(update, "skill:crisis", coach.CRISIS_TEXT)
    elif skill != "none":
        reply = await coach.skill_reply(skill, text, entry_date(now_local(), config.DAY_CUTOFF_HOUR))
        if reply:
            await say(update, f"skill:{skill}", reply)


# ----------------------------------------------------------------------- golf, meals

async def handle_golf(update: Update, text: str, image: bytes | None = None) -> None:
    body = text.strip()
    if body.lower().split()[:2] in (["golf", "delete"], ["/golf", "delete"]):
        row = store.delete_last_golf_round()
        await say(update, "golf", f"Deleted the round of {fmt_day(row['played_on'])} ({row['score']})."
                  if row else "No round to delete.")
        return
    if image is None and len(body.split()) < 2:
        await say(update, "golf", "Tell me the round, for example:\n"
                  "golf 92 at Rotterdam, par 72, 34 putts, 6/14 fairways, 5 greens, 3 penalties")
        return
    parsed = await golf.parse(body, image)
    row = golf.to_row(parsed, entry_date(now_local(), config.DAY_CUTOFF_HOUR), body) if parsed else None
    if row is None:
        await say(update, "golf", "I could not read a round with a total score from that. "
                  "Nothing was saved. Try: golf 92, par 72, 34 putts")
        return
    row["differential"] = golf.differential(row["score"], row.get("course_rating"), row.get("slope"))
    if row["differential"] is not None and row["holes"] == 18:
        row["index_estimate"] = golf.handicap_index(store.golf_differentials() + [row["differential"]])
    store.add_golf_round(row)
    reply = f"Round saved for {fmt_day(row['played_on'])}. {golf.describe(row)}."
    if row.get("index_estimate") is not None:
        reply += f"\nHandicap index estimate: {row['index_estimate']}."
    elif row["differential"] is None:
        reply += "\nAdd the course rating and slope (on the scorecard) to get a handicap estimate."
    gaps = golf.missing(row)
    if gaps:
        reply += "\nNot given: " + ", ".join(gaps) + ". Add them next time for better stats."
    await say(update, "golf", reply)


async def handle_range(update: Update, text: str, image: bytes | None = None) -> None:
    body = text.strip()
    if body.lower().split()[:2] in (["range", "delete"], ["/range", "delete"]):
        rows = store.delete_last_range_batch()
        await say(update, "range", f"Deleted the last range entry ({', '.join(r['club'] for r in rows)}, "
                  f"{fmt_day(rows[0]['session_date'])})." if rows else "No range entry to delete.")
        return
    if image is None and len(body.split()) < 3:
        await say(update, "range", "Send the averages per club, for example:\n"
                  "range driver: 25 shots, hand speed 62 mph, backswing 10:30, tempo 3.1, plane 45/52, "
                  "wrist top 70 impact 5\n7 iron: hand speed 55, backswing 10:00, tempo 2.9\n"
                  "Or send a screenshot of the session with the caption “range”.")
        return
    parsed = await range_mode.parse(body, image)
    rows = range_mode.to_rows(parsed, entry_date(now_local(), config.DAY_CUTOFF_HOUR), body) if parsed else []
    if not rows:
        await say(update, "range", "I could not read any swing numbers from that. Nothing was saved.")
        return
    store.add_range_rows(rows)
    await say(update, "range", f"Range session saved for {fmt_day(rows[0]['session_date'])}:\n" +
              "\n".join("• " + range_mode.describe(r) for r in rows) +
              "\nWrong? /range delete removes it.")


async def cmd_range(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await handle_range(update, "range " + update.effective_message.text.partition(" ")[2])


async def cmd_golf(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await handle_golf(update, "golf " + " ".join(context.args or []))


async def on_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    caption = (msg.caption or "").strip()
    file = await msg.photo[-1].get_file()
    image = bytes(await file.download_as_bytearray())
    if caption.lower().startswith("golf"):
        await handle_golf(update, caption, image)
        return
    if caption.lower().startswith("range"):
        await handle_range(update, caption, image)
        return
    ts = msg.date.astimezone(config.TZ)
    est = await meals.estimate(caption, image)
    if est is None:
        await say(update, "meal", "I could not estimate that photo right now. Nothing was saved.")
        return
    if not est.get("is_food") or est.get("kcal") is None:
        # Not a meal: a screenshot of a range session is stored as one even without a caption.
        parsed = await range_mode.parse(caption or "range", image)
        if parsed and range_mode.to_rows(parsed, entry_date(now_local(), config.DAY_CUTOFF_HOUR), caption):
            await handle_range(update, caption or "range", image)
            return
        await say(update, "meal", "That is not a meal and I found no swing numbers in it, so I saved "
                  "nothing. For a golf scorecard, send the photo with the caption “golf”.")
        return
    day = entry_date(ts, config.DAY_CUTOFF_HOUR)
    store.add_meal(ts, day, "photo", est)
    total = store.meal_total(day)
    await say(update, "meal", meals.describe(est) +
              f"\nLogged meals for {fmt_day(day)}: {total['meals']}, about {total['kcal']} kcal, "
              f"{total['protein_g']} g protein.")


async def on_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A file sent to the bot. A CSV or text export of a range session is read as one."""
    msg = update.effective_message
    doc = msg.document
    name = (doc.file_name or "").lower()
    if not name.endswith((".csv", ".txt", ".tsv")) or (doc.file_size or 0) > 2_000_000:
        await say(update, "range", "I can read a CSV export of a range session (up to 2 MB). "
                  "I did not read this file, and nothing was saved.")
        return
    file = await doc.get_file()
    text = bytes(await file.download_as_bytearray()).decode("utf-8-sig", errors="replace")
    store.log_chat("user", "range-csv", f"{doc.file_name}\n{text[:200000]}")
    rows = range_mode.from_csv(text)
    if rows:
        store.replace_range_rows(rows, range_mode.CSV_NOTE)
        days = sorted({r["session_date"] for r in rows})
        await say(update, "range", f"Range session saved from the CSV ({sum(r['shots'] for r in rows)} "
                  f"swings, {', '.join(fmt_day(d) for d in days)}). Averages per club:\n" +
                  "\n".join("• " + range_mode.describe(r) for r in rows) +
                  "\nSending the same file again replaces these, it does not double them.")
        return
    await context.bot.send_chat_action(config.ALLOWED_CHAT_ID, "typing")
    await handle_range(update, "range\n" + text[:60000])


async def cmd_meal(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    if args[:1] == ["delete"]:
        row = store.delete_last_meal()
        await say(update, "meal", f"Deleted: {row['description']} ({fmt_day(row['entry_date'])})."
                  if row else "No meal to delete.")
        return
    if not args:
        await say(update, "meal", "Send a photo of the meal, or describe it: /meal 200 g chicken, rice, salad")
        return
    ts = now_local()
    est = await meals.estimate(" ".join(args))
    if est is None or not est.get("is_food") or est.get("kcal") is None:
        await say(update, "meal", "I could not estimate that. Nothing was saved.")
        return
    store.add_meal(ts, entry_date(ts, config.DAY_CUTOFF_HOUR), "text", est)
    await say(update, "meal", meals.describe(est).replace("from the photo", "from your description"))


# ------------------------------------------------------------------------------ coach

async def send_brief(context: ContextTypes.DEFAULT_TYPE) -> None:
    text, _ = await coach.morning_brief(now_local().date())
    await context.bot.send_message(config.ALLOWED_CHAT_ID, text[:4000])
    store.log_chat("bot", "brief", text)


async def cmd_brief(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await send_brief(context)


async def cmd_weekly(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await say(update, "weekly", await coach.weekly_report(now_local().date()))


async def cmd_ask(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    question = " ".join(context.args or []).strip()
    if not question:
        await say(update, "ask", "Ask about your data, for example:\n/ask how was my sleep this week?")
        return
    store.log_chat("user", "ask", question)
    await context.bot.send_chat_action(config.ALLOWED_CHAT_ID, "typing")
    await say(update, "ask", await coach.ask(question, now_local().date()))


async def cmd_patterns(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await say(update, "ask", "Days logged per behaviour:\n" + coach.describe_behaviors_waiting())


async def cmd_review(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await say(update, "skill:review", coach.REVIEW_TEXT)


async def cmd_profile(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.effective_message.text.partition(" ")[2].strip()
    if text:
        store.set_state("profile", text[:1500])
        await say(update, "profile", "Profile saved. The brief and the coach replies will use it.")
        return
    current = coach.profile()
    await say(update, "profile", (f"Your profile:\n{current}" if current else "No profile yet.") +
              "\n\nReplace it with one message, for example:\n/profile 38, BJJ 3x a week and golf, "
              "goal: lose 4 kg and sleep 7.5 h. Bad left knee.")


async def retry_untagged() -> None:
    for row in store.untagged():
        ts = row["ts"].astimezone(config.TZ)
        tags = await tagger.extract(row["text"], ts)
        if tags is None:
            return  # API still unavailable; try again on the next tick
        store.set_tags(row["id"], entry_date(ts, config.DAY_CUTOFF_HOUR, tags["applies_to"]), tags)


# -------------------------------------------------------------------------- check-in

def checkin_view(day: date) -> tuple[str, InlineKeyboardMarkup | None]:
    tracked = store.tracked()
    answers = store.checkin_answers(day)
    lines, rows = [], []
    for name in tracked:
        label = vocabulary.label(name)
        if name in answers:
            lines.append(f"{'✅' if answers[name]['present'] else '➖'} {label}")
        else:
            lines.append(f"❔ {label}")
        rows.append([
            InlineKeyboardButton(label, callback_data="noop"),
            InlineKeyboardButton("Yes", callback_data=f"ci|{day.isoformat()}|{name}|1"),
            InlineKeyboardButton("No", callback_data=f"ci|{day.isoformat()}|{name}|0"),
        ])
    open_count = sum(name not in answers for name in tracked)
    head = f"Check-in for {fmt_day(day)}" + (" (done)" if not open_count else "")
    return head + "\n" + "\n".join(lines), InlineKeyboardMarkup(rows)


async def send_checkin(context: ContextTypes.DEFAULT_TYPE, day: date) -> None:
    if not store.tracked():
        return
    text, keyboard = checkin_view(day)
    await context.bot.send_message(config.ALLOWED_CHAT_ID, text, reply_markup=keyboard)


async def cmd_checkin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    # Same day rule as the morning prompt: it asks about the day that has ended.
    day = entry_date(now_local(), config.DAY_CUTOFF_HOUR) - timedelta(days=1)
    if context.args and context.args[0].lower() == "today":
        day += timedelta(days=1)
    if not store.tracked():
        await update.effective_message.reply_text("Nothing is tracked. Add something with /track add alcohol")
        return
    await send_checkin(context, day)


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query.data == "noop":
        await query.answer()
        return
    _, day_s, name, value = query.data.split("|")
    day = date.fromisoformat(day_s)
    store.set_checkin_answer(day, name, value == "1")
    await query.answer(f"{vocabulary.label(name)}: {'yes' if value == '1' else 'no'}")
    text, keyboard = checkin_view(day)
    if text != query.message.text:
        await query.edit_message_text(text, reply_markup=keyboard)


# -------------------------------------------------------------------------- commands

async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(HELP)


async def cmd_undo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    row = store.delete_last()
    if not row:
        await update.effective_message.reply_text("Nothing to undo.")
        return
    what = "the check-in" if row["source"] == "checkin" else f"“{(row['text'] or '')[:80]}”"
    await update.effective_message.reply_text(f"Deleted {what} from {fmt_day(row['entry_date'])}.")


async def cmd_today(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    day = entry_date(now_local(), config.DAY_CUTOFF_HOUR)
    rows = store.entries_for(day)
    if not rows:
        await update.effective_message.reply_text(f"Nothing logged for {fmt_day(day)} yet.")
        return
    lines = [f"Logged for {fmt_day(day)}:"]
    for r in rows:
        summary = tagger.describe(r["tags"]) if r["tags"] else "not tagged yet"
        if r["source"] == "checkin":
            lines.append(f"• check-in: {summary}")
        else:
            lines.append(f"• {r['ts'].astimezone(config.TZ):%H:%M} “{r['text'][:60]}” → {summary or 'note'}")
    await update.effective_message.reply_text("\n".join(lines))


async def cmd_track(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    args = context.args or []
    if len(args) >= 2 and args[0].lower() in ("add", "remove"):
        name = vocabulary.canonical(" ".join(args[1:]))
        if args[0].lower() == "add":
            store.track(name)
            await msg.reply_text(f"Added: {vocabulary.label(name)}")
        else:
            removed = store.untrack(name)
            await msg.reply_text(f"Removed: {vocabulary.label(name)}" if removed
                                 else f"“{name}” was not on the list.")
        return
    tracked = store.tracked()
    listing = "\n".join(f"• {vocabulary.label(n)}  ({n})" for n in tracked) or "(nothing)"
    await msg.reply_text(
        "Asked every morning:\n" + listing +
        "\n\nChange with:\n/track add sauna\n/track remove pet_in_bed")


# ------------------------------------------------------------------------- scheduler

async def tick(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs every few minutes. Uses the clock, not fixed alarms, so a laptop that was
    asleep at the scheduled time still sends things when it wakes up."""
    for job in (tick_brief, tick_checkin, tick_weekly, tick_health, retry_untagged_job):
        try:
            await job(context)
        except Exception:
            log.exception("%s failed; will run again", job.__name__)


def synced_since(moment: datetime) -> bool:
    last = store.get_state("last_sync_at")
    try:
        return bool(last) and datetime.fromisoformat(last) >= moment
    except ValueError:
        return False


def overnight_ready(today: date) -> bool:
    """True once last night's HRV or sleep is in the database."""
    rows = queries.get_days(today.isoformat(), today.isoformat())
    return any(r.get("hrv_ms") is not None or r.get("sleep_hours") is not None for r in rows)


async def tick_brief(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Once a day, as soon as last night's data is in. The watch often uploads hours after
    waking up, so the brief waits for it instead of reporting an empty night."""
    now = now_local()
    today = now.date().isoformat()
    if not config.BRIEF_TIME <= now.time() <= config.BRIEF_LATEST:
        return
    if store.get_state("brief_sent_for") == today:
        return
    if overnight_ready(now.date()) or now.time() >= config.BRIEF_FALLBACK:
        store.set_state("brief_sent_for", today)
        await send_brief(context)
    elif now.time() >= config.BRIEF_NUDGE and store.get_state("brief_nudged_for") != today:
        store.set_state("brief_nudged_for", today)
        text = ("Last night's data has not reached Garmin yet. Open the Garmin Connect app on "
                "your phone so the watch uploads. Your brief follows by itself within 15 minutes.")
        await context.bot.send_message(config.ALLOWED_CHAT_ID, text)
        store.log_chat("bot", "brief", text)


async def tick_checkin(context: ContextTypes.DEFAULT_TYPE) -> None:
    now = now_local()
    today = now.date()
    if (config.CHECKIN_TIME <= now.time() <= config.CHECKIN_LATEST
            and store.get_state("checkin_prompted_for") != today.isoformat()):
        store.set_state("checkin_prompted_for", today.isoformat())
        await send_checkin(context, today - timedelta(days=1))


async def tick_weekly(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Sunday from 19:00; if the laptop was off, Monday morning instead."""
    now = now_local()
    sunday = now.date() - timedelta(days=(now.weekday() - config.WEEKLY_WEEKDAY) % 7)
    due = ((now.date() == sunday and now.time() >= config.WEEKLY_TIME)
           or (now.date() == sunday + timedelta(days=1) and now.hour < 12))
    if not due or store.get_state("weekly_sent_for") == sunday.isoformat():
        return
    store.set_state("weekly_sent_for", sunday.isoformat())
    text = await coach.weekly_report(sunday)
    await context.bot.send_message(config.ALLOWED_CHAT_ID, text[:4000])
    store.log_chat("bot", "weekly", text)


async def tick_health(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Warn when the Garmin key is about to expire or the sync has stopped working."""
    now = now_local()
    if now.hour < 9 or store.get_state("health_checked_for") == now.date().isoformat():
        return
    store.set_state("health_checked_for", now.date().isoformat())
    notes = []
    if config.GARMIN_KEY_EXPIRES:
        try:
            left = (date.fromisoformat(config.GARMIN_KEY_EXPIRES) - now.date()).days
            if left in (14, 7, 3, 1, 0) or left < 0:
                notes.append(f"Your Garmin API key expires in {left} days." if left > 0 else
                             "Your Garmin API key has expired.")
                notes.append("Create a new one at connect.garmin.com/app/settings/personalApiToken; "
                             "the README says where to put it.")
        except ValueError:
            pass
    if not synced_since(now - timedelta(hours=30)):
        notes.append("No successful Garmin sync in the last 30 hours. If the laptop was on, the key "
                     "may have expired or Garmin is unreachable (make logs shows the error).")
    if notes:
        await context.bot.send_message(config.ALLOWED_CHAT_ID, "\n".join(notes))


async def retry_untagged_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    await retry_untagged()


async def setup_mode(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    if chat:
        log.info("Setup mode: message received from chat id %s. Put it in "
                 "TELEGRAM_ALLOWED_CHAT_ID and restart.", chat.id)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx logs full request URLs, and Telegram URLs contain the bot token.
    for noisy in ("httpx", "httpcore", "telegram", "apscheduler", "anthropic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    if not config.TELEGRAM_BOT_TOKEN:
        log.error("TELEGRAM_BOT_TOKEN is empty; nothing to do. Set it in .env and restart.")
        time.sleep(3600)
        return 1
    while not store.schema_ready():
        log.info("Waiting for garmin-sync to apply the database migrations")
        time.sleep(5)

    asyncio.set_event_loop(asyncio.new_event_loop())
    app = Application.builder().token(config.TELEGRAM_BOT_TOKEN).build()
    if config.ALLOWED_CHAT_ID is None:
        log.warning("TELEGRAM_ALLOWED_CHAT_ID is empty: the bot answers nobody. "
                    "Send it a message to see your chat id in this log.")
        app.add_handler(MessageHandler(filters.ALL, setup_mode))
    else:
        if not config.ANTHROPIC_API_KEY:
            log.warning("ANTHROPIC_API_KEY is empty: messages are saved but not tagged")
        me = filters.Chat(chat_id=config.ALLOWED_CHAT_ID)
        app.add_handler(CommandHandler(["start", "help"], cmd_help, filters=me))
        app.add_handler(CommandHandler("undo", cmd_undo, filters=me))
        app.add_handler(CommandHandler("today", cmd_today, filters=me))
        app.add_handler(CommandHandler("track", cmd_track, filters=me))
        app.add_handler(CommandHandler("checkin", cmd_checkin, filters=me))
        for name, fn in (("brief", cmd_brief), ("weekly", cmd_weekly), ("ask", cmd_ask),
                         ("patterns", cmd_patterns), ("review", cmd_review), ("profile", cmd_profile),
                         ("golf", cmd_golf), ("range", cmd_range), ("meal", cmd_meal)):
            app.add_handler(CommandHandler(name, fn, filters=me))
        app.add_handler(CallbackQueryHandler(on_button, pattern=r"^(ci\||noop$)"))
        app.add_handler(MessageHandler(me & filters.PHOTO, on_photo))
        app.add_handler(MessageHandler(me & filters.Document.ALL, on_document))
        app.add_handler(MessageHandler(me & filters.TEXT & ~filters.COMMAND, on_text))
        app.job_queue.run_repeating(tick, interval=300, first=15)
        log.info("Bot started for one chat; check-in at %s", config.CHECKIN_TIME.strftime("%H:%M"))
    app.run_polling(allowed_updates=Update.ALL_TYPES)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
