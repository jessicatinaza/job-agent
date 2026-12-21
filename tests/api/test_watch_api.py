"""API tests for the company watch endpoints.

Every app here gets a tmp_path database and a FakeFetcher, so no request reaches the
network (the autouse guard in tests/conftest.py fails any test that tries). The security
checks for the new POST endpoints are in test_security.py's POSTS list, with the others.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from job_agent.api.app import create_app
from job_agent.finding import fetch
from job_agent.finding.fetch import FetchError, Fetcher, Request, Response
from job_agent.finding.greenhouse import feed_url, posting_url

FEED = feed_url("riverlark")
POSTING = posting_url("riverlark", "4012001")
NOT_FOUND_BODY = b'{"status":404,"error":"Job not found"}'   # the real 404 body
NEW_COMPANY = {"name": "Riverlark Software", "board_kind": "greenhouse", "board": "riverlark"}
COMPANY_KEYS = {"id", "name", "board_kind", "board_token", "careers_url", "created_at",
                "last_checked_at", "last_check_error", "empty_checks", "open_postings",
                "new_postings", "last_first_seen_at"}
POSTING_KEYS = {"id", "company_id", "external_id", "title", "location", "url", "first_seen_at",
                "last_seen_at", "removed_at", "job_id", "is_new"}


def entry(job_id):
    return {"id": job_id, "title": "Sales Development Representative",
            "location": {"name": "Remote (US)"},
            "absolute_url": f"https://careers.example.com/jobs/search?gh_jid={job_id}"}


def feed(*job_ids):
    body = {"jobs": [entry(i) for i in job_ids], "meta": {"total": len(job_ids)}}
    return Response(FEED, 200, json.dumps(body).encode())


def posting_answer(job_id):
    body = {**entry(job_id), "content": "&lt;p&gt;Book first meetings.&lt;/p&gt;"}
    return Response(POSTING, 200, json.dumps(body).encode())


class FakeFetcher:
    """Answers each address from a table (a Response, or an exception to raise).
    A copy of test_watch.py's: tests/ isn't a package, so test files can't import each other."""

    def __init__(self):
        self.answers = {}
        self.urls = []

    def get(self, url):
        self.urls.append(url)
        answer = self.answers[url]
        if isinstance(answer, BaseException):
            raise answer
        return answer


@pytest.fixture
def fetcher() -> FakeFetcher:
    return FakeFetcher()


@pytest.fixture
def client(tmp_path: Path, fetcher: FakeFetcher, local_client) -> TestClient:
    return local_client(create_app(tmp_path / "watch_api.db", web_dist=None, fetcher=fetcher))


def assert_error(response, status: int, error: str) -> dict:
    """Every error response has exactly the ErrorOut shape."""
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error", "message", "existing_job_id"}, body
    assert body["error"] == error
    assert isinstance(body["message"], str) and body["message"]
    return body


def checked_company(client, fetcher, *job_ids) -> int:
    """Save Riverlark and check it once, with the feed listing `job_ids`."""
    company_id = client.post("/api/companies", json=NEW_COMPANY).json()["id"]
    fetcher.answers[FEED] = feed(*job_ids)
    assert client.post(f"/api/companies/{company_id}/check").status_code == 200
    return company_id


# --- The app and the network guard ------------------------------------------------------

def test_the_app_makes_one_shared_fetcher(tmp_path: Path) -> None:
    # One Fetcher keeps the robots.txt cache and the pacing, so the app must share one.
    app = create_app(tmp_path / "watch_api.db", web_dist=None)
    assert isinstance(app.state.fetcher, Fetcher)


def test_the_network_guard_is_on() -> None:
    # The positive control for tests/conftest.py: the module's real resolver and
    # transport are replaced for every test.
    with pytest.raises(AssertionError):
        fetch.resolve_host("boards-api.greenhouse.io")
    with pytest.raises(AssertionError):
        fetch.http_transport(Request(
            address="93.184.215.14", host="boards-api.greenhouse.io", port=443, scheme="https",
            target="/", headers={}, timeout=10.0, max_bytes=100,
        ))


# --- Companies ---------------------------------------------------------------------------

def test_companies_start_empty(client: TestClient) -> None:
    assert client.get("/api/companies").json() == []


def test_a_company_is_listed_with_its_counts(client: TestClient, fetcher: FakeFetcher) -> None:
    checked_company(client, fetcher, 4012001, 4012002)
    [company] = client.get("/api/companies").json()
    assert set(company) == COMPANY_KEYS
    assert (company["open_postings"], company["new_postings"], company["last_check_error"]) == (
        2, 2, None)


def test_saving_a_company_returns_it_without_a_request(client: TestClient, fetcher) -> None:
    response = client.post("/api/companies", json={**NEW_COMPANY,
                                                   "careers_url": "https://careers.example.com"})
    assert response.status_code == 201
    body = response.json()
    assert set(body) == COMPANY_KEYS
    assert (body["board_token"], body["last_checked_at"]) == ("riverlark", None)
    assert fetcher.urls == []


def test_a_greenhouse_link_is_saved_as_its_token(client: TestClient) -> None:
    body = {**NEW_COMPANY, "board": "https://job-boards.greenhouse.io/riverlark"}
    assert client.post("/api/companies", json=body).json()["board_token"] == "riverlark"


def test_the_same_board_twice_is_a_conflict(client: TestClient) -> None:
    first = client.post("/api/companies", json=NEW_COMPANY).json()["id"]
    body = assert_error(client.post("/api/companies", json=NEW_COMPANY), 409, "duplicate_company")
    assert f"#{first}" in body["message"]


