"""The guarded fetcher: the only code in the app that makes outside requests.

Every request goes through the same checks (docs/FINDING.md, Security and Terms):
- The address: http or https on the scheme's own port, a host name (never an address)
  made of ASCII letters, digits, hyphens and dots, no user name, and no blocked site.
- The connection: the host is resolved for each request, every address it gives must be
  public, and the request goes to exactly the address that was checked.
- robots.txt is read for each host before its first page, kept for a day, and followed.
- Pacing: one request at a time in the whole app, and at least a second apart per host.
- Redirects are checked like the first address (at most 3), and https never drops to http.
- 429 and 503 are retried (3 attempts in all), honoring Retry-After up to a minute.
- 10-second timeouts, which also cap a whole response, and a 2 MB cap.
Every FetchError message is the app's own wording; nothing a server sent is repeated.
"""

from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from typing import Any
from urllib.parse import quote, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from job_agent.tracker.repository import is_web_address

TIMEOUT = 10.0            # seconds for each request, and for a whole response
MAX_BYTES = 2_000_000     # the largest response body read
MIN_INTERVAL = 1.0        # seconds between the starts of two requests to one host
MAX_REDIRECTS = 3
ROBOTS_TTL = 86_400       # seconds a host's robots.txt is kept
MAX_ATTEMPTS = 3          # tries for a request answered with 429 or 503
BACKOFF = (2.0, 4.0)      # seconds before the 2nd and 3rd tries, without Retry-After
RETRY_AFTER_LIMIT = 60.0  # a longer Retry-After isn't waited for

# Never fetched (docs/FINDING.md): a host is refused when any part of its name is one of
# these, which covers country domains too. Grows only by a code change with a test.
BLOCKED_SITES = frozenset({"linkedin", "indeed", "glassdoor", "ziprecruiter"})


def _app_version() -> str:
    try:
        return version("job-agent")
    except PackageNotFoundError:
        return "0"


ROBOTS_AGENT = "job-agent"   # the name robots.txt rules are matched against
USER_AGENT = f"job-agent/{_app_version()} (personal job tracker)"
_HEADERS = {"User-Agent": USER_AGENT, "Accept": "*/*", "Accept-Encoding": "identity"}

_PORTS = {"http": 80, "https": 443}
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_RETRIED = frozenset({429, 503})
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")   # one part of a host name
_PATH_SAFE = "!$&'()*+,/:;=?@~%"   # left as they are in a request target; the rest is encoded

_NOT_ALLOWED = ("That address isn't allowed: the app fetches only public http or https "
                "addresses by name, on their usual ports.")
_BLOCKED = "The app never fetches from LinkedIn, Indeed, Glassdoor or ZipRecruiter."
_DOWNGRADE = "A redirect from https to plain http was refused."


class FetchError(Exception):
    """A request that didn't produce an answer. Safe to store and show."""


class AddressRefusedError(FetchError):
    """The guard refused an address before anything was sent to it."""


class RobotsRefusedError(FetchError):
    """The host's robots.txt asks automated tools not to fetch that page."""


@dataclass(frozen=True, slots=True)
class Request:
    """One request for a transport: connect to `address`, and ask `host` for `target`."""

    address: str
    host: str
    port: int
    scheme: str
    target: str
    headers: Mapping[str, str]
    timeout: float
    max_bytes: int


@dataclass(frozen=True, slots=True)
class TransportResponse:
    """What a transport got back. Header names are lowercase."""

    status: int
    headers: Mapping[str, str]
    body: bytes


@dataclass(frozen=True, slots=True)
class Response:
    """What `Fetcher.get` returns: the final address after redirects, the status and body."""

    url: str
    status: int
    body: bytes


@dataclass(frozen=True, slots=True)
class _Target:
    scheme: str
    host: str
    port: int
    target: str

    @property
    def url(self) -> str:
        return f"{self.scheme}://{self.host}{self.target}"


Transport = Callable[[Request], TransportResponse]


