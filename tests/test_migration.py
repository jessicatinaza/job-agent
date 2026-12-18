"""Schema upgrades: version 1 to 2 (docs/FINDING.md, slice 1).

Every test builds its own database, from FROZEN_V1_SCHEMA, in memory or in pytest's
temporary folder. Nothing here opens data/jobs.db or data/demo.db.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from job_agent.tracker import db

# The version 1 schema exactly as released, with every enum value spelled out. Never edit
# it: it stands for databases that already exist on people's machines.
FROZEN_V1_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    company          TEXT    NOT NULL CHECK (trim(company) <> ''),
    title            TEXT    NOT NULL CHECK (trim(title) <> ''),
    url              TEXT    UNIQUE,
    location         TEXT,
    source           TEXT,
    description      TEXT,
    notes            TEXT,
    work_arrangement TEXT    CHECK (work_arrangement IN ('remote', 'hybrid', 'onsite')),
    salary_min       INTEGER CHECK (salary_min >= 0),
    salary_max       INTEGER CHECK (salary_max >= 0),
    contact_name     TEXT,
    contact_email    TEXT,
    status           TEXT    NOT NULL DEFAULT 'found' CHECK (status IN ('found', 'tailored', 'approved', 'applied', 'interview', 'rejected', 'offer', 'passed')),
    created_at       TEXT    NOT NULL CHECK (created_at LIKE '____-__-__T__:__:__.______+00:00'),
    updated_at       TEXT    NOT NULL CHECK (updated_at LIKE '____-__-__T__:__:__.______+00:00'),
    CHECK (salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max)
) STRICT;

CREATE TABLE IF NOT EXISTS status_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id      INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    from_status TEXT    CHECK (from_status IN ('found', 'tailored', 'approved', 'applied', 'interview', 'rejected', 'offer', 'passed')),
    to_status   TEXT    NOT NULL CHECK (to_status IN ('found', 'tailored', 'approved', 'applied', 'interview', 'rejected', 'offer', 'passed')),
    changed_at  TEXT    NOT NULL CHECK (changed_at LIKE '____-__-__T__:__:__.______+00:00'),
    note        TEXT
) STRICT;

CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_history_job ON status_history(job_id, id);
"""

T1 = "2026-01-05T09:00:00.000000+00:00"
T2 = "2026-01-06T09:00:00.000000+00:00"
T3 = "2026-01-07T09:00:00.000000+00:00"
T4 = "2026-01-08T09:00:00.000000+00:00"

# Fictional rows: one job with every field filled, one with only the required ones.
JOBS = [
    (1, "Riverlark Software", "Account Executive", "https://careers.example.com/jobs/1",
     "Denver, CO", "Referral", "Full posting text.", "Met the team at a meetup.", "hybrid",
     90000, 120000, "Sam Rivera", "sam@example.com", "applied", T1, T4),
    (2, "Brindlecove Analytics", "Sales Development Rep", None, None, None, None, None,
     None, None, None, None, None, "found", T2, T2),
]
HISTORY = [
    (1, 1, None, "found", T1, None),
    (2, 1, "found", "tailored", T2, "Tailored the resume"),
    (3, 1, "tailored", "approved", T3, None),
    (4, 1, "approved", "applied", T4, "Applied on the company site"),
    (5, 2, None, "found", T2, None),
]

NEW_TABLES = {"watched_companies", "board_postings"}

COMPANY = {"name": "Riverlark Software", "board_kind": "greenhouse",
           "board_token": "riverlark", "careers_url": None, "created_at": T1,
           "last_checked_at": None, "last_check_error": None, "empty_checks": 0}
POSTING = {"company_id": 1, "external_id": "4012345", "title": "Sales Development Rep",
           "location": "Remote", "url": "https://careers.example.com/jobs/4012345",
           "first_seen_at": T1, "last_seen_at": T1, "removed_at": None, "job_id": 1}


