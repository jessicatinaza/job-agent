"""Tests for the Greenhouse reader (job_agent.finding.greenhouse).

The reader turns Greenhouse Job Board API responses into the app's own records. It never
touches the network: the fetcher (a later commit) hands it a status code and the body.
Fixtures are fictional but shaped like the real responses seen in the trial fetches on
2026-12-19: list entries with company-domain links and extra fields (first_published,
company_name, data_compliance and others), and the exact 404 body for an unknown token.
"""

import html
import json

import pytest

from job_agent.finding.greenhouse import (
    DESCRIPTION_LIMIT,
    BoardNotFoundError,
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
from job_agent.tracker.models import SeenPosting

NOT_FOUND_BODY = b'{"status":404,"error":"Job not found"}'  # the real 404 body, byte for byte
GOOD_TOKENS = ["river-lark", "river_lark", "riverlark2", "r" * 100]
BAD_TOKENS = [
    "", " ", " riverlark", "river lark", "riverlark/jobs", "../riverlark",
    "riverlark?content=true", "riverlark#top", "-riverlark", "rïverlark", "r" * 101, None, 7,
]


def job(job_id=4012001, title="Sales Development Representative", **overrides):
    """One list entry with every field the real list response carried (fictional values)."""
    entry = {
        "absolute_url": f"https://careers.example.com/jobs/search?gh_jid={job_id}",
        "data_compliance": [{"type": "gdpr", "requires_consent": False,
                             "requires_processing_consent": False,
                             "requires_retention_consent": False, "retention_period": None}],
        "education": "education_optional",
        "internal_job_id": 3100001,
        "location": {"name": "Remote (US)"},
        "metadata": None,
        "id": job_id,
        "updated_at": "2026-12-15T17:31:45-05:00",
        "requisition_id": "See Opening ID",
        "title": title,
        "company_name": "Riverlark Software",
        "first_published": "2026-09-18T13:27:51-04:00",
        "language": "en",
        "application_deadline": None,
    }
    entry.update(overrides)
    return entry


def without(entry, key):
    return {k: v for k, v in entry.items() if k != key}


def feed(*jobs, total=None):
    """A list response body as bytes; meta.total defaults to the number of jobs."""
    count = len(jobs) if total is None else total
    return json.dumps({"jobs": list(jobs), "meta": {"total": count}}).encode()


# --- Addresses -------------------------------------------------------------------

def test_feed_url_is_the_job_board_api_list_endpoint():
    assert feed_url("riverlark") == "https://boards-api.greenhouse.io/v1/boards/riverlark/jobs"


def test_feed_url_keeps_the_token_as_typed():
    # Whether tokens are case-sensitive isn't documented, so the reader never changes case.
    assert feed_url("RiverLark") == "https://boards-api.greenhouse.io/v1/boards/RiverLark/jobs"


@pytest.mark.parametrize("token", GOOD_TOKENS)
def test_feed_url_allows_letters_digits_hyphens_and_underscores(token):
    assert feed_url(token).endswith(f"/boards/{token}/jobs")


@pytest.mark.parametrize("token", BAD_TOKENS)
def test_feed_url_refuses_a_token_that_isnt_a_plain_slug(token):
    with pytest.raises(InvalidBoardAddressError):
        feed_url(token)


@pytest.mark.parametrize("token", GOOD_TOKENS)
def test_check_token_gives_back_a_good_token_as_typed(token):
    assert check_token(token) == token


@pytest.mark.parametrize("token", BAD_TOKENS)
def test_check_token_refuses_a_token_that_isnt_a_plain_slug(token):
    with pytest.raises(InvalidBoardAddressError):
        check_token(token)


def test_posting_url_is_the_single_job_endpoint():
    assert (posting_url("riverlark", "4012001")
            == "https://boards-api.greenhouse.io/v1/boards/riverlark/jobs/4012001")


@pytest.mark.parametrize("external_id", ["", "abc", "40-12", "4012001/x", " 4012001", None, 4012001])
def test_posting_url_refuses_an_id_that_isnt_digits_as_text(external_id):
    with pytest.raises(InvalidBoardAddressError):
        posting_url("riverlark", external_id)


def test_posting_url_refuses_a_bad_token():
    with pytest.raises(InvalidBoardAddressError):
        posting_url("river lark", "4012001")


# --- Reading a feed ----------------------------------------------------------------

def test_reads_each_posting_in_feed_order():
    body = feed(
        job(4012001, "Sales Development Representative"),
        job(4012002, "GTM Engineer", location={"name": "New York, NY"}),
        job(4012003, "Implementation Manager"),
    )
    assert read_feed("riverlark", 200, body) == [
        SeenPosting("4012001", "Sales Development Representative", "Remote (US)",
                    "https://careers.example.com/jobs/search?gh_jid=4012001"),
        SeenPosting("4012002", "GTM Engineer", "New York, NY",
                    "https://careers.example.com/jobs/search?gh_jid=4012002"),
        SeenPosting("4012003", "Implementation Manager", "Remote (US)",
                    "https://careers.example.com/jobs/search?gh_jid=4012003"),
    ]


@pytest.mark.parametrize("link", [
    "https://careers.example.com/jobs/search?gh_jid=4012001",   # a company's own domain
    "https://job-boards.greenhouse.io/riverlark/jobs/4012001",  # Greenhouse's hosted board
])
def test_links_are_kept_as_the_feed_gives_them(link):
    [posting] = read_feed("riverlark", 200, feed(job(absolute_url=link)))
    assert posting.url == link


def test_a_posting_with_only_an_id_and_a_title():
    [posting] = read_feed("riverlark", 200, feed({"id": 4012001, "title": "SDR"}))
    assert posting == SeenPosting("4012001", "SDR", None, None)


def test_unknown_fields_are_ignored():
    [posting] = read_feed("riverlark", 200, feed(job(brand_new_field={"nested": [1, 2]})))
    assert posting.external_id == "4012001"


@pytest.mark.parametrize("location, expected", [
    ({"name": "  Remote (US)  "}, "Remote (US)"),
    ({"name": ""}, None),
    ({"name": "   "}, None),
    ({"name": None}, None),
    ({"name": 5}, None),
    ({}, None),
    (None, None),
    ("Remote (US)", None),   # not the documented shape
    (["Remote"], None),
])
def test_location_is_the_trimmed_name_or_nothing(location, expected):
    [posting] = read_feed("riverlark", 200, feed(job(location=location)))
    assert posting.location == expected


@pytest.mark.parametrize("key", ["location", "absolute_url"])
def test_a_missing_location_or_link_is_nothing(key):
    [posting] = read_feed("riverlark", 200, feed(without(job(), key)))
    assert getattr(posting, "location" if key == "location" else "url") is None


@pytest.mark.parametrize("link, expected", [
    ("  https://careers.example.com/jobs/1  ", "https://careers.example.com/jobs/1"),
    ("", None),
    (None, None),
    ("careers.example.com/jobs/1", None),
    ("ftp://careers.example.com/jobs/1", None),
    ("javascript:alert(1)", None),
    ("https://", None),
    (7, None),
])
def test_link_is_kept_only_when_it_is_a_web_address(link, expected):
    # One odd link doesn't fail the check: the posting is kept without it.
    [posting] = read_feed("riverlark", 200, feed(job(absolute_url=link)))
    assert posting.url == expected


def test_title_is_trimmed():
    [posting] = read_feed("riverlark", 200, feed(job(title="  GTM Engineer  ")))
    assert posting.title == "GTM Engineer"


@pytest.mark.parametrize("job_id", [4012001, "4012001"])
def test_the_id_is_read_as_text(job_id):
    [posting] = read_feed("riverlark", 200, feed(job(job_id)))
    assert posting.external_id == "4012001"


def test_an_empty_board_is_an_empty_list():
    # A success, not an error: the outage guard in record_check decides what it means.
    assert read_feed("riverlark", 200, feed()) == []


@pytest.mark.parametrize("body", [
    json.dumps({"jobs": [job()]}).encode(),                          # no meta at all
    json.dumps({"jobs": [job()], "meta": {"total": "1"}}).encode(),
    json.dumps({"jobs": [job()], "meta": {"total": None}}).encode(),
    json.dumps({"jobs": [job(4012001), job(4012002)], "meta": {"total": True}}).encode(),  # True == 1
], ids=["no meta", "text total", "null total", "boolean total"])
def test_total_is_checked_only_when_it_is_a_whole_number(body):
    assert len(read_feed("riverlark", 200, body)) == len(json.loads(body)["jobs"])


# --- Failed checks -------------------------------------------------------------------

def test_unknown_board_token_is_board_not_found():
    with pytest.raises(BoardNotFoundError) as caught:
        read_feed("riverlark", 404, NOT_FOUND_BODY)
    message = str(caught.value)
    assert "riverlark" in message and "Check the token" in message
    assert "Job not found" not in message   # Greenhouse's own wording is misleading here
    assert isinstance(caught.value, FeedError)


def test_404_without_json_is_still_board_not_found():
    with pytest.raises(BoardNotFoundError):
        read_feed("riverlark", 404, b"<html>Not Found</html>")


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_busy_or_down_says_try_again_later(status):
    with pytest.raises(FeedError) as caught:
        read_feed("riverlark", status, b"")
    assert not isinstance(caught.value, BoardNotFoundError)
    assert f"HTTP {status}" in str(caught.value) and "try again later" in str(caught.value)


@pytest.mark.parametrize("status", [204, 301, 400, 401, 403, 410])
def test_other_statuses_are_failed_checks(status):
    with pytest.raises(FeedError) as caught:
        read_feed("riverlark", status, NOT_FOUND_BODY)
    assert not isinstance(caught.value, BoardNotFoundError)
    assert f"HTTP {status}" in str(caught.value)


@pytest.mark.parametrize("body", [
    b"", b"not json", b"\xff\xfe\x00", b"[]", b'"jobs"', b'{"jobs": null}', b'{"jobs": {}}',
    b'{"meta": {"total": 0}}', b"<html><body>Down for maintenance</body></html>",
])
def test_an_unreadable_body_is_a_failed_check_not_an_empty_board(body):
    with pytest.raises(FeedError) as caught:
        read_feed("riverlark", 200, body)
    assert "couldn't read" in str(caught.value)


def test_a_total_that_disagrees_with_the_list_is_a_failed_check():
    # The whole board came in one response in the trial (741 of 741). If the counts ever
    # differ, the feed may have started paging: missing postings must not look removed.
    with pytest.raises(FeedError) as caught:
        read_feed("riverlark", 200, feed(job(4012001), job(4012002), total=3))
    assert "2" in str(caught.value) and "3" in str(caught.value)


@pytest.mark.parametrize("entry", [
    "x", None, [],
    without(job(), "id"), job(None), job("abc"), job(""), job(-1), job(True), job(1.5),
    without(job(), "title"), job(title=None), job(title=""), job(title="   "), job(title=7),
], ids=[
    "text entry", "null entry", "list entry",
    "no id", "null id", "letters id", "blank id", "negative id", "boolean id", "decimal id",
    "no title", "null title", "empty title", "blank title", "number title",
])
def test_an_unreadable_entry_fails_the_whole_check(entry):
    # A valid posting comes first: nothing is returned for part of a feed.
    with pytest.raises(FeedError):
        read_feed("riverlark", 200, feed(job(4012100), entry))


@pytest.mark.parametrize("first, second", [(4012001, 4012001), (4012001, "4012001")])
def test_the_same_id_twice_fails_the_whole_check(first, second):
    with pytest.raises(FeedError):
        read_feed("riverlark", 200, feed(job(first), job(second, "Another role")))


@pytest.mark.parametrize("status, body", [
    (200, b"<html>MARKER-7Q</html>"),
    (503, b"MARKER-7Q upstream error"),
    (200, feed(job(title=7, company_name="MARKER-7Q"))),
], ids=["not json", "server error", "bad entry"])
def test_messages_never_repeat_what_greenhouse_sent(status, body):
    with pytest.raises(FeedError) as caught:
        read_feed("riverlark", status, body)
    assert "MARKER-7Q" not in str(caught.value)


# --- Reading one posting's description --------------------------------------------------

MISSING = object()
RAW = ("<p>Riverlark is hiring an <strong>SDR</strong>.</p>"
       "<ul><li>Book first meetings</li><li>Research &amp; outreach</li></ul>")
RAW_AS_TEXT = "Riverlark is hiring an SDR.\n\n- Book first meetings\n- Research & outreach"


def posting(content=MISSING):
    """A single-job body: a list entry plus the fields the docs' example adds."""
    entry = job(4012001)
    entry["departments"] = [{"id": 11, "name": "Sales", "parent_id": None, "child_ids": []}]
    entry["offices"] = [{"id": 21, "name": "Remote", "location": "Remote (US)",
                         "parent_id": None, "child_ids": []}]
    if content is not MISSING:
        entry["content"] = content
    return json.dumps(entry).encode()


@pytest.mark.parametrize("content", [
    RAW,
    html.escape(RAW, quote=False),                               # escaped once
    html.escape(html.escape(RAW, quote=False), quote=False),     # escaped twice, as in the docs
], ids=["raw html", "escaped once", "escaped twice"])
def test_description_reads_raw_and_escaped_html_the_same(content):
    assert read_posting(200, posting(content)) == RAW_AS_TEXT


@pytest.mark.parametrize("content, expected", [
    ("<p>Line one<br>Line   two</p>\n\n\n<p>  Para  two </p>", "Line one\nLine two\n\nPara two"),
    ("<h2>About us</h2><p>We build tools.</p>", "About us\n\nWe build tools."),
    ("<p>Remote&nbsp;(US)</p>", "Remote (US)"),
    ("<p>Hi</p><script>alert(1)</script><style>p { color: red }</style>", "Hi"),
], ids=["breaks and spaces", "headings", "non-breaking space", "script and style"])
def test_description_becomes_plain_text(content, expected):
    assert read_posting(200, posting(content)) == expected


def test_description_is_capped():
    text = read_posting(200, posting("<p>" + "a" * (DESCRIPTION_LIMIT + 500) + "</p>"))
    assert text == "a" * DESCRIPTION_LIMIT


@pytest.mark.parametrize("content", [MISSING, None, "", "   ", "<p></p>", 7],
                         ids=["missing", "null", "empty", "blank", "empty paragraph", "number"])
def test_no_description_is_nothing(content):
    assert read_posting(200, posting(content)) is None


def test_a_removed_posting_is_posting_gone():
    with pytest.raises(PostingGoneError) as caught:
        read_posting(404, NOT_FOUND_BODY)
    assert isinstance(caught.value, FeedError)


@pytest.mark.parametrize("status, body", [(503, b""), (200, b"not json"), (200, b"[]")],
                         ids=["server error", "not json", "not an object"])
def test_other_posting_failures_are_feed_errors(status, body):
    with pytest.raises(FeedError) as caught:
        read_posting(status, body)
    assert not isinstance(caught.value, PostingGoneError)


# --- Finding the board token in a link ------------------------------------------------

@pytest.mark.parametrize("link", [
    "https://boards.greenhouse.io/riverlark",
    "https://boards.greenhouse.io/riverlark/",
    "https://boards.greenhouse.io/riverlark/jobs/4012001",
    "http://boards.greenhouse.io/riverlark",
    "https://job-boards.greenhouse.io/riverlark/jobs/4012001?gh_src=abc",
    "https://Boards.Greenhouse.IO/riverlark",
    "https://boards.greenhouse.io/embed/job_board?for=riverlark",
    "https://boards.greenhouse.io/embed/job_app?for=riverlark&token=4012001",
])
def test_board_token_from_link_finds_the_token(link):
    assert board_token_from_link(link) == "riverlark"


@pytest.mark.parametrize("link", [
    "https://careers.example.com/jobs/search?gh_jid=4012001",  # a company's own domain
    "https://boards.greenhouse.io/",
    "https://boards.greenhouse.io/embed/job_board",            # embed link without for=
    "https://boards.greenhouse.io/embed/job_board?for=river%20lark",
    "https://boards.greenhouse.io/river%20lark",
    "https://careers.example.com/boards.greenhouse.io/riverlark",
    "https://boards.greenhouse.io.example.com/riverlark",
    "https://user@boards.greenhouse.io/riverlark",
    "https://boards.greenhouse.io:8443/riverlark",
    "ftp://boards.greenhouse.io/riverlark",
    "boards.greenhouse.io/riverlark",
    "",
    None,
])
def test_board_token_from_link_gives_nothing_otherwise(link):
    assert board_token_from_link(link) is None
