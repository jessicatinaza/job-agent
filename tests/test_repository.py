"""Behavior of repository.py: adding and editing jobs, status changes, undo, and counts."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

import pytest

from job_agent.tracker import repository as repo
from job_agent.tracker.models import (
    ALLOWED_TRANSITIONS,
    InvalidTransitionError,
    Job,
    JobNotFoundError,
    NothingToUndoError,
    Status,
    WorkArrangement,
    next_statuses,
)
from job_agent.tracker.repository import DuplicateUrlError, InvalidJobDataError, UnknownFieldError

S = Status
NAIVE = datetime(2026, 1, 1, 12, 0)

# Shortest path from FOUND to each status.
PATH_TO: dict[Status, list[Status]] = {
    S.FOUND: [],
    S.TAILORED: [S.TAILORED],
    S.APPROVED: [S.TAILORED, S.APPROVED],
    S.APPLIED: [S.TAILORED, S.APPROVED, S.APPLIED],
    S.INTERVIEW: [S.TAILORED, S.APPROVED, S.APPLIED, S.INTERVIEW],
    S.REJECTED: [S.TAILORED, S.APPROVED, S.APPLIED, S.REJECTED],
    S.OFFER: [S.TAILORED, S.APPROVED, S.APPLIED, S.INTERVIEW, S.OFFER],
    S.PASSED: [S.PASSED],
}

VALID_MOVES = [(s, t) for s in S for t in next_statuses(s)]
INVALID_MOVES = [(s, t) for s in S for t in S if t not in ALLOWED_TRANSITIONS[s]]


def move_id(move: tuple[Status, Status]) -> str:
    return f"{move[0]}->{move[1]}"


def make_job(conn: sqlite3.Connection, clock, status: Status = S.FOUND, **fields) -> Job:
    """Add a job and walk it to `status` through allowed transitions."""
    company = fields.pop("company", "Acme")
    title = fields.pop("title", "Engineer")
    job = repo.add_job(conn, company, title, now=clock(), **fields)
    for step in PATH_TO[status]:
        job = repo.update_status(conn, job.id, step, now=clock())
    assert job.status == status
    return job


def job_count(conn: sqlite3.Connection) -> int:
    return len(repo.list_jobs(conn))


def test_helpers_cover_every_status() -> None:
    assert set(PATH_TO) == set(S)
    non_terminal = {s for s in S if ALLOWED_TRANSITIONS[s]}
    assert {s for s, _ in VALID_MOVES} == non_terminal
    assert {s for s, _ in INVALID_MOVES} == set(S)


# --- add_job --------------------------------------------------------------------

def test_add_job_starts_found_with_creation_history(conn, clock) -> None:
    t = clock()
    job = repo.add_job(conn, "Acme", "Engineer", now=t)

    assert job.status == S.FOUND
    assert job.created_at == job.updated_at == t
    assert job.created_at.tzinfo is not None

    [entry] = repo.get_history(conn, job.id)
    assert (entry.from_status, entry.to_status, entry.changed_at) == (None, S.FOUND, t)


def test_add_job_default_now_is_aware_utc(conn) -> None:
    before = datetime.now(UTC)
    job = repo.add_job(conn, "Acme", "Engineer")
    after = datetime.now(UTC)
    assert before <= job.created_at <= after
    assert job.created_at.utcoffset().total_seconds() == 0


def test_add_job_stores_optional_fields(conn, clock) -> None:
    job = repo.add_job(
        conn,
        "Acme",
        "Engineer",
        now=clock(),
        url="https://jobs.example.com/1",
        location="Springfield",
        source="Company site",
        description="Build things.",
        notes="Referral possible",
        work_arrangement="remote",
        salary_min=100_000,
        salary_max=130_000,
        contact_name="Pat Example",
        contact_email="pat@example.com",
    )
    stored = repo.get_job(conn, job.id)
    assert stored == job
    assert stored.work_arrangement is WorkArrangement.REMOTE
    assert (stored.salary_min, stored.salary_max) == (100_000, 130_000)
    assert stored.contact_email == "pat@example.com"


def test_add_job_strips_text_and_stores_blank_as_none(conn, clock) -> None:
    job = repo.add_job(conn, "  Acme  ", " Engineer ", now=clock(), url="", notes="   ")
    assert (job.company, job.title) == ("Acme", "Engineer")
    assert job.url is None and job.notes is None


def test_blank_urls_are_not_duplicates(conn, clock) -> None:
    repo.add_job(conn, "A", "Engineer", now=clock(), url="")
    repo.add_job(conn, "B", "Engineer", now=clock(), url="  ")
    assert job_count(conn) == 2


def test_add_job_rejects_unknown_field(conn, clock) -> None:
    with pytest.raises(UnknownFieldError, match="salry_min"):
        repo.add_job(conn, "Acme", "Engineer", now=clock(), salry_min=1)
    assert job_count(conn) == 0


@pytest.mark.parametrize("field", ["status", "id", "created_at", "updated_at"])
def test_add_job_rejects_managed_fields(conn, clock, field) -> None:
    with pytest.raises(UnknownFieldError):
        repo.add_job(conn, "Acme", "Engineer", now=clock(), **{field: "x"})
    assert job_count(conn) == 0


def test_add_job_status_field_error_points_to_update_status(conn, clock) -> None:
    with pytest.raises(UnknownFieldError, match="update_status"):
        repo.add_job(conn, "Acme", "Engineer", now=clock(), status="applied")


def test_hostile_field_name_never_reaches_sql(conn, clock) -> None:
    hostile = "notes) VALUES ('x'); DROP TABLE jobs; --"
    with pytest.raises(UnknownFieldError):
        repo.add_job(conn, "Acme", "Engineer", now=clock(), **{hostile: "x"})
    repo.add_job(conn, "Acme", "Engineer", now=clock())  # table still exists
    assert job_count(conn) == 1


@pytest.mark.parametrize(
    ("company", "title"),
    [("", "Engineer"), ("Acme", "   "), (None, "Engineer"), ("Acme", None)],
)
def test_add_job_requires_company_and_title(conn, clock, company, title) -> None:
    with pytest.raises(InvalidJobDataError, match="required"):
        repo.add_job(conn, company, title, now=clock())
    assert job_count(conn) == 0


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"work_arrangement": "moon"}, "must be one of"),
        ({"salary_min": "lots"}, "whole number"),
        ({"salary_min": True}, "whole number"),
        ({"salary_min": -5}, "negative"),
        ({"salary_min": 150_000, "salary_max": 100_000}, "greater than"),
        ({"notes": 42}, "must be text"),
    ],
)
def test_add_job_rejects_invalid_values(conn, clock, fields, message) -> None:
    with pytest.raises(InvalidJobDataError, match=message):
        repo.add_job(conn, "Acme", "Engineer", now=clock(), **fields)
    assert job_count(conn) == 0


def test_duplicate_url_on_add_raises_clear_error(conn, clock) -> None:
    first = repo.add_job(conn, "Acme", "Engineer", now=clock(), url="https://jobs.example.com/1")
    with pytest.raises(DuplicateUrlError, match=f"job #{first.id}") as excinfo:
        repo.add_job(conn, "Acme", "Engineer II", now=clock(), url="https://jobs.example.com/1")
    assert not isinstance(excinfo.value, sqlite3.IntegrityError)
    assert excinfo.value.existing_job_id == first.id
    assert job_count(conn) == 1


# --- Posting URL check ----------------------------------------------------------
# The front end's isWebAddress examples (web/src/addJob.ts), plus the places where the
# server is stricter.

ACCEPTED_URLS = [
    "https://example.com/job",
    "http://example.com",
    "HTTPS://Example.com/x",  # the scheme is case-insensitive
    "https://example.com:8443/x",
]
REFUSED_URLS = [
    "javascript:alert(1)",
    "data:text/html,hi",
    "ftp://example.com",
    "example.com",
    "https://",
    "mailto:a@example.com",
    "https://exa mple.com",  # whitespace in the host
    "https://\\x",  # a backslash in the host: the browser reads it as "https:///x"
    "https://exa\\mple.com",
    "https://example.com:99999",  # port out of range
    "https://example.com:abc",  # port not a number
    "https://exa\tmple.com",  # urlsplit alone would delete the tab and see example.com
    "https://example.com/a\nb",
    "https://example.com/a\rb",
    "https://example.com/\x00",
    "https://example.com/a\x1fb",  # the last code below 0x20 (mid-text: strip() trims 0x1c-0x1f)
    "https://example.com/\x7f",
]


@pytest.mark.parametrize("url", ACCEPTED_URLS)
def test_add_job_accepts_a_web_address_and_stores_it_as_typed(conn, clock, url) -> None:
    try:
        job = repo.add_job(conn, "Acme", "Engineer", now=clock(), url=url)
    except InvalidJobDataError as e:
        pytest.fail(f"{url!r} was refused: {e}")
    assert repo.get_job(conn, job.id).url == url


def test_add_job_stores_the_url_trimmed(conn, clock) -> None:
    job = repo.add_job(conn, "Acme", "Engineer", now=clock(), url="  https://example.com/job \n")
    assert job.url == "https://example.com/job"


@pytest.mark.parametrize("url", REFUSED_URLS)
def test_add_job_refuses_a_url_that_is_not_a_web_address(conn, clock, url) -> None:
    with pytest.raises(InvalidJobDataError, match="http:// or https://"):
        repo.add_job(conn, "Acme", "Engineer", now=clock(), url=url)
    assert job_count(conn) == 0


def test_update_job_refuses_a_bad_url_and_keeps_the_row(conn, clock) -> None:
    job = make_job(conn, clock, url="https://example.com/job")
    with pytest.raises(InvalidJobDataError, match="http:// or https://"):
        repo.update_job(conn, job.id, now=clock(), url="javascript:alert(1)")
    assert repo.get_job(conn, job.id) == job


def legacy_job(conn, clock, monkeypatch: pytest.MonkeyPatch, url: str) -> Job:
    """A row saved before the URL check existed. The check is off only for this add,
    so the test needs no SQL."""
    with monkeypatch.context() as m:
        m.setattr(repo, "_is_web_address", lambda _text: True)
        return make_job(conn, clock, url=url)


def test_an_existing_bad_url_is_left_alone_by_other_changes(conn, clock, monkeypatch) -> None:
    job = legacy_job(conn, clock, monkeypatch, "javascript:alert(1)")
    assert repo.update_job(conn, job.id, now=clock(), notes="checked").url == "javascript:alert(1)"
    assert repo.update_status(conn, job.id, S.TAILORED, now=clock()).url == "javascript:alert(1)"
    assert repo.update_job(conn, job.id, now=clock(), url=None).url is None  # clearing it works


def test_re_adding_an_existing_bad_url_is_refused_as_invalid_not_duplicate(conn, clock, monkeypatch) -> None:
    legacy_job(conn, clock, monkeypatch, "javascript:alert(1)")
    with pytest.raises(InvalidJobDataError, match="http:// or https://"):
        repo.add_job(conn, "Acme", "Engineer II", now=clock(), url="javascript:alert(1)")
    assert job_count(conn) == 1


# --- update_job -----------------------------------------------------------------

def test_update_job_changes_fields_and_updated_at(conn, clock) -> None:
    job = make_job(conn, clock, notes="old")
    history_before = repo.get_history(conn, job.id)
    t = clock()

    updated = repo.update_job(conn, job.id, now=t, notes="new", location="Remote")

    assert (updated.notes, updated.location) == ("new", "Remote")
    assert updated.updated_at == t
    assert updated.created_at == job.created_at
    assert updated.status == job.status
    assert repo.get_history(conn, job.id) == history_before


def test_update_job_can_clear_optional_field(conn, clock) -> None:
    job = make_job(conn, clock, notes="something")
    assert repo.update_job(conn, job.id, now=clock(), notes=None).notes is None


def test_update_job_cannot_clear_required_field(conn, clock) -> None:
    job = make_job(conn, clock)
    with pytest.raises(InvalidJobDataError, match="required"):
        repo.update_job(conn, job.id, now=clock(), company=None)


def test_update_job_cannot_change_status(conn, clock) -> None:
    job = make_job(conn, clock)
    with pytest.raises(UnknownFieldError, match="update_status"):
        repo.update_job(conn, job.id, now=clock(), status="applied")
    assert repo.get_job(conn, job.id).status == S.FOUND


def test_update_job_rejects_unknown_field(conn, clock) -> None:
    job = make_job(conn, clock)
    with pytest.raises(UnknownFieldError, match="'colour'"):
        repo.update_job(conn, job.id, now=clock(), colour="blue")


def test_update_job_with_no_fields_changes_nothing(conn, clock) -> None:
    job = make_job(conn, clock)
    assert repo.update_job(conn, job.id, now=clock()) == job


def test_update_job_salary_checked_against_existing_value(conn, clock) -> None:
    job = make_job(conn, clock, salary_max=100_000)
    with pytest.raises(InvalidJobDataError, match="greater than"):
        repo.update_job(conn, job.id, now=clock(), salary_min=200_000)
    assert repo.get_job(conn, job.id).salary_min is None


def test_duplicate_url_on_update_raises_clear_error(conn, clock) -> None:
    first = make_job(conn, clock, url="https://jobs.example.com/1")
    second = make_job(conn, clock, url="https://jobs.example.com/2")
    with pytest.raises(DuplicateUrlError, match=f"job #{first.id}"):
        repo.update_job(conn, second.id, now=clock(), url="https://jobs.example.com/1")
    # Re-saving a job's own URL is not a duplicate.
    repo.update_job(conn, first.id, now=clock(), url="https://jobs.example.com/1")


# --- update_status --------------------------------------------------------------

@pytest.mark.parametrize("move", VALID_MOVES, ids=move_id)
def test_valid_transition(conn, clock, move) -> None:
    start, target = move
    job = make_job(conn, clock, start)
    history_len = len(repo.get_history(conn, job.id))
    t = clock()

    moved = repo.update_status(conn, job.id, target, note="  why  ", now=t)

    assert moved.status == target
    assert moved.updated_at == t
    history = repo.get_history(conn, job.id)
    assert len(history) == history_len + 1
    last = history[-1]
    assert (last.from_status, last.to_status, last.changed_at, last.note) == (start, target, t, "why")


@pytest.mark.parametrize("move", INVALID_MOVES, ids=move_id)
def test_invalid_transition(conn, clock, move) -> None:
    start, target = move
    job = make_job(conn, clock, start)
    history_before = repo.get_history(conn, job.id)

    with pytest.raises(InvalidTransitionError):
        repo.update_status(conn, job.id, target, now=clock())

    assert repo.get_job(conn, job.id) == job  # status and updated_at unchanged
    assert repo.get_history(conn, job.id) == history_before


# Hand-written on purpose, NOT derived from ALLOWED_TRANSITIONS: if the table is
# edited by mistake, the generated tests above change with it, but these don't.
FORBIDDEN_MOVES = [
    (S.FOUND, S.APPLIED),        # skipping tailoring and approval
    (S.TAILORED, S.APPLIED),     # skipping approval
    (S.PASSED, S.APPLIED),       # applying to a skipped posting
    (S.FOUND, S.REJECTED),       # "rejected" means the company said no after applying
    (S.TAILORED, S.REJECTED),
    (S.APPROVED, S.REJECTED),
    (S.FOUND, S.INTERVIEW),
    (S.APPROVED, S.INTERVIEW),   # can't interview without applying
    (S.FOUND, S.OFFER),
    (S.APPLIED, S.OFFER),        # offer only after an interview
    (S.APPLIED, S.APPROVED),     # can't un-apply (use undo)
    (S.APPLIED, S.PASSED),       # passing is only before applying
    (S.INTERVIEW, S.APPLIED),
    (S.REJECTED, S.APPLIED),     # terminal statuses have no exits
    (S.OFFER, S.REJECTED),
    (S.PASSED, S.FOUND),
]


@pytest.mark.parametrize("move", FORBIDDEN_MOVES, ids=move_id)
def test_hand_written_forbidden_moves_raise(conn, clock, move) -> None:
    start, target = move
    job = make_job(conn, clock, start)
    history_before = repo.get_history(conn, job.id)

    with pytest.raises(InvalidTransitionError):
        repo.update_status(conn, job.id, target, now=clock())

    assert repo.get_job(conn, job.id) == job
    assert repo.get_history(conn, job.id) == history_before


def test_update_status_accepts_string(conn, clock) -> None:
    job = make_job(conn, clock)
    assert repo.update_status(conn, job.id, "tailored", now=clock()).status == S.TAILORED


def test_update_status_rejects_unknown_status_string(conn, clock) -> None:
    job = make_job(conn, clock)
    with pytest.raises(ValueError):
        repo.update_status(conn, job.id, "ghosted", now=clock())


def test_update_status_is_one_transaction(conn, clock) -> None:
    """If writing the history row fails, the status change is rolled back too."""
    job = make_job(conn, clock)
    conn.execute(
        "CREATE TEMP TRIGGER fail_history BEFORE INSERT ON status_history "
        "BEGIN SELECT RAISE(ABORT, 'simulated failure'); END"
    )
    with pytest.raises(sqlite3.IntegrityError, match="simulated failure"):
        repo.update_status(conn, job.id, S.TAILORED, now=clock())
    assert repo.get_job(conn, job.id) == job


# --- undo_last_status -----------------------------------------------------------

def test_undo_restores_status_and_removes_history_row(conn, clock) -> None:
    job = make_job(conn, clock, S.TAILORED)
    history = repo.get_history(conn, job.id)
    t = clock()

    undone = repo.undo_last_status(conn, job.id, now=t)

    assert undone.status == S.FOUND
    assert undone.updated_at == t
    assert repo.get_history(conn, job.id) == history[:-1]


def test_undo_steps_back_repeatedly_then_stops(conn, clock) -> None:
    job = make_job(conn, clock, S.APPLIED)
    for expected in (S.APPROVED, S.TAILORED, S.FOUND):
        assert repo.undo_last_status(conn, job.id, now=clock()).status == expected
    with pytest.raises(NothingToUndoError):
        repo.undo_last_status(conn, job.id, now=clock())


def test_undo_on_new_job_raises(conn, clock) -> None:
    job = make_job(conn, clock)
    with pytest.raises(NothingToUndoError):
        repo.undo_last_status(conn, job.id, now=clock())
    assert repo.get_job(conn, job.id) == job
    assert len(repo.get_history(conn, job.id)) == 1


def test_undo_out_of_terminal_status(conn, clock) -> None:
    job = make_job(conn, clock, S.REJECTED)
    assert repo.undo_last_status(conn, job.id, now=clock()).status == S.APPLIED


def test_undo_uses_insertion_order_not_timestamps(conn, clock) -> None:
    """A backdated change is still the one undone, because it was recorded last."""
    later, earlier = datetime(2026, 6, 1, tzinfo=UTC), datetime(2026, 1, 1, tzinfo=UTC)
    job = repo.add_job(conn, "Acme", "Engineer", now=later)
    repo.update_status(conn, job.id, S.TAILORED, now=earlier)
    assert repo.undo_last_status(conn, job.id, now=clock()).status == S.FOUND


def test_undo_is_one_transaction(conn, clock) -> None:
    job = make_job(conn, clock, S.TAILORED)
    conn.execute(
        "CREATE TEMP TRIGGER fail_delete BEFORE DELETE ON status_history "
        "BEGIN SELECT RAISE(ABORT, 'simulated failure'); END"
    )
    with pytest.raises(sqlite3.IntegrityError, match="simulated failure"):
        repo.undo_last_status(conn, job.id, now=clock())
    assert repo.get_job(conn, job.id) == job
    assert len(repo.get_history(conn, job.id)) == 2


def test_get_undoable_change(conn, clock) -> None:
    job = make_job(conn, clock)
    assert repo.get_undoable_change(conn, job.id) is None
    repo.update_status(conn, job.id, S.TAILORED, now=clock())
    change = repo.get_undoable_change(conn, job.id)
    assert (change.from_status, change.to_status) == (S.FOUND, S.TAILORED)


# --- Naive datetimes and missing jobs -------------------------------------------

def test_naive_now_rejected_everywhere_and_nothing_written(conn, clock) -> None:
    with pytest.raises(ValueError, match="Naive"):
        repo.add_job(conn, "Acme", "Engineer", now=NAIVE)
    assert job_count(conn) == 0

    job = make_job(conn, clock, S.TAILORED)
    history = repo.get_history(conn, job.id)
    for call in (
        lambda: repo.update_status(conn, job.id, S.APPROVED, now=NAIVE),
        lambda: repo.update_job(conn, job.id, notes="x", now=NAIVE),
        lambda: repo.undo_last_status(conn, job.id, now=NAIVE),
    ):
        with pytest.raises(ValueError, match="Naive"):
            call()
    assert repo.get_job(conn, job.id) == job
    assert repo.get_history(conn, job.id) == history


def test_get_job_missing_returns_none(conn) -> None:
    assert repo.get_job(conn, 999) is None


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(lambda c, t: repo.update_status(c, 999, S.TAILORED, now=t), id="update_status"),
        pytest.param(lambda c, t: repo.update_job(c, 999, notes="x", now=t), id="update_job"),
        pytest.param(lambda c, t: repo.undo_last_status(c, 999, now=t), id="undo_last_status"),
        pytest.param(lambda c, t: repo.get_history(c, 999), id="get_history"),
        pytest.param(lambda c, t: repo.get_undoable_change(c, 999), id="get_undoable_change"),
    ],
)
def test_missing_job_raises_job_not_found(conn, clock, call) -> None:
    with pytest.raises(JobNotFoundError, match="999"):
        call(conn, clock())


# --- list_jobs ------------------------------------------------------------------

def test_list_jobs_filters_and_orders_most_recent_first(conn, clock) -> None:
    a = make_job(conn, clock, company="A")
    b = make_job(conn, clock, S.TAILORED, company="B")
    c = make_job(conn, clock, company="C")
    repo.update_job(conn, a.id, now=clock(), notes="touched")  # A is now most recent

    assert [j.company for j in repo.list_jobs(conn)] == ["A", "C", "B"]
    assert [j.id for j in repo.list_jobs(conn, S.FOUND)] == [a.id, c.id]
    assert [j.id for j in repo.list_jobs(conn, "tailored")] == [b.id]


# --- Counts ---------------------------------------------------------------------

def test_counts_on_empty_database_are_zero_for_every_status(conn) -> None:
    for counts in (repo.current_status_counts(conn), repo.ever_reached_counts(conn)):
        assert counts == dict.fromkeys(S, 0)


def test_current_status_counts(conn, clock) -> None:
    make_job(conn, clock)
    make_job(conn, clock)
    make_job(conn, clock, S.INTERVIEW)
    make_job(conn, clock, S.OFFER)
    counts = repo.current_status_counts(conn)
    assert counts[S.FOUND] == 2
    assert counts[S.INTERVIEW] == 1
    assert counts[S.OFFER] == 1
    assert sum(counts.values()) == 4


def test_interview_then_rejected_counts_as_ever_interview_not_current(conn, clock) -> None:
    job = make_job(conn, clock, S.INTERVIEW)
    repo.update_status(conn, job.id, S.REJECTED, now=clock())

    current = repo.current_status_counts(conn)
    ever = repo.ever_reached_counts(conn)
    assert current[S.INTERVIEW] == 0
    assert current[S.REJECTED] == 1
    assert ever[S.INTERVIEW] == 1
    assert ever[S.APPLIED] == 1
    assert ever[S.REJECTED] == 1


def test_ever_reached_counts_each_job_once(conn, clock) -> None:
    job = make_job(conn, clock, S.APPROVED)
    repo.update_status(conn, job.id, S.TAILORED, now=clock())
    repo.update_status(conn, job.id, S.APPROVED, now=clock())
    ever = repo.ever_reached_counts(conn)
    assert ever[S.APPROVED] == 1
    assert ever[S.TAILORED] == 1


def test_undone_change_no_longer_counts_as_ever_reached(conn, clock) -> None:
    job = make_job(conn, clock, S.INTERVIEW)
    repo.undo_last_status(conn, job.id, now=clock())
    ever = repo.ever_reached_counts(conn)
    assert ever[S.INTERVIEW] == 0
    assert ever[S.APPLIED] == 1


# --- list_jobs_that_reached -----------------------------------------------------

def reached(conn: sqlite3.Connection, status: Status | str) -> list[str]:
    return [j.company for j in repo.list_jobs_that_reached(conn, status)]


def test_interview_then_rejected_is_listed_under_every_status_it_reached(conn, clock) -> None:
    job = make_job(conn, clock, S.INTERVIEW, company="Rejected After Interview")
    repo.update_status(conn, job.id, S.REJECTED, now=clock())

    for status in (S.FOUND, S.TAILORED, S.APPROVED, S.APPLIED, S.INTERVIEW, S.REJECTED):
        assert reached(conn, status) == ["Rejected After Interview"], status
    for status in (S.OFFER, S.PASSED):
        assert reached(conn, status) == [], status
    assert repo.list_jobs(conn, S.INTERVIEW) == []  # not *currently* interviewing


def test_reached_distinguishes_applied_from_interview_and_passed(conn, clock) -> None:
    make_job(conn, clock, S.APPLIED, company="Applied")
    make_job(conn, clock, S.PASSED, company="Passed")
    assert reached(conn, S.APPLIED) == ["Applied"]
    assert reached(conn, S.INTERVIEW) == []
    assert reached(conn, S.PASSED) == ["Passed"]


def test_reached_lists_each_job_once_after_back_and_forth(conn, clock) -> None:
    job = make_job(conn, clock, S.APPROVED)
    repo.update_status(conn, job.id, S.TAILORED, now=clock())
    repo.update_status(conn, job.id, S.APPROVED, now=clock())
    assert reached(conn, S.APPROVED) == ["Acme"]
    assert reached(conn, S.TAILORED) == ["Acme"]


def test_undone_change_is_no_longer_listed_as_reached(conn, clock) -> None:
    job = make_job(conn, clock, S.INTERVIEW)
    repo.undo_last_status(conn, job.id, now=clock())
    assert reached(conn, S.INTERVIEW) == []
    assert reached(conn, S.APPLIED) == ["Acme"]


def test_reached_found_lists_every_job_most_recent_first(conn, clock) -> None:
    a = make_job(conn, clock, S.APPLIED, company="A")
    make_job(conn, clock, S.OFFER, company="B")
    make_job(conn, clock, company="C")
    repo.update_job(conn, a.id, now=clock(), notes="touched")  # A is now most recent
    assert reached(conn, S.FOUND) == ["A", "C", "B"]
    assert reached(conn, "applied") == ["A", "B"]  # plain strings work too


def test_reached_list_always_matches_ever_reached_counts(conn, clock) -> None:
    for status in S:
        make_job(conn, clock, status, company=f"Co {status.value}")
    rejected = make_job(conn, clock, S.INTERVIEW, company="Interview then rejected")
    repo.update_status(conn, rejected.id, S.REJECTED, now=clock())
    undone = make_job(conn, clock, S.OFFER, company="Offer undone")
    repo.undo_last_status(conn, undone.id, now=clock())

    ever = repo.ever_reached_counts(conn)
    for status in S:
        assert len(repo.list_jobs_that_reached(conn, status)) == ever[status], status


def test_reached_on_empty_database_and_unknown_status(conn) -> None:
    assert repo.list_jobs_that_reached(conn, S.APPLIED) == []
    with pytest.raises(ValueError):
        repo.list_jobs_that_reached(conn, "hired")