@pytest.mark.parametrize("body", [
    {**NEW_COMPANY, "paused": True},          # unknown fields are an error, not ignored
    {**NEW_COMPANY, "name": 7},               # strict types: no coercion
    {"name": "Riverlark Software", "board_kind": "greenhouse"},   # no board
], ids=["unknown field", "number for text", "missing board"])
def test_a_malformed_company_is_refused(client: TestClient, body) -> None:
    assert_error(client.post("/api/companies", json=body), 422, "invalid_request")
    assert client.get("/api/companies").json() == []


# --- Previewing a board --------------------------------------------------------------------

def test_a_preview_counts_open_roles_and_saves_nothing(client: TestClient, fetcher) -> None:
    fetcher.answers[FEED] = feed(4012001, 4012002, 4012003)
    response = client.post("/api/companies/preview", json={"board_kind": "greenhouse",
                                                           "board": "riverlark"})
    assert response.json() == {"board_kind": "greenhouse", "board_token": "riverlark",
                               "open_postings": 3}
    assert client.get("/api/companies").json() == []


@pytest.mark.parametrize("kind, board, words", [
    ("greenhouse", "river lark", "board token"),
    ("lever", "lantern", "not supported yet"),
], ids=["bad token", "not supported"])
def test_a_preview_that_cannot_be_made_is_refused_before_any_request(
    client: TestClient, fetcher, kind, board, words
) -> None:
    response = client.post("/api/companies/preview", json={"board_kind": kind, "board": board})
    assert words in assert_error(response, 422, "invalid_data")["message"]
    assert fetcher.urls == []


def test_a_preview_of_an_unknown_board_is_a_source_error(client: TestClient, fetcher) -> None:
    fetcher.answers[FEED] = Response(FEED, 404, NOT_FOUND_BODY)
    response = client.post("/api/companies/preview", json={"board_kind": "greenhouse",
                                                           "board": "riverlark"})
    assert "Check the token" in assert_error(response, 502, "source_error")["message"]


# --- Checking a company ------------------------------------------------------------------

def test_check_now_returns_what_the_check_found(client: TestClient, fetcher) -> None:
    company_id = client.post("/api/companies", json=NEW_COMPANY).json()["id"]
    fetcher.answers[FEED] = feed(4012001, 4012002)
    response = client.post(f"/api/companies/{company_id}/check")
    assert response.json() == {"new": 2, "still_listed": 0, "returned": 0, "removed": 0,
                               "held_back": False}


def test_a_failed_check_is_a_source_error_and_is_recorded(client: TestClient, fetcher) -> None:
    company_id = client.post("/api/companies", json=NEW_COMPANY).json()["id"]
    fetcher.answers[FEED] = FetchError("The request to boards-api.greenhouse.io timed out.")
    body = assert_error(client.post(f"/api/companies/{company_id}/check"), 502, "source_error")
    assert client.get("/api/companies").json()[0]["last_check_error"] == body["message"]


def test_a_source_error_never_repeats_what_the_server_sent(client: TestClient, fetcher) -> None:
    company_id = client.post("/api/companies", json=NEW_COMPANY).json()["id"]
    fetcher.answers[FEED] = Response(FEED, 200, b"<html>MARKER-7Q</html>")
    response = client.post(f"/api/companies/{company_id}/check")
    assert_error(response, 502, "source_error")
    assert "MARKER-7Q" not in response.text


def test_checking_an_unknown_company_is_not_found(client: TestClient, fetcher) -> None:
    assert_error(client.post("/api/companies/99/check"), 404, "not_found")
    assert fetcher.urls == []


# --- Postings ----------------------------------------------------------------------------

def test_a_companys_postings_are_listed(client: TestClient, fetcher) -> None:
    company_id = checked_company(client, fetcher, 4012001, 4012002)
    postings = client.get(f"/api/companies/{company_id}/postings").json()
    assert [set(p) for p in postings] == [POSTING_KEYS, POSTING_KEYS]
    assert all(p["is_new"] for p in postings)


def test_postings_of_an_unknown_company_are_not_found(client: TestClient) -> None:
    assert_error(client.get("/api/companies/99/postings"), 404, "not_found")


def test_add_to_board_returns_the_found_job(client: TestClient, fetcher) -> None:
    company_id = checked_company(client, fetcher, 4012001)
    posting_id = client.get(f"/api/companies/{company_id}/postings").json()[0]["id"]
    fetcher.answers[POSTING] = posting_answer(4012001)
    job = client.post(f"/api/postings/{posting_id}/add").json()
    assert (job["status"], job["source"], job["description"]) == (
        "found", "Company watch", "Book first meetings.")
    assert [j["id"] for j in client.get("/api/jobs").json()] == [job["id"]]


def test_a_posting_no_longer_listed_is_a_conflict(client: TestClient, fetcher) -> None:
    company_id = checked_company(client, fetcher, 4012001)
    posting_id = client.get(f"/api/companies/{company_id}/postings").json()[0]["id"]
    fetcher.answers[POSTING] = Response(POSTING, 404, NOT_FOUND_BODY)
    assert_error(client.post(f"/api/postings/{posting_id}/add"), 409, "no_longer_listed")
    assert client.get("/api/jobs").json() == []


def test_add_when_the_description_cannot_be_fetched(client: TestClient, fetcher) -> None:
    company_id = checked_company(client, fetcher, 4012001)
    posting_id = client.get(f"/api/companies/{company_id}/postings").json()[0]["id"]
    fetcher.answers[POSTING] = FetchError("The request to boards-api.greenhouse.io timed out.")
    assert_error(client.post(f"/api/postings/{posting_id}/add"), 502, "source_error")
    assert client.get("/api/jobs").json() == []


def test_adding_an_unknown_posting_is_not_found(client: TestClient, fetcher) -> None:
    assert_error(client.post("/api/postings/99/add"), 404, "not_found")
    assert fetcher.urls == []
