"""Tests for the guarded fetcher (job_agent.finding.fetch).

The fetcher is the only code that makes outside requests. These tests give it a fake DNS,
a fake transport and a fake clock, so nothing here reaches the internet. The last section
checks the real transport against a small server on 127.0.0.1 (this machine only).
"""

import socket
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import pytest

from job_agent.finding.fetch import (
    MAX_BYTES,
    MAX_REDIRECTS,
    MIN_INTERVAL,
    ROBOTS_TTL,
    TIMEOUT,
    USER_AGENT,
    AddressRefusedError,
    Fetcher,
    FetchError,
    Request,
    Response,
    RobotsRefusedError,
    TransportResponse,
    http_transport,
    resolve_host,
)

PUBLIC = "93.184.215.14"     # public addresses (IANA's example.com range): the fake DNS
PUBLIC_2 = "93.184.215.15"   # hands them out, and nothing ever connects to them
GREENHOUSE_ROBOTS = (        # boards-api.greenhouse.io/robots.txt as fetched on 2026-12-19
    b"# See http://www.robotstxt.org/robotstxt.html for documentation on how to use the "
    b"robots.txt file\n\nUser-agent: *\nDisallow: /embed/\n"
)


def response(status=200, body=b"{}", **headers):
    """A transport response. Header names use underscores here (retry_after) and are sent
    on as lowercase names with hyphens (retry-after), the way the transport gives them."""
    return TransportResponse(status, {k.replace("_", "-"): v for k, v in headers.items()}, body)


class FakeNet:
    """A fake DNS, transport and clock. Routed answers come in order and the last one
    repeats; /robots.txt answers 404 (no rules) unless a route is set for it."""

    def __init__(self):
        self.dns = {
            "boards-api.greenhouse.io": [PUBLIC],
            "careers.example.com": [PUBLIC],
            "jobs.example.org": [PUBLIC_2],
            "notindeed.example.com": [PUBLIC_2],
        }
        self.routes = {}
        self.requests = []
        self.now = 1000.0
        self.sleeps = []

    def route(self, url, *answers):
        parts = urlsplit(url)
        target = parts.path + (f"?{parts.query}" if parts.query else "")
        self.routes[(parts.hostname, target)] = list(answers)

    def resolve(self, host):
        if host not in self.dns:
            raise OSError("[Errno 8] nodename nor servname provided, or not known")
        return list(self.dns[host])

    def transport(self, request):
        self.requests.append(request)
        answers = self.routes.get((request.host, request.target))
        if answers is None:
            if request.target == "/robots.txt":
                return response(404, b"")
            raise AssertionError(f"unexpected request: {request.host}{request.target}")
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def fetcher(self):
        return Fetcher(resolve=self.resolve, transport=self.transport,
                       clock=self.clock, sleep=self.sleep)

    def targets(self, host=None):
        return [r.target for r in self.requests if host is None or r.host == host]


@pytest.fixture
def net():
    return FakeNet()


def test_limits_match_the_plan():
    # docs/FINDING.md: 10-second timeouts, a 2 MB cap, at least a second apart,
    # every redirect re-checked (at most 3), robots.txt cached for a day.
    assert (TIMEOUT, MAX_BYTES, MIN_INTERVAL, MAX_REDIRECTS, ROBOTS_TTL) == (
        10.0, 2_000_000, 1.0, 3, 86_400)


# --- The address guard -----------------------------------------------------------------

