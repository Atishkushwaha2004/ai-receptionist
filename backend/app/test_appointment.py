"""Run:  python -m unittest backend.app.test_appointment -v   (from the project root)
Uses a temporary database, your real appointments.db is never touched."""
import os
import tempfile
import unittest
from datetime import timedelta

from . import database, services
from .utils import AppointmentError, normalize_date, normalize_phone, normalize_time, now_local


def future(days=3):
    return (now_local() + timedelta(days=days)).strftime("%Y-%m-%d")


class UtilsTests(unittest.TestCase):
    def test_time_formats(self):
        for raw, expected in [("3 PM", "15:00"), ("11AM", "11:00"), ("10:00 AM", "10:00"),
                              ("15:00", "15:00"), ("9:30 pm", "21:30")]:
            self.assertEqual(normalize_time(raw), expected)
        with self.assertRaises(AppointmentError):
            normalize_time("banana")

    def test_date_formats(self):
        self.assertEqual(normalize_date("12/10/2026"), "2026-10-12")
        self.assertEqual(normalize_date("2026-10-12"), "2026-10-12")
        with self.assertRaises(AppointmentError):
            normalize_date("32/13/2026")

    def test_phone_formats(self):
        for raw in ("9876543210", "09876543210", "+91 98765-43210", "919876543210"):
            self.assertEqual(normalize_phone(raw), "+919876543210")
        with self.assertRaises(AppointmentError):
            normalize_phone("12345")


class BookingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._saved_url = os.environ.pop("DATABASE_URL", None)  # tests must never touch Neon
        os.environ["DATABASE_PATH"] = os.path.join(self.tmp.name, "test.db")
        database.create_table()

    def tearDown(self):
        os.environ.pop("DATABASE_PATH", None)
        if self._saved_url is not None:
            os.environ["DATABASE_URL"] = self._saved_url
        self.tmp.cleanup()

    def book(self, time="10:00", date=None, name="Rahul"):
        return services.create_appointment(name, "9876543210", date or future(), time, "Consultation")

    def test_create_and_read(self):
        appt = self.book("3 PM")
        self.assertEqual(appt["time"], "15:00")
        self.assertEqual(appt["phone"], "+919876543210")
        self.assertEqual(appt["status"], "pending")

    def test_double_booking_blocked(self):
        self.book("10:00")
        with self.assertRaises(AppointmentError) as ctx:
            self.book("10 AM", name="Someone else")
        self.assertEqual(ctx.exception.code, "conflict")

    def test_cancelled_slot_can_be_rebooked(self):
        appt = self.book("10:00")
        services.cancel_appointment(appt["id"], "9876543210")
        self.assertEqual(self.book("10:00", name="New")["status"], "pending")

    def test_wrong_phone_cannot_cancel(self):
        appt = self.book()
        with self.assertRaises(AppointmentError) as ctx:
            services.cancel_appointment(appt["id"], "9000000000")
        self.assertEqual(ctx.exception.code, "not_found")
        self.assertEqual(services.get_appointment(appt["id"])["status"], "pending")

    def test_reschedule_resets_reminder_and_checks_conflicts(self):
        first, second = self.book("10:00"), self.book("11:00", name="B")
        with database.db() as c:
            c.execute("UPDATE appointments SET reminder_sent = 1 WHERE id = ?", (first["id"],))
        with self.assertRaises(AppointmentError):
            services.reschedule_appointment(first["id"], future(), "11:00", "9876543210")
        moved = services.reschedule_appointment(first["id"], future(), "12:00", "9876543210")
        self.assertEqual(moved["time"], "12:00")
        with database.db() as c:
            flag = c.execute("SELECT reminder_sent AS flag FROM appointments WHERE id = ?", (first["id"],)).fetchone()["flag"]
        self.assertEqual(flag, 0)
        self.assertEqual(second["time"], "11:00")

    def test_rejects_past_and_off_slot(self):
        with self.assertRaises(AppointmentError):
            self.book("10:00", date="2020-01-01")
        with self.assertRaises(AppointmentError):
            self.book("03:28")

    def test_available_slots_and_stats(self):
        self.book("10:00")
        slots = services.available_slots(future())["available_slots"]
        self.assertNotIn("10:00", slots)
        self.assertIn("11:00", slots)
        self.assertEqual(services.stats()["total"], 1)

    def test_status_change_reports_previous_status(self):
        appt = self.book("10:00")
        changed = services.update_status(appt["id"], "confirmed")
        self.assertEqual((changed["previous_status"], changed["status"]), ("pending", "confirmed"))
        again = services.update_status(appt["id"], "confirmed")
        self.assertEqual(again["previous_status"], "confirmed")


if __name__ == "__main__":
    unittest.main()
