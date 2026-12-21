"""Request and response shapes for the API (Pydantic models).

These define the JSON contract, and the OpenAPI schema generated from them is
the source of the front end's TypeScript types.

Requests use strict types (StrictStr, StrictInt): a value like "50000" or true
is passed through unconverted and rejected, instead of being silently coerced.
The repository then applies its own validation (blank strings, negative
salaries, min <= max, duplicate URLs) exactly as it does for the dashboard.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from job_agent.tracker.models import BoardKind, Status, WorkArrangement

# --- Responses ------------------------------------------------------------------
# Optional values are required-but-nullable here (no defaults), so the generated
# TypeScript types say `string | null` rather than an optional property.


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)  # build from the Job dataclass

    id: int
    company: str
    title: str
    status: Status
    created_at: datetime
    updated_at: datetime
    url: str | None
    location: str | None
    source: str | None
    description: str | None
    notes: str | None
    work_arrangement: WorkArrangement | None
    salary_min: int | None
    salary_max: int | None
    contact_name: str | None
    contact_email: str | None


class StatusChangeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    from_status: Status | None  # None for the entry created when the job was added
    to_status: Status
    changed_at: datetime
    note: str | None


class JobDetail(BaseModel):
    """Everything the detail panel needs, in one response."""

    job: JobOut
    history: list[StatusChangeOut] = Field(
        description=(
            "Oldest first; the first entry is the creation. "
            "Reverse a copy for a newest-first timeline."
        )
    )
    next_statuses: list[Status]  # allowed moves, in pipeline order (from models.py)
    undoable: StatusChangeOut | None  # the change Undo would revert, if any


class StatusCounts(BaseModel):
    """One count per status. Explicit fields (not dict[Status, int]) so the generated
    TypeScript type has all eight keys; a test keeps them equal to the Status enum."""

    found: int
    tailored: int
    approved: int
    applied: int
    interview: int
    rejected: int
    offer: int
    passed: int

    @classmethod
    def from_counts(cls, counts: dict[Status, int]) -> StatusCounts:
        return cls(**{status.value: n for status, n in counts.items()})


class Summary(BaseModel):
    total: int
    active: int  # jobs in a status that can still move ("roles in motion")
    current: StatusCounts  # jobs in each status right now
    ever: StatusCounts  # jobs that ever reached each status (from history)
    interview_rate: int | None  # whole percent, halves rounded up; None before any application


class Session(BaseModel):
    token: str  # per-launch; send it in the X-Job-Agent-Token header on every POST
    demo: bool  # True when serving the fictional demo database
    db_name: str  # file name only, never the full path


class CompanyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)  # build from the WatchedCompany dataclass

    id: int
    name: str
    board_kind: BoardKind
    board_token: str
    created_at: datetime
    careers_url: str | None
    last_checked_at: datetime | None  # the last successful check
    last_check_error: str | None  # why the latest check failed, until one succeeds
    empty_checks: int  # empty feeds in a row (the outage guard)
    open_postings: int
    new_postings: int  # first seen in the last successful check
    last_first_seen_at: datetime | None


class PostingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company_id: int
    external_id: str
    title: str
    location: str | None
    url: str | None
    first_seen_at: datetime
    last_seen_at: datetime
    removed_at: datetime | None  # set while the board no longer lists it
    job_id: int | None  # the job it was added to the board as
    is_new: bool


class CheckResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    new: int
    still_listed: int
    returned: int
    removed: int
    held_back: bool  # removals withheld because the feed came back empty (the outage guard)


class BoardPreviewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    board_kind: BoardKind
    board_token: str
    open_postings: int


class ErrorOut(BaseModel):
    error: str  # machine-readable code, e.g. "invalid_transition"
    message: str  # readable explanation for the UI
    existing_job_id: int | None = None  # set for "duplicate_url"


# --- Requests -------------------------------------------------------------------


class JobCreate(BaseModel):
    """Fields for a new job. Names match repository.EDITABLE_FIELDS (tested)."""

    model_config = ConfigDict(extra="forbid")  # unknown fields are an error, not ignored

    company: StrictStr = Field(max_length=200)
    title: StrictStr = Field(max_length=200)
    url: StrictStr | None = Field(default=None, max_length=2000)
    location: StrictStr | None = Field(default=None, max_length=200)
    source: StrictStr | None = Field(default=None, max_length=200)
    description: StrictStr | None = Field(default=None, max_length=20_000)
    notes: StrictStr | None = Field(default=None, max_length=5_000)
    work_arrangement: WorkArrangement | None = None
    salary_min: StrictInt | None = None
    salary_max: StrictInt | None = None
    contact_name: StrictStr | None = Field(default=None, max_length=200)
    contact_email: StrictStr | None = Field(default=None, max_length=320)


class StatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Status
    note: StrictStr | None = Field(default=None, max_length=1_000)


class CompanyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: StrictStr = Field(max_length=200)
    board_kind: BoardKind
    board: StrictStr = Field(max_length=2000)  # a board token or a Greenhouse board link
    careers_url: StrictStr | None = Field(default=None, max_length=2000)


class BoardPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    board_kind: BoardKind
    board: StrictStr = Field(max_length=2000)