@pytest.mark.parametrize("url", [
    "ftp://careers.example.com/x",
    "file:///etc/passwd",
    "careers.example.com/x",
    "https://careers.example.com:8443/x",
    "http://careers.example.com:8080/x",
    "https://user:pw@careers.example.com/x",
    "https://93.184.215.14/x",                 # an address instead of a host name
    "https://[2606:2800:220:1::1]/x",
    "http://2130706433/x",                     # 127.0.0.1 written as one number
    "http://0x7f000001/x",                     # ... and in hex
    "http://127.1/x",                          # ... and shortened
    "http://1.2.3.4.5/x",                      # all numbers, but not an address either
    "https://www.linkedin.com/jobs/view/1",
    "https://linkedin.com/x",
    "https://uk.indeed.com/viewjob?jk=1",
    "https://www.glassdoor.co.uk/job-listing/x",
    "https://www.ziprecruiter.com/jobs/x",
    "",
    None,
    7,
    "https://careers.example.com@10.0.0.5/x",   # the "@" trick
    "https://WWW.LinkedIn.COM/x",
    "https://www.linkedin.com./x",              # trailing dot
    "https://indeed.example.com/x",             # the cost of matching whole parts of names
    "https://www.linked%69n.com/x",             # percent-encoding in the host
    "https://careers%2eexample.com/x",
    "https://careers。example。com/x",           # look-alike dots
    "https://bücher.example.com/x",             # non-ASCII host
    "https://careers..example.com/x",
    "https://" + "a" * 60 + (".a" * 100) + ".com/x",   # longer than 253 characters
    "http://0177.0.0.1/x",                      # octal
    "https://[fe80::1%25en0]/x",                # IPv6 with a zone
    "https://careers.example.com\\.evil.example/x",
    "http://careers.example.com:443/x",         # the port must match the scheme
    "https://careers.example.com:80/x",
])
def test_refuses_an_address_before_any_request(net, url):
    with pytest.raises(AddressRefusedError):
        net.fetcher().get(url)
    assert net.requests == []


@pytest.mark.parametrize("url", ["https://careers.example.com:443/x", "http://careers.example.com:80/x"])
def test_ports_80_and_443_may_be_written_out(net, url):
    net.route(url, response())
    assert net.fetcher().get(url).status == 200


def test_a_name_that_only_contains_a_blocked_site_is_allowed(net):
    net.route("https://notindeed.example.com/x", response())
    assert net.fetcher().get("https://notindeed.example.com/x").status == 200


def test_a_trailing_dot_is_the_same_host(net):
    net.route("https://careers.example.com/a", response())
    net.route("https://careers.example.com/b", response())
    fetcher = net.fetcher()
    fetcher.get("https://careers.example.com./a")
    fetcher.get("https://careers.example.com/b")
    assert net.targets() == ["/robots.txt", "/a", "/b"]
    assert {r.host for r in net.requests} == {"careers.example.com"}


def test_a_host_written_in_ascii_form_is_allowed(net):
    net.dns["xn--bcher-kva.example.com"] = [PUBLIC_2]
    net.route("https://xn--bcher-kva.example.com/x", response())
    assert net.fetcher().get("https://xn--bcher-kva.example.com/x").status == 200


@pytest.mark.parametrize("address", [
    "127.0.0.1", "10.0.0.5", "172.16.0.1", "192.168.1.1",
    "169.254.169.254",          # cloud metadata
    "100.64.0.1",               # carrier-grade NAT
    "0.0.0.0",
    "224.0.0.1",                # multicast: Python calls it "global", the guard doesn't
    "::1", "fe80::1", "fc00::1",
    "::ffff:127.0.0.1",         # loopback inside an IPv6 address
])
def test_refuses_a_host_that_resolves_to_a_non_public_address(net, address):
    net.dns["careers.example.com"] = [address]
    with pytest.raises(AddressRefusedError):
        net.fetcher().get("https://careers.example.com/x")
    assert net.requests == []


def test_refuses_a_host_when_any_of_its_addresses_is_not_public(net):
    net.dns["careers.example.com"] = [PUBLIC, "10.0.0.5"]
    with pytest.raises(AddressRefusedError):
        net.fetcher().get("https://careers.example.com/x")


def test_a_host_with_no_addresses_is_a_fetch_error(net):
    net.dns["careers.example.com"] = []
    with pytest.raises(FetchError):
        net.fetcher().get("https://careers.example.com/x")
    assert net.requests == []


def test_an_unknown_host_is_a_fetch_error_in_the_apps_words(net):
    with pytest.raises(FetchError) as caught:
        net.fetcher().get("https://nowhere.example.net/x")
    assert "nodename" not in str(caught.value)


