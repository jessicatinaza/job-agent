"""Schema constraints, connection setup, and timestamp conversion in db.py.

These tests use raw SQL on purpose: they check that the database itself
enforces the rules, even for writes that bypass repository.py.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from job_agent.tracker import db

# Captured at import, before the autouse fixture replaces it for each test.
REAL_DEFAULT_DB_PATH = db.default_db_path

TS = db.to_db_timestamp(datetime(2026, 12, 2, 21, 0, tzinfo=UTC))
VALID_JOB = {
    "company": "Acme",
    "title": "Engineer",
    "status": "found",
    "work_arrangement": None,
    "salary_min": None,
    "salary_max": None,
    "created_at": TS,
    "updated_at": TS,
}
INSERT_JOB = f"INSERT INTO jobs ({', '.join(VALID_JOB)}) VALUES ({', '.join(['?'] * len(VALID_JOB))})"
INSERT_HISTORY = (
    "INSERT INTO status_history (job_id, from_status, to_status, changed_at) VALUES (?, ?, ?, ?)"
)


def insert_job(conn: sqlite3.Connection, **overrides: object) -> int:
    row = {**VALID_JOB, **overrides}
    with conn:
        return conn.execute(INSERT_JOB, tuple(row.values())).lastrowid


# --- Connection -----------------------------------------------------------------

def test_foreign_keys_enabled_on_new_connection(conn: sqlite3.Connection) -> None:
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_schema_version_is_set(conn: sqlite3.Connection) -> None:
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION


def test_connect_creates_parent_directory(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "dir" / "test.db"
    connection = db.connect(path)
    connection.close()
    assert path.exists()


def test_connect_without_path_is_blocked_in_tests() -> None:
    with pytest.raises(AssertionError, match="must not open the default database"):
        db.connect()


def test_default_db_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv(db.DB_ENV_VAR, raising=False)
    assert REAL_DEFAULT_DB_PATH() == db.PROJECT_ROOT / "data" / "jobs.db"

    monkeypatch.setenv(db.DB_ENV_VAR, "data/demo.db")
    assert REAL_DEFAULT_DB_PATH() == db.PROJECT_ROOT / "data" / "demo.db"

    absolute = tmp_path / "other.db"
    monkeypatch.setenv(db.DB_ENV_VAR, str(absolute))
    assert REAL_DEFAULT_DB_PATH() == absolute


# --- Timestamps -----------------------------------------------------------------

def test_naive_datetime_rejected() -> None:
    with pytest.raises(ValueError, match="Naive datetime"):
        db.to_db_timestamp(datetime(2026, 12, 2, 12, 0))


def test_round_trip_returns_equal_aware_utc_datetime() -> None:
    eastern = timezone(timedelta(hours=-5))
    original = datetime(2026, 12, 2, 16, 26, 16, 123456, tzinfo=eastern)
    text = db.to_db_timestamp(original)
    back = db.from_db_timestamp(text)
    assert text == "2026-12-02T21:26:16.123456+00:00"
    assert back == original
    assert back.utcoffset() == timedelta(0)


def test_stored_text_is_fixed_width_even_without_microseconds() -> None:
    text = db.to_db_timestamp(datetime(2026, 12, 2, 21, 0, tzinfo=UTC))
    assert text == "2026-12-02T21:00:00.000000+00:00"


def test_text_order_matches_time_order() -> None:
    earlier = datetime(2026, 12, 2, 9, 0, 0, 999999, tzinfo=UTC)
    later = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)
    assert db.to_db_timestamp(earlier) < db.to_db_timestamp(later)


@pytest.mark.parametrize("text", ["2026-12-02T16:00:00.000000-05:00", "2026-12-02T16:00:00"])
def test_from_db_timestamp_rejects_non_utc_text(text: str) -> None:
    with pytest.raises(ValueError, match="not UTC"):
        db.from_db_timestamp(text)


# --- Constraints ----------------------------------------------------------------

def test_valid_insert_accepted(conn: sqlite3.Connection) -> None:
    """Control case, so the rejections below aren't false positives."""
    assert insert_job(conn, salary_min=100_000, salary_max=150_000, work_arrangement="remote") == 1


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"status": "ghosted"}, id="bad status"),
        pytest.param({"company": "   "}, id="empty company"),
        pytest.param({"title": ""}, id="empty title"),
        pytest.param({"salary_min": 150_000, "salary_max": 100_000}, id="salary_min > salary_max"),
        pytest.param({"salary_min": -1}, id="negative salary"),
        pytest.param({"salary_min": "lots"}, id="text in INTEGER column (STRICT)"),
        pytest.param({"work_arrangement": "moon"}, id="bad work_arrangement"),
        pytest.param({"created_at": "2026-12-02 16:26"}, id="malformed timestamp"),
        pytest.param({"updated_at": "2026-12-02T16:26:00.000000"}, id="naive timestamp text"),
    ],
)
def test_invalid_job_rows_rejected(conn: sqlite3.Connection, overrides: dict) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        insert_job(conn, **overrides)
    assert conn.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0


def test_history_rejects_bad_status_and_unknown_job(conn: sqlite3.Connection) -> None:
    job_id = insert_job(conn)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"), conn:
        conn.execute(INSERT_HISTORY, (job_id, None, "ghosted", TS))
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"), conn:
        conn.execute(INSERT_HISTORY, (999, None, "found", TS))


def test_deleting_job_cascades_to_history(conn: sqlite3.Connection) -> None:
    job_id = insert_job(conn)
    other_id = insert_job(conn, company="Other Co")
    with conn:
        conn.execute(INSERT_HISTORY, (job_id, None, "found", TS))
        conn.execute(INSERT_HISTORY, (job_id, "found", "tailored", TS))
        conn.execute(INSERT_HISTORY, (other_id, None, "found", TS))

    with conn:
        conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))

    count = "SELECT count(*) FROM status_history WHERE job_id = ?"
    assert conn.execute(count, (job_id,)).fetchone()[0] == 0
    assert conn.execute(count, (other_id,)).fetchone()[0] == 1


def test_init_schema_twice_is_harmless(conn: sqlite3.Connection) -> None:
    insert_job(conn)
    db.init_schema(conn)
    db.init_schema(conn)
    assert conn.execute("SELECT count(*) FROM jobs").fetchone()[0] == 1
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION


def test_init_schema_does_not_write_when_current(conn: sqlite3.Connection) -> None:
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    db.init_schema(conn)
    conn.set_trace_callback(None)
    assert statements == ["PRAGMA user_version"]


def test_reopening_existing_database_needs_no_write_lock(tmp_path: Path) -> None:
    """Another connection holds the write lock; opening a new one must not wait for it."""
    path = tmp_path / "busy.db"
    db.connect(path).close()  # create the schema
    holder = sqlite3.connect(path)
    holder.execute("BEGIN IMMEDIATE")
    try:
        reader = db.connect(path, timeout=0)  # timeout=0: fail at once if it needed the lock
        assert reader.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0
        reader.close()
    finally:
        holder.rollback()
        holder.close()


def test_newer_schema_version_refused(conn: sqlite3.Connection) -> None:
    conn.execute(f"PRAGMA user_version = {db.SCHEMA_VERSION + 1}")
    with pytest.raises(RuntimeError, match="newer than this code"):
        db.init_schema(conn)
