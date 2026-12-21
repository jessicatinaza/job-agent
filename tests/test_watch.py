"""Tests for the company watch logic (job_agent.finding.watch).

watch.py connects the fetcher, the Greenhouse reader and the repository. These tests use
an in-memory database and a fake fetcher that answers from a table, so nothing reaches
the network. The feed and posting bodies are fictional, shaped like the real responses
seen in the trial fetches.
"""

import json
from datetime import UTC, datetime, timedelta

import pytest

from job_agent.finding import watch
from job_agent.finding.fetch import (
    AddressRefusedError,
    FetchError,
    Response,
    RobotsRefusedError,
)
from job_agent.finding.greenhouse import feed_url, posting_url
from job_agent.finding.watch import BoardPreview, NoLongerListedError, SourceError
from job_agent.tracker import repository as repo
from job_agent.tracker.models import (
    BoardKind,
    CheckResult,
    CompanyNotFoundError,
    PostingNotFoundError,
    SeenPosting,
    Status,
)
from job_agent.tracker.repository import DuplicateCompanyError, InvalidWatchDataError

T0 = datetime(2026, 3, 2, 9, 0, tzinfo=UTC)
FEED = feed_url("riverlark")
NOT_FOUND_BODY = b'{"status":404,"error":"Job not found"}'   # the real 404 body


def at(minutes):
    return T0 + timedelta(minutes=minutes)


def entry(job_id, title="Sales Development Representative"):
    return {"id": job_id, "title": title, "location": {"name": "Remote (US)"},
            "absolute_url": f"https://careers.example.com/jobs/search?gh_jid={job_id}",
            "first_published": "2026-09-18T13:27:51-04:00", "company_name": "Riverlark Software"}


def feed(*job_ids, url=FEED):
    body = {"jobs": [entry(i) for i in job_ids], "meta": {"total": len(job_ids)}}
    return Response(url, 200, json.dumps(body).encode())


def posting_answer(job_id, content="&lt;p&gt;Book first meetings with &lt;b&gt;new&lt;/b&gt; customers.&lt;/p&gt;"):
    body = {**entry(job_id), "content": content, "departments": [], "offices": []}
    if content is None:
        del body["content"]
    url = posting_url("riverlark", str(job_id))
    return Response(url, 200, json.dumps(body).encode())


class FakeFetcher:
    """Answers each address from a table (a Response, or an exception to raise)."""

    def __init__(self, answers=None):
        self.answers = dict(answers or {})
        self.urls = []

    def get(self, url):
        self.urls.append(url)
        answer = self.answers[url]
        if isinstance(answer, BaseException):
            raise answer
        return answer


@pytest.fixture
def company(conn):
    return repo.add_company(conn, "Riverlark Software", BoardKind.GREENHOUSE, "riverlark", now=at(0))


def posting_id(conn, company, external_id):
    return next(p.id for p in repo.list_postings(conn, company.id) if p.external_id == external_id)


# --- Checking a company ------------------------------------------------------------

def test_a_check_records_what_the_feed_lists(conn, company):
    fetcher = FakeFetcher({FEED: feed(4012001, 4012002)})
    result = watch.check_company(conn, fetcher, company.id, now=at(1))
    assert result == CheckResult(new=2, still_listed=0, returned=0, removed=0, held_back=False)
    assert fetcher.urls == [FEED]
    assert {p.external_id for p in repo.list_postings(conn, company.id)} == {"4012001", "4012002"}
    assert repo.get_company(conn, company.id).last_checked_at == at(1)


def test_the_next_check_finds_new_and_removed_postings(conn, company):
    watch.check_company(conn, FakeFetcher({FEED: feed(4012001, 4012002)}), company.id, now=at(1))
    result = watch.check_company(conn, FakeFetcher({FEED: feed(4012002, 4012003)}), company.id, now=at(2))
    assert result == CheckResult(new=1, still_listed=1, returned=0, removed=1, held_back=False)


