"""Dashboard tests with Streamlit's AppTest, which runs the script headlessly.

Importing app/dashboard.py runs the whole page, so every test first points
`db.default_db_path` at a database in pytest's tmp_path. If a test forgot,
the autouse guard in conftest.py would fail it instead of opening data/jobs.db.
Every app run asserts there was no uncaught exception.
"""

from __future__ import annotations

import json
import sqlite3
import tomllib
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
    interviews = next(m for m in at.metric if m.label == "Interviews")
    assert interviews.proto.delta == "1 active"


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


def test_url_that_is_not_a_web_address_shows_error_and_keeps_input(db_path: Path) -> None:
    seed(db_path, url="https://jobs.example.com/1")
    at = run_app()
    at.text_input(key="new_company").input("Acme")
    at.text_input(key="new_title").input("Engineer")
    at.text_input(key="new_url").input("javascript:alert(1)")
    click_add_job(at)

    assert any("http:// or https://" in e for e in errors(at))
    assert metrics(at)["Tracked"] == "1"
    assert at.text_input(key="new_url").value == "javascript:alert(1)"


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


def column_config(element) -> dict:
    """The column_config a dataframe was rendered with, as plain JSON."""
    return json.loads(element.proto.columns)


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"salary_min": 50_000, "salary_max": 65_000}, "$50K–$65K"),
        ({"salary_min": 52_500, "salary_max": 1_200_000}, "$52.5K–$1.2M"),
        ({"salary_min": 60_000, "salary_max": 60_000}, "$60K"),
        ({"salary_min": 50_000}, "$50K+"),
        ({"salary_max": 65_000}, "Up to $65K"),
        ({}, "—"),
    ],
)
def test_base_salary_is_one_readable_column(db_path: Path, fields: dict, expected: str) -> None:
    seed(db_path, **fields)
    table = run_app().dataframe[0].value
    assert table["Base salary"].iloc[0] == expected
    assert table["Base salary"].map(type).eq(str).all()  # text, never a null shown as "None"


def test_table_shows_six_columns_with_widths_and_hidden_id(db_path: Path) -> None:
    seed(db_path, url="https://careers.example.com/acme/1", location="Riverton")
    element = run_app().dataframe[0]
    config = column_config(element)
    visible = [c for c in element.value.columns if not config.get(c, {}).get("hidden")]
    assert visible == ["Company", "Title", "Status", "Base salary", "Updated", "Link"]
    assert config["ID"]["hidden"]  # still in the data for reference, not shown
    assert all(isinstance(config[c].get("width"), int) for c in visible)


def test_every_status_has_its_own_table_color(db_path: Path) -> None:
    seed(db_path)
    options = column_config(run_app().dataframe[0])["Status"]["type_config"]["options"]
    colors = {o["value"]: o["color"] for o in options}
    assert set(colors) == {s.value.capitalize() for s in S}  # labels unchanged
    assert len(set(colors.values())) == len(S)  # no two statuses share a color


def test_selected_job_details_appear_under_the_status_chip(db_path: Path) -> None:
    seed(db_path, work_arrangement="remote", location="Remote", salary_min=55_000, salary_max=65_000)
    at = run_app()
    assert "Remote · $55K–$65K" in [c.value for c in at.caption]  # duplicate "Remote" dropped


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


def test_history_uses_the_same_status_colors(db_path: Path) -> None:
    seed(db_path, S.TAILORED, S.PASSED)
    history = run_app().tabs[1].dataframe[0]
    rows = history.value  # newest first
    assert [list(v) for v in rows["To"]] == [["Passed"], ["Tailored"], ["Found"]]
    assert [list(v) for v in rows["From"]] == [["Tailored"], ["Found"], []]
    assert rows["Note"].iloc[-1] == "Added to tracker"
    config = column_config(history)
    jobs_options = column_config(run_app().dataframe[0])["Status"]["type_config"]["options"]
    assert config["From"]["type_config"]["options"] == jobs_options
    assert config["To"]["type_config"]["options"] == jobs_options


def test_optional_add_fields_sit_in_a_collapsed_expander(db_path: Path) -> None:
    at = run_app()
    always =[w.key for w in at.sidebar.text_input if w.key in ("new_company", "new_title", "new_url")]
    assert always == ["new_company", "new_title", "new_url"]
    expander = next(e for e in at.sidebar.expander if e.label == "More details")
    assert not expander.proto.expanded
    inside = {w.key for kind in ("text_input", "text_area", "number_input", "selectbox") for w in getattr(expander, kind)}
    assert inside == {
        "new_location", "new_work_arrangement", "new_salary_min", "new_salary_max",
        "new_source", "new_contact_name", "new_contact_email", "new_description", "new_notes",
    }
    assert not inside & set(always)  # the three key fields stay visible


def test_config_hides_developer_toolbar() -> None:
    config_file = Path(APP).parents[1] / ".streamlit" / "config.toml"
    config = tomllib.loads(config_file.read_text())
    assert config["client"]["toolbarMode"] == "viewer"


# --- Clickable metric cards -----------------------------------------------------

CARD_KEYS = ("tracked", "applied", "interviews", "offers", "rejections", "passed")


