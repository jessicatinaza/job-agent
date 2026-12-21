"""Behavior of the company-watch functions in repository.py (docs/FINDING.md, slice 1):
watched companies, recording each check of a company's job board, and adding a posting
to the board as a Found job. All data is fictional; every test uses an in-memory database.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from job_agent.tracker import repository as repo
from job_agent.tracker.models import (
    BoardKind,
    BoardPosting,
    CheckResult,
    CompanyNotFoundError,
    PostingNotFoundError,
    SeenPosting,
    Status,
    WatchedCompany,
)
from job_agent.tracker.repository import (
    DuplicateCompanyError,
    InvalidJobDataError,
    InvalidWatchDataError,
)

T0 = datetime(2026, 3, 2, 9, 0, tzinfo=UTC)
NAIVE = datetime(2026, 3, 2, 9, 0)


def at(minutes: int) -> datetime:
    """A fixed time, `minutes` after T0."""
    return T0 + timedelta(minutes=minutes)


def url_for(external_id: str) -> str:
    return f"https://careers.example.com/riverlark/{external_id}"


def seen(
    external_id: str, title: str = "Sales Development Rep", location: str | None = "Remote (US)"
) -> SeenPosting:
    return SeenPosting(
        external_id=external_id, title=title, location=location, url=url_for(external_id)
    )


@pytest.fixture
def company(conn: sqlite3.Connection) -> WatchedCompany:
    return repo.add_company(
        conn, "Riverlark Software", BoardKind.GREENHOUSE, "riverlark",
        careers_url="https://careers.example.com/riverlark", now=at(0),
    )


def by_external_id(conn: sqlite3.Connection, company_id: int) -> dict[str, BoardPosting]:
    return {p.external_id: p for p in repo.list_postings(conn, company_id)}


def first_posting(conn: sqlite3.Connection, company_id: int) -> BoardPosting:
    return repo.list_postings(conn, company_id)[0]


# --- Watched companies --------------------------------------------------------

def test_add_company_saves_it_with_no_checks_yet(conn, company) -> None:
    assert company == WatchedCompany(
        id=company.id,
        name="Riverlark Software",
        board_kind=BoardKind.GREENHOUSE,
        board_token="riverlark",
        created_at=at(0),
        careers_url="https://careers.example.com/riverlark",
        last_checked_at=None,
        last_check_error=None,
        empty_checks=0,
        open_postings=0,
        new_postings=0,
        last_first_seen_at=None,
    )
    assert repo.get_company(conn, company.id) == company


def test_add_company_trims_text_and_accepts_the_kind_as_text(conn) -> None:
    c = repo.add_company(conn, "  Brindlecove Analytics ", "greenhouse", " brindlecove ", now=at(0))
    assert (c.name, c.board_kind, c.board_token) == (
        "Brindlecove Analytics", BoardKind.GREENHOUSE, "brindlecove"
    )


def test_blank_careers_url_is_stored_as_none(conn) -> None:
    c = repo.add_company(
        conn, "Brindlecove Analytics", BoardKind.GREENHOUSE, "brindlecove", careers_url="  ",
        now=at(0),
    )
    assert c.careers_url is None


@pytest.mark.parametrize(
    "bad",
    [
        {"name": ""},
        {"name": "   "},
        {"name": None},
        {"board_kind": "workday"},
        {"board_kind": ""},
        {"board_token": ""},
        {"board_token": "  "},
        {"careers_url": "javascript:alert(1)"},
        {"careers_url": "careers.example.com"},
    ],
)
def test_add_company_refuses_bad_values(conn, bad: dict) -> None:
    args = {"name": "Riverlark Software", "board_kind": "greenhouse", "board_token": "riverlark"}
    with pytest.raises(InvalidWatchDataError):
        repo.add_company(conn, **{**args, **bad}, now=at(0))
    assert repo.list_companies(conn) == []


def test_same_board_twice_is_refused(conn, company) -> None:
    with pytest.raises(DuplicateCompanyError) as caught:
        repo.add_company(conn, "Riverlark (again)", BoardKind.GREENHOUSE, "riverlark", now=at(1))
    assert caught.value.existing_company_id == company.id
    assert len(repo.list_companies(conn)) == 1


def test_same_token_on_another_kind_of_board_is_allowed(conn, company) -> None:
    other = repo.add_company(conn, "Riverlark Software", BoardKind.LEVER, "riverlark", now=at(1))
    assert other.id != company.id


def test_list_companies_in_name_order_ignoring_case(conn) -> None:
    for name, token in [
        ("brindlecove Analytics", "brindlecove"),
        ("Alderpine Labs", "alderpine"),
        ("Copperfield", "copperfield"),
    ]:
        repo.add_company(conn, name, BoardKind.GREENHOUSE, token, now=at(0))
    assert [c.name for c in repo.list_companies(conn)] == [
        "Alderpine Labs", "brindlecove Analytics", "Copperfield"
    ]


def test_get_company_returns_none_for_an_unknown_id(conn) -> None:
    assert repo.get_company(conn, 999) is None


def test_naive_time_refused(conn) -> None:
    with pytest.raises(ValueError):
        repo.add_company(conn, "Riverlark Software", BoardKind.GREENHOUSE, "riverlark", now=NAIVE)


# --- Recording a check ----------------------------------------------------------

def test_first_check_saves_every_posting_as_new(conn, company) -> None:
    result = repo.record_check(conn, company.id, [seen("1"), seen("2")], now=at(10))

    assert result == CheckResult(new=2, still_listed=0, returned=0, removed=0, held_back=False)
    postings = by_external_id(conn, company.id)
    assert set(postings) == {"1", "2"}
    p = postings["1"]
    assert (p.title, p.location, p.url) == ("Sales Development Rep", "Remote (US)", url_for("1"))
    assert (p.first_seen_at, p.last_seen_at, p.removed_at, p.job_id, p.is_new) == (
        at(10), at(10), None, None, True
    )
    c = repo.get_company(conn, company.id)
    assert (c.last_checked_at, c.open_postings, c.new_postings, c.last_first_seen_at) == (
        at(10), 2, 2, at(10)
    )


def test_next_check_sorts_new_still_listed_and_removed(conn, company) -> None:
    repo.record_check(conn, company.id, [seen("1"), seen("2")], now=at(10))
    result = repo.record_check(conn, company.id, [seen("2"), seen("3")], now=at(20))

    assert result == CheckResult(new=1, still_listed=1, returned=0, removed=1, held_back=False)
    p = by_external_id(conn, company.id)
    assert (p["1"].removed_at, p["1"].last_seen_at, p["1"].is_new) == (at(20), at(10), False)
    assert (p["2"].first_seen_at, p["2"].last_seen_at, p["2"].removed_at, p["2"].is_new) == (
        at(10), at(20), None, False
    )
    assert (p["3"].first_seen_at, p["3"].is_new) == (at(20), True)
    c = repo.get_company(conn, company.id)
    assert (c.open_postings, c.new_postings, c.last_first_seen_at) == (2, 1, at(20))


def test_check_keeps_each_postings_details_up_to_date(conn, company) -> None:
    repo.record_check(conn, company.id, [seen("1")], now=at(10))
    changed = SeenPosting(
        external_id="1", title="Senior SDR", location=None,
        url="https://careers.example.com/riverlark/1?v=2",
    )
    repo.record_check(conn, company.id, [changed], now=at(20))

    p = by_external_id(conn, company.id)["1"]
    assert (p.title, p.location, p.url, p.first_seen_at) == (
        "Senior SDR", None, "https://careers.example.com/riverlark/1?v=2", at(10)
    )


def test_posting_that_comes_back_is_listed_again(conn, company) -> None:
    repo.record_check(conn, company.id, [seen("1")], now=at(10))
    repo.record_check(conn, company.id, [seen("2")], now=at(20))  # "1" is removed
    result = repo.record_check(conn, company.id, [seen("1"), seen("2")], now=at(30))

    assert result == CheckResult(new=0, still_listed=1, returned=1, removed=0, held_back=False)
    p = by_external_id(conn, company.id)["1"]
    assert (p.removed_at, p.first_seen_at, p.last_seen_at, p.is_new) == (None, at(10), at(30), False)


# --- The outage guard -----------------------------------------------------------

def test_one_empty_feed_removes_nothing(conn, company) -> None:
    repo.record_check(conn, company.id, [seen("1"), seen("2")], now=at(10))
    result = repo.record_check(conn, company.id, [], now=at(20))

    assert result == CheckResult(new=0, still_listed=0, returned=0, removed=0, held_back=True)
    for p in repo.list_postings(conn, company.id):
        assert (p.removed_at, p.last_seen_at) == (None, at(10))
    c = repo.get_company(conn, company.id)
    assert (c.empty_checks, c.last_checked_at, c.open_postings) == (1, at(20), 2)


def test_second_empty_feed_in_a_row_removes_everything(conn, company) -> None:
    repo.record_check(conn, company.id, [seen("1"), seen("2")], now=at(10))
    repo.record_check(conn, company.id, [], now=at(20))
    result = repo.record_check(conn, company.id, [], now=at(30))

    assert result == CheckResult(new=0, still_listed=0, returned=0, removed=2, held_back=False)
    assert [p.removed_at for p in repo.list_postings(conn, company.id)] == [at(30), at(30)]
    c = repo.get_company(conn, company.id)
    assert (c.empty_checks, c.open_postings) == (2, 0)


def test_a_feed_with_postings_resets_the_empty_count(conn, company) -> None:
    repo.record_check(conn, company.id, [seen("1")], now=at(10))
    repo.record_check(conn, company.id, [], now=at(20))
    repo.record_check(conn, company.id, [seen("1")], now=at(30))
    assert repo.get_company(conn, company.id).empty_checks == 0

    result = repo.record_check(conn, company.id, [], now=at(40))
    assert result.held_back is True
    assert first_posting(conn, company.id).removed_at is None


def test_empty_first_check_holds_nothing_back(conn, company) -> None:
    result = repo.record_check(conn, company.id, [], now=at(10))

    assert result == CheckResult(new=0, still_listed=0, returned=0, removed=0, held_back=False)
    c = repo.get_company(conn, company.id)
    assert (c.last_checked_at, c.empty_checks) == (at(10), 1)


# --- Bad feed data ----------------------------------------------------------------

@pytest.mark.parametrize(
    "postings",
    [
        [seen("1"), seen("1")],
        [seen("2"), SeenPosting(external_id="  ", title="SDR", location=None, url=None)],
        [seen("2"), SeenPosting(external_id="1", title=" ", location=None, url=None)],
        [seen("2"), SeenPosting(external_id="1", title="SDR", location=None, url="javascript:alert(1)")],
    ],
    ids=["the same id twice", "blank id", "blank title", "not a web address"],
)
def test_bad_feed_data_is_refused_and_nothing_is_recorded(conn, company, postings) -> None:
    with pytest.raises(InvalidWatchDataError):
        repo.record_check(conn, company.id, postings, now=at(10))
    assert repo.list_postings(conn, company.id) == []
    assert repo.get_company(conn, company.id).last_checked_at is None


def test_check_trims_text_and_stores_blank_location_and_url_as_none(conn, company) -> None:
    raw = SeenPosting(external_id=" 7 ", title=" SDR ", location="  ", url="  ")
    repo.record_check(conn, company.id, [raw], now=at(10))
    p = first_posting(conn, company.id)
    assert (p.external_id, p.title, p.location, p.url) == ("7", "SDR", None, None)


def test_check_for_an_unknown_company(conn) -> None:
    with pytest.raises(CompanyNotFoundError):
        repo.record_check(conn, 999, [seen("1")], now=at(10))


# --- A failed check ---------------------------------------------------------------

def test_failed_check_keeps_postings_and_notes_the_error(conn, company) -> None:
    repo.record_check(conn, company.id, [seen("1")], now=at(10))
    repo.record_check_failure(conn, company.id, "  The board returned 503  ")

    c = repo.get_company(conn, company.id)
    assert (c.last_check_error, c.last_checked_at, c.empty_checks, c.open_postings) == (
        "The board returned 503", at(10), 0, 1
    )
    assert first_posting(conn, company.id).removed_at is None


def test_next_successful_check_clears_the_error(conn, company) -> None:
    repo.record_check_failure(conn, company.id, "timed out")
    repo.record_check(conn, company.id, [seen("1")], now=at(10))
    assert repo.get_company(conn, company.id).last_check_error is None


def test_failure_message_is_capped_at_500_characters(conn, company) -> None:
    repo.record_check_failure(conn, company.id, "x" * 2000)
    assert repo.get_company(conn, company.id).last_check_error == "x" * 500


@pytest.mark.parametrize("message", ["", "   ", None])
def test_failure_needs_a_message(conn, company, message) -> None:
    with pytest.raises(InvalidWatchDataError):
        repo.record_check_failure(conn, company.id, message)


def test_failure_for_an_unknown_company(conn) -> None:
    with pytest.raises(CompanyNotFoundError):
        repo.record_check_failure(conn, 999, "timed out")


# --- Listing postings -------------------------------------------------------------

def test_postings_are_listed_newest_first_with_removed_ones_last(conn, company) -> None:
    repo.record_check(conn, company.id, [seen("1")], now=at(10))
    repo.record_check(conn, company.id, [seen("1"), seen("2")], now=at(20))
    repo.record_check(conn, company.id, [seen("2"), seen("3")], now=at(30))
    assert [p.external_id for p in repo.list_postings(conn, company.id)] == ["3", "2", "1"]


def test_postings_of_an_unknown_company(conn) -> None:
    with pytest.raises(CompanyNotFoundError):
        repo.list_postings(conn, 999)


def test_postings_belong_to_their_company(conn, company) -> None:
    other = repo.add_company(conn, "Brindlecove Analytics", BoardKind.GREENHOUSE, "brindlecove", now=at(0))
    repo.record_check(conn, company.id, [seen("1")], now=at(10))
    repo.record_check(conn, other.id, [seen("1")], now=at(10))  # the same id elsewhere is another posting
    repo.record_check(conn, company.id, [seen("2")], now=at(20))  # removes Riverlark's "1" only

    assert by_external_id(conn, company.id)["1"].removed_at == at(20)
    assert by_external_id(conn, other.id)["1"].removed_at is None


def test_get_posting_returns_one_posting(conn, company) -> None:
    repo.record_check(conn, company.id, [seen("4012001")], now=at(1))
    pid = repo.list_postings(conn, company.id)[0].id
    posting = repo.get_posting(conn, pid)
    assert (posting.id, posting.company_id, posting.external_id, posting.is_new) == (
        pid, company.id, "4012001", True)


def test_get_posting_is_none_for_an_unknown_id(conn) -> None:
    assert repo.get_posting(conn, 99) is None


def test_get_posting_is_new_only_until_the_next_check(conn, company) -> None:
    repo.record_check(conn, company.id, [seen("4012001")], now=at(1))
    repo.record_check(conn, company.id, [seen("4012001")], now=at(2))
    pid = repo.list_postings(conn, company.id)[0].id
    assert repo.get_posting(conn, pid).is_new is False


# --- Adding a posting to the board --------------------------------------------------

def test_add_to_board_makes_a_found_job_and_links_it(conn, company) -> None:
    repo.record_check(conn, company.id, [seen("1")], now=at(10))
    posting = first_posting(conn, company.id)

    job = repo.add_posting_to_board(conn, posting.id, description="Full posting text.", now=at(15))

    assert (job.status, job.company, job.title, job.url, job.location, job.source,
            job.description, job.created_at) == (
        Status.FOUND, "Riverlark Software", "Sales Development Rep", url_for("1"),
        "Remote (US)", "Company watch", "Full posting text.", at(15),
    )
    assert [c.to_status for c in repo.get_history(conn, job.id)] == [Status.FOUND]
    assert first_posting(conn, company.id).job_id == job.id


def test_adding_the_same_posting_twice_returns_the_same_job(conn, company) -> None:
    repo.record_check(conn, company.id, [seen("1")], now=at(10))
    posting = first_posting(conn, company.id)

    first = repo.add_posting_to_board(conn, posting.id, now=at(15))
    again = repo.add_posting_to_board(conn, posting.id, description="ignored", now=at(16))

    assert again == first
    assert len(repo.list_jobs(conn)) == 1


def test_a_job_already_saved_with_the_same_url_is_linked_not_copied(conn, company) -> None:
    existing = repo.add_job(conn, "Riverlark", "SDR", url=url_for("1"), now=at(5))
    repo.record_check(conn, company.id, [seen("1")], now=at(10))

    job = repo.add_posting_to_board(
        conn, first_posting(conn, company.id).id, description="Full posting text.", now=at(15)
    )

    assert job == existing  # the saved job is left exactly as it was
    assert len(repo.list_jobs(conn)) == 1
    assert len(repo.get_history(conn, existing.id)) == 1
    assert first_posting(conn, company.id).job_id == existing.id


def test_a_job_linked_to_another_posting_is_refused(conn, company) -> None:
    other = repo.add_company(conn, "Brindlecove Analytics", BoardKind.GREENHOUSE, "brindlecove", now=at(0))
    repo.record_check(conn, company.id, [seen("1")], now=at(10))
    same_url = SeenPosting(external_id="9", title="SDR", location=None, url=url_for("1"))
    repo.record_check(conn, other.id, [same_url], now=at(10))
    repo.add_posting_to_board(conn, first_posting(conn, company.id).id, now=at(15))

    with pytest.raises(InvalidWatchDataError):
        repo.add_posting_to_board(conn, first_posting(conn, other.id).id, now=at(16))

    assert first_posting(conn, other.id).job_id is None
    assert len(repo.list_jobs(conn)) == 1


def test_a_posting_without_a_url_can_be_added(conn, company) -> None:
    bare = SeenPosting(external_id="1", title="SDR", location=None, url=None)
    repo.record_check(conn, company.id, [bare], now=at(10))
    job = repo.add_posting_to_board(conn, first_posting(conn, company.id).id, now=at(15))
    assert (job.url, job.location) == (None, None)


def test_blank_description_is_stored_as_none(conn, company) -> None:
    repo.record_check(conn, company.id, [seen("1")], now=at(10))
    job = repo.add_posting_to_board(conn, first_posting(conn, company.id).id, description="   ", now=at(15))
    assert job.description is None


def test_a_refused_add_changes_nothing(conn, company) -> None:
    repo.record_check(conn, company.id, [seen("1")], now=at(10))
    with pytest.raises(InvalidJobDataError):
        repo.add_posting_to_board(conn, first_posting(conn, company.id).id, description=123, now=at(15))
    assert repo.list_jobs(conn) == []
    assert first_posting(conn, company.id).job_id is None


def test_a_posting_no_longer_listed_can_still_be_added(conn, company) -> None:
    repo.record_check(conn, company.id, [seen("1")], now=at(10))
    repo.record_check(conn, company.id, [seen("2")], now=at(20))  # "1" is removed
    removed = by_external_id(conn, company.id)["1"]

    job = repo.add_posting_to_board(conn, removed.id, now=at(25))
    assert job.status is Status.FOUND


def test_add_an_unknown_posting(conn) -> None:
    with pytest.raises(PostingNotFoundError):
        repo.add_posting_to_board(conn, 999)