@pytest.mark.parametrize("answer, words", [
    (FetchError("The request to boards-api.greenhouse.io timed out."), "timed out"),
    (AddressRefusedError("boards-api.greenhouse.io points to a private or local network address, so it was refused."), "refused"),
    (RobotsRefusedError("The robots.txt file on boards-api.greenhouse.io asks automated tools not to fetch that page."), "robots.txt"),
    (Response(FEED, 404, NOT_FOUND_BODY), "Check the token"),
    (Response(FEED, 503, b""), "try again later"),
    (Response(FEED, 200, b"<html>Down for maintenance</html>"), "couldn't read"),
], ids=["timeout", "address refused", "robots", "unknown token", "busy", "unreadable"])
def test_a_failed_check_is_recorded_and_changes_nothing_else(conn, company, answer, words):
    watch.check_company(conn, FakeFetcher({FEED: feed(4012001)}), company.id, now=at(1))
    with pytest.raises(SourceError) as caught:
        watch.check_company(conn, FakeFetcher({FEED: answer}), company.id, now=at(2))
    assert words in str(caught.value)
    after = repo.get_company(conn, company.id)
    assert after.last_check_error == str(caught.value)
    assert after.last_checked_at == at(1)               # still the last successful check
    assert [p.removed_at for p in repo.list_postings(conn, company.id)] == [None]


def test_failures_never_count_as_empty_feeds(conn, company):
    watch.check_company(conn, FakeFetcher({FEED: feed(4012001)}), company.id, now=at(1))
    failing = FakeFetcher({FEED: Response(FEED, 503, b"")})
    for minute in (2, 3, 4):
        with pytest.raises(SourceError):
            watch.check_company(conn, failing, company.id, now=at(minute))
    assert repo.get_company(conn, company.id).empty_checks == 0
    assert [p.removed_at for p in repo.list_postings(conn, company.id)] == [None]


def test_an_empty_feed_goes_to_the_outage_guard(conn, company):
    watch.check_company(conn, FakeFetcher({FEED: feed(4012001)}), company.id, now=at(1))
    result = watch.check_company(conn, FakeFetcher({FEED: feed()}), company.id, now=at(2))
    assert result.held_back is True and result.removed == 0
    assert repo.get_company(conn, company.id).empty_checks == 1


def test_checking_an_unknown_company_fetches_nothing(conn):
    fetcher = FakeFetcher()
    with pytest.raises(CompanyNotFoundError):
        watch.check_company(conn, fetcher, 99, now=at(1))
    assert fetcher.urls == []


def test_a_board_that_is_not_supported_yet_is_recorded_not_fetched(conn):
    lever = repo.add_company(conn, "Lantern Labs", BoardKind.LEVER, "lantern", now=at(0))
    fetcher = FakeFetcher()
    with pytest.raises(SourceError) as caught:
        watch.check_company(conn, fetcher, lever.id, now=at(1))
    assert "not supported yet" in str(caught.value)
    assert repo.get_company(conn, lever.id).last_check_error == str(caught.value)
    assert fetcher.urls == []


def test_a_successful_check_clears_the_last_error(conn, company):
    with pytest.raises(SourceError):
        watch.check_company(conn, FakeFetcher({FEED: Response(FEED, 503, b"")}), company.id, now=at(1))
    watch.check_company(conn, FakeFetcher({FEED: feed(4012001)}), company.id, now=at(2))
    assert repo.get_company(conn, company.id).last_check_error is None


def test_the_recorded_error_never_repeats_what_the_server_sent(conn, company):
    answer = Response(FEED, 200, b"<html>MARKER-7Q</html>")
    with pytest.raises(SourceError):
        watch.check_company(conn, FakeFetcher({FEED: answer}), company.id, now=at(1))
    assert "MARKER-7Q" not in repo.get_company(conn, company.id).last_check_error


def test_a_saved_token_greenhouse_cannot_use_is_recorded_not_fetched(conn):
    odd = repo.add_company(conn, "Riverlark Software", BoardKind.GREENHOUSE, "river lark", now=at(0))
    fetcher = FakeFetcher()
    with pytest.raises(SourceError) as caught:
        watch.check_company(conn, fetcher, odd.id, now=at(1))
    assert "board token" in str(caught.value)
    assert repo.get_company(conn, odd.id).last_check_error == str(caught.value)
    assert fetcher.urls == []


# --- Adding a company ------------------------------------------------------------------

def test_adding_a_greenhouse_company(conn):
    saved = watch.add_company(conn, "Riverlark Software", "greenhouse", "riverlark",
                              careers_url="https://careers.example.com", now=at(0))
    assert (saved.name, saved.board_kind, saved.board_token) == (
        "Riverlark Software", BoardKind.GREENHOUSE, "riverlark")


