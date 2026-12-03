"""Dashboard tests with Streamlit's AppTest, which runs the script headlessly.

Importing app/dashboard.py runs the whole page, so every test first points
`db.default_db_path` at a database in pytest's tmp_path. If a test forgot,
the autouse guard in conftest.py would fail it instead of opening data/jobs.db.
Every app run asserts there was no uncaught exception.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from job_agent.tracker import db
from job_agent.tracker import repository as repo
from job_agent.tracker.models import Status, next_statuses

APP = str(Path(__file__).resolve().parents[1] / "app" / "dashboard.py")
S = Status


@pytest.fixture
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "dashboard.db"
    monkeypatch.setattr(db, "default_db_path", lambda: path)
    return path


def seed(path: Path, *steps: Status, **fields) -> int:
    """Add a job to the test database and walk it through `steps`."""
    conn = db.connect(path)
    try:
        job = repo.add_job(conn, fields.pop("company", "Acme"), fields.pop("title", "Engineer"), **fields)
        for step in steps:
            repo.update_status(conn, job.id, step)
        return job.id
    finally:
        conn.close()


def read(path: Path, job_id: int):
    conn = db.connect(path)
    try:
        return repo.get_job(conn, job_id), repo.get_history(conn, job_id)
    finally:
        conn.close()


def run_app() -> AppTest:
    # Generous timeout: the first run that renders a table imports pandas/pyarrow,
    # which can take well over 10s on a cold cache (fresh clone or CI).
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    return at


def rerun(at: AppTest) -> AppTest:
    at.run()
    assert not at.exception, at.exception
    return at


def metrics(at: AppTest) -> dict[str, str]:
    return {m.label: m.value for m in at.metric}


def errors(at: AppTest) -> list[str]:
    return [e.value for e in at.error]


def has_demo_badge(at: AppTest) -> bool:
    return any("Demo data" in m.value for m in at.markdown)


def click_add_job(at: AppTest) -> AppTest:
    next(b for b in at.button if b.label == "Add job").click()
    return rerun(at)


def move(at: AppTest, job_id: int, current: Status, target: Status, note: str = "") -> AppTest:
    at.selectbox(key=f"next_status_{job_id}_{current.value}").set_value(target)
    if note:
        at.text_input(key=f"note_{job_id}").input(note)
    at.button(key="update_status_button").click()
    return rerun(at)


# --- Page basics and the demo badge (case 6) --------------------------------------

def test_empty_database_shows_zero_metrics_and_no_badge(db_path: Path) -> None:
    at = run_app()
    assert metrics(at) == {
        "Tracked": "0", "Applied": "0", "Interviews": "0",
        "Offers": "0", "Rejections": "0", "Passed": "0",
    }
    assert any("No jobs yet" in i.value for i in at.info)
    assert not has_demo_badge(at)


def test_demo_badge_shown_for_demo_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Pretend tmp_path is the project root, so "data/demo.db" lives under tmp_path.
    monkeypatch.setattr(db, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(db, "default_db_path", lambda: tmp_path / "data" / "demo.db")
    assert has_demo_badge(run_app())


def test_demo_badge_absent_for_other_db_even_if_named_demo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(db, "default_db_path", lambda: tmp_path / "elsewhere" / "demo.db")
    assert not has_demo_badge(run_app())


def test_metrics_reflect_ever_and_current_counts(db_path: Path) -> None:
    seed(db_path, S.TAILORED, S.APPROVED, S.APPLIED, S.INTERVIEW, S.REJECTED)
    seed(db_path, S.TAILORED, S.APPROVED, S.APPLIED, S.INTERVIEW)
    seed(db_path, S.PASSED)
    at = run_app()
    assert metrics(at) == {
        "Tracked": "3", "Applied": "2", "Interviews": "2",
        "Offers": "0", "Rejections": "1", "Passed": "1",
    }
    assert any(c.value == "1 active" for c in at.caption)


def tracking_factory(opened: list[sqlite3.Connection]) -> type[sqlite3.Connection]:
    """A Connection subclass that appends each new connection to `opened` and
    records whether close() was called.

    (Probing a connection from the test thread doesn't work: the app runs on
    AppTest's thread, so Python's same-thread check fires before any 'closed'
    error.) A new class per call means no state is shared between tests.
    """

    class TrackingConnection(sqlite3.Connection):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            self.was_closed = False
            opened.append(self)

        def close(self) -> None:
            self.was_closed = True
            super().close()

    return TrackingConnection


def test_every_connection_is_closed_after_a_run(db_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seed(db_path, S.TAILORED)  # before patching, so seed's connections aren't tracked
    opened: list[sqlite3.Connection] = []
    factory = tracking_factory(opened)
    real_sqlite_connect = sqlite3.connect
    monkeypatch.setattr(
        db.sqlite3, "connect", lambda *a, **k: real_sqlite_connect(*a, factory=factory, **k)
    )

    at = run_app()
    at.button(key="undo_button").click()
    rerun(at)

    assert len(opened) >= 3  # page loads + the undo action
    assert all(conn.was_closed for conn in opened)


# --- Add job form (cases 1-3) ---------------------------------------------------

def test_add_job_works_and_form_resets(db_path: Path) -> None:
    at = run_app()
    at.text_input(key="new_company").input("Acme")
    at.text_input(key="new_title").input("Engineer")
    at.text_input(key="new_url").input("https://jobs.example.com/1")
    at.number_input(key="new_salary_min").set_value(100_000)
    at.number_input(key="new_salary_max").set_value(130_000)
    click_add_job(at)

    assert not errors(at)
    assert any("Added Acme" in s.value for s in at.success)
    assert metrics(at)["Tracked"] == "1"
    assert len(at.dataframe[0].value) == 1
    for key in ("new_company", "new_title", "new_url"):
        assert at.text_input(key=key).value == ""
    assert at.number_input(key="new_salary_min").value is None

    job, history = read(db_path, 1)
    assert (job.company, job.url, job.salary_min, job.salary_max) == (
        "Acme", "https://jobs.example.com/1", 100_000, 130_000,
    )
    assert [h.to_status for h in history] == [S.FOUND]


def test_duplicate_url_shows_error_and_keeps_input(db_path: Path) -> None:
    seed(db_path, url="https://jobs.example.com/1")
    at = run_app()
    at.text_input(key="new_company").input("Acme again")
    at.text_input(key="new_title").input("Engineer II")
    at.text_input(key="new_url").input("https://jobs.example.com/1")
    click_add_job(at)

    assert any("already saved as job #1" in e for e in errors(at))
    assert metrics(at)["Tracked"] == "1"
    assert at.text_input(key="new_company").value == "Acme again"
    assert at.text_input(key="new_title").value == "Engineer II"
    assert at.text_input(key="new_url").value == "https://jobs.example.com/1"


def test_salary_min_greater_than_max_shows_error(db_path: Path) -> None:
    at = run_app()
    at.text_input(key="new_company").input("Acme")
    at.text_input(key="new_title").input("Engineer")
    at.number_input(key="new_salary_min").set_value(150_000)
    at.number_input(key="new_salary_max").set_value(100_000)
    click_add_job(at)

    assert any("salary_min cannot be greater than salary_max" in e for e in errors(at))
    assert metrics(at)["Tracked"] == "0"
    assert at.number_input(key="new_salary_min").value == 150_000


def test_blank_company_shows_error(db_path: Path) -> None:
    at = run_app()
    at.text_input(key="new_company").input("   ")
    at.text_input(key="new_title").input("Engineer")
    click_add_job(at)
    assert any("company is required" in e for e in errors(at))


# --- Status updates (case 4) ----------------------------------------------------

@pytest.mark.parametrize("status", [S.FOUND, S.TAILORED, S.APPROVED, S.APPLIED, S.INTERVIEW])
def test_dropdown_offers_exactly_next_statuses(db_path: Path, status: Status) -> None:
    path = {
        S.FOUND: [], S.TAILORED: [S.TAILORED], S.APPROVED: [S.TAILORED, S.APPROVED],
        S.APPLIED: [S.TAILORED, S.APPROVED, S.APPLIED],
        S.INTERVIEW: [S.TAILORED, S.APPROVED, S.APPLIED, S.INTERVIEW],
    }[status]
    job_id = seed(db_path, *path)
    at = run_app()
    choice = at.selectbox(key=f"next_status_{job_id}_{status.value}")
    assert choice.options == [s.value.capitalize() for s in next_statuses(status)]


def test_found_never_offers_applied(db_path: Path) -> None:
    job_id = seed(db_path)
    at = run_app()
    options = at.selectbox(key=f"next_status_{job_id}_found").options
    assert "Applied" not in options
    assert options == ["Tailored", "Passed"]


def test_move_job_through_statuses_with_history(db_path: Path) -> None:
    job_id = seed(db_path)
    at = run_app()
    path = [S.FOUND, S.TAILORED, S.APPROVED, S.APPLIED, S.INTERVIEW, S.OFFER]
    for current, target in zip(path, path[1:]):
        move(at, job_id, current, target, note=f"to {target.value}")
        assert not errors(at)
        assert any(f"moved to {target.value.capitalize()}" in s.value for s in at.success)

    job, history = read(db_path, job_id)
    assert job.status == S.OFFER
    assert [h.to_status for h in history] == path
    assert history[-1].note == "to offer"
    assert metrics(at)["Offers"] == "1"
    assert any("final status" in i.value for i in at.info)
    assert len(at.dataframe[1].value) == len(path)  # history table


def test_stale_transition_shows_error_not_traceback(db_path: Path) -> None:
    """Another tab moves the job first; this tab's now-invalid choice shows st.error."""
    job_id = seed(db_path, S.TAILORED, S.APPROVED)
    at = run_app()
    at.selectbox(key=f"next_status_{job_id}_approved").set_value(S.APPLIED)

    conn = db.connect(db_path)
    repo.update_status(conn, job_id, S.PASSED)
    conn.close()

    at.button(key="update_status_button").click()
    rerun(at)
    assert any("Cannot move from 'passed' to 'applied'" in e for e in errors(at))
    assert read(db_path, job_id)[0].status == S.PASSED


