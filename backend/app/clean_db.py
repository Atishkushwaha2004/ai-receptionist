"""One-time cleanup of existing appointment data (SQLite file, or Neon/PostgreSQL if DATABASE_URL is set).

    python -m backend.app.clean_db --dry-run     (only show what would change)
    python -m backend.app.clean_db               (apply)

What it does:
  * SQLite: makes a backup copy first (appointments_backup_<time>.db)
  * converts times like '10:00 AM', '11AM', '3 PM'  ->  '10:00', '11:00', '15:00'
  * converts dates like '12/10/2026' (DD/MM/YYYY)    ->  '2026-10-12'
  * converts phones to +91XXXXXXXXXX format
  * if two ACTIVE appointments share one slot, keeps the oldest and marks the rest 'cancelled'
"""
import argparse
import sqlite3
from datetime import datetime
from pathlib import Path

from .database import create_table, db_path, get_connection, using_postgres
from .utils import normalize_date, normalize_phone, normalize_time


def plan_fixes(rows):
    """rows: records with id, phone, date, time, status (ascending id).
    Returns (fixed, duplicates, problems): fixed maps id -> cleaned values."""
    fixed, problems = {}, []
    for row in rows:
        new = {"phone": row["phone"], "date": row["date"], "time": row["time"], "status": row["status"]}
        for field, func in (("phone", normalize_phone), ("date", normalize_date), ("time", normalize_time)):
            try:
                new[field] = func(row[field])
            except ValueError:
                problems.append(f"  #{row['id']}: cannot read {field} {row[field]!r} (left as is)")
        fixed[row["id"]] = new

    seen, duplicates = {}, []
    for appointment_id, new in fixed.items():  # ascending id -> the oldest wins
        if new["status"] == "cancelled":
            continue
        slot = (new["date"], new["time"])
        if slot in seen:
            new["status"] = "cancelled"
            duplicates.append(f"  #{appointment_id} duplicates #{seen[slot]} at {slot[0]} {slot[1]} -> cancelled")
        else:
            seen[slot] = appointment_id
    return fixed, duplicates, problems


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    dry = parser.parse_args().dry_run

    if using_postgres():
        print("Database: PostgreSQL (DATABASE_URL). Tip: create a Neon branch/snapshot first if you want a backup.")
    else:
        path = Path(db_path())
        if not path.exists():
            print(f"No database at {path}")
            return

    connection = get_connection()
    if not dry and not using_postgres():
        backup = path.with_name(f"{path.stem}_backup_{datetime.now():%Y%m%d_%H%M%S}.db")
        target = sqlite3.connect(backup)
        connection.backup(target)
        target.close()
        print(f"Backup saved: {backup}")

    rows = connection.execute(
        "SELECT id, phone, date, time, status FROM appointments ORDER BY id"
    ).fetchall()
    fixed, duplicates, problems = plan_fixes(rows)

    changed = 0
    for row in rows:
        new = fixed[row["id"]]
        if all(new[k] == row[k] for k in new):
            continue
        changed += 1
        diff = ", ".join(f"{k}: {row[k]!r} -> {new[k]!r}" for k in new if new[k] != row[k])
        print(f"  #{row['id']}: {diff}")
        if not dry:
            connection.execute(
                "UPDATE appointments SET phone = ?, date = ?, time = ?, status = ? WHERE id = ?",
                (new["phone"], new["date"], new["time"], new["status"], row["id"]),
            )

    if not dry:
        connection.commit()
    connection.close()

    print(f"\n{changed} row(s) {'would be ' if dry else ''}changed.")
    for line in duplicates:
        print(line)
    for line in problems:
        print(line)
    if not dry:
        create_table()  # builds the unique-slot index now that duplicates are gone
        print("Done.")


if __name__ == "__main__":
    main()
