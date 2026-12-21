"""Greenhouse reader: turns Job Board API responses into the app's own records.

No network here: the fetcher hands over the status code and the body. What the trial
fetches on 2026-12-19 showed (docs/FINDING.md):
- The list endpoint returns {"jobs": [...], "meta": {"total": n}}: the whole board in one
  response. Each entry has an id, a title, a location {"name": ...}, an absolute_url and
  more; the links can be on the company's own domain.
- An unknown board token gets 404 with {"status":404,"error":"Job not found"}.
- A single job includes `content`: its HTML, escaped once as entities.
Every FeedError message is the app's own wording and safe to store and show; nothing
Greenhouse sent is repeated in one.
"""

from __future__ import annotations

import html
import json
import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, urlsplit

from job_agent.tracker.models import SeenPosting
from job_agent.tracker.repository import is_web_address

API_BASE = "https://boards-api.greenhouse.io/v1/boards"
BOARD_HOSTS = frozenset({"boards.greenhouse.io", "job-boards.greenhouse.io"})
DESCRIPTION_LIMIT = 20_000   # the longest description kept, in characters

# Our own rule (tokens aren't defined in the docs): it keeps "/", "?", "#" and spaces out
# of the request address. ASCII only; "[0-9]" rather than "\d", which matches other scripts' digits.
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}")
_DIGITS = re.compile(r"[0-9]+")
_MAX_UNESCAPES = 4           # raw, once- or twice-escaped HTML, plus one pass to confirm
_UNREADABLE = "Greenhouse sent a response the app couldn't read."


class InvalidBoardAddressError(ValueError):
    """A board token or posting id can't be made into a Greenhouse address."""


class FeedError(Exception):
    """The response isn't a usable answer, so the check failed. Safe to store and show."""


class BoardNotFoundError(FeedError):
    """Greenhouse has no board with that token."""


class PostingGoneError(FeedError):
    """Greenhouse no longer lists that posting."""


# --- Addresses -----------------------------------------------------------------------

def feed_url(token: str) -> str:
    """The list endpoint for a board. The token is used exactly as typed."""
    return f"{API_BASE}/{check_token(token)}/jobs"


def posting_url(token: str, external_id: str) -> str:
    """The single-job endpoint, which includes the posting's description."""
    checked = check_token(token)
    if not (isinstance(external_id, str) and _DIGITS.fullmatch(external_id)):
        raise InvalidBoardAddressError("A Greenhouse posting id is digits only.")
    return f"{API_BASE}/{checked}/jobs/{external_id}"


def check_token(token: Any) -> str:
    """The token, unchanged, if it fits the app's rule for Greenhouse board tokens;
    otherwise InvalidBoardAddressError. Used before any address is built or saved."""
    if not (isinstance(token, str) and _TOKEN.fullmatch(token)):
        raise InvalidBoardAddressError(
            "A Greenhouse board token is letters, digits, hyphens and underscores "
            "(up to 100 characters, starting with a letter or digit)."
        )
    return token


def board_token_from_link(link: str | None) -> str | None:
    """The board token in a Greenhouse board link (boards.greenhouse.io/{token},
    job-boards.greenhouse.io/{token}, or an embed link with for={token}), else None.
    Links on a company's own domain don't name the token, so they give None."""
    if not isinstance(link, str) or not is_web_address(link.strip()):
        return None
    parts = urlsplit(link.strip())
    if (parts.hostname not in BOARD_HOSTS or parts.port is not None
            or parts.username is not None or parts.password is not None):
        return None
    segments = [s for s in parts.path.split("/") if s]
    if segments[:1] == ["embed"]:
        values = parse_qs(parts.query).get("for", [])
        candidate = values[0] if len(values) == 1 else None
    else:
        candidate = segments[0] if segments else None
    return candidate if candidate is not None and _TOKEN.fullmatch(candidate) else None


# --- Reading responses ------------------------------------------------------------------

def read_feed(token: str, status: int, body: bytes | str) -> list[SeenPosting]:
    """The postings a board lists now, in feed order. Only a 200 with a readable list
    succeeds; anything else raises FeedError, so a failure never looks like an empty board.
    A posting without a readable id or title fails the whole check; an odd location or
    link is dropped from that posting instead."""
    if status == 404:
        shown = f" '{token}'" if isinstance(token, str) and _TOKEN.fullmatch(token) else ""
        raise BoardNotFoundError(f"Greenhouse has no board with the token{shown}. Check the token.")
    _require_ok(status)
    data = _json_object(body)
    jobs = data.get("jobs")
    if not isinstance(jobs, list):
        raise FeedError(_UNREADABLE)
    meta = data.get("meta")
    total = meta.get("total") if isinstance(meta, dict) else None
    if isinstance(total, int) and not isinstance(total, bool) and total != len(jobs):
        raise FeedError(
            f"Greenhouse listed {len(jobs)} of {total} postings, so the check stopped "
            "rather than mark the rest removed."
        )
    postings: list[SeenPosting] = []
    seen: set[str] = set()
    for number, entry in enumerate(jobs, start=1):
        posting = _read_entry(entry)
        if posting is None:
            raise FeedError(f"Greenhouse listed a posting the app couldn't read (number {number}).")
        if posting.external_id in seen:
            raise FeedError(f"Greenhouse listed the same posting twice (number {number}).")
        seen.add(posting.external_id)
        postings.append(posting)
    return postings