def test_a_greenhouse_link_gives_the_token(conn):
    saved = watch.add_company(conn, "Riverlark Software", "greenhouse",
                              "https://job-boards.greenhouse.io/riverlark/jobs/4012001", now=at(0))
    assert saved.board_token == "riverlark"


@pytest.mark.parametrize("board", ["river lark", "riverlark/jobs", "-riverlark"])
def test_a_token_greenhouse_cannot_use_is_refused(conn, board):
    with pytest.raises(InvalidWatchDataError):
        watch.add_company(conn, "Riverlark Software", "greenhouse", board, now=at(0))
    assert repo.list_companies(conn) == []


@pytest.mark.parametrize("kind", ["lever", "ashby"])
def test_boards_not_supported_yet_cannot_be_added(conn, kind):
    with pytest.raises(InvalidWatchDataError) as caught:
        watch.add_company(conn, "Lantern Labs", kind, "lantern", now=at(0))
    assert "not supported yet" in str(caught.value)
    assert repo.list_companies(conn) == []


def test_the_same_board_twice_is_a_duplicate(conn, company):
    with pytest.raises(DuplicateCompanyError):
        watch.add_company(conn, "Riverlark again", "greenhouse", "riverlark", now=at(1))


def via_add(conn, kind, board):
    return watch.add_company(conn, "Riverlark Software", kind, board, now=at(0)).board_token


def via_preview(conn, kind, board):
    return watch.preview_board(FakeFetcher({FEED: feed(4012001)}), kind, board).board_token


BOTH = pytest.mark.parametrize("save_or_preview", [via_add, via_preview], ids=["add", "preview"])


@BOTH
def test_an_unknown_board_kind_is_refused(conn, save_or_preview):
    with pytest.raises(InvalidWatchDataError) as caught:
        save_or_preview(conn, "workday", "riverlark")
    assert "board_kind must be one of" in str(caught.value)
    assert repo.list_companies(conn) == []


@BOTH
def test_a_link_that_names_no_greenhouse_board_is_refused(conn, save_or_preview):
    with pytest.raises(InvalidWatchDataError) as caught:
        save_or_preview(conn, "greenhouse", "https://careers.example.com/jobs")
    assert "enter the board token" in str(caught.value)
    assert repo.list_companies(conn) == []


@BOTH
def test_spaces_around_a_token_are_trimmed(conn, save_or_preview):
    assert save_or_preview(conn, "greenhouse", "  riverlark  ") == "riverlark"


# --- Previewing a board before saving it --------------------------------------------------

def test_a_preview_counts_the_open_roles_and_saves_nothing(conn):
    fetcher = FakeFetcher({FEED: feed(4012001, 4012002, 4012003)})
    assert watch.preview_board(fetcher, "greenhouse", "riverlark") == BoardPreview(
        board_kind=BoardKind.GREENHOUSE, board_token="riverlark", open_postings=3)
    assert repo.list_companies(conn) == []


def test_a_preview_takes_a_greenhouse_link(conn):
    fetcher = FakeFetcher({FEED: feed(4012001)})
    preview = watch.preview_board(fetcher, "greenhouse", "https://boards.greenhouse.io/riverlark")
    assert preview.board_token == "riverlark" and fetcher.urls == [FEED]


def test_a_preview_of_a_bad_token_fetches_nothing():
    fetcher = FakeFetcher()
    with pytest.raises(InvalidWatchDataError):
        watch.preview_board(fetcher, "greenhouse", "river lark")
    assert fetcher.urls == []


def test_a_preview_of_an_unknown_board_says_to_check_the_token():
    fetcher = FakeFetcher({FEED: Response(FEED, 404, NOT_FOUND_BODY)})
    with pytest.raises(SourceError) as caught:
        watch.preview_board(fetcher, "greenhouse", "riverlark")
    assert "Check the token" in str(caught.value)


def test_a_preview_of_a_board_not_supported_yet_fetches_nothing():
    fetcher = FakeFetcher()
    with pytest.raises(InvalidWatchDataError):
        watch.preview_board(fetcher, "lever", "lantern")
    assert fetcher.urls == []


# --- Adding a posting to the board -----------------------------------------------------------