def make_v1_database(path: Path | str) -> sqlite3.Connection:
    """A version 1 database with the fictional rows, built without the app's code."""
    raw = sqlite3.connect(path)
    raw.executescript(FROZEN_V1_SCHEMA)
    raw.executemany(f"INSERT INTO jobs VALUES ({', '.join('?' * 16)})", JOBS)
    raw.executemany("INSERT INTO status_history VALUES (?, ?, ?, ?, ?, ?)", HISTORY)
    raw.execute("PRAGMA user_version = 1")
    raw.commit()
    return raw


@pytest.fixture
def v1_path(tmp_path: Path) -> Path:
    path = tmp_path / "jobs.db"
    make_v1_database(path).close()
    return path


def open_raw(path: Path) -> sqlite3.Connection:
    """Open without the app's code, so nothing is upgraded by opening."""
    return sqlite3.connect(path)


def version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def table_names(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def v1_definitions(conn: sqlite3.Connection) -> list[tuple]:
    """The stored definitions of the version 1 tables and their indexes."""
    rows = conn.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master"
        " WHERE tbl_name IN ('jobs', 'status_history') ORDER BY name"
    )
    return [tuple(r) for r in rows]


def snapshot(conn: sqlite3.Connection) -> dict[str, list[tuple]]:
    """Everything version 1 holds: rows, definitions and the id counters."""
    def rows(sql: str) -> list[tuple]:
        return [tuple(r) for r in conn.execute(sql)]

    return {
        "jobs": rows("SELECT * FROM jobs ORDER BY id"),
        "history": rows("SELECT * FROM status_history ORDER BY id"),
        "definitions": v1_definitions(conn),
        "id counters": rows("SELECT name, seq FROM sqlite_sequence ORDER BY name"),
    }


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def insert(conn: sqlite3.Connection, table: str, row: dict) -> None:
    columns = ", ".join(row)
    marks = ", ".join("?" * len(row))
    conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})", tuple(row.values()))


# --- New databases ---------------------------------------------------------------

def test_new_database_is_created_at_version_2(conn: sqlite3.Connection) -> None:
    assert version(conn) == db.SCHEMA_VERSION == 2
    assert NEW_TABLES <= table_names(conn)


def test_new_file_database_makes_no_backup(tmp_path: Path) -> None:
    db.connect(tmp_path / "jobs.db").close()
    assert not (tmp_path / "backups").exists()


def test_frozen_v1_schema_matches_what_the_code_creates(v1_path: Path) -> None:
    with closing(db.connect(":memory:")) as new, closing(open_raw(v1_path)) as old:
        assert v1_definitions(new) == v1_definitions(old)


# --- Upgrading a version 1 database -------------------------------------------------

def test_v1_database_is_upgraded_to_version_2(v1_path: Path) -> None:
    with closing(db.connect(v1_path)) as conn:
        assert version(conn) == 2
        assert NEW_TABLES <= table_names(conn)


def test_upgrade_leaves_jobs_and_history_untouched(v1_path: Path) -> None:
    with closing(open_raw(v1_path)) as raw:
        before = snapshot(raw)
    with closing(db.connect(v1_path)) as conn:
        assert snapshot(conn) == before


def test_foreign_keys_still_enforced_after_upgrade(v1_path: Path) -> None:
    with closing(db.connect(v1_path)) as conn:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO status_history (job_id, to_status, changed_at)"
                " VALUES (999, 'found', ?)", (T1,)
            )
        with pytest.raises(sqlite3.IntegrityError):
            insert(conn, "board_postings", {**POSTING, "company_id": 999})

        insert(conn, "watched_companies", COMPANY)
        insert(conn, "board_postings", POSTING)  # linked to job 1
        conn.execute("DELETE FROM jobs WHERE id = 1")
        assert conn.execute("SELECT count(*) FROM status_history WHERE job_id = 1").fetchone()[0] == 0
        assert conn.execute("SELECT job_id FROM board_postings").fetchone()[0] is None

        conn.execute("DELETE FROM watched_companies")
        assert conn.execute("SELECT count(*) FROM board_postings").fetchone()[0] == 0


