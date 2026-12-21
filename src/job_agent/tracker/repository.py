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
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from job_agent.tracker.db import from_db_timestamp, to_db_timestamp, utc_now
from job_agent.tracker.models import (
    BoardKind,
    BoardPosting,
    CheckResult,
    CompanyNotFoundError,
    InvalidTransitionError,
    Job,
    JobNotFoundError,
    NothingToUndoError,
    PostingNotFoundError,
    SeenPosting,
    Status,
    StatusChange,
    TrackerError,
    WatchedCompany,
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


class InvalidWatchDataError(TrackerError, ValueError):
    """A watched-company or board-posting value failed validation."""


class DuplicateCompanyError(TrackerError):
    def __init__(self, board_kind: str, board_token: str, existing_company_id: int | None = None) -> None:
        where = f" as company #{existing_company_id}" if existing_company_id is not None else ""
        super().__init__(f"This {board_kind} board is already watched{where}: {board_token}")
        self.board_kind = board_kind
        self.board_token = board_token
        self.existing_company_id = existing_company_id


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

    try:
        with _write_transaction(conn):
            job_id = _insert_job(conn, values, ts)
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


# --- Company watch (docs/FINDING.md, slice 1) ----------------------------------------

WATCH_SOURCE = "Company watch"    # the `source` of jobs added from a watched board
CHECK_ERROR_LIMIT = 500           # the longest check error kept, in characters
EMPTY_CHECKS_BEFORE_REMOVING = 2  # empty feeds in a row before listed postings are removed

# Each company with counts from its postings. "New" means first seen in the company's
# last successful check (all of them after the first check).
_COMPANY_SELECT = """
SELECT c.*,
       count(p.id) FILTER (WHERE p.removed_at IS NULL) AS open_postings,
       count(p.id) FILTER (WHERE p.removed_at IS NULL AND p.first_seen_at = c.last_checked_at)
           AS new_postings,
       max(p.first_seen_at) AS last_first_seen_at
FROM watched_companies c LEFT JOIN board_postings p ON p.company_id = c.id
"""


def add_company(
    conn: sqlite3.Connection,
    name: str,
    board_kind: BoardKind | str,
    board_token: str,
    *,
    careers_url: str | None = None,
    now: datetime | None = None,
) -> WatchedCompany:
    """Start watching a company's public job board. Text is trimmed; a careers link, if
    given, must be a full web address.
    Raises InvalidWatchDataError, DuplicateCompanyError, or ValueError for a naive `now`.
    """
    clean_name = _required_text(name, "name")
    kind = check_board_kind(board_kind)
    token = _required_text(board_token, "board_token")
    link = _optional_web_address(careers_url, "careers_url")
    ts = _timestamp(now)
    with _write_transaction(conn):
        row = conn.execute(
            "SELECT id FROM watched_companies WHERE board_kind = ? AND board_token = ?",
            (kind.value, token),
        ).fetchone()
        if row:
            raise DuplicateCompanyError(kind.value, token, row["id"])
        company_id = conn.execute(
            "INSERT INTO watched_companies (name, board_kind, board_token, careers_url, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (clean_name, kind.value, token, link, ts),
        ).lastrowid
    return _require_company(conn, company_id)


def get_company(conn: sqlite3.Connection, company_id: int) -> WatchedCompany | None:
    row = conn.execute(_COMPANY_SELECT + " WHERE c.id = ? GROUP BY c.id", (company_id,)).fetchone()
    return _row_to_company(row) if row else None


def list_companies(conn: sqlite3.Connection) -> list[WatchedCompany]:
    """Every watched company, in name order (ignoring case)."""
    rows = conn.execute(_COMPANY_SELECT + " GROUP BY c.id ORDER BY c.name COLLATE NOCASE, c.id")
    return [_row_to_company(row) for row in rows]


def record_check(
    conn: sqlite3.Connection,
    company_id: int,
    postings: Sequence[SeenPosting],
    *,
    now: datetime | None = None,
) -> CheckResult:
    """Record one successful check of a company's board: what its feed lists now.

    New posting ids are saved; ones still listed get a new last-seen time and their latest
    details; ones that come back are listed again; listed ones missing from the feed are
    marked removed. The outage guard: an empty feed removes nothing until a second empty
    feed in a row. The whole list is checked before anything is written, and everything
    is written in one transaction, so bad feed data records nothing.
    Raises CompanyNotFoundError, InvalidWatchDataError, or ValueError for a naive `now`.
    """
    seen = _clean_postings(postings)
    seen_ids = {p.external_id for p in seen}
    ts = _timestamp(now)
    new = still_listed = returned = removed = 0
    held_back = False
    with _write_transaction(conn):
        company = conn.execute(
            "SELECT empty_checks FROM watched_companies WHERE id = ?", (company_id,)
        ).fetchone()
        if company is None:
            raise CompanyNotFoundError(company_id)
        known = {
            row["external_id"]: row
            for row in conn.execute(
                "SELECT id, external_id, removed_at FROM board_postings WHERE company_id = ?",
                (company_id,),
            )
        }
        for p in seen:
            row = known.get(p.external_id)
            if row is None:
                conn.execute(
                    "INSERT INTO board_postings (company_id, external_id, title, location, url,"
                    " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (company_id, p.external_id, p.title, p.location, p.url, ts, ts),
                )
                new += 1
                continue
            if row["removed_at"] is None:
                still_listed += 1
            else:
                returned += 1
            conn.execute(
                "UPDATE board_postings SET title = ?, location = ?, url = ?, last_seen_at = ?,"
                " removed_at = NULL WHERE id = ?",
                (p.title, p.location, p.url, ts, row["id"]),
            )

        empty_checks = 0 if seen else company["empty_checks"] + 1
        gone = [
            row["id"] for external_id, row in known.items()
            if row["removed_at"] is None and external_id not in seen_ids
        ]
        if gone and not seen and empty_checks < EMPTY_CHECKS_BEFORE_REMOVING:
            held_back = True
        elif gone:
            conn.executemany(
                "UPDATE board_postings SET removed_at = ? WHERE id = ?", [(ts, i) for i in gone]
            )
            removed = len(gone)
        conn.execute(
            "UPDATE watched_companies SET last_checked_at = ?, last_check_error = NULL,"
            " empty_checks = ? WHERE id = ?",
            (ts, empty_checks, company_id),
        )
    return CheckResult(
        new=new, still_listed=still_listed, returned=returned, removed=removed, held_back=held_back
    )


def record_check_failure(conn: sqlite3.Connection, company_id: int, message: str) -> None:
    """Note why a check failed (trimmed, at most CHECK_ERROR_LIMIT characters). Nothing else
    changes: postings stay as they were, and last_checked_at keeps the last successful
    check. The next successful check clears the message.
    Raises CompanyNotFoundError or InvalidWatchDataError.
    """
    text = _required_text(message, "message")[:CHECK_ERROR_LIMIT]
    with _write_transaction(conn):
        updated = conn.execute(
            "UPDATE watched_companies SET last_check_error = ? WHERE id = ?", (text, company_id)
        ).rowcount
        if not updated:
            raise CompanyNotFoundError(company_id)


# Shared by get_posting and list_postings, so "new" is decided in one place: still
# listed, and first seen in the company's last successful check.
_POSTING_SELECT = (
    "SELECT p.*, (p.removed_at IS NULL AND p.first_seen_at IS c.last_checked_at) AS is_new"
    " FROM board_postings p JOIN watched_companies c ON c.id = p.company_id"
)


def get_posting(conn: sqlite3.Connection, posting_id: int) -> BoardPosting | None:
    row = conn.execute(_POSTING_SELECT + " WHERE p.id = ?", (posting_id,)).fetchone()
    return _row_to_posting(row) if row else None


def list_postings(conn: sqlite3.Connection, company_id: int) -> list[BoardPosting]:
    """A company's postings: listed ones first, newest first, then those no longer listed."""
    _require_company(conn, company_id)
    rows = conn.execute(
        _POSTING_SELECT + " WHERE p.company_id = ?"
        " ORDER BY p.removed_at IS NOT NULL, p.first_seen_at DESC, p.id DESC",
        (company_id,),
    )
    return [_row_to_posting(row) for row in rows]


def add_posting_to_board(
    conn: sqlite3.Connection,
    posting_id: int,
    *,
    description: str | None = None,
    now: datetime | None = None,
) -> Job:
    """Add a watched posting to the board as a Found job, with source "Company watch".

    A posting that's already on the board returns its job. A job already saved with
    exactly the same URL is linked instead of copied, and left as it was. Creating the
    job and linking the posting happen in one transaction.
    Raises PostingNotFoundError, InvalidWatchDataError (the matching job is already linked
    to another posting), InvalidJobDataError, or ValueError for a naive `now`.
    """
    ts = _timestamp(now)
    try:
        with _write_transaction(conn):
            posting = conn.execute(
                "SELECT p.title, p.location, p.url, p.job_id, c.name AS company"
                " FROM board_postings p JOIN watched_companies c ON c.id = p.company_id"
                " WHERE p.id = ?",
                (posting_id,),
            ).fetchone()
            if posting is None:
                raise PostingNotFoundError(posting_id)
            if posting["job_id"] is not None:
                return _require_job(conn, posting["job_id"])

            same_url = None
            if posting["url"]:
                same_url = conn.execute(
                    "SELECT id FROM jobs WHERE url = ?", (posting["url"],)
                ).fetchone()
            if same_url is not None:
                job_id = same_url["id"]
                if conn.execute(
                    "SELECT 1 FROM board_postings WHERE job_id = ?", (job_id,)
                ).fetchone():
                    raise InvalidWatchDataError(
                        f"job #{job_id} is already linked to another posting"
                    )
            else:
                values = _clean_values({
                    "company": posting["company"],
                    "title": posting["title"],
                    "url": posting["url"],
                    "location": posting["location"],
                    "source": WATCH_SOURCE,
                    "description": description,
                })
                job_id = _insert_job(conn, values, ts)
            conn.execute("UPDATE board_postings SET job_id = ? WHERE id = ?", (job_id, posting_id))
    except sqlite3.IntegrityError as e:
        raise _integrity_error(e, None) from e
    return _require_job(conn, job_id)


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


def _insert_job(conn: sqlite3.Connection, values: Mapping[str, Any], ts: str) -> int:
    """Insert a cleaned job in status FOUND with its creation entry; the caller holds the
    transaction. Column names come from the EDITABLE_FIELDS constant, in its order."""
    if values.get("url"):
        _ensure_url_unique(conn, values["url"])
    columns = [name for name in EDITABLE_FIELDS if name in values]
    params = [values[name] for name in columns] + [Status.FOUND.value, ts, ts]
    placeholders = ", ".join(["?"] * len(params))
    sql = f"INSERT INTO jobs ({', '.join(columns)}, status, created_at, updated_at) VALUES ({placeholders})"
    job_id = conn.execute(sql, params).lastrowid
    _insert_history(conn, job_id, None, Status.FOUND, ts, note=None)
    return job_id


def _required_text(value: Any, name: str) -> str:
    text = _optional_text(value, name)
    if text is None:
        raise InvalidWatchDataError(f"{name} is required")
    return text


def _optional_text(value: Any, name: str) -> str | None:
    """Trimmed text, or None for a missing or blank value."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidWatchDataError(f"{name} must be text (got {type(value).__name__})")
    return value.strip() or None


def _optional_web_address(value: Any, name: str) -> str | None:
    """Like _optional_text, but a value must pass the posting-URL rule. The refused text
    isn't repeated in the message (see URL_RULE)."""
    text = _optional_text(value, name)
    if text is not None and not is_web_address(text):
        raise InvalidWatchDataError(f"{name} must be a full web address starting with http:// or https://")
    return text


def check_board_kind(value: Any) -> BoardKind:
    """The BoardKind for a stored or typed value; otherwise InvalidWatchDataError."""
    try:
        return BoardKind(value)
    except ValueError:
        allowed = ", ".join(k.value for k in BoardKind)
        raise InvalidWatchDataError(f"board_kind must be one of: {allowed}") from None


def _clean_postings(postings: Sequence[SeenPosting]) -> list[SeenPosting]:
    """Check and trim a whole feed before anything is written. The same id twice is refused."""
    cleaned: list[SeenPosting] = []
    ids: set[str] = set()
    for p in postings:
        external_id = _required_text(p.external_id, "external_id")
        if external_id in ids:
            raise InvalidWatchDataError(f"the feed lists posting {external_id!r} twice")
        ids.add(external_id)
        cleaned.append(SeenPosting(
            external_id=external_id,
            title=_required_text(p.title, "title"),
            location=_optional_text(p.location, "location"),
            url=_optional_web_address(p.url, "url"),
        ))
    return cleaned


def _require_company(conn: sqlite3.Connection, company_id: int) -> WatchedCompany:
    company = get_company(conn, company_id)
    if company is None:
        raise CompanyNotFoundError(company_id)
    return company


def _optional_timestamp(text: str | None) -> datetime | None:
    return from_db_timestamp(text) if text is not None else None


def _row_to_company(row: sqlite3.Row) -> WatchedCompany:
    return WatchedCompany(
        id=row["id"],
        name=row["name"],
        board_kind=BoardKind(row["board_kind"]),
        board_token=row["board_token"],
        created_at=from_db_timestamp(row["created_at"]),
        careers_url=row["careers_url"],
        last_checked_at=_optional_timestamp(row["last_checked_at"]),
        last_check_error=row["last_check_error"],
        empty_checks=row["empty_checks"],
        open_postings=row["open_postings"],
        new_postings=row["new_postings"],
        last_first_seen_at=_optional_timestamp(row["last_first_seen_at"]),
    )


def _row_to_posting(row: sqlite3.Row) -> BoardPosting:
    return BoardPosting(
        id=row["id"],
        company_id=row["company_id"],
        external_id=row["external_id"],
        title=row["title"],
        first_seen_at=from_db_timestamp(row["first_seen_at"]),
        last_seen_at=from_db_timestamp(row["last_seen_at"]),
        location=row["location"],
        url=row["url"],
        removed_at=_optional_timestamp(row["removed_at"]),
        job_id=row["job_id"],
        is_new=bool(row["is_new"]),
    )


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
    if name == "url" and not is_web_address(value):
        raise InvalidJobDataError(URL_RULE)
    # Stored exactly as typed (only trimmed): duplicate URLs match on the exact text.
    return value


def is_web_address(text: str) -> bool:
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
