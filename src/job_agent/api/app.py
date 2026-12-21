"""FastAPI application factory and error handling.

`create_app()` does not open or even locate the database: the path is resolved
per request (see routes.database_path). That keeps app construction safe for
tests and for exporting the OpenAPI schema.

Every error the client sees has the same shape, ErrorOut {error, message}:
repository errors, a job board that couldn't be read (502, or 409 for a posting
no longer listed), a busy database, request validation failures and routing
errors such as an unknown URL or wrong method (FastAPI's and Starlette's own
{"detail": ...} formats are converted), and unexpected errors (a generic 500
that never includes the exception text or a traceback).
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from job_agent.finding.fetch import Fetcher
from job_agent.finding.watch import Getter, NoLongerListedError, SourceError
from job_agent.tracker.models import (
    CompanyNotFoundError,
    InvalidTransitionError,
    JobNotFoundError,
    NothingToUndoError,
    PostingNotFoundError,
    TrackerError,
)
from job_agent.tracker.repository import (
    DuplicateCompanyError,
    DuplicateUrlError,
    InvalidJobDataError,
    InvalidWatchDataError,
    UnknownFieldError,
)

from .routes import router
from .schemas import ErrorOut
from .security import SECURITY_HEADERS, LocalOnlyMiddleware, LocalPolicy, new_token
from .web import DEFAULT_WEB_DIST, add_web_routes

logger = logging.getLogger(__name__)

DEFAULT_PORT = 8765

# Repository errors -> (HTTP status, error code). Checked in order, so the base
# TrackerError comes last as the catch-all for any tracker error not listed.
TRACKER_ERRORS: tuple[tuple[type[TrackerError], int, str], ...] = (
    (JobNotFoundError, 404, "not_found"),
    (CompanyNotFoundError, 404, "not_found"),
    (PostingNotFoundError, 404, "not_found"),
    (DuplicateUrlError, 409, "duplicate_url"),
    (DuplicateCompanyError, 409, "duplicate_company"),
    (InvalidTransitionError, 409, "invalid_transition"),
    (NothingToUndoError, 409, "nothing_to_undo"),
    (InvalidJobDataError, 422, "invalid_data"),
    (UnknownFieldError, 422, "invalid_data"),
    (InvalidWatchDataError, 422, "invalid_data"),
    (TrackerError, 400, "tracker_error"),
)

# Job board errors (watch.py) -> (HTTP status, error code). The subclass comes first.
SOURCE_ERRORS: tuple[tuple[type[SourceError], int, str], ...] = (
    (NoLongerListedError, 409, "no_longer_listed"),
    (SourceError, 502, "source_error"),
)


def error_response(status: int, error: str, message: str, **extra) -> JSONResponse:
    body = ErrorOut(error=error, message=message, **extra)
    return JSONResponse(body.model_dump(), status_code=status)


async def tracker_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """404 / 409 / 422 with the repository's own readable message."""
    for error_type, status, code in TRACKER_ERRORS:
        if isinstance(exc, error_type):
            extra = {}
            if isinstance(exc, DuplicateUrlError):
                extra["existing_job_id"] = exc.existing_job_id
            return error_response(status, code, str(exc), **extra)
    raise exc  # unreachable: the last entry matches every TrackerError


async def source_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """502 when a job board couldn't be read, 409 when it no longer lists the posting.
    The message is the app's own wording (watch.py promises it), never the board's."""
    for error_type, status, code in SOURCE_ERRORS:
        if isinstance(exc, error_type):
            return error_response(status, code, str(exc))
    raise exc  # unreachable: the last entry matches every SourceError


async def database_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """503 for sqlite3.OperationalError, e.g. "database is locked" after the busy timeout.

    SQLite's own message isn't passed on, so file paths and internals never reach
    the client. (This also covers rarer operational failures such as a missing or
    unreadable file: "unavailable" describes those too.)
    """
    logger.warning("Database error on %s %s: %s", request.method, request.url.path, exc)
    message = "The database is busy or unavailable. Please try again."
    return error_response(503, "database_busy", message)


async def validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """422 in our shape instead of FastAPI's detail list.

    e.g. {"error": "invalid_request", "message": "salary_min: Input should be a valid integer"}
    """
    assert isinstance(exc, RequestValidationError)
    parts = []
    for err in exc.errors()[:5]:
        where = ".".join(str(p) for p in err["loc"] if p not in ("body", "query", "path"))
        parts.append(f"{where}: {err['msg']}" if where else err["msg"])
    return error_response(422, "invalid_request", "; ".join(parts) or "Invalid request")


# Starlette's own HTTP errors (raised by routing, not by our code) -> error codes.
HTTP_ERROR_CODES = {404: "route_not_found", 405: "method_not_allowed"}


async def http_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Unknown URLs (404) and wrong methods (405) in our shape instead of {"detail": ...}.

    Keeps the headers Starlette sets, e.g. `Allow: GET` on a 405.
    """
    assert isinstance(exc, StarletteHTTPException)
    code = HTTP_ERROR_CODES.get(exc.status_code, "http_error")
    message = exc.detail if isinstance(exc.detail, str) else "Request failed"
    response = error_response(exc.status_code, code, message)
    response.headers.update(exc.headers or {})
    return response


async def unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """500 for anything else: a generic message only; the details go to the server log.

    Starlette sends this from outside all user middleware, so the security headers
    are added here directly."""
    logger.exception("Unexpected error on %s %s", request.method, request.url.path)
    message = "Something went wrong on the server. Please try again."
    response = error_response(500, "internal_error", message)
    response.headers.update(SECURITY_HEADERS)
    return response


def create_app(
    db_path: Path | None = None,
    *,
    port: int = DEFAULT_PORT,
    dev: bool = False,
    web_dist: Path | None = DEFAULT_WEB_DIST,
    fetcher: Getter | None = None,
) -> FastAPI:
    """Build the API. `db_path=None` means "use db.default_db_path() at request time"
    ($JOB_AGENT_DB or data/jobs.db), so the demo workflow keeps working.

    `port` is the port the server listens on; the Host and Origin allowlists use it.
    `dev=True` also accepts the Vite dev server; only the --dev CLI flag sets it.
    Every call creates a new per-launch token (see security.py).
    `web_dist` is the built front end (served at "/" after the API routes); if it
    doesn't exist yet, a placeholder page is shown. Tests pass a temporary folder.
    `fetcher` makes the company watch's outside requests; the default is one shared
    Fetcher (building it makes no request). Tests pass a fake.
    """
    app = FastAPI(
        title="Job Agent API",
        version="0.1.0",
        # The Swagger and ReDoc pages load scripts from a CDN; this app makes no external requests.
        docs_url=None,
        redoc_url=None,
    )
    app.state.db_path = db_path
    app.state.token = new_token()
    app.state.dev = dev
    app.state.web_dist = web_dist
    app.state.fetcher = fetcher if fetcher is not None else Fetcher()
    policy = LocalPolicy.for_port(port, token=app.state.token, dev=dev)
    app.add_middleware(LocalOnlyMiddleware, policy=policy)  # runs before routing
    app.add_exception_handler(TrackerError, tracker_error_handler)
    app.add_exception_handler(SourceError, source_error_handler)
    app.add_exception_handler(sqlite3.OperationalError, database_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_error_handler)
    app.add_exception_handler(Exception, unexpected_error_handler)
    app.include_router(router)
    add_web_routes(app)  # last, so API routes always win
    return app
