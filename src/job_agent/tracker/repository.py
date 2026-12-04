"""Read and write tracker data. All row-level SQL lives here.

The dashboard and future agent stages call these functions; they never run SQL
themselves. That keeps the rules in one place:

- Field names are checked against fixed whitelists. SQL text is built only from
  those whitelist constants, never from caller-supplied keys, and every value
  is passed as a `?` parameter.
- Status changes go through `update_status`, which enforces ALLOWED_TRANSITIONS.
  `update_job` cannot change status.
- Every write runs in one transaction, so a job and its history never disagree.
- Timestamps are aware UTC datetimes; conversion uses the helpers in `db.py`.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from job_agent.tracker.db import from_db_timestamp, to_db_timestamp, utc_now
from job_agent.tracker.models import (
    InvalidTransitionError,
    Job,
    JobNotFoundError,
    NothingToUndoError,
    Status,
    StatusChange,
    TrackerError,
    WorkArrangement,
    can_transition,
)

# --- Field whitelists -----------------------------------------------------------
# The only column names that callers may set. `status`, `id`, and the timestamps
# are deliberately absent: they are managed by this module.

REQUIRED_FIELDS: tuple[str, ...] = ("company", "title")
OPTIONAL_FIELDS: tuple[str, ...] = (
    "url",
    "location",
    "source",
    "description",
    "notes",
    "work_arrangement",
    "salary_min",
    "salary_max",
    "contact_name",
    "contact_email",
)
EDITABLE_FIELDS: tuple[str, ...] = REQUIRED_FIELDS + OPTIONAL_FIELDS

_INT_FIELDS = frozenset({"salary_min", "salary_max"})
_ENUM_FIELDS = frozenset({"work_arrangement"})

# A posting URL must be an absolute http(s) web address. The message doesn't repeat the
# refused text, so a `javascript:` string never ends up in error output or logs.
_WEB_SCHEMES = frozenset({"http", "https"})
URL_RULE = "url must be a full web address starting with http:// or https://"


# --- Errors specific to writing job data ---------------------------------------

class UnknownFieldError(TrackerError, ValueError):
    """A field name that isn't in the whitelist was passed."""


class InvalidJobDataError(TrackerError, ValueError):
    """A field value failed validation (in Python or by a database constraint)."""


class DuplicateUrlError(TrackerError):
    def __init__(self, url: str, existing_job_id: int | None = None) -> None:
        where = f" as job #{existing_job_id}" if existing_job_id is not None else ""
        super().__init__(f"This URL is already saved{where}: {url}")
        self.url = url
        self.existing_job_id = existing_job_id


# --- Writes ---------------------------------------------------------------------

def add_job(
    conn: sqlite3.Connection,
    company: str,
    title: str,
    *,
    now: datetime | None = None,
    **fields: Any,
) -> Job:
    """Save a new job in status FOUND, with its creation entry in history.

    Optional fields are passed by keyword, e.g. `url=..., salary_min=120000`.
    Raises UnknownFieldError, InvalidJobDataError, DuplicateUrlError, or
    ValueError for a naive `now`.
    """
    _check_field_names(fields, OPTIONAL_FIELDS, "add_job")
    values = _clean_values({"company": company, "title": title, **fields})
    ts = _timestamp(now)

    # Column names come from the EDITABLE_FIELDS constant, in its order.
    columns = [name for name in EDITABLE_FIELDS if name in values]
    params = [values[name] for name in columns] + [Status.FOUND.value, ts, ts]
    placeholders = ", ".join(["?"] * len(params))
    sql = f"INSERT INTO jobs ({', '.join(columns)}, status, created_at, updated_at) VALUES ({placeholders})"

    try:
        with _write_transaction(conn):
            if values.get("url"):
                _ensure_url_unique(conn, values["url"])
            job_id = conn.execute(sql, params).lastrowid
            _insert_history(conn, job_id, None, Status.FOUND, ts, note=None)
    except sqlite3.IntegrityError as e:
        raise _integrity_error(e, values.get("url")) from e
    return _require_job(conn, job_id)


def update_job(
    conn: sqlite3.Connection,
    job_id: int,
    *,
    now: datetime | None = None,
    **fields: Any,
) -> Job:
    """Change a job's details (not its status; use `update_status` for that).

    Pass an optional field as None to clear it.
    """
    _check_field_names(fields, EDITABLE_FIELDS, "update_job")
    values = _clean_values(fields)
    ts = _timestamp(now)
    if not values:
        return _require_job(conn, job_id)

    columns = [name for name in EDITABLE_FIELDS if name in values]
    assignments = ", ".join(f"{name} = ?" for name in columns)
    params = [values[name] for name in columns] + [ts, job_id]
    sql = f"UPDATE jobs SET {assignments}, updated_at = ? WHERE id = ?"

    try:
        with _write_transaction(conn):
            if values.get("url"):
                _ensure_url_unique(conn, values["url"], exclude_job_id=job_id)
            if conn.execute(sql, params).rowcount == 0:
                raise JobNotFoundError(job_id)
    except sqlite3.IntegrityError as e:
        raise _integrity_error(e, values.get("url")) from e
    return _require_job(conn, job_id)


def update_status(
    conn: sqlite3.Connection,
    job_id: int,
    new_status: Status | str,
    note: str | None = None,
    *,
    now: datetime | None = None,
) -> Job:
    """Move a job to `new_status` if ALLOWED_TRANSITIONS permits it, and record it in history.

    Raises JobNotFoundError, InvalidTransitionError, or ValueError (unknown
    status string, naive `now`).
    """
    new_status = Status(new_status)
    ts = _timestamp(now)
    note = _clean_note(note)

    with _write_transaction(conn):
        current = _current_status(conn, job_id)
        if not can_transition(current, new_status):
            raise InvalidTransitionError(current, new_status)
        conn.execute(
            "UPDATE jobs SET status = ?, updated_at = ? WHERE id = ?",
            (new_status.value, ts, job_id),
        )
        _insert_history(conn, job_id, current, new_status, ts, note)
    return _require_job(conn, job_id)


def undo_last_status(conn: sqlite3.Connection, job_id: int, *, now: datetime | None = None) -> Job:
    """Revert the job's most recent status change and delete that history entry.

    The creation entry can't be undone (raises NothingToUndoError). Deleting
    the entry, rather than logging an "undo" event, keeps ever-reached counts
    accurate: a mistaken move to interview is not counted as an interview.
    """
    ts = _timestamp(now)

    with _write_transaction(conn):
        current = _current_status(conn, job_id)
        last = _last_history_row(conn, job_id)
        if last is None or last["from_status"] is None:
            raise NothingToUndoError(job_id)
        if last["to_status"] != current:
            raise TrackerError(
                f"Job {job_id} history is inconsistent: status is '{current}' "
                f"but the last change was to '{last['to_status']}'"
            )
        conn.execute(
            "UPDATE jobs SET status = ?, updated_at = ? WHERE id = ?",
            (last["from_status"], ts, job_id),
        )
        conn.execute("DELETE FROM status_history WHERE id = ?", (last["id"],))
    return _require_job(conn, job_id)


# --- Reads ----------------------------------------------------------------------

def get_job(conn: sqlite3.Connection, job_id: int) -> Job | None:
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return _row_to_job(row) if row else None


def list_jobs(conn: sqlite3.Connection, status: Status | str | None = None) -> list[Job]:
    """All jobs (or those in one status), most recently updated first."""
    if status is None:
        rows = conn.execute("SELECT * FROM jobs ORDER BY updated_at DESC, id DESC")
    else:
        rows = conn.execute(
            "SELECT * FROM jobs WHERE status = ? ORDER BY updated_at DESC, id DESC",
            (Status(status).value,),
        )
    return [_row_to_job(row) for row in rows]


def list_jobs_that_reached(conn: sqlite3.Connection, status: Status | str) -> list[Job]:
    """Jobs whose history includes `status` (now or in the past), most recently updated first.

    The list behind `ever_reached_counts`: same history rows, each job once, and an
    undone change no longer counts (undo deletes its history row).
    """
    rows = conn.execute(
        "SELECT * FROM jobs"
        " WHERE id IN (SELECT job_id FROM status_history WHERE to_status = ?)"
        " ORDER BY updated_at DESC, id DESC",
        (Status(status).value,),
    )
    return [_row_to_job(row) for row in rows]


