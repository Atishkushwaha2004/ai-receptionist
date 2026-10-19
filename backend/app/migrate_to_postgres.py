"""One-time copy of your local SQLite data into Neon (PostgreSQL).

  1. put  DATABASE_URL=<your Neon connection string>  in .env
  2. python -m backend.app.migrate_to_postgres                      (uses ./appointments.db)
     python -m backend.app.migrate_to_postgres C:\\path\\to\\appointments.db

Safe to run twice: ids that already exist in Neon are skipped. Dates, times and phone numbers are
cleaned on the way in, and a duplicate active slot is copied as 'cancelled', so the unique-slot rule
can be created. Your SQLite file is only read, never changed.
"""
import os
import sqlite3
import sys
from pathlib import Path

from . import config
from .clean_db import plan_fixes
from .database import DEFAULT_DB, create_table, db, describe_database, using_postgres


def read_source(path):
    """Rows of the SQLite file as dicts; columns an old file lacks get their defaults."""
    source = sqlite3.connect(path)
    source.row_factory = sqlite3.Row
    columns = {r["name"] for r in source.execute("PRAGMA table_info(appointments)")}

    def pick(name, default):
        return name if name in columns else f"{default} AS {name}"

    rows = source.execute(
        f"""
        SELECT id, name, phone, date, time, purpose,
               {pick('status', "'pending'")}, {pick('created_at', 'NULL')}, {pick('reminder_sent', '0')}
        FROM appointments ORDER BY id
        """
    ).fetchall()
    try:
        settings = [dict(r) for r in source.execute("SELECT key, value FROM settings")]
    except sqlite3.OperationalError:
        settings = []
    source.close()
    return [dict(r) for r in rows], settings


def copy_rows(rows, settings=()):
    """Insert cleaned rows into the ACTIVE database. Returns (copied, skipped, notes)."""
    fixed, duplicates, problems = plan_fixes(rows)
    copied = 0
    with db() as connection:
        for row in rows:
            new = fixed[row["id"]]
            cursor = connection.execute(
                """
                INSERT INTO appointments
                    (id, name, phone, date, time, purpose, status, created_at, reminder_sent)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (id) DO NOTHING
                """,
                (row["id"], row["name"], new["phone"], new["date"], new["time"], row["purpose"],
                 new["status"], row["created_at"], row["reminder_sent"]),
            )
            copied += max(cursor.rowcount, 0)
        for item in settings:
            connection.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO NOTHING",
                (item["key"], item["value"]),
            )
        if using_postgres():
            # keep the id counter ahead of the ids we just copied
            connection.execute(
                "SELECT setval(pg_get_serial_sequence('appointments', 'id'), "
                "(SELECT COALESCE(MAX(id), 1) FROM appointments))"
            )
    return copied, len(rows) - copied, duplicates + problems


def main():
    config.load_env()  # read .env (DATABASE_URL), same file the server uses
    if not using_postgres():
        print("DATABASE_URL is not set.")
        print(f".env file read: {config.ENV_PATH or 'NONE FOUND'}")
        print("Add  DATABASE_URL=<your Neon connection string>  to that file (no quotes) and run again.")
        return
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(os.getenv("DATABASE_PATH") or DEFAULT_DB)
    if not source.exists():
        print(f"SQLite file not found: {source}")
        return

    print(f"Copying {source}  ->  {describe_database()}")
    rows, settings = read_source(source)
    create_table()
    copied, skipped, notes = copy_rows(rows, settings)
    print(f"{copied} appointment(s) copied, {skipped} already existed.")
    for line in notes:
        print(line)
    print("Done. Start the server and check /admin.")


if __name__ == "__main__":
    main()