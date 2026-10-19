import logging
import os
from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler

from .database import db, get_setting, using_postgres
from .notifications import send_sms
from .utils import normalize_date, normalize_time, now_local

logger = logging.getLogger(__name__)

scheduler = BackgroundScheduler()

# A reminder that keeps failing (e.g. Twilio trial: number not verified) is retried a few times
# and then skipped until the server restarts, instead of failing every minute.
MAX_FAILED_ATTEMPTS = 3
_failed_attempts = {}


def get_reminder_hours():
    try:
        hours = int(get_setting("reminder_hours", "24"))
    except (TypeError, ValueError):
        return 24
    return hours if 1 <= hours <= 168 else 24


def check_reminders():
    now = now_local()
    until = now + timedelta(hours=get_reminder_hours())

    with db() as connection:
        rows = connection.execute(
            """
            SELECT id, name, phone, date, time, purpose
            FROM appointments
            WHERE status IN ('pending', 'confirmed') AND reminder_sent = 0
            """
        ).fetchall()

    for row in rows:
        if _failed_attempts.get(row["id"], 0) >= MAX_FAILED_ATTEMPTS:
            continue

        try:
            date = normalize_date(row["date"])
            time = normalize_time(row["time"])
            when = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M")
        except ValueError:
            logger.warning("Appointment %s has unreadable date/time: %s %s", row["id"], row["date"], row["time"])
            continue

        if not (now <= when <= until):
            continue

        message = (
            f"Reminder: Your appointment (ID: {row['id']}) is scheduled for "
            f"{date} at {time}. Purpose: {row['purpose']}."
        )
        try:
            send_sms(row["phone"], message)  # no DB connection is held during the network call
        except Exception:
            count = _failed_attempts.get(row["id"], 0) + 1
            _failed_attempts[row["id"]] = count
            if count == 1:
                logger.exception("Reminder SMS failed for appointment %s", row["id"])
            else:
                logger.warning("Reminder SMS failed again for appointment %s (%s/%s)",
                               row["id"], count, MAX_FAILED_ATTEMPTS)
            if count >= MAX_FAILED_ATTEMPTS:
                logger.warning("Giving up on the reminder for appointment %s until the server restarts", row["id"])
            continue

        _failed_attempts.pop(row["id"], None)
        with db() as connection:
            connection.execute("UPDATE appointments SET reminder_sent = 1 WHERE id = ?", (row["id"],))
        logger.info("Reminder sent for appointment %s", row["id"])


def check_interval_minutes():
    """How often to look for due reminders. 1 minute locally. With Neon the default is 15 minutes,
    so the database can fall asleep in between (Neon's free plan has a monthly compute allowance).
    Override with REMINDER_CHECK_MINUTES in .env."""
    default = "15" if using_postgres() else "1"
    try:
        return max(1, int(os.getenv("REMINDER_CHECK_MINUTES") or default))
    except ValueError:
        return int(default)


def start_scheduler():
    minutes = check_interval_minutes()
    scheduler.add_job(
        check_reminders,
        "interval",
        minutes=minutes,
        id="appointment_reminders",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    if not scheduler.running:
        scheduler.start()
    logger.info("Reminder scheduler started (checks every %s min)", minutes)


def stop_scheduler():
    if scheduler.running:
        scheduler.shutdown(wait=False)
