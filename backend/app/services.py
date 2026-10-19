"""Appointment business logic. Used by BOTH the REST API (main.py) and the AI tools (ai.py),
so every rule (validation, double-booking, phone check) lives in exactly one place."""
from datetime import datetime

from .database import IntegrityError, db
from .utils import (
    AppointmentError,
    get_time_slots,
    normalize_date,
    normalize_phone,
    normalize_time,
    now_local,
    phones_match,
    validate_slot,
)

STATUSES = ("pending", "confirmed", "cancelled", "completed")
COLUMNS = "id, name, phone, date, time, purpose, status, created_at"


def _clean_text(value, label, max_len):
    text = str(value or "").strip()
    if not text:
        raise AppointmentError(f"{label} is required.")
    if len(text) > max_len:
        raise AppointmentError(f"{label} is too long (max {max_len} characters).")
    return text


def _slot_free(connection, date, time, exclude_id=None):
    row = connection.execute(
        """
        SELECT 1 FROM appointments
        WHERE date = ? AND time = ? AND status != 'cancelled' AND id != ?
        LIMIT 1
        """,
        (date, time, exclude_id or -1),
    ).fetchone()
    return row is None


def _load(connection, appointment_id, phone=None):
    row = connection.execute(
        f"SELECT {COLUMNS} FROM appointments WHERE id = ?", (appointment_id,)
    ).fetchone()
    # Same message for "no such id" and "wrong phone": don't let people probe IDs.
    if row is None or (phone is not None and not phones_match(phone, row["phone"])):
        raise AppointmentError("Appointment not found for this ID and phone number.", "not_found")
    return dict(row)


# ---------- reads ----------

def get_appointment(appointment_id, phone=None):
    with db() as connection:
        return _load(connection, appointment_id, phone)


def list_appointments(order="id DESC"):
    order_sql = {"id DESC": "id DESC", "slot": "date ASC, time ASC"}[order]
    with db() as connection:
        rows = connection.execute(
            f"SELECT {COLUMNS} FROM appointments ORDER BY {order_sql}"
        ).fetchall()
    return [dict(r) for r in rows]


def stats():
    result = {s: 0 for s in STATUSES}
    with db() as connection:
        for row in connection.execute("SELECT status, COUNT(*) AS n FROM appointments GROUP BY status"):
            result[row["status"]] = row["n"]
    result["total"] = sum(result[s] for s in STATUSES)
    return result


def check_availability(date, time):
    date, time = validate_slot(date, time)
    with db() as connection:
        free = _slot_free(connection, date, time)
    return {"available": free, "date": date, "time": time}


def available_slots(date):
    date = normalize_date(date)
    now = now_local()
    if date < now.strftime("%Y-%m-%d"):
        raise AppointmentError("This date is in the past.")
    with db() as connection:
        booked = {
            r["time"]
            for r in connection.execute(
                "SELECT time FROM appointments WHERE date = ? AND status != 'cancelled'", (date,)
            )
        }
    slots = []
    for slot in get_time_slots():
        if slot in booked:
            continue
        if datetime.strptime(f"{date} {slot}", "%Y-%m-%d %H:%M") <= now:
            continue
        slots.append(slot)
    return {"date": date, "available_slots": slots}


# ---------- writes ----------

def create_appointment(name, phone, date, time, purpose):
    name = _clean_text(name, "Name", 100)
    purpose = _clean_text(purpose, "Purpose", 300)
    phone = normalize_phone(phone)
    date, time = validate_slot(date, time)
    try:
        with db(immediate=True) as connection:
            if not _slot_free(connection, date, time):
                raise AppointmentError("That slot is already booked.", "conflict")
            cursor = connection.execute(
                """
                INSERT INTO appointments (name, phone, date, time, purpose, status, created_at)
                VALUES (?, ?, ?, ?, ?, 'pending', ?)
                RETURNING id
                """,
                (name, phone, date, time, purpose, datetime.now().isoformat(timespec="seconds")),
            )
            appointment_id = cursor.fetchall()[0]["id"]
    except IntegrityError:
        raise AppointmentError("That slot is already booked.", "conflict")
    return get_appointment(appointment_id)


def cancel_appointment(appointment_id, phone=None):
    with db(immediate=True) as connection:
        appointment = _load(connection, appointment_id, phone)
        if appointment["status"] == "cancelled":
            raise AppointmentError("This appointment is already cancelled.")
        if appointment["status"] == "completed":
            raise AppointmentError("A completed appointment cannot be cancelled.")
        connection.execute("UPDATE appointments SET status = 'cancelled' WHERE id = ?", (appointment_id,))
    appointment["status"] = "cancelled"
    return appointment


def reschedule_appointment(appointment_id, new_date, new_time, phone=None):
    new_date, new_time = validate_slot(new_date, new_time)
    try:
        with db(immediate=True) as connection:
            appointment = _load(connection, appointment_id, phone)
            if appointment["status"] in ("cancelled", "completed"):
                raise AppointmentError(f"A {appointment['status']} appointment cannot be rescheduled.")
            if not _slot_free(connection, new_date, new_time, exclude_id=appointment_id):
                raise AppointmentError("That slot is already booked.", "conflict")
            # reminder_sent = 0 so the customer gets a reminder for the NEW time
            connection.execute(
                "UPDATE appointments SET date = ?, time = ?, reminder_sent = 0 WHERE id = ?",
                (new_date, new_time, appointment_id),
            )
    except IntegrityError:
        raise AppointmentError("That slot is already booked.", "conflict")
    appointment.update(date=new_date, time=new_time)
    return appointment


# ---------- admin ----------

def update_status(appointment_id, new_status):
    if new_status not in STATUSES:
        raise AppointmentError("Invalid status.")
    try:
        with db(immediate=True) as connection:
            previous = _load(connection, appointment_id)["status"]
            connection.execute("UPDATE appointments SET status = ? WHERE id = ?", (new_status, appointment_id))
    except IntegrityError:
        raise AppointmentError("Another active appointment already uses this slot.", "conflict")
    appointment = get_appointment(appointment_id)
    appointment["previous_status"] = previous  # lets the caller see "pending -> confirmed"
    return appointment


def update_appointment(appointment_id, name, phone, date, time, purpose, status):
    """Full edit by admin. Past dates / off-slot times are allowed here on purpose."""
    if status not in STATUSES:
        raise AppointmentError("Invalid status.")
    values = (
        _clean_text(name, "Name", 100),
        normalize_phone(phone),
        normalize_date(date),
        normalize_time(time),
        _clean_text(purpose, "Purpose", 300),
        status,
        appointment_id,
    )
    try:
        with db(immediate=True) as connection:
            previous = _load(connection, appointment_id)["status"]
            connection.execute(
                """
                UPDATE appointments
                SET name = ?, phone = ?, date = ?, time = ?, purpose = ?, status = ?, reminder_sent = 0
                WHERE id = ?
                """,
                values,
            )
    except IntegrityError:
        raise AppointmentError("Another active appointment already uses this slot.", "conflict")
    appointment = get_appointment(appointment_id)
    appointment["previous_status"] = previous
    return appointment


def delete_appointment(appointment_id):
    with db(immediate=True) as connection:
        _load(connection, appointment_id)
        connection.execute("DELETE FROM appointments WHERE id = ?", (appointment_id,))
