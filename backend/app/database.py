"""Database helpers. Two modes, chosen by .env:

  * DATABASE_URL set   -> PostgreSQL (e.g. Neon). Use this on Render: the data lives outside Render.
  * DATABASE_URL empty -> local SQLite file (appointments.db). Good for development.

All SQL in the project is written with '?' placeholders; for PostgreSQL they are converted to '%s' here.
"""
import logging
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # only needed when DATABASE_URL is set
    psycopg = None
    dict_row = None

logger = logging.getLogger(__name__)

# <project root>/appointments.db  (override with DATABASE_PATH in .env)
DEFAULT_DB = Path(__file__).resolve().parents[2] / "appointments.db"

# "Duplicate / constraint" errors of both drivers, so `except IntegrityError` works in either mode
IntegrityError = (sqlite3.IntegrityError,) + ((psycopg.IntegrityError,) if psycopg else ())


def database_url():
    return (os.getenv("DATABASE_URL") or "").strip()


def using_postgres():
    return bool(database_url())


def db_path():
    return os.getenv("DATABASE_PATH") or str(DEFAULT_DB)


def describe_database():
    """For the startup log. Never includes the password."""
    if using_postgres():
        return f"PostgreSQL ({urlparse(database_url()).hostname})"
    return f"SQLite file {db_path()}"


class _PostgresConnection:
    """Lets a psycopg connection accept the same '?' placeholders the SQLite code uses."""

    def __init__(self, connection):
        self._connection = connection

    def execute(self, sql, params=()):
        return self._connection.execute(sql.replace("?", "%s"), params or None)

    def commit(self):
        self._connection.commit()

    def rollback(self):
        self._connection.rollback()

    def close(self):
        self._connection.close()


def get_connection():
    if using_postgres():
        if psycopg is None:
            raise RuntimeError('DATABASE_URL is set but psycopg is not installed: pip install "psycopg[binary]"')
        return _PostgresConnection(
            psycopg.connect(
                database_url(),
                connect_timeout=10,
                prepare_threshold=None,  # safe behind Neon's connection pooler
                row_factory=dict_row,
            )
        )
    connection = sqlite3.connect(db_path(), timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


@contextmanager
def db(immediate=False):
    """Commit on success, rollback on error, always close.
    immediate=True takes the SQLite write lock up-front (check-then-write). On PostgreSQL the
    unique-slot index protects against double booking instead, so it is not needed there."""
    connection = get_connection()
    try:
        if immediate and not using_postgres():
            connection.execute("BEGIN IMMEDIATE")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


EXTRA_COLUMNS = [
    ("status", "TEXT NOT NULL DEFAULT 'pending'"),
    ("created_at", "TEXT"),
    ("reminder_sent", "INTEGER NOT NULL DEFAULT 0"),
]


def create_table():
    postgres = using_postgres()
    id_column = "id SERIAL PRIMARY KEY" if postgres else "id INTEGER PRIMARY KEY AUTOINCREMENT"

    with db() as connection:
        connection.execute(
            f"""
            CREATE TABLE IF NOT EXISTS appointments (
                {id_column},
                name TEXT NOT NULL,
                phone TEXT NOT NULL,
                date TEXT NOT NULL,
                time TEXT NOT NULL,
                purpose TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT,
                reminder_sent INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        # Older tables: add whichever columns are missing
        if postgres:
            for column, ddl in EXTRA_COLUMNS:
                connection.execute(f"ALTER TABLE appointments ADD COLUMN IF NOT EXISTS {column} {ddl}")
        else:
            existing = {r["name"] for r in connection.execute("PRAGMA table_info(appointments)")}
            for column, ddl in EXTRA_COLUMNS:
                if column not in existing:
                    connection.execute(f"ALTER TABLE appointments ADD COLUMN {column} {ddl}")

        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_appointments_slot ON appointments(date, time)"
        )

    # No two active appointments may share a slot (enforced by the database itself)
    try:
        with db() as connection:
            connection.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS uniq_active_slot
                ON appointments(date, time) WHERE status != 'cancelled'
                """
            )
    except IntegrityError:
        logger.warning(
            "Duplicate active slots exist, unique index not created. "
            "Run:  python -m backend.app.clean_db"
        )


def get_setting(key, default=None):
    with db() as connection:
        row = connection.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return default if row is None else row["value"]


def set_setting(key, value):
    with db() as connection:
        connection.execute(
            """
            INSERT INTO settings (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, str(value)),
        )
