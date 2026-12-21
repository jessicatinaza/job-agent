"""API endpoints. Each one calls repository functions only (no SQL here).

Connections: every endpoint opens its own connection with `open_db(request)`
and closes it before returning. The endpoints are plain `def` functions, which
FastAPI runs on a worker thread; opening the connection *inside* the endpoint
keeps it on that one thread, as SQLite's same-thread check requires. (A FastAPI
dependency could run on a different worker thread than the endpoint.)
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fastapi import APIRouter, Request, Response

from job_agent.finding import watch
from job_agent.tracker import db
from job_agent.tracker import repository as repo
from job_agent.tracker.models import (
    ACTIVE_STATUSES,
    JobNotFoundError,
    Status,
    interview_rate,
    next_statuses,
)

from .schemas import (
    BoardPreviewOut,
    BoardPreviewRequest,
    CheckResultOut,
    CompanyCreate,
    CompanyOut,
    ErrorOut,
    JobCreate,
    JobDetail,
    JobOut,
    PostingOut,
    Session,
    StatusChangeOut,
    StatusCounts,
    StatusUpdate,
    Summary,
)

router = APIRouter(prefix="/api")

# Documented error shapes, so the OpenAPI schema (and the generated TS types)
# describe what the server really sends. Every endpoint with path, query or body
# parameters declares INVALID; otherwise FastAPI would document its own
# HTTPValidationError shape, which our handler never returns.
INVALID = {422: {"model": ErrorOut, "description": "Invalid request or job data"}}
NOT_FOUND = {404: {"model": ErrorOut, "description": "No job with this id"}}
CONFLICT = {409: {"model": ErrorOut, "description": "Not allowed in the job's current state"}}
COMPANY_NOT_FOUND = {404: {"model": ErrorOut, "description": "No watched company with this id"}}
POSTING_NOT_FOUND = {404: {"model": ErrorOut, "description": "No board posting with this id"}}
DUPLICATE_COMPANY = {409: {"model": ErrorOut, "description": "This board is already watched"}}
NO_LONGER_LISTED = {409: {"model": ErrorOut, "description": "The board no longer lists this posting"}}
SOURCE_ERROR = {502: {"model": ErrorOut, "description": "The job board couldn't be read"}}


def database_path(request: Request) -> Path:
    """The configured database, resolved per request (so create_app() never touches it)."""
    return request.app.state.db_path or db.default_db_path()


@contextmanager
def open_db(request: Request) -> Iterator[sqlite3.Connection]:
    conn = db.connect(database_path(request))
    try:
        yield conn
    finally:
        conn.close()


def is_demo(path: Path) -> bool:
    return path.resolve() == (db.PROJECT_ROOT / "data" / "demo.db").resolve()


# --- Reads ----------------------------------------------------------------------

@router.get("/session", response_model=Session)
def get_session(request: Request, response: Response) -> Session:
    response.headers["Cache-Control"] = "no-store"  # never cache the token
    path = database_path(request)
    return Session(token=request.app.state.token, demo=is_demo(path), db_name=path.name)


@router.get("/summary", response_model=Summary)
def get_summary(request: Request) -> Summary:
    with open_db(request) as conn:
        current = repo.current_status_counts(conn)
        ever = repo.ever_reached_counts(conn)
    return Summary(
        total=sum(current.values()),
        active=sum(current[s] for s in ACTIVE_STATUSES),
        current=StatusCounts.from_counts(current),
        ever=StatusCounts.from_counts(ever),
        interview_rate=interview_rate(ever[Status.INTERVIEW], ever[Status.APPLIED]),
    )


@router.get("/jobs", response_model=list[JobOut], responses=INVALID)
def list_jobs(request: Request, reached: Status | None = None) -> list[JobOut]:
    """Jobs newest-updated first; `reached` keeps only jobs that ever reached that status."""
    with open_db(request) as conn:
        if reached is None:
            jobs = repo.list_jobs(conn)
        else:
            jobs = repo.list_jobs_that_reached(conn, reached)
    return [JobOut.model_validate(j) for j in jobs]


@router.get("/jobs/{job_id}", response_model=JobDetail, responses={**NOT_FOUND, **INVALID})
def get_job_detail(request: Request, job_id: int) -> JobDetail:
    with open_db(request) as conn:
        job = repo.get_job(conn, job_id)
        if job is None:
            raise JobNotFoundError(job_id)
        history = repo.get_history(conn, job_id)
        undoable = repo.get_undoable_change(conn, job_id)
    return JobDetail(
        job=JobOut.model_validate(job),
        history=[StatusChangeOut.model_validate(h) for h in history],
        next_statuses=next_statuses(job.status),
        undoable=StatusChangeOut.model_validate(undoable) if undoable else None,
    )


# --- Writes ---------------------------------------------------------------------

@router.post("/jobs", response_model=JobOut, status_code=201, responses={**CONFLICT, **INVALID})
def create_job(request: Request, body: JobCreate) -> JobOut:
    # Only the fields the client actually sent; omitted ones keep add_job's defaults.
    fields = body.model_dump(exclude={"company", "title"}, exclude_unset=True)
    with open_db(request) as conn:
        job = repo.add_job(conn, body.company, body.title, **fields)
    return JobOut.model_validate(job)


@router.post(
    "/jobs/{job_id}/status", response_model=JobOut, responses={**NOT_FOUND, **CONFLICT, **INVALID}
)
def change_status(request: Request, job_id: int, body: StatusUpdate) -> JobOut:
    with open_db(request) as conn:
        job = repo.update_status(conn, job_id, body.status, body.note)
    return JobOut.model_validate(job)


@router.post(
    "/jobs/{job_id}/undo", response_model=JobOut, responses={**NOT_FOUND, **CONFLICT, **INVALID}
)
def undo_status(request: Request, job_id: int) -> JobOut:
    with open_db(request) as conn:
        job = repo.undo_last_status(conn, job_id)
    return JobOut.model_validate(job)


# --- Company watch --------------------------------------------------------------
# Outside requests go through the app's one shared Fetcher (app.state.fetcher). watch.py
# holds no transaction open while a request is made, so a slow board never locks the database.

@router.get("/companies", response_model=list[CompanyOut])
def list_companies(request: Request) -> list[CompanyOut]:
    with open_db(request) as conn:
        companies = repo.list_companies(conn)
    return [CompanyOut.model_validate(c) for c in companies]


@router.post("/companies/preview", response_model=BoardPreviewOut,
             responses={**SOURCE_ERROR, **INVALID})
def preview_board(request: Request, body: BoardPreviewRequest) -> BoardPreviewOut:
    """Read a board's feed without saving anything."""
    preview = watch.preview_board(request.app.state.fetcher, body.board_kind, body.board)
    return BoardPreviewOut.model_validate(preview)