def test_connects_to_the_address_that_was_checked(net):
    net.route("https://careers.example.com/x?y=1", response())
    net.fetcher().get("https://careers.example.com/x?y=1")
    request = net.requests[-1]
    assert (request.address, request.host, request.port, request.scheme, request.target) == (
        PUBLIC, "careers.example.com", 443, "https", "/x?y=1")


def test_each_request_resolves_and_checks_again(net):
    # A host that answers with a public address first and a private one later is refused
    # the second time (DNS rebinding).
    answers = iter([[PUBLIC], [PUBLIC], ["10.0.0.5"]])
    net.route("https://careers.example.com/a", response())
    net.route("https://careers.example.com/b", response())
    fetcher = Fetcher(resolve=lambda host: next(answers), transport=net.transport,
                      clock=net.clock, sleep=net.sleep)
    fetcher.get("https://careers.example.com/a")
    with pytest.raises(AddressRefusedError):
        fetcher.get("https://careers.example.com/b")
    assert net.targets() == ["/robots.txt", "/a"]


# --- What each request carries -------------------------------------------------------------

def test_sends_only_a_generic_user_agent_and_plain_accept_headers(net):
    net.route("https://careers.example.com/x", response())
    net.fetcher().get("https://careers.example.com/x")
    for request in net.requests:
        assert dict(request.headers) == {
            "User-Agent": USER_AGENT, "Accept": "*/*", "Accept-Encoding": "identity"}
    assert USER_AGENT.startswith("job-agent/") and USER_AGENT.endswith("(personal job tracker)")
    assert "@" not in USER_AGENT


def test_every_request_has_the_timeout_and_size_limit(net):
    net.route("https://careers.example.com/x", response())
    net.fetcher().get("https://careers.example.com/x")
    assert all(r.timeout == TIMEOUT and r.max_bytes == MAX_BYTES for r in net.requests)


def test_returns_the_status_body_and_final_address(net):
    net.route("https://careers.example.com/x", response(200, b'{"jobs": []}'))
    assert net.fetcher().get("https://careers.example.com/x") == Response(
        "https://careers.example.com/x", 200, b'{"jobs": []}')


def test_spaces_and_non_ascii_in_the_path_are_encoded(net):
    net.route("https://careers.example.com/caf%C3%A9%20jobs?q=a%20b", response())
    net.fetcher().get("https://careers.example.com/café jobs?q=a b")
    assert net.requests[-1].target == "/caf%C3%A9%20jobs?q=a%20b"


# --- robots.txt --------------------------------------------------------------------------

def test_robots_is_read_first_and_once_per_host(net):
    net.route("https://careers.example.com/a", response())
    net.route("https://careers.example.com/b", response())
    fetcher = net.fetcher()
    fetcher.get("https://careers.example.com/a")
    fetcher.get("https://careers.example.com/b")
    assert net.targets() == ["/robots.txt", "/a", "/b"]


def test_the_real_greenhouse_robots_file_refuses_only_embed_paths(net):
    net.route("https://boards-api.greenhouse.io/robots.txt", response(200, GREENHOUSE_ROBOTS))
    net.route("https://boards-api.greenhouse.io/v1/boards/riverlark/jobs", response())
    fetcher = net.fetcher()
    assert fetcher.get("https://boards-api.greenhouse.io/v1/boards/riverlark/jobs").status == 200
    with pytest.raises(RobotsRefusedError):
        fetcher.get("https://boards-api.greenhouse.io/embed/job_board?for=riverlark")


