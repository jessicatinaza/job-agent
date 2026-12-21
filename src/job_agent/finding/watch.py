"""The company watch: connects the guarded fetcher, the Greenhouse reader and the repository.

Three rules hold everywhere in this module:
- A failed check never reaches record_check, so a failure can never look like an empty
  feed (the outage guard only ever sees real answers). It's recorded with
  record_check_failure instead, and raised as SourceError.
- No transaction is open during a network request: each repository call opens its own,
  after the fetch has finished.
- Every message raised here is the app's own wording (FetchError and FeedError promise
  the same), so it's safe to store, show and return from the API.

Only Greenhouse is supported in slice 1. Lever and Ashby companies can't be added here;
one saved some other way is recorded as "not supported yet" when checked, never fetched.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from job_agent.finding.fetch import FetchError, Response
from job_agent.finding.greenhouse import (
    FeedError,
    InvalidBoardAddressError,
    PostingGoneError,
    board_token_from_link,
    check_token,
    feed_url,
    posting_url,
    read_feed,
    read_posting,
)
from job_agent.tracker import repository as repo
from job_agent.tracker.models import (
    BoardKind,
    CheckResult,
    CompanyNotFoundError,
    Job,
    PostingNotFoundError,
    SeenPosting,
    WatchedCompany,
)
from job_agent.tracker.repository import InvalidWatchDataError, is_web_address

SUPPORTED = frozenset({BoardKind.GREENHOUSE})


class SourceError(Exception):
    """The board couldn't be read (a refused address, a timeout, an error answer, or one
    the app couldn't read). Safe to store and show."""


class NoLongerListedError(SourceError):
    """The board no longer lists the posting, so it wasn't added."""


class Getter(Protocol):
    """What this module needs from a fetcher: Fetcher, or a fake in tests."""

    def get(self, url: str) -> Response: ...


@dataclass(frozen=True, slots=True)
class BoardPreview:
    """What a board's feed lists now, read before the company is saved."""

    board_kind: BoardKind
    board_token: str
    open_postings: int


# --- Companies -----------------------------------------------------------------------

def preview_board(fetcher: Getter, board_kind: Any, board: Any) -> BoardPreview:
    """Read a board's feed without saving anything ("Greenhouse · 23 open roles").
    `board` is a token or a Greenhouse board link.
    Raises InvalidWatchDataError (before any request) or SourceError."""
    kind, token = _board(board_kind, board)
    postings = _read_board(fetcher, kind, token)
    return BoardPreview(board_kind=kind, board_token=token, open_postings=len(postings))


def add_company(
    conn: sqlite3.Connection,
    name: Any,
    board_kind: Any,
    board: Any,
    *,
    careers_url: str | None = None,
    now: datetime | None = None,
) -> WatchedCompany:
    """Start watching a company. `board` is a token or a Greenhouse board link.
    Raises InvalidWatchDataError or DuplicateCompanyError; never fetches."""
    kind, token = _board(board_kind, board)
    return repo.add_company(conn, name, kind, token, careers_url=careers_url, now=now)


def check_company(
    conn: sqlite3.Connection, fetcher: Getter, company_id: int, *, now: datetime | None = None
) -> CheckResult:
    """Read the company's feed now and record what it lists.
    On failure: the reason is recorded on the company, nothing else changes, and
    SourceError is raised. Raises CompanyNotFoundError before any request."""
    company = repo.get_company(conn, company_id)
    if company is None:
        raise CompanyNotFoundError(company_id)
    try:
        postings = _read_board(fetcher, company.board_kind, company.board_token)
    except SourceError as error:
        repo.record_check_failure(conn, company_id, str(error))
        raise
    return repo.record_check(conn, company_id, postings, now=now)


# --- Postings ------------------------------------------------------------------------

def add_to_board(
    conn: sqlite3.Connection, fetcher: Getter, posting_id: int, *, now: datetime | None = None
) -> Job:
    """Add a posting to the board as a Found job, with its full description.
    A posting already on the board returns its job without a request. If the description
    can't be fetched, nothing is added: NoLongerListedError when the board no longer
    lists the posting, SourceError otherwise (try again later).
    Raises PostingNotFoundError before any request."""
    posting = repo.get_posting(conn, posting_id)
    if posting is None:
        raise PostingNotFoundError(posting_id)
    if posting.job_id is None:
        company = repo.get_company(conn, posting.company_id)
        description = _read_description(fetcher, company, posting.external_id)
    else:
        description = None   # already on the board: add_posting_to_board returns its job
    return repo.add_posting_to_board(conn, posting_id, description=description, now=now)


# --- Internals -----------------------------------------------------------------------

def _board(board_kind: Any, board: Any) -> tuple[BoardKind, str]:
    """The board kind and token for a company that's about to be previewed or saved.
    Raises InvalidWatchDataError; never fetches."""
    kind = repo.check_board_kind(board_kind)
    if kind not in SUPPORTED:
        raise InvalidWatchDataError(_not_supported(kind))
    text = board.strip() if isinstance(board, str) else board
    if isinstance(text, str) and is_web_address(text):
        token = board_token_from_link(text)
        if token is None:
            raise InvalidWatchDataError(
                "This link doesn't name a Greenhouse board; enter the board token instead."
            )
        return kind, token
    try:
        return kind, check_token(text)
    except InvalidBoardAddressError as error:
        raise InvalidWatchDataError(str(error)) from None


def _read_board(fetcher: Getter, kind: BoardKind, token: str) -> list[SeenPosting]:
    """The postings the board lists now. Raises SourceError."""
    if kind not in SUPPORTED:
        raise SourceError(_not_supported(kind))
    try:
        url = feed_url(token)   # a token saved some other way may not fit the rule
    except InvalidBoardAddressError as error:
        raise SourceError(str(error)) from None
    response = _get(fetcher, url)
    try:
        return read_feed(token, response.status, response.body)
    except FeedError as error:
        raise SourceError(str(error)) from None


def _read_description(fetcher: Getter, company: WatchedCompany, external_id: str) -> str | None:
    """One posting's description. Raises NoLongerListedError or SourceError."""
    if company.board_kind not in SUPPORTED:
        raise SourceError(_not_supported(company.board_kind))
    try:
        url = posting_url(company.board_token, external_id)
    # Kept, but no test reaches it: check_company refuses a token that doesn't fit the
    # rule, and the reader gives only digit ids, so a posting this refuses needs a company
    # saved and checked through the repository directly, two steps around this module.
    except InvalidBoardAddressError as error:
        raise SourceError(str(error)) from None
    response = _get(fetcher, url)
    try:
        return read_posting(response.status, response.body)
    except PostingGoneError as error:
        raise NoLongerListedError(str(error)) from None
    except FeedError as error:
        raise SourceError(str(error)) from None


def _get(fetcher: Getter, url: str) -> Response:
    try:
        return fetcher.get(url)
    except FetchError as error:   # includes refused addresses and robots.txt refusals
        raise SourceError(str(error)) from None


def _not_supported(kind: BoardKind) -> str:
    return (f"{kind.value.capitalize()} boards are not supported yet; "
            "only Greenhouse can be watched for now.")