def get_history(conn: sqlite3.Connection, job_id: int) -> list[StatusChange]:
    """A job's status changes, oldest first (the first entry is its creation)."""
    _current_status(conn, job_id)  # raises JobNotFoundError
    rows = conn.execute(
        "SELECT * FROM status_history WHERE job_id = ? ORDER BY id", (job_id,)
    )
    return [_row_to_change(row) for row in rows]


def get_undoable_change(conn: sqlite3.Connection, job_id: int) -> StatusChange | None:
    """The change `undo_last_status` would revert, or None if there's nothing to undo."""
    _current_status(conn, job_id)  # raises JobNotFoundError
    last = _last_history_row(conn, job_id)
    if last is None or last["from_status"] is None:
        return None
    return _row_to_change(last)


def current_status_counts(conn: sqlite3.Connection) -> dict[Status, int]:
    """How many jobs are in each status right now (every status present, zero if none)."""
    counts = dict.fromkeys(Status, 0)
    for row in conn.execute("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status"):
        counts[Status(row["status"])] = row["n"]
    return counts


def ever_reached_counts(conn: sqlite3.Connection) -> dict[Status, int]:
    """How many jobs have ever been in each status, from history (each job counted once)."""
    counts = dict.fromkeys(Status, 0)
    rows = conn.execute(
        "SELECT to_status, COUNT(DISTINCT job_id) AS n FROM status_history GROUP BY to_status"
    )
    for row in rows:
        counts[Status(row["to_status"])] = row["n"]
    return counts


# --- Internals ------------------------------------------------------------------

@contextmanager
def _write_transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """One transaction: commit if the block succeeds, roll back if it raises.

    BEGIN IMMEDIATE takes the write lock up front, so a read-check-write (e.g.
    "is this transition allowed?" then "update") can't interleave with another
    connection's write, such as a second browser tab.
    """
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        yield


def _timestamp(now: datetime | None) -> str:
    """Aware datetime (default: current time) -> stored text. Naive raises ValueError."""
    return to_db_timestamp(utc_now() if now is None else now)


def _check_field_names(fields: Mapping[str, Any], allowed: tuple[str, ...], action: str) -> None:
    unknown = sorted(set(fields) - set(allowed))
    if not unknown:
        return
    hint = " Use update_status() to change status." if "status" in unknown else ""
    raise UnknownFieldError(
        f"{action}: unknown field(s): {', '.join(map(repr, unknown))}. "
        f"Allowed: {', '.join(allowed)}.{hint}"
    )