@pytest.mark.parametrize("robots, path, allowed", [
    (b"User-agent: job-agent\nDisallow: /\n", "/v1/x", False),
    (b"User-agent: *\nDisallow: /\n", "/v1/x", False),
    (b"User-agent: otherbot\nDisallow: /\n", "/v1/x", True),
    (b"User-agent: *\nDisallow: /private\n", "/private/x", False),
    (b"User-agent: *\nDisallow: /private\n", "/public/x", True),
    (b"User-agent: *\nAllow: /\n", "/v1/x", True),
    (b"", "/v1/x", True),
], ids=["names us", "everyone", "another bot", "disallowed path", "other path", "allow all", "empty"])
def test_robots_rules_are_followed(net, robots, path, allowed):
    url = f"https://careers.example.com{path}"
    net.route("https://careers.example.com/robots.txt", response(200, robots))
    net.route(url, response())
    if allowed:
        assert net.fetcher().get(url).status == 200
    else:
        with pytest.raises(RobotsRefusedError):
            net.fetcher().get(url)
        assert net.targets() == ["/robots.txt"]


@pytest.mark.parametrize("status, allowed", [(404, True), (410, True), (401, False), (403, False)])
def test_robots_status_decides_when_there_is_no_file(net, status, allowed):
    net.route("https://careers.example.com/robots.txt", response(status, b""))
    net.route("https://careers.example.com/x", response())
    if allowed:
        assert net.fetcher().get("https://careers.example.com/x").status == 200
    else:
        with pytest.raises(RobotsRefusedError):
            net.fetcher().get("https://careers.example.com/x")


@pytest.mark.parametrize("answer", [response(500, b""), response(503, b""), TimeoutError("timed out")],
                         ids=["500", "503", "timeout"])
def test_unreadable_robots_stops_the_fetch_and_is_not_remembered(net, answer):
    net.route("https://careers.example.com/robots.txt", answer, response(404, b""))
    net.route("https://careers.example.com/x", response())
    fetcher = net.fetcher()
    with pytest.raises(FetchError) as caught:
        fetcher.get("https://careers.example.com/x")
    assert not isinstance(caught.value, RobotsRefusedError)
    assert fetcher.get("https://careers.example.com/x").status == 200
    assert net.targets() == ["/robots.txt", "/robots.txt", "/x"]


def test_robots_is_remembered_for_a_day(net):
    net.route("https://careers.example.com/robots.txt", response(200, b"User-agent: *\nDisallow:\n"))
    net.route("https://careers.example.com/x", response())
    fetcher = net.fetcher()
    fetcher.get("https://careers.example.com/x")
    net.now += ROBOTS_TTL - 10
    fetcher.get("https://careers.example.com/x")
    assert net.targets().count("/robots.txt") == 1
    net.now += 20
    fetcher.get("https://careers.example.com/x")
    assert net.targets().count("/robots.txt") == 2


def test_each_host_has_its_own_robots(net):
    net.route("https://careers.example.com/robots.txt", response(200, b"User-agent: *\nDisallow: /\n"))
    net.route("https://jobs.example.org/x", response())
    fetcher = net.fetcher()
    with pytest.raises(RobotsRefusedError):
        fetcher.get("https://careers.example.com/x")
    assert fetcher.get("https://jobs.example.org/x").status == 200


def test_a_robots_redirect_is_followed(net):
    net.route("https://careers.example.com/robots.txt",
              response(301, b"", location="https://jobs.example.org/careers-robots.txt"))
    net.route("https://jobs.example.org/careers-robots.txt",
              response(200, b"User-agent: *\nDisallow: /\n"))
    with pytest.raises(RobotsRefusedError):
        net.fetcher().get("https://careers.example.com/x")


@pytest.mark.parametrize("location", [
    "https://internal.example.com/robots.txt",      # resolves to a private address below
    "https://www.linkedin.com/robots.txt",
    "http://careers.example.com/robots.txt",        # https to http
], ids=["private", "blocked site", "downgrade"])
def test_a_robots_redirect_is_checked_like_any_other(net, location):
    net.dns["internal.example.com"] = ["10.0.0.5"]
    net.route("https://careers.example.com/robots.txt", response(301, b"", location=location))
    with pytest.raises(AddressRefusedError):
        net.fetcher().get("https://careers.example.com/x")
    assert net.targets() == ["/robots.txt"]         # nothing sent anywhere else


