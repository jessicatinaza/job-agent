"""SQLite connection, schema, and timestamp conversion.

This is the only module besides `repository.py` that talks to SQLite, and it
holds the schema (DDL). Row-level reads and writes live in `repository.py`.

Timestamps: Python code only ever handles timezone-aware UTC datetimes. They
are stored as fixed-width ISO-8601 text, e.g. "2026-12-02T21:26:16.000000+00:00".
Because every stored value has the same width and the same +00:00 offset,
sorting the text sorts chronologically, so ORDER BY on these columns is correct.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from job_agent.tracker.models import Status, WorkArrangement

logger = logging.getLogger(__name__)

# src/job_agent/tracker/db.py -> parents[3] is the repository root.
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "jobs.db"
DB_ENV_VAR = "JOB_AGENT_DB"

# Bump when the schema changes, and add the step to `_steps_from`.
SCHEMA_VERSION = 2

# Backups go in a folder beside the database: data/jobs.db -> data/backups/ (ignored by Git).
BACKUP_FOLDER = "backups"


class MigrationError(RuntimeError):
    """A schema upgrade was stopped before it changed anything."""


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
    try:
        conn.row_factory = sqlite3.Row             # rows readable by column name: row["company"]
        conn.execute("PRAGMA foreign_keys = ON")   # off by default in SQLite, per connection
        init_schema(conn)
    except BaseException:
        conn.close()  # a failed upgrade leaves no open connection behind
        raise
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

# Version 1: jobs and their status history. Released: its text must not change.
SCHEMA_V1: tuple[str, ...] = (
    f"""CREATE TABLE IF NOT EXISTS jobs (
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
) STRICT""",
    f"""CREATE TABLE IF NOT EXISTS status_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id      INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    from_status TEXT    CHECK (from_status IN ({STATUSES})),
    to_status   TEXT    NOT NULL CHECK (to_status IN ({STATUSES})),
    changed_at  TEXT    NOT NULL CHECK (changed_at LIKE '{_TS_PATTERN}'),
    note        TEXT
) STRICT""",
    "CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status)",
    "CREATE INDEX IF NOT EXISTS idx_history_job ON status_history(job_id, id)",
)

# Version 1 to 2: the company watch (docs/FINDING.md, slice 1). Adds two tables and leaves
# jobs and status_history as they are. A released step never changes, so its values are
# spelled out here instead of coming from enums or _TS_PATTERN.
V1_TO_V2: tuple[str, ...] = (
    """CREATE TABLE watched_companies (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT    NOT NULL CHECK (trim(name) <> ''),
    board_kind       TEXT    NOT NULL CHECK (board_kind IN ('greenhouse', 'lever', 'ashby')),
    board_token      TEXT    NOT NULL CHECK (trim(board_token) <> ''),
    careers_url      TEXT,
    created_at       TEXT    NOT NULL CHECK (created_at LIKE '____-__-__T__:__:__.______+00:00'),
    last_checked_at  TEXT    CHECK (last_checked_at LIKE '____-__-__T__:__:__.______+00:00'),
    last_check_error TEXT,
    empty_checks     INTEGER NOT NULL DEFAULT 0 CHECK (empty_checks >= 0),
    UNIQUE (board_kind, board_token)
) STRICT""",
    """CREATE TABLE board_postings (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id    INTEGER NOT NULL REFERENCES watched_companies(id) ON DELETE CASCADE,
    external_id   TEXT    NOT NULL CHECK (trim(external_id) <> ''),
    title         TEXT    NOT NULL CHECK (trim(title) <> ''),
    location      TEXT,
    url           TEXT,
    first_seen_at TEXT    NOT NULL CHECK (first_seen_at LIKE '____-__-__T__:__:__.______+00:00'),
    last_seen_at  TEXT    NOT NULL CHECK (last_seen_at LIKE '____-__-__T__:__:__.______+00:00'),
    removed_at    TEXT    CHECK (removed_at LIKE '____-__-__T__:__:__.______+00:00'),
    job_id        INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    UNIQUE (company_id, external_id)
) STRICT""",
    # Each job links to at most one posting; any number of postings can have no job,
    # because empty values never collide in a unique index.
    "CREATE UNIQUE INDEX idx_postings_job ON board_postings(job_id)",
)


def init_schema(conn: sqlite3.Connection) -> None:
    """Create or upgrade the schema to SCHEMA_VERSION. Safe to call on every connection.

    When the schema is already current this only reads, so opening a connection never
    takes the write lock. A database that already held data (version 1 or later) is
    backed up before it's upgraded; see `_backup_before_upgrade`.
    """
    start = _user_version(conn)
    if start > SCHEMA_VERSION:
        raise RuntimeError(
            f"Database schema v{start} is newer than this code (v{SCHEMA_VERSION}). Update the app."
        )
    version = start
    while version < SCHEMA_VERSION:
        _upgrade(conn, version, _steps_from(version), backup=start >= 1 and version == start)
        version = _user_version(conn)


def _steps_from(version: int) -> tuple[str, ...]:
    """The statements that take the schema from `version` to `version + 1`."""
    return {0: SCHEMA_V1, 1: V1_TO_V2}[version]


def _upgrade(
    conn: sqlite3.Connection, from_version: int, statements: tuple[str, ...], *, backup: bool
) -> None:
    """Run one upgrade step in a single transaction: all of it or none of it.

    BEGIN IMMEDIATE takes the write lock first, so two connections opening the database
    at once can't both upgrade it: the second waits, sees the new version and stops. Any
    failure (the backup, a statement or the commit) rolls everything back, including the
    version number, which SQLite changes inside the same transaction.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        if _user_version(conn) != from_version:  # another connection got there first
            conn.rollback()
            return
        if backup:
            _backup_before_upgrade(conn, from_version)
        for statement in statements:
            conn.execute(statement)
        conn.execute(f"PRAGMA user_version = {from_version + 1}")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