class Fetcher:
    """Makes guarded GET requests. One Fetcher keeps the robots.txt cache and the pacing,
    so the app should share one instance."""

    def __init__(
        self,
        *,
        resolve: Callable[[str], list[str]] | None = None,
        transport: Transport | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._resolve = resolve or resolve_host
        self._transport = transport or http_transport
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._last_start: dict[str, float] = {}
        self._robots: dict[tuple[str, str, int], tuple[float, RobotFileParser]] = {}

    def get(self, url: str) -> Response:
        """Fetch a page through every check. Raises FetchError (AddressRefusedError,
        RobotsRefusedError) when there's no answer to give; any status is returned."""
        start = _check_url(url)
        with self._lock:
            final, answer = self._follow(start, for_robots=False)
        return Response(final.url, answer.status, answer.body)

    def _follow(self, target: _Target, *, for_robots: bool) -> tuple[_Target, TransportResponse]:
        for _ in range(MAX_REDIRECTS + 1):
            if for_robots:
                answer = self._send(target)
            else:
                self._check_robots(target)
                answer = self._send_with_retries(target)
            following = _redirect(target, answer)
            if following is None:
                return target, answer
            target = following
        raise FetchError(f"The address redirected more than {MAX_REDIRECTS} times.")

    def _check_robots(self, target: _Target) -> None:
        key = (target.scheme, target.host, target.port)
        cached = self._robots.get(key)
        now = self._clock()
        if cached is None or now - cached[0] >= ROBOTS_TTL:
            rules = self._read_robots(target)
            self._robots[key] = (now, rules)
        else:
            rules = cached[1]
        if not rules.can_fetch(ROBOTS_AGENT, target.url):
            raise RobotsRefusedError(
                f"The robots.txt file on {target.host} asks automated tools not to fetch that page."
            )

    def _read_robots(self, target: _Target) -> RobotFileParser:
        """The host's rules. A file is parsed; 401 and 403 refuse everything; another 4xx
        means no rules; anything else fails the fetch and isn't kept."""
        unreadable = f"The app couldn't read robots.txt on {target.host}; try again later."
        robots = _Target(target.scheme, target.host, target.port, "/robots.txt")
        try:
            _, answer = self._follow(robots, for_robots=True)
        except AddressRefusedError:
            raise
        except FetchError:
            raise FetchError(unreadable) from None
        rules = RobotFileParser()
        if 200 <= answer.status < 300:
            rules.parse(answer.body.decode("utf-8", errors="replace").splitlines())
            rules.modified()   # marks the rules as read; can_fetch refuses everything until then
        elif answer.status in (401, 403):
            rules.disallow_all = True
        elif 400 <= answer.status < 500:
            rules.allow_all = True
        else:
            raise FetchError(unreadable)
        return rules

    def _send_with_retries(self, target: _Target) -> TransportResponse:
        attempt = 0
        while True:
            answer = self._send(target)
            attempt += 1
            if answer.status not in _RETRIED or attempt == MAX_ATTEMPTS:
                return answer
            wait = _retry_after(answer.headers.get("retry-after"))
            if wait is None:
                wait = BACKOFF[attempt - 1]
            elif wait > RETRY_AFTER_LIMIT:
                return answer
            if wait > 0:
                self._sleep(wait)

    def _send(self, target: _Target) -> TransportResponse:
        """One request: pacing, a fresh resolve and check, the connection to that address,
        the size check, and the app's own words for any failure."""
        self._pace(target.host)
        address = _public_address(target.host, self._resolve)
        request = Request(
            address=address, host=target.host, port=target.port, scheme=target.scheme,
            target=target.target, headers=dict(_HEADERS), timeout=TIMEOUT, max_bytes=MAX_BYTES,
        )
        try:
            answer = self._transport(request)
        except TimeoutError:
            raise FetchError(f"The request to {target.host} timed out.") from None
        except (OSError, http.client.HTTPException):   # OSError includes ssl.SSLError
            raise FetchError(f"The app couldn't get an answer from {target.host}.") from None
        if len(answer.body) > MAX_BYTES:
            raise FetchError(
                f"The answer from {target.host} was larger than {MAX_BYTES:,} bytes, so it was refused."
            )
        return answer

    def _pace(self, host: str) -> None:
        last = self._last_start.get(host)
        if last is not None:
            wait = last + MIN_INTERVAL - self._clock()
            if wait > 0:
                self._sleep(wait)
        self._last_start[host] = self._clock()


# --- The address guard ----------------------------------------------------------------

def _check_url(url: Any) -> _Target:
    """A checked address, or AddressRefusedError. Nothing is looked up or sent here."""
    if not isinstance(url, str) or not is_web_address(url):
        raise AddressRefusedError(_NOT_ALLOWED)
    parts = urlsplit(url)
    if parts.username is not None or parts.password is not None:
        raise AddressRefusedError(_NOT_ALLOWED)
    host = _checked_host(parts.hostname)
    port = parts.port if parts.port is not None else _PORTS[parts.scheme]
    if port != _PORTS[parts.scheme]:
        raise AddressRefusedError(_NOT_ALLOWED)
    raw_target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return _Target(parts.scheme, host, port, quote(raw_target, safe=_PATH_SAFE))


def _checked_host(hostname: str | None) -> str:
    """A host name in its one plain form: lowercase (urlsplit lowers it), one trailing dot
    dropped, ASCII letters, digits and hyphens in parts of 1-63 characters, at most 253 in
    all, a last part with a letter in it, and nothing an address parser would accept."""
    if not hostname:
        raise AddressRefusedError(_NOT_ALLOWED)
    host = hostname[:-1] if hostname.endswith(".") else hostname
    labels = host.split(".")
    if (len(host) > 253
            or not all(_LABEL.fullmatch(label) for label in labels)
            or not any(c.isalpha() for c in labels[-1])
            or _is_address(host)):
        raise AddressRefusedError(_NOT_ALLOWED)
    if any(label in BLOCKED_SITES for label in labels):
        raise AddressRefusedError(_BLOCKED)
    return host


def _is_address(host: str) -> bool:
    """True for anything that names an address rather than a host. inet_aton also accepts
    the old forms (one number, hex, octal, shortened like 127.1) that ip_address doesn't."""
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    try:
        socket.inet_aton(host)
        return True
    except OSError:
        return False


def _public_address(host: str, resolve: Callable[[str], list[str]]) -> str:
    """The address to connect to. Every address the host gives must be public."""
    try:
        addresses = resolve(host)
    except (OSError, UnicodeError):
        raise FetchError(f"The app couldn't find {host}.") from None
    if not addresses:
        raise FetchError(f"The app couldn't find {host}.")
    if not all(_is_public(address) for address in addresses):
        raise AddressRefusedError(
            f"{host} points to a private or local network address, so it was refused."
        )
    return addresses[0]


def _is_public(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    # ::ffff:127.0.0.1 is 127.0.0.1. Python 3.12.4 and later already look inside these in
    # is_global; this keeps 3.12.0-3.12.3 (which pyproject.toml allows) safe as well.
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    # is_global alone isn't enough: Python counts multicast addresses as global.
    return ip.is_global and not ip.is_multicast


def _redirect(target: _Target, answer: TransportResponse) -> _Target | None:
    """The checked address to follow, or None when the answer isn't a redirect to follow."""
    if answer.status not in _REDIRECTS:
        return None
    location = answer.headers.get("location")
    if not location:
        return None
    following = _check_url(urljoin(target.url, location.strip()))
    if target.scheme == "https" and following.scheme == "http":
        raise AddressRefusedError(_DOWNGRADE)
    return following


def _retry_after(value: str | None) -> float | None:
    """Retry-After in seconds, or None when it's missing or not a whole number of seconds
    (the date form isn't used)."""
    if value is None:
        return None
    text = value.strip()
    if not (text.isascii() and text.isdigit()):
        return None
    return float(int(text))


# --- The real resolver and transport ----------------------------------------------------

def resolve_host(host: str) -> list[str]:
    """Every address the system resolver gives for a host, in its order, without repeats."""
    addresses: list[str] = []
    for *_, sockaddr in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM):
        address = sockaddr[0]
        if address not in addresses:
            addresses.append(address)
    return addresses


_TLS = ssl.create_default_context()   # checks the certificate and the host name


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """Connects to the checked address while naming the host (the Host header)."""

    def __init__(self, address: str, host: str, port: int, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout)
        self._address = address

    def connect(self) -> None:
        self.sock = socket.create_connection((self._address, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Connects to the checked address; TLS still checks the certificate against the host."""

    def __init__(self, address: str, host: str, port: int, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout, context=_TLS)
        self._address = address

    def connect(self) -> None:
        sock = socket.create_connection((self._address, self.port), self.timeout)
        try:
            self.sock = _TLS.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


def http_transport(request: Request) -> TransportResponse:
    """Sends one GET with the standard library: no redirects followed, no proxies (http.client
    doesn't read proxy settings), no decompression. Reads at most max_bytes + 1 bytes, so the
    fetcher can tell an answer is too large, and gives up when the whole response takes
    longer than the timeout. Raises TimeoutError, OSError or http.client.HTTPException."""
    pinned = _PinnedHTTPSConnection if request.scheme == "https" else _PinnedHTTPConnection
    connection = pinned(request.address, request.host, request.port, request.timeout)
    deadline = time.monotonic() + request.timeout
    try:
        connection.request("GET", request.target, headers=dict(request.headers))
        # Kept here: http.client sets connection.sock to None once the server says it will
        # close, but the response goes on reading from this same socket.
        sock = connection.sock
        sock.settimeout(max(deadline - time.monotonic(), 0.001))
        reply = connection.getresponse()
        headers = {name.lower(): value for name, value in reply.getheaders()}
        chunks: list[bytes] = []
        size = 0
        while size <= request.max_bytes:
            if reply.isclosed():   # the whole body is in: http.client has closed the socket
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("the response took longer than the timeout")
            sock.settimeout(remaining)   # no single read may outlast the deadline
            chunk = reply.read1(min(65_536, request.max_bytes + 1 - size))
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
        return TransportResponse(reply.status, headers, b"".join(chunks))
    finally:
        connection.close()