OTHER_COMPANY = {**COMPANY, "name": "Brindlecove Analytics", "board_token": "brindlecove"}
OTHER_POSTING = {**POSTING, "external_id": "5000", "job_id": None}


def test_new_tables_accept_valid_rows(v1_path: Path) -> None:
    """The positive control for the next test: its base rows are valid."""
    with closing(db.connect(v1_path)) as conn:
        insert(conn, "watched_companies", COMPANY)
        insert(conn, "board_postings", POSTING)
        insert(conn, "watched_companies", OTHER_COMPANY)
        insert(conn, "board_postings", OTHER_POSTING)


@pytest.mark.parametrize(
    ("table", "overrides"),
    [
        ("watched_companies", {"name": "  "}),
        ("watched_companies", {"board_kind": "workday"}),
        ("watched_companies", {"board_token": ""}),
        ("watched_companies", {"created_at": "2026-01-05"}),
        ("watched_companies", {"last_checked_at": "yesterday"}),
        ("watched_companies", {"empty_checks": -1}),
        ("watched_companies", {"board_token": "riverlark"}),  # same board twice
        ("board_postings", {"external_id": " "}),
        ("board_postings", {"title": ""}),
        ("board_postings", {"first_seen_at": "not a time"}),
        ("board_postings", {"removed_at": "soon"}),
        ("board_postings", {"external_id": "4012345"}),  # same posting twice
        ("board_postings", {"job_id": 1}),  # one job linked to two postings
    ],
)
def test_new_tables_refuse_bad_rows(v1_path: Path, table: str, overrides: dict) -> None:
    with closing(db.connect(v1_path)) as conn:
        insert(conn, "watched_companies", COMPANY)
        insert(conn, "board_postings", POSTING)
        base = OTHER_COMPANY if table == "watched_companies" else OTHER_POSTING
        with pytest.raises(sqlite3.IntegrityError):
            insert(conn, table, {**base, **overrides})


# --- The backup -------------------------------------------------------------------

def test_upgrade_writes_a_checked_backup_first(v1_path: Path) -> None:
    with closing(open_raw(v1_path)) as raw:
        before = snapshot(raw)
    db.connect(v1_path).close()

    files = sorted((v1_path.parent / "backups").iterdir())
    assert len(files) == 1
    backup = files[0]
    assert re.fullmatch(r"jobs-v1-\d{8}T\d{12}Z\.db", backup.name)
    with closing(open_raw(backup)) as copy:
        assert version(copy) == 1
        assert copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert snapshot(copy) == before
        assert not NEW_TABLES & table_names(copy)


def test_backup_is_made_while_other_writers_wait(v1_path: Path, monkeypatch) -> None:
    real_copy = db._copy_database
    seen: list[str] = []

    def copy_after_trying_a_write(source: Path, target: Path) -> None:
        with closing(sqlite3.connect(v1_path, timeout=0)) as other:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                other.execute(
                    "INSERT INTO status_history (job_id, to_status, changed_at)"
                    " VALUES (2, 'found', ?)", (T1,)
                )
        seen.append("other writer blocked")
        real_copy(source, target)

    monkeypatch.setattr(db, "_copy_database", copy_after_trying_a_write)
    db.connect(v1_path).close()
    assert seen == ["other writer blocked"]


def test_in_memory_database_is_upgraded_without_a_backup(monkeypatch) -> None:
    monkeypatch.setattr(
        db, "_copy_database", lambda *_: pytest.fail("no backup for an in-memory database")
    )
    with closing(make_v1_database(":memory:")) as raw:
        db.init_schema(raw)
        assert version(raw) == 2