# --- Backups ------------------------------------------------------------------

def _backup_before_upgrade(conn: sqlite3.Connection, from_version: int) -> Path | None:
    """Copy the database into a `backups` folder beside it, before an upgrade.

    For data/jobs.db the copy is data/backups/jobs-v1-<UTC time>.db. It runs while `conn`
    holds the write lock, so no write can land between the copy and the upgrade. The
    copy is written under a ".partial" name, checked, and only then renamed, so a failed
    backup never leaves a file that looks complete. Any failure raises MigrationError,
    and the caller rolls back before anything is changed.
    Returns the backup's path, or None for an in-memory database (nothing to keep).
    """
    source = _database_file(conn)
    if source is None:
        return None
    folder = source.parent / BACKUP_FOLDER
    stamp = utc_now().strftime("%Y%m%dT%H%M%S%fZ")
    target = folder / f"{source.stem}-v{from_version}-{stamp}.db"
    partial = folder / f"{target.name}.partial"
    wrote_partial = False
    try:
        folder.mkdir(exist_ok=True)
        if target.exists() or partial.exists():
            raise FileExistsError(target.name)  # never overwrite an earlier backup
        wrote_partial = True
        _copy_database(source, partial)
        _check_backup(conn, partial, from_version)
        partial.rename(target)
    except Exception as e:
        if wrote_partial:
            partial.unlink(missing_ok=True)
        raise MigrationError(
            f"Couldn't back up {source.name} before upgrading it to schema "
            f"v{from_version + 1}, so nothing was changed ({type(e).__name__}: {e})"
        ) from e
    logger.warning(
        "Backed up %s to %s before upgrading it to schema v%d",
        source.name, target, from_version + 1,
    )
    return target


def _copy_database(source: Path, target: Path) -> None:
    """Write a consistent, compact copy of `source` to `target`, which must not exist.

    Uses VACUUM INTO on a second, read-only connection. In the default rollback-journal
    mode a reader can work while the upgrading connection holds the write lock, and
    VACUUM INTO is an ordinary statement: it obeys the busy timeout and raises instead of
    waiting forever. (Connection.backup() run from the locked connection hung in a trial.)
    """
    reader = sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True, timeout=5.0)
    try:
        reader.execute("VACUUM INTO ?", (str(target),))
    finally:
        reader.close()


def _check_backup(conn: sqlite3.Connection, copy: Path, from_version: int) -> None:
    """Refuse a copy that is damaged, has the wrong version, or is missing rows."""
    check = sqlite3.connect(f"{copy.as_uri()}?mode=ro", uri=True)
    try:
        if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("the copy failed SQLite's integrity check")
        if _user_version(check) != from_version:
            raise ValueError("the copy has the wrong schema version")
        for table in ("jobs", "status_history"):
            if _count(check, table) != _count(conn, table):
                raise ValueError(f"the copy's {table} row count differs")
    finally:
        check.close()


def _database_file(conn: sqlite3.Connection) -> Path | None:
    """The main database's file, or None for an in-memory database."""
    for _seq, name, file in conn.execute("PRAGMA database_list"):
        if name == "main":
            return Path(file) if file else None
    return None


def _user_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _count(conn: sqlite3.Connection, table: str) -> int:
    # Only ever called with the fixed table names above, never with outside input.
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