def test_too_many_robots_redirects_is_a_fetch_error(net):
    for here, there in [("robots.txt", "r1"), ("r1", "r2"), ("r2", "r3"), ("r3", "r4")]:
        net.route(f"https://careers.example.com/{here}", response(302, b"", location=f"/{there}"))
    with pytest.raises(FetchError):
        net.fetcher().get("https://careers.example.com/x")
    assert "/x" not in net.targets()


# --- Pacing -------------------------------------------------------------------------------

def test_requests_to_one_host_are_at_least_a_second_apart(net):
    net.route("https://careers.example.com/x", response())
    fetcher = net.fetcher()
    fetcher.get("https://careers.example.com/x")      # robots.txt, then a wait, then /x
    fetcher.get("https://careers.example.com/x")
    assert net.sleeps == [MIN_INTERVAL, MIN_INTERVAL]


def test_no_wait_once_a_second_has_passed(net):
    net.route("https://careers.example.com/x", response())
    fetcher = net.fetcher()
    fetcher.get("https://careers.example.com/x")
    net.now += 5
    fetcher.get("https://careers.example.com/x")
    assert net.sleeps == [MIN_INTERVAL]


def test_another_host_does_not_wait(net):
    net.route("https://careers.example.com/x", response())
    net.route("https://jobs.example.org/robots.txt", response(404, b""))
    net.route("https://jobs.example.org/x", response())
    fetcher = net.fetcher()
    fetcher.get("https://careers.example.com/x")
    fetcher.get("https://jobs.example.org/x")        # its robots.txt goes straight out
    assert net.sleeps == [MIN_INTERVAL, MIN_INTERVAL]   # one wait per host, before its page


def test_only_one_request_is_in_flight_at_a_time(net):
    net.route("https://careers.example.com/slow", response())
    net.route("https://jobs.example.org/other", response())
    entered, release, seen = threading.Event(), threading.Event(), []

    def transport(request):
        seen.append(request.target)
        if request.target == "/slow":
            entered.set()
            release.wait(5)
        return net.transport(request)

    fetcher = Fetcher(resolve=net.resolve, transport=transport, clock=net.clock, sleep=net.sleep)
    first = threading.Thread(target=fetcher.get, args=("https://careers.example.com/slow",))
    first.start()
    assert entered.wait(5)
    second = threading.Thread(target=fetcher.get, args=("https://jobs.example.org/other",))
    second.start()
    time.sleep(0.2)
    assert seen == ["/robots.txt", "/slow"]     # the second request is still waiting
    release.set()
    first.join(5)
    second.join(5)
    assert seen[-1] == "/other"


# --- Redirects ------------------------------------------------------------------------------

@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_follows_a_redirect(net, status):
    net.route("https://careers.example.com/old", response(status, b"", location="/new"))
    net.route("https://careers.example.com/new", response(200, b"done"))
    assert net.fetcher().get("https://careers.example.com/old") == Response(
        "https://careers.example.com/new", 200, b"done")


def test_a_redirect_to_another_host_reads_that_hosts_robots(net):
    net.route("https://careers.example.com/old", response(302, b"", location="https://jobs.example.org/x"))
    net.route("https://jobs.example.org/x", response())
    assert net.fetcher().get("https://careers.example.com/old").url == "https://jobs.example.org/x"
    assert net.targets("jobs.example.org") == ["/robots.txt", "/x"]


@pytest.mark.parametrize("location", [
    "https://internal.example.com/x",          # resolves to a private address below
    "https://www.linkedin.com/jobs/view/1",
    "https://93.184.215.14/x",
    "http://careers.example.com/new",          # https to http
    "https://careers.example.com:8443/x",
    "//internal.example.com/x",
    "ftp://careers.example.com/x",
    "javascript:alert(1)",
], ids=["private", "blocked site", "address", "downgrade", "port",
        "scheme-relative", "ftp", "javascript"])
