"""SQLite connection, schema, and timestamp conversion.

This is the only module besides `repository.py` that talks to SQLite, and it
holds the schema (DDL). Row-level reads and writes live in `repository.py`.

Timestamps: Python code only ever handles timezone-aware UTC datetimes. They
are stored as fixed-width ISO-8601 text, e.g. "2026-12-02T21:26:16.000000+00:00".
Because every stored value has the same width and the same +00:00 offset,
sorting the text sorts chronologically, so ORDER BY on these columns is correct.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from job_agent.tracker.models import Status, WorkArrangement

# src/job_agent/tracker/db.py -> parents[3] is the repository root.
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "jobs.db"
DB_ENV_VAR = "JOB_AGENT_DB"

# Bump when the schema changes, and add a migration step in `init_schema`.
SCHEMA_VERSION = 1


# --- Timestamps ---------------------------------------------------------------

def utc_now() -> datetime:
    """The current time as an aware UTC datetime."""
    return datetime.now(UTC)


def to_db_timestamp(dt: datetime) -> str:
    """Aware datetime -> fixed-width UTC ISO-8601 text. Rejects naive datetimes."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"Naive datetime not allowed (no timezone): {dt!r}")
    return dt.astimezone(UTC).isoformat(timespec="microseconds")


def from_db_timestamp(text: str) -> datetime:
    """Stored text -> aware UTC datetime. Rejects text without a +00:00 offset."""
    dt = datetime.fromisoformat(text)
    if dt.utcoffset() != timedelta(0):
        raise ValueError(f"Stored timestamp is not UTC: {text!r}")
    return dt.astimezone(UTC)


# --- Connection ---------------------------------------------------------------

def default_db_path() -> Path:
    """The database to use: $JOB_AGENT_DB if set, else data/jobs.db.

    A relative $JOB_AGENT_DB is resolved against the project root, so the app
    opens the same file no matter which directory it is started from.
    """
    override = os.environ.get(DB_ENV_VAR)
    if not override:
        return DEFAULT_DB_PATH
    path = Path(override).expanduser()
    return path if path.is_absolute() else PROJECT_ROOT / path


def connect(path: str | Path | None = None, *, timeout: float = 5.0) -> sqlite3.Connection:
    """Open (creating if needed) a tracker database and make sure its schema exists.

    Pass ":memory:" for a throwaway in-memory database (used by tests).

    `timeout` is SQLite's busy timeout in seconds: how long a write waits for
    another connection's write lock before raising "database is locked".
    Connections keep Python's default same-thread check: open one per unit of
    work and close it, rather than sharing one across threads.
    """
    if path is None:
        path = default_db_path()
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(path, timeout=timeout)
    conn.row_factory = sqlite3.Row             # rows readable by column name: row["company"]
    conn.execute("PRAGMA foreign_keys = ON")   # off by default in SQLite, per connection
    init_schema(conn)
    return conn


# --- Schema -------------------------------------------------------------------

def _sql_list(values: type[Status] | type[WorkArrangement]) -> str:
    """Enum -> "'a', 'b', 'c'" for a CHECK (... IN (...)) clause.

    Only ever called with our own enums (fixed constants, never user input),
    so building SQL from them with an f-string is safe.
    """
    return ", ".join(f"'{member.value}'" for member in values)


# Fixed-width UTC ISO-8601: YYYY-MM-DDTHH:MM:SS.ffffff+00:00 (`_` matches any one character).
_TS_PATTERN = "____-__-__T__:__:__.______+00:00"

STATUSES = _sql_list(Status)
ARRANGEMENTS = _sql_list(WorkArrangement)

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS jobs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    company          TEXT    NOT NULL CHECK (trim(company) <> ''),
    title            TEXT    NOT NULL CHECK (trim(title) <> ''),
    url              TEXT    UNIQUE,
    location         TEXT,
    source           TEXT,
    description      TEXT,
    notes            TEXT,
    work_arrangement TEXT    CHECK (work_arrangement IN ({ARRANGEMENTS})),
    salary_min       INTEGER CHECK (salary_min >= 0),
    salary_max       INTEGER CHECK (salary_max >= 0),
    contact_name     TEXT,
    contact_email    TEXT,
    status           TEXT    NOT NULL DEFAULT 'found' CHECK (status IN ({STATUSES})),
    created_at       TEXT    NOT NULL CHECK (created_at LIKE '{_TS_PATTERN}'),
    updated_at       TEXT    NOT NULL CHECK (updated_at LIKE '{_TS_PATTERN}'),
    CHECK (salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max)
) STRICT;

CREATE TABLE IF NOT EXISTS status_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id      INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    from_status TEXT    CHECK (from_status IN ({STATUSES})),
    to_status   TEXT    NOT NULL CHECK (to_status IN ({STATUSES})),
    changed_at  TEXT    NOT NULL CHECK (changed_at LIKE '{_TS_PATTERN}'),
    note        TEXT
) STRICT;

CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_history_job ON status_history(job_id, id);
"""


def init_schema(conn: sqlite3.Connection) -> None:
    """Create tables if missing. Safe to call on every connection (idempotent).

    When the schema is already current this only reads, so opening a
    connection never takes the write lock.
    """
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise RuntimeError(
            f"Database schema v{version} is newer than this code (v{SCHEMA_VERSION}). Update the app."
        )
    if version == SCHEMA_VERSION:
        return
    conn.executescript(SCHEMA)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()
