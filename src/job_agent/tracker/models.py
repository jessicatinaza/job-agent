"""Core types for the tracker: statuses, the Job record, and status transition rules.

This module has no database code, so it can be imported anywhere (UI, tests,
future agent stages) without side effects.

All datetimes in these records are timezone-aware UTC. Conversion to and from
the ISO-8601 text stored in SQLite happens only in `db.py`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class Status(StrEnum):
    """Where a job is in the pipeline. Values are what's stored in SQLite."""

    FOUND = "found"          # posting saved, nothing done yet
    TAILORED = "tailored"    # resume tailored for this posting
    APPROVED = "approved"    # user reviewed and approved applying
    APPLIED = "applied"      # application submitted
    INTERVIEW = "interview"  # interview stage reached
    REJECTED = "rejected"    # the company turned me down (only after applying)
    OFFER = "offer"          # offer received
    PASSED = "passed"        # I decided to skip this posting (before applying)


class WorkArrangement(StrEnum):
    REMOTE = "remote"
    HYBRID = "hybrid"
    ONSITE = "onsite"


class BoardKind(StrEnum):
    """Which public job board a watched company uses. Values are what's stored in SQLite."""

    GREENHOUSE = "greenhouse"
    LEVER = "lever"
    ASHBY = "ashby"


# Which statuses each status may move to. Anything not listed is rejected.
# Safety properties (checked by tests):
#   - APPLIED is reachable only from APPROVED, so nothing (the dashboard or a
#     future agent) can apply without explicit approval.
#   - REJECTED is reachable only after applying; skipping a posting is PASSED.
ALLOWED_TRANSITIONS: dict[Status, frozenset[Status]] = {
    Status.FOUND: frozenset({Status.TAILORED, Status.PASSED}),
    Status.TAILORED: frozenset({Status.APPROVED, Status.FOUND, Status.PASSED}),
    Status.APPROVED: frozenset({Status.APPLIED, Status.TAILORED, Status.PASSED}),
    Status.APPLIED: frozenset({Status.INTERVIEW, Status.REJECTED}),
    Status.INTERVIEW: frozenset({Status.OFFER, Status.REJECTED}),
    # Terminal statuses: no moves out (use undo to correct a mistake).
    Status.REJECTED: frozenset(),
    Status.OFFER: frozenset(),
    Status.PASSED: frozenset(),
}


def can_transition(current: Status, new: Status) -> bool:
    return new in ALLOWED_TRANSITIONS[current]


def next_statuses(current: Status) -> list[Status]:
    """Allowed next statuses, in pipeline order (for the dashboard's dropdown)."""
    return [s for s in Status if s in ALLOWED_TRANSITIONS[current]]


# --- Derived numbers (shown by the UI, never recomputed there) ---------------

# Derived from the transition table, so they can't disagree with it.
TERMINAL_STATUSES: frozenset[Status] = frozenset(
    s for s, moves in ALLOWED_TRANSITIONS.items() if not moves
)
# "Roles in motion": every status that can still move, in pipeline order.
ACTIVE_STATUSES: tuple[Status, ...] = tuple(s for s in Status if s not in TERMINAL_STATUSES)


def interview_rate(ever_interviewed: int, ever_applied: int) -> int | None:
    """Share of applications that reached an interview, as a whole percent.

    Rounds halves *up* (12.5% -> 13%), the way people read percentages. Python's
    round() would give 12, because it rounds halves to the nearest even number.
    Integer arithmetic avoids float error: (200*i + a) // (2*a) == floor(100*i/a + 0.5).
    Returns None when nothing has been applied (no rate to show yet).
    """
    if ever_interviewed < 0 or ever_applied < 0:
        raise ValueError("counts cannot be negative")
    if ever_interviewed > ever_applied:
        raise ValueError(
            "cannot have more interviews than applications (interview requires applied)"
        )
    if ever_applied == 0:
        return None
    return (200 * ever_interviewed + ever_applied) // (2 * ever_applied)


# --- Errors -----------------------------------------------------------------

class TrackerError(Exception):
    """Base class for all tracker errors."""


class JobNotFoundError(TrackerError):
    def __init__(self, job_id: int) -> None:
        super().__init__(f"No job with id {job_id}")
        self.job_id = job_id


class InvalidTransitionError(TrackerError):
    def __init__(self, current: Status, new: Status) -> None:
        allowed = ", ".join(next_statuses(current)) or "none (terminal status)"
        super().__init__(f"Cannot move from '{current}' to '{new}'. Allowed: {allowed}")
        self.current = current
        self.new = new


class NothingToUndoError(TrackerError):
    def __init__(self, job_id: int) -> None:
        super().__init__(f"Job {job_id} has no status change to undo")
        self.job_id = job_id


class CompanyNotFoundError(TrackerError):
    def __init__(self, company_id: int) -> None:
        super().__init__(f"No watched company with id {company_id}")
        self.company_id = company_id


class PostingNotFoundError(TrackerError):
    def __init__(self, posting_id: int) -> None:
        super().__init__(f"No board posting with id {posting_id}")
        self.posting_id = posting_id


# --- Records ----------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Job:
    """One job posting, as stored in the `jobs` table. Datetimes are aware UTC."""

    id: int
    company: str
    title: str
    status: Status
    created_at: datetime
    updated_at: datetime
    url: str | None = None
    location: str | None = None
    source: str | None = None
    description: str | None = None
    notes: str | None = None
    work_arrangement: WorkArrangement | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    contact_name: str | None = None
    contact_email: str | None = None


@dataclass(frozen=True, slots=True)
class StatusChange:
    """One row of `status_history`. from_status is None for the creation entry."""

    id: int
    job_id: int
    from_status: Status | None
    to_status: Status
    changed_at: datetime
    note: str | None = None


@dataclass(frozen=True, slots=True)
class WatchedCompany:
    """A company whose public job board is watched (`watched_companies`), with counts from
    its postings. Datetimes are aware UTC."""

    id: int
    name: str
    board_kind: BoardKind
    board_token: str
    created_at: datetime
    careers_url: str | None = None
    last_checked_at: datetime | None = None      # the last successful check
    last_check_error: str | None = None          # why the latest check failed, until one succeeds
    empty_checks: int = 0                        # empty feeds in a row (the outage guard)
    open_postings: int = 0                       # postings still listed
    new_postings: int = 0                        # listed postings first seen in the last check
    last_first_seen_at: datetime | None = None   # the newest "first seen" among its postings


@dataclass(frozen=True, slots=True)
class BoardPosting:
    """One posting on a watched company's board (`board_postings`). Datetimes are aware UTC."""

    id: int
    company_id: int
    external_id: str
    title: str
    first_seen_at: datetime
    last_seen_at: datetime
    location: str | None = None
    url: str | None = None
    removed_at: datetime | None = None   # when it left the feed ("No longer listed")
    job_id: int | None = None            # the job it was added to the board as
    is_new: bool = False                 # first seen in the company's last successful check


@dataclass(frozen=True, slots=True)
class SeenPosting:
    """One posting as a board's feed lists it: what `record_check` is given."""

    external_id: str
    title: str
    location: str | None = None
    url: str | None = None


@dataclass(frozen=True, slots=True)
class CheckResult:
    """What one successful check found."""

    new: int
    still_listed: int
    returned: int
    removed: int
    held_back: bool  # removals withheld because the feed came back empty (the outage guard)