def test_a_redirect_is_checked_like_the_first_address(net, location):
    net.dns["internal.example.com"] = ["10.0.0.5"]
    net.route("https://careers.example.com/old", response(302, b"", location=location))
    with pytest.raises(AddressRefusedError):
        net.fetcher().get("https://careers.example.com/old")


def test_a_redirect_into_a_disallowed_path_is_refused(net):
    net.route("https://careers.example.com/robots.txt", response(200, b"User-agent: *\nDisallow: /private\n"))
    net.route("https://careers.example.com/old", response(301, b"", location="/private/x"))
    with pytest.raises(RobotsRefusedError):
        net.fetcher().get("https://careers.example.com/old")


def chain(net):
    for here, there in [("r1", "r2"), ("r2", "r3"), ("r3", "r4"), ("r4", "done")]:
        net.route(f"https://careers.example.com/{here}", response(302, b"", location=f"/{there}"))
    net.route("https://careers.example.com/done", response())


def test_three_redirects_are_followed(net):
    chain(net)
    assert net.fetcher().get("https://careers.example.com/r2").url == "https://careers.example.com/done"


def test_a_fourth_redirect_is_a_fetch_error(net):
    chain(net)
    with pytest.raises(FetchError) as caught:
        net.fetcher().get("https://careers.example.com/r1")
    assert "redirect" in str(caught.value)
    assert "/done" not in net.targets()


def test_a_redirect_without_a_location_is_returned_as_it_is(net):
    net.route("https://careers.example.com/old", response(302, b""))
    assert net.fetcher().get("https://careers.example.com/old").status == 302


# --- Retries ---------------------------------------------------------------------------------

def test_429_waits_as_long_as_retry_after_says(net):
    net.route("https://careers.example.com/x", response(429, b"", retry_after="3"), response())
    assert net.fetcher().get("https://careers.example.com/x").status == 200
    assert net.sleeps == [MIN_INTERVAL, 3.0]


def test_503_without_retry_after_backs_off(net):
    net.route("https://careers.example.com/x", response(503, b""), response(503, b""), response())
    assert net.fetcher().get("https://careers.example.com/x").status == 200
    assert net.sleeps == [MIN_INTERVAL, 2.0, 4.0]


def test_gives_up_after_three_attempts_and_returns_the_last_answer(net):
    net.route("https://careers.example.com/x", response(503, b""))
    assert net.fetcher().get("https://careers.example.com/x").status == 503
    assert net.targets().count("/x") == 3
    assert net.sleeps == [MIN_INTERVAL, 2.0, 4.0]


def test_a_retry_after_over_a_minute_is_not_waited_for(net):
    net.route("https://careers.example.com/x", response(429, b"", retry_after="120"))
    assert net.fetcher().get("https://careers.example.com/x").status == 429
    assert net.targets().count("/x") == 1
    assert net.sleeps == [MIN_INTERVAL]


@pytest.mark.parametrize("value", ["Wed, 21 Oct 2026 07:28:00 GMT", "soon", "-5"])
def test_an_unusable_retry_after_backs_off_instead(net, value):
    net.route("https://careers.example.com/x", response(429, b"", retry_after=value), response())
    net.fetcher().get("https://careers.example.com/x")
    assert net.sleeps == [MIN_INTERVAL, 2.0]


@pytest.mark.parametrize("status", [500, 502, 504, 404])
def test_other_statuses_are_not_retried(net, status):
    net.route("https://careers.example.com/x", response(status, b""))
    assert net.fetcher().get("https://careers.example.com/x").status == status
    assert net.targets().count("/x") == 1


# --- Size and failures ------------------------------------------------------------------------

@pytest.mark.parametrize("size, ok", [(MAX_BYTES, True), (MAX_BYTES + 1, False)])
def test_a_body_over_the_size_limit_is_a_fetch_error(net, size, ok):
    net.route("https://careers.example.com/x", response(200, b"a" * size))
    if ok:
        assert len(net.fetcher().get("https://careers.example.com/x").body) == MAX_BYTES
    else:
        with pytest.raises(FetchError) as caught:
            net.fetcher().get("https://careers.example.com/x")
        assert "larger than" in str(caught.value)