@pytest.fixture
def card_jobs(db_path: Path) -> Path:
    """One job per interesting path, including interview-then-rejected."""
    seed(db_path, *PATH_TO[S.OFFER], company="Offer Co")
    seed(db_path, *PATH_TO[S.INTERVIEW], S.REJECTED, company="Interview Rejected")
    seed(db_path, *PATH_TO[S.APPLIED], S.REJECTED, company="Applied Rejected")
    seed(db_path, *PATH_TO[S.INTERVIEW], company="Interviewing")
    seed(db_path, *PATH_TO[S.APPLIED], company="Applied Co")
    seed(db_path, *PATH_TO[S.PASSED], company="Passed Co")
    seed(db_path, company="Found Co")
    return db_path


def table_companies(at: AppTest) -> set[str]:
    return set(at.dataframe[0].value["Company"])


def captions(at: AppTest) -> list[str]:
    return [c.value for c in at.caption if c.value.startswith("Showing")]


def click_card(at: AppTest, key: str) -> AppTest:
    at.button(key=f"card_{key}").click()
    return rerun(at)


def highlighted(at: AppTest) -> list[str]:
    return [k for k in CARD_KEYS if at.button(key=f"card_{k}").proto.type == "primary"]


ALL = {"Offer Co", "Interview Rejected", "Applied Rejected", "Interviewing", "Applied Co", "Passed Co", "Found Co"}


@pytest.mark.parametrize(
    ("card", "expected", "caption"),
    [
        ("tracked", ALL, "Showing all 7 jobs"),
        # "Ever reached" cards: past statuses count, so the rejected jobs appear here.
        ("applied", {"Offer Co", "Interview Rejected", "Applied Rejected", "Interviewing", "Applied Co"},
         "Showing 5 jobs that reached Applied"),
        ("interviews", {"Offer Co", "Interview Rejected", "Interviewing"},
         "Showing 3 jobs that reached Interview"),
        # Current-status cards.
        ("offers", {"Offer Co"}, "Showing 1 job currently in Offer"),
        ("rejections", {"Interview Rejected", "Applied Rejected"}, "Showing 2 jobs currently in Rejected"),
        ("passed", {"Passed Co"}, "Showing 1 job currently in Passed"),
    ],
)
def test_clicking_a_card_shows_exactly_its_jobs(card_jobs: Path, card: str, expected: set, caption: str) -> None:
    at = run_app()
    assert highlighted(at) == []
    assert captions(at) == []

    at = click_card(at, card)
    assert table_companies(at) == expected
    assert captions(at) == [caption]
    assert highlighted(at) == [card]  # only the clicked card
    assert any(m.proto.icon == ":material/filter_alt:" for m in at.metric)  # not color alone


def test_card_counts_match_the_rows_they_show(card_jobs: Path) -> None:
    at = run_app()
    counts = metrics(at)
    labels = dict(zip(CARD_KEYS, ("Tracked", "Applied", "Interviews", "Offers", "Rejections", "Passed")))
    for key, label_ in labels.items():
        at = click_card(at, key)
        assert len(at.dataframe[0].value) == int(counts[label_]), key


def test_current_status_card_sets_the_dropdown(card_jobs: Path) -> None:
    at = click_card(run_app(), "offers")
    assert at.selectbox(key="status_filter").value == S.OFFER
    at = click_card(at, "interviews")  # ever card: dropdown back to All
    assert at.selectbox(key="status_filter").value is None
    assert highlighted(at) == ["interviews"]


def test_clear_filter_restores_everything(card_jobs: Path) -> None:
    at = run_app()
    assert at.button(key="clear_filter_button").disabled  # nothing to clear yet

    for card in ("applied", "rejections"):
        at = click_card(at, card)
        assert not at.button(key="clear_filter_button").disabled
        at.button(key="clear_filter_button").click()
        at = rerun(at)
        assert table_companies(at) == ALL
        assert captions(at) == []
        assert highlighted(at) == []
        assert at.selectbox(key="status_filter").value is None
        assert at.button(key="clear_filter_button").disabled


def test_clear_filter_also_clears_a_dropdown_filter(card_jobs: Path) -> None:
    at = run_app()
    at.selectbox(key="status_filter").set_value(S.PASSED)
    at = rerun(at)
    assert not at.button(key="clear_filter_button").disabled
    at.button(key="clear_filter_button").click()
    assert table_companies(rerun(at)) == ALL


def test_changing_the_dropdown_replaces_a_card_filter(card_jobs: Path) -> None:
    at = click_card(run_app(), "interviews")
    at.selectbox(key="status_filter").set_value(S.FOUND)
    at = rerun(at)
    assert table_companies(at) == {"Found Co"}  # dropdown wins, ever filter gone
    assert highlighted(at) == []
    assert captions(at) == []


def test_cards_with_zero_jobs_are_disabled(db_path: Path) -> None:
    seed(db_path)  # one found job: only Tracked has a count
    at = run_app()
    assert not at.button(key="card_tracked").disabled
    for key in CARD_KEYS[1:]:
        assert at.button(key=f"card_{key}").disabled, key


def test_emptied_card_filter_still_offers_a_way_back(card_jobs: Path) -> None:
    """Undoing the only offer empties the Offers view; Clear filter must still be there."""
    at = click_card(run_app(), "offers")
    at.button(key="undo_button").click()  # Offer Co goes back to Interview
    at = rerun(at)
    assert any("No jobs in this status" in i.value for i in at.info)
    assert not at.button(key="clear_filter_button").disabled
    at.button(key="clear_filter_button").click()
    assert table_companies(rerun(at)) == ALL
