"""Shared helpers: local time, date/time/phone normalisation and slot validation."""
import logging
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

DEFAULT_SLOTS = "09:00,10:00,11:00,12:00,14:00,15:00,16:00,17:00"


class AppointmentError(ValueError):
    """Business-rule error. `code` is one of: invalid, not_found, conflict, forbidden."""

    def __init__(self, message, code="invalid"):
        super().__init__(message)
        self.code = code


def get_time_slots():
    """Bookable slots. Change via TIME_SLOTS in .env, e.g. TIME_SLOTS=10:00,11:00,12:00"""
    raw = os.getenv("TIME_SLOTS", DEFAULT_SLOTS)
    return [s.strip() for s in raw.split(",") if s.strip()]


def now_local():
    """Current time in the business time zone (default Asia/Kolkata), naive datetime."""
    tz_name = os.getenv("TIMEZONE", "Asia/Kolkata")
    try:
        return datetime.now(ZoneInfo(tz_name)).replace(tzinfo=None)
    except Exception:  # e.g. Windows without `pip install tzdata`
        logger.warning("Time zone %s not available, using server time", tz_name)
        return datetime.now()


def normalize_time(value):
    """'3 PM', '11AM', '3:30pm', '15:00' -> 'HH:MM'."""
    text = re.sub(r"\s+", " ", str(value or "").strip().upper())
    text = re.sub(r"(\d)(AM|PM)$", r"\1 \2", text)
    for fmt in ("%I:%M %p", "%I %p", "%H:%M"):
        try:
            return datetime.strptime(text, fmt).strftime("%H:%M")
        except ValueError:
            continue
    raise AppointmentError(f"Invalid time: {value!r}. Use e.g. 15:00 or 3 PM.")


def normalize_date(value):
    """'2026-10-12', '12/10/2026' (DD/MM/YYYY), '12-10-2026' -> 'YYYY-MM-DD'."""
    text = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise AppointmentError(f"Invalid date: {value!r}. Use YYYY-MM-DD.")


def normalize_phone(value):
    """Return E.164 number. 10-digit numbers get DEFAULT_COUNTRY_CODE (+91)."""
    raw = str(value or "").strip()
    digits = re.sub(r"\D", "", raw)
    country = os.getenv("DEFAULT_COUNTRY_CODE", "+91")
    if raw.startswith("+"):
        phone = "+" + digits
    else:
        digits = digits.lstrip("0")
        cc_digits = country.lstrip("+")
        if len(digits) == 10 + len(cc_digits) and digits.startswith(cc_digits):
            phone = "+" + digits
        else:
            phone = country + digits
    if not re.fullmatch(r"\+\d{10,15}", phone):
        raise AppointmentError("Invalid phone number.")
    return phone


def phones_match(a, b):
    """Compare two numbers by their last 10 digits."""
    da, db_ = re.sub(r"\D", "", str(a or "")), re.sub(r"\D", "", str(b or ""))
    return len(da) >= 10 and len(db_) >= 10 and da[-10:] == db_[-10:]


def validate_slot(date_value, time_value):
    """Normalise + check the slot is a real bookable slot in the future."""
    date = normalize_date(date_value)
    time = normalize_time(time_value)
    slots = get_time_slots()
    if time not in slots:
        raise AppointmentError("Time must be one of: " + ", ".join(slots))
    when = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M")
    if when <= now_local():
        raise AppointmentError("This date/time is in the past.")
    return date, time