def test_a_timeout_is_a_fetch_error_in_the_apps_words(net):
    net.route("https://careers.example.com/x", TimeoutError("timed out after 10s, detail-7Q"))
    with pytest.raises(FetchError) as caught:
        net.fetcher().get("https://careers.example.com/x")
    assert "timed out" in str(caught.value) and "detail-7Q" not in str(caught.value)


@pytest.mark.parametrize("error", [
    ConnectionRefusedError("detail-7Q"), ssl.SSLError("detail-7Q"), OSError("detail-7Q"),
], ids=["refused", "tls", "other"])
def test_a_connection_failure_is_a_fetch_error_in_the_apps_words(net, error):
    net.route("https://careers.example.com/x", error)
    with pytest.raises(FetchError) as caught:
        net.fetcher().get("https://careers.example.com/x")
    assert "detail-7Q" not in str(caught.value)


# --- The real resolver and transport, on this machine only -------------------------------------

def test_the_real_resolver_and_guard_refuse_localhost():
    def transport(request):
        raise AssertionError("no request should be made")
    assert {"127.0.0.1", "::1"} & set(resolve_host("localhost"))
    with pytest.raises(AddressRefusedError):
        Fetcher(transport=transport, resolve=resolve_host).get("http://localhost/x")


class _Handler(BaseHTTPRequestHandler):
    seen: list = []

    def do_GET(self):
        _Handler.seen.append((self.path, self.headers.get("Host")))
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.end_headers()
            return
        body = b"x" * 100 if self.path == "/big" else b'{"jobs": []}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def local_port():
    _Handler.seen = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


def local_request(port, target, *, max_bytes=MAX_BYTES, timeout=5.0):
    return Request(address="127.0.0.1", host="careers.example.com", port=port, scheme="http",
                   target=target, headers={"User-Agent": USER_AGENT, "Accept": "*/*",
                                           "Accept-Encoding": "identity"},
                   timeout=timeout, max_bytes=max_bytes)


def test_real_transport_connects_to_the_address_and_names_the_host(local_port):
    answer = http_transport(local_request(local_port, "/jobs?x=1"))
    assert (answer.status, answer.body) == (200, b'{"jobs": []}')
    assert answer.headers["content-type"] == "application/json"
    assert _Handler.seen == [("/jobs?x=1", f"careers.example.com:{local_port}")]


def test_real_transport_does_not_follow_redirects(local_port):
    answer = http_transport(local_request(local_port, "/redirect"))
    assert (answer.status, answer.headers["location"]) == (302, "/elsewhere")
    assert [path for path, _ in _Handler.seen] == ["/redirect"]


def test_real_transport_stops_reading_one_byte_past_the_limit(local_port):
    answer = http_transport(local_request(local_port, "/big", max_bytes=10))
    assert len(answer.body) == 11       # the fetcher sees it's over and refuses it


def test_real_transport_times_out():
    listener = socket.socket()          # accepts the connection but never answers
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    try:
        started = time.monotonic()
        with pytest.raises(TimeoutError):
            http_transport(local_request(listener.getsockname()[1], "/", timeout=0.3))
        assert time.monotonic() - started < 3
    finally:
        listener.close()


def test_real_transport_gives_up_on_a_response_that_never_finishes():
    # A server that sends a byte every 0.1 s never trips a per-read timeout; the
    # timeout also caps the whole response.
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)

    def drip():
        conn, _ = listener.accept()
        with conn:
            conn.recv(4096)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n")
            for _ in range(50):
                try:
                    conn.sendall(b"x")
                except OSError:
                    return
                time.sleep(0.1)

    thread = threading.Thread(target=drip, daemon=True)
    thread.start()
    try:
        started = time.monotonic()
        with pytest.raises(TimeoutError):
            http_transport(local_request(listener.getsockname()[1], "/", timeout=0.5))
        assert time.monotonic() - started < 2
    finally:
        listener.close()
        thread.join(6)