def checked(conn, company, *job_ids):
    watch.check_company(conn, FakeFetcher({FEED: feed(*job_ids)}), company.id, now=at(1))


def test_adding_a_posting_saves_its_description(conn, company):
    checked(conn, company, 4012001)
    url = posting_url("riverlark", "4012001")
    fetcher = FakeFetcher({url: posting_answer(4012001)})
    job = watch.add_to_board(conn, fetcher, posting_id(conn, company, "4012001"), now=at(2))
    assert fetcher.urls == [url]
    assert (job.status, job.source, job.company) == (Status.FOUND, "Company watch", "Riverlark Software")
    assert job.description == "Book first meetings with new customers."
    assert repo.get_posting(conn, posting_id(conn, company, "4012001")).job_id == job.id


def test_a_posting_already_on_the_board_is_not_fetched_again(conn, company):
    checked(conn, company, 4012001)
    pid = posting_id(conn, company, "4012001")
    first = watch.add_to_board(conn, FakeFetcher({posting_url("riverlark", "4012001"): posting_answer(4012001)}),
                               pid, now=at(2))
    fetcher = FakeFetcher()
    assert watch.add_to_board(conn, fetcher, pid, now=at(3)) == first
    assert fetcher.urls == []


def test_a_posting_greenhouse_no_longer_lists_is_not_added(conn, company):
    checked(conn, company, 4012001)
    url = posting_url("riverlark", "4012001")
    pid = posting_id(conn, company, "4012001")
    with pytest.raises(NoLongerListedError):
        watch.add_to_board(conn, FakeFetcher({url: Response(url, 404, NOT_FOUND_BODY)}), pid, now=at(2))
    assert repo.list_jobs(conn) == []
    assert repo.get_posting(conn, pid).job_id is None


@pytest.mark.parametrize("make_answer", [
    lambda url: FetchError("The request to boards-api.greenhouse.io timed out."),
    lambda url: Response(url, 503, b""),
    lambda url: Response(url, 200, b"not json"),
], ids=["timeout", "busy", "unreadable"])
def test_when_the_description_cannot_be_fetched_nothing_is_added(conn, company, make_answer):
    checked(conn, company, 4012001)
    url = posting_url("riverlark", "4012001")
    with pytest.raises(SourceError) as caught:
        watch.add_to_board(conn, FakeFetcher({url: make_answer(url)}),
                           posting_id(conn, company, "4012001"), now=at(2))
    assert not isinstance(caught.value, NoLongerListedError)
    assert repo.list_jobs(conn) == []


def test_a_posting_without_a_description_is_added_without_one(conn, company):
    checked(conn, company, 4012001)
    url = posting_url("riverlark", "4012001")
    job = watch.add_to_board(conn, FakeFetcher({url: posting_answer(4012001, content=None)}),
                             posting_id(conn, company, "4012001"), now=at(2))
    assert job.description is None


def test_a_posting_on_a_board_not_supported_yet_is_not_fetched(conn):
    lever = repo.add_company(conn, "Lantern Labs", BoardKind.LEVER, "lantern", now=at(0))
    repo.record_check(conn, lever.id, [SeenPosting("4012001", "SDR", None, None)], now=at(1))
    fetcher = FakeFetcher()
    with pytest.raises(SourceError) as caught:
        watch.add_to_board(conn, fetcher, posting_id(conn, lever, "4012001"), now=at(2))
    assert "not supported yet" in str(caught.value)
    assert repo.list_jobs(conn) == [] and fetcher.urls == []


def test_adding_an_unknown_posting_fetches_nothing(conn):
    fetcher = FakeFetcher()
    with pytest.raises(PostingNotFoundError):
        watch.add_to_board(conn, fetcher, 99, now=at(1))
    assert fetcher.urls == []


def test_a_job_saved_with_the_same_link_is_linked_and_left_as_it_was(conn, company):
    checked(conn, company, 4012001)
    mine = repo.add_job(conn, "Riverlark", "SDR",
                        url="https://careers.example.com/jobs/search?gh_jid=4012001",
                        description="My own notes on the role.", now=at(2))
    url = posting_url("riverlark", "4012001")
    job = watch.add_to_board(conn, FakeFetcher({url: posting_answer(4012001)}),
                             posting_id(conn, company, "4012001"), now=at(3))
    assert job.id == mine.id and job.description == "My own notes on the role."