def read_posting(status: int, body: bytes | str) -> str | None:
    """One posting's description as plain text (capped), or None when it has none."""
    if status == 404:
        raise PostingGoneError("Greenhouse no longer lists this posting.")
    _require_ok(status)
    content = _json_object(body).get("content")
    return _description(content) if isinstance(content, str) else None


# --- Internals -----------------------------------------------------------------------

def _require_ok(status: int) -> None:
    if status == 200:
        return
    if status == 429 or 500 <= status <= 599:
        raise FeedError(f"Greenhouse is busy or unavailable (HTTP {status}); try again later.")
    raise FeedError(f"Greenhouse answered with HTTP {status}, which the app doesn't handle.")


def _json_object(body: bytes | str) -> dict[str, Any]:
    try:
        data = json.loads(body)
    # JSONDecodeError and UnicodeDecodeError are ValueErrors; very deep nesting is a
    # RecursionError. `from None` drops the original error, which may quote the body.
    except (ValueError, RecursionError):
        raise FeedError(_UNREADABLE) from None
    if not isinstance(data, dict):
        raise FeedError(_UNREADABLE)
    return data


def _read_entry(entry: Any) -> SeenPosting | None:
    if not isinstance(entry, dict):
        return None
    external_id = _external_id(entry.get("id"))
    title = _text(entry.get("title"))
    if external_id is None or title is None:
        return None
    location = entry.get("location")
    return SeenPosting(
        external_id=external_id,
        title=title,
        location=_text(location.get("name")) if isinstance(location, dict) else None,
        url=_web_address(entry.get("absolute_url")),
    )


def _external_id(value: Any) -> str | None:
    """A posting id as text: a whole number (not a boolean) of 0 or more, or digits."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value) if value >= 0 else None
    if isinstance(value, str) and _DIGITS.fullmatch(value):
        return value
    return None


def _text(value: Any) -> str | None:
    """Trimmed text, or None for anything else or blank."""
    return (value.strip() or None) if isinstance(value, str) else None


def _web_address(value: Any) -> str | None:
    """The link, trimmed, if it passes the app's URL rule (the one record_check uses)."""
    text = _text(value)
    return text if text is not None and is_web_address(text) else None


def _description(content: str) -> str | None:
    # Greenhouse sends the HTML escaped as entities (once, in the trial; the docs show
    # twice). Unescape until nothing changes, then read the HTML as text.
    for _ in range(_MAX_UNESCAPES):
        unescaped = html.unescape(content)
        if unescaped == content:
            break
        content = unescaped
    text = _html_to_text(content)[:DESCRIPTION_LIMIT].rstrip()
    return text or None


class _TextExtractor(HTMLParser):
    """Collects the visible text, with line breaks where blocks, list items and <br> are."""

    _BLOCKS = frozenset({
        "p", "div", "section", "article", "header", "footer", "blockquote", "pre",
        "ul", "ol", "table", "h1", "h2", "h3", "h4", "h5", "h6",
    })
    _SKIPPED = frozenset({"script", "style", "template", "noscript"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)   # entities in text come back decoded
        self.parts: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIPPED:
            self._skipping += 1
        elif tag in self._BLOCKS:
            self.parts.append("\n\n")
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in ("br", "tr"):
            self.parts.append("\n")
        elif tag in ("td", "th"):
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIPPED:
            self._skipping = max(0, self._skipping - 1)
        elif tag in self._BLOCKS:
            self.parts.append("\n\n")

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            # In HTML, any run of whitespace (newlines and non-breaking spaces included)
            # shows as one space; line breaks come only from the tags above.
            self.parts.append(re.sub(r"\s+", " ", data))


def _html_to_text(markup: str) -> str:
    parser = _TextExtractor()
    parser.feed(markup)
    parser.close()
    lines = [" ".join(line.split()) for line in "".join(parser.parts).split("\n")]
    kept: list[str] = []
    for line in lines:   # at most one blank line in a row, none at either end
        if line or (kept and kept[-1]):
            kept.append(line)
    while kept and not kept[-1]:
        kept.pop()
    return "\n".join(kept)
