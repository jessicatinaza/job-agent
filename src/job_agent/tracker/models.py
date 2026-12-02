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