def test_busy_database_shows_error_not_traceback(db_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Another connection holds the write lock past the busy timeout."""
    job_id = seed(db_path)
    real_connect = db.connect
    monkeypatch.setattr(db, "connect", lambda *a, **k: real_connect(*a, **{**k, "timeout": 0.1}))
    at = run_app()
    at.selectbox(key=f"next_status_{job_id}_found").set_value(S.TAILORED)

    holder = sqlite3.connect(db_path)
    holder.execute("BEGIN IMMEDIATE")
    try:
        at.button(key="update_status_button").click()
        rerun(at)
    finally:
        holder.rollback()
        holder.close()

    assert any("database is busy" in e for e in errors(at))
    assert read(db_path, job_id)[0].status == S.FOUND


# --- Undo (case 5) --------------------------------------------------------------

def test_undo_disabled_on_new_job(db_path: Path) -> None:
    seed(db_path)
    at = run_app()
    assert at.button(key="undo_button").disabled


def test_undo_works_after_status_change(db_path: Path) -> None:
    job_id = seed(db_path)
    at = run_app()
    move(at, job_id, S.FOUND, S.TAILORED)

    undo = at.button(key="undo_button")
    assert not undo.disabled
    assert undo.label == "Undo last change (Found → Tailored)"
    undo.click()
    rerun(at)

    assert any("back to Found" in s.value for s in at.success)
    job, history = read(db_path, job_id)
    assert job.status == S.FOUND
    assert len(history) == 1
    assert at.button(key="undo_button").disabled


# --- Visuals --------------------------------------------------------------------

PATH_TO = {
    S.FOUND: [],
    S.TAILORED: [S.TAILORED],
    S.APPROVED: [S.TAILORED, S.APPROVED],
    S.APPLIED: [S.TAILORED, S.APPROVED, S.APPLIED],
    S.INTERVIEW: [S.TAILORED, S.APPROVED, S.APPLIED, S.INTERVIEW],
    S.REJECTED: [S.TAILORED, S.APPROVED, S.APPLIED, S.REJECTED],
    S.OFFER: [S.TAILORED, S.APPROVED, S.APPLIED, S.INTERVIEW, S.OFFER],
    S.PASSED: [S.PASSED],
}


def test_status_column_shows_one_badge_per_job_for_every_status(db_path: Path) -> None:
    for status in S:
        seed(db_path, *PATH_TO[status], company=f"Co {status.value}")
    at = run_app()  # every status rendered: no missing style

    table = at.dataframe[0].value
    by_company = dict(zip(table["Company"], table["Status"]))
    assert len(by_company) == len(S)
    for status in S:
        assert list(by_company[f"Co {status.value}"]) == [status.value.capitalize()]


def test_table_has_hidden_id_and_numeric_salaries(db_path: Path) -> None:
    seed(db_path, salary_min=75_000, salary_max=95_000)
    at = run_app()
    table = at.dataframe[0].value
    assert "ID" in table.columns  # still in the data, hidden by column_config
    assert "Salary" not in table.columns
    assert table["Base min"].iloc[0] == 75_000
    assert table["Base max"].iloc[0] == 95_000


def test_current_status_badge_uses_status_color(db_path: Path) -> None:
    seed(db_path, *PATH_TO[S.OFFER])
    at = run_app()
    assert any(":green-badge[" in m.value and "Offer" in m.value for m in at.markdown)


def test_history_lives_in_its_own_tab(db_path: Path) -> None:
    seed(db_path, S.TAILORED)
    at = run_app()
    labels = [t.label for t in at.tabs]
    assert labels == [":material/swap_horiz: Update", ":material/history: History (2)"]
    assert len(at.tabs[1].dataframe[0].value) == 2