def _clean_values(fields: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and normalize whitelisted field values for storage."""
    return {name: _clean_value(name, value) for name, value in fields.items()}


def _clean_value(name: str, value: Any) -> Any:
    if value is None:
        if name in REQUIRED_FIELDS:
            raise InvalidJobDataError(f"{name} is required")
        return None

    if name in _ENUM_FIELDS:
        try:
            return WorkArrangement(value).value
        except ValueError:
            allowed = ", ".join(w.value for w in WorkArrangement)
            raise InvalidJobDataError(f"{name} must be one of: {allowed} (got {value!r})") from None

    if name in _INT_FIELDS:
        # bool is a subclass of int in Python (True == 1), so exclude it explicitly.
        if isinstance(value, bool) or not isinstance(value, int):
            raise InvalidJobDataError(f"{name} must be a whole number (got {value!r})")
        if value < 0:
            raise InvalidJobDataError(f"{name} cannot be negative (got {value})")
        return value

    # Everything else is text. Blank strings become None, so an empty form field
    # stores NULL (and two blank URLs don't collide on the UNIQUE constraint).
    if not isinstance(value, str):
        raise InvalidJobDataError(f"{name} must be text (got {type(value).__name__})")
    value = value.strip()
    if not value:
        if name in REQUIRED_FIELDS:
            raise InvalidJobDataError(f"{name} is required")
        return None
    if name == "url" and not _is_web_address(value):
        raise InvalidJobDataError(URL_RULE)
    # Stored exactly as typed (only trimmed): duplicate URLs match on the exact text.
    return value


def _is_web_address(text: str) -> bool:
    """An absolute http or https URL with a host and, if given, a valid port: the
    front end's isWebAddress rule (web/src/addJob.ts). Stricter in two ways: ASCII
    control characters anywhere are refused (urlsplit silently deletes tab, CR and LF),
    and so are forms the browser repairs, like http:example.com and https:///x. A host
    may not contain whitespace or a backslash, which the browser reads as a slash."""
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in text):
        return False
    try:
        parts = urlsplit(text)  # the scheme comes back lowercased
        host = parts.hostname
        _ = parts.port  # raises ValueError for a port that isn't a number in range
    except ValueError:  # also an unbalanced IPv6 bracket, e.g. "https://[bad/"
        return False
    return parts.scheme in _WEB_SCHEMES and bool(host) and not any(c.isspace() or c == "\\" for c in host)


def _clean_note(note: str | None) -> str | None:
    if note is None:
        return None
    if not isinstance(note, str):
        raise InvalidJobDataError(f"note must be text (got {type(note).__name__})")
    return note.strip() or None


def _ensure_url_unique(conn: sqlite3.Connection, url: str, exclude_job_id: int | None = None) -> None:
    row = conn.execute(
        "SELECT id FROM jobs WHERE url = ? AND id IS NOT ?", (url, exclude_job_id)
    ).fetchone()
    if row:
        raise DuplicateUrlError(url, row["id"])


def _integrity_error(e: sqlite3.IntegrityError, url: str | None) -> TrackerError:
    """Translate a database constraint failure into a tracker error."""
    message = str(e)
    if "UNIQUE constraint failed: jobs.url" in message:
        return DuplicateUrlError(url or "(unknown)")
    if "salary_min <= salary_max" in message:
        return InvalidJobDataError("salary_min cannot be greater than salary_max")
    return InvalidJobDataError(f"Invalid job data ({message})")


def _current_status(conn: sqlite3.Connection, job_id: int) -> Status:
    row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        raise JobNotFoundError(job_id)
    return Status(row["status"])


def _last_history_row(conn: sqlite3.Connection, job_id: int) -> sqlite3.Row | None:
    # Newest by id (AUTOINCREMENT never reuses ids), not by timestamp: timestamps
    # can be backdated via `now`, but insertion order is always correct.
    return conn.execute(
        "SELECT * FROM status_history WHERE job_id = ? ORDER BY id DESC LIMIT 1", (job_id,)
    ).fetchone()


def _insert_history(
    conn: sqlite3.Connection,
    job_id: int,
    from_status: Status | None,
    to_status: Status,
    ts: str,
    note: str | None,
) -> None:
    conn.execute(
        "INSERT INTO status_history (job_id, from_status, to_status, changed_at, note) VALUES (?, ?, ?, ?, ?)",
        (job_id, from_status.value if from_status else None, to_status.value, ts, note),
    )


def _require_job(conn: sqlite3.Connection, job_id: int) -> Job:
    job = get_job(conn, job_id)
    if job is None:
        raise JobNotFoundError(job_id)
    return job


def _row_to_job(row: sqlite3.Row) -> Job:
    arrangement = row["work_arrangement"]
    return Job(
        id=row["id"],
        company=row["company"],
        title=row["title"],
        status=Status(row["status"]),
        created_at=from_db_timestamp(row["created_at"]),
        updated_at=from_db_timestamp(row["updated_at"]),
        url=row["url"],
        location=row["location"],
        source=row["source"],
        description=row["description"],
        notes=row["notes"],
        work_arrangement=WorkArrangement(arrangement) if arrangement else None,
        salary_min=row["salary_min"],
        salary_max=row["salary_max"],
        contact_name=row["contact_name"],
        contact_email=row["contact_email"],
    )


def _row_to_change(row: sqlite3.Row) -> StatusChange:
    from_status = row["from_status"]
    return StatusChange(
        id=row["id"],
        job_id=row["job_id"],
        from_status=Status(from_status) if from_status else None,
        to_status=Status(row["to_status"]),
        changed_at=from_db_timestamp(row["changed_at"]),
        note=row["note"],
    )