def test_failed_backup_stops_the_upgrade_and_changes_nothing(v1_path: Path) -> None:
    (v1_path.parent / "backups").write_text("a file where the backups folder should be")
    before = sha256(v1_path)

    with pytest.raises(db.MigrationError, match="nothing was changed"):
        db.connect(v1_path)

    assert sha256(v1_path) == before
    with closing(open_raw(v1_path)) as raw:
        assert version(raw) == 1
        assert not NEW_TABLES & table_names(raw)


def test_failed_backup_check_leaves_no_partial_copy(v1_path: Path, monkeypatch) -> None:
    def damaged(*_: object) -> None:
        raise ValueError("pretend the copy is damaged")

    monkeypatch.setattr(db, "_check_backup", damaged)
    before = sha256(v1_path)

    with pytest.raises(db.MigrationError, match="nothing was changed"):
        db.connect(v1_path)

    assert list((v1_path.parent / "backups").iterdir()) == []
    assert sha256(v1_path) == before


# --- Failures partway through -----------------------------------------------------

@pytest.mark.parametrize("position", ["first", "middle", "last"])
def test_failed_step_rolls_back_the_whole_upgrade(v1_path: Path, monkeypatch, position: str) -> None:
    steps = list(db.V1_TO_V2)
    at = {"first": 0, "middle": 1, "last": len(steps)}[position]
    steps.insert(at, "CREATE TABLE broken (")  # not valid SQL
    monkeypatch.setattr(db, "V1_TO_V2", tuple(steps))
    with closing(open_raw(v1_path)) as raw:
        before = snapshot(raw)

    with pytest.raises(sqlite3.OperationalError):
        db.connect(v1_path)

    with closing(open_raw(v1_path)) as raw:
        assert version(raw) == 1
        assert not (NEW_TABLES | {"broken"}) & table_names(raw)
        assert snapshot(raw) == before
        assert raw.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


@pytest.mark.parametrize("position", ["first", "middle", "last"])
def test_failed_step_rolls_back_on_a_connection_that_stays_open(
    v1_path: Path, monkeypatch, position: str
) -> None:
    """Closing a connection throws away an unfinished transaction, which would hide a
    missing rollback, so this one stays open and is checked straight after the failure."""
    steps = list(db.V1_TO_V2)
    at = {"first": 0, "middle": 1, "last": len(steps)}[position]
    steps.insert(at, "CREATE TABLE broken (")  # not valid SQL
    monkeypatch.setattr(db, "V1_TO_V2", tuple(steps))

    with closing(open_raw(v1_path)) as conn:
        with pytest.raises(sqlite3.OperationalError):
            db.init_schema(conn)

        assert conn.in_transaction is False
        assert version(conn) == 1
        assert not (NEW_TABLES | {"broken"}) & table_names(conn)
        # The write lock is released: another connection can write straight away.
        with closing(sqlite3.connect(v1_path, timeout=0)) as other:
            other.execute("UPDATE jobs SET notes = notes WHERE id = 1")
            other.commit()


class CommitFails(sqlite3.Connection):
    """A connection whose commit fails, after every statement and the version have run."""

    def commit(self) -> None:
        raise sqlite3.OperationalError("pretend the disk is full")


def test_failed_commit_rolls_back_the_version_number_too(v1_path: Path) -> None:
    with closing(sqlite3.connect(v1_path, factory=CommitFails)) as raw:
        with pytest.raises(sqlite3.OperationalError, match="pretend"):
            db.init_schema(raw)
        assert raw.in_transaction is False
    with closing(open_raw(v1_path)) as raw:
        assert version(raw) == 1
        assert not NEW_TABLES & table_names(raw)


def test_upgrade_runs_once_when_another_connection_got_there_first(v1_path: Path) -> None:
    db.connect(v1_path).close()  # the first connection upgrades and backs up
    with closing(open_raw(v1_path)) as late:
        # As if this connection had read version 1 just before the first one upgraded.
        db._upgrade(late, 1, db.V1_TO_V2, backup=True)
        assert version(late) == 2
    assert len(list((v1_path.parent / "backups").iterdir())) == 1