@router.post("/companies", response_model=CompanyOut, status_code=201,
             responses={**DUPLICATE_COMPANY, **INVALID})
def create_company(request: Request, body: CompanyCreate) -> CompanyOut:
    with open_db(request) as conn:
        company = watch.add_company(conn, body.name, body.board_kind, body.board,
                                    careers_url=body.careers_url)
    return CompanyOut.model_validate(company)


@router.post("/companies/{company_id}/check", response_model=CheckResultOut,
             responses={**COMPANY_NOT_FOUND, **SOURCE_ERROR, **INVALID})
def check_company(request: Request, company_id: int) -> CheckResultOut:
    with open_db(request) as conn:
        result = watch.check_company(conn, request.app.state.fetcher, company_id)
    return CheckResultOut.model_validate(result)


@router.get("/companies/{company_id}/postings", response_model=list[PostingOut],
            responses={**COMPANY_NOT_FOUND, **INVALID})
def list_postings(request: Request, company_id: int) -> list[PostingOut]:
    with open_db(request) as conn:
        postings = repo.list_postings(conn, company_id)
    return [PostingOut.model_validate(p) for p in postings]


@router.post("/postings/{posting_id}/add", response_model=JobOut,
             responses={**POSTING_NOT_FOUND, **NO_LONGER_LISTED, **SOURCE_ERROR, **INVALID})
def add_posting_to_board(request: Request, posting_id: int) -> JobOut:
    """Add a posting to the board as a Found job, with its full description."""
    with open_db(request) as conn:
        job = watch.add_to_board(conn, request.app.state.fetcher, posting_id)
    return JobOut.model_validate(job)
