"""Streamlit dashboard for the job application tracker.

Run:        uv run streamlit run app/dashboard.py
Demo data:  JOB_AGENT_DB=data/demo.db uv run streamlit run app/dashboard.py

The UI only calls functions from `job_agent.tracker.repository`; it contains no SQL.
Streamlit reruns this whole script top to bottom on every interaction. Button
actions run in callbacks just before that rerun.

Connections: every database access goes through `open_db()`, which opens a
fresh connection and closes it when the block ends. Nothing holds a connection
across reruns or shares one between sessions; SQLite's own locking (plus the
busy timeout in `db.connect`) coordinates concurrent tabs.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import TypeVar

import streamlit as st

from job_agent.tracker import db
from job_agent.tracker import repository as repo
from job_agent.tracker.models import (
    InvalidTransitionError,
    Job,
    Status,
    TrackerError,
    WorkArrangement,
    next_statuses,
)
from job_agent.tracker.repository import DuplicateUrlError, InvalidJobDataError

T = TypeVar("T")

# Errors shown to the user with st.error, never as a traceback. The three named
# ones are the expected cases; TrackerError covers the rest (e.g. a job changed
# or removed in another tab).
USER_ERRORS = (DuplicateUrlError, InvalidJobDataError, InvalidTransitionError, TrackerError)

# Keys of the "Add job" form widgets, in st.session_state.
TEXT_FORM_FIELDS = ("url", "location", "source", "contact_name", "contact_email", "description", "notes")
ADD_FORM_KEYS = (
    "new_company",
    "new_title",
    "new_work_arrangement",
    "new_salary_min",
    "new_salary_max",
    *(f"new_{name}" for name in TEXT_FORM_FIELDS),
)


# --- Database access (the only way this file touches the database) --------------

@contextmanager
def open_db() -> Iterator[sqlite3.Connection]:
    """A fresh connection to the configured database, closed when the block ends."""
    conn = db.connect(db.default_db_path())
    try:
        yield conn
    finally:
        conn.close()


def run_action(area: str, action: Callable[[sqlite3.Connection], T]) -> T | None:
    """Run a write in its own connection. Expected errors become a flash message."""
    try:
        with open_db() as conn:
            return action(conn)
    except USER_ERRORS as e:
        flash(area, "error", str(e))
    except sqlite3.OperationalError as e:  # e.g. "database is locked" after the busy timeout
        flash(area, "error", f"The database is busy or unavailable ({e}). Please try again.")
    return None


# --- Formatting -----------------------------------------------------------------

def label(status: Status) -> str:
    return status.value.capitalize()


def local_time(dt: datetime, fmt: str = "%Y-%m-%d %H:%M") -> str:
    """Stored times are UTC; show them in this computer's local timezone."""
    return dt.astimezone().strftime(fmt)


def salary_range(job: Job) -> str:
    low, high = job.salary_min, job.salary_max
    if low is None and high is None:
        return ""
    if low is not None and high is not None:
        return f"${low:,}–${high:,}"
    return f"${low:,}+" if low is not None else f"up to ${high:,}"


# --- Flash messages (survive the rerun that follows a callback) -------------------

def flash(area: str, kind: str, message: str) -> None:
    st.session_state[f"flash_{area}"] = (kind, message)


def show_flash(area: str) -> None:
    item = st.session_state.pop(f"flash_{area}", None)
    if item:
        kind, message = item
        (st.error if kind == "error" else st.success)(message)


# --- Callbacks (run before the script reruns) -------------------------------------

def add_job_callback() -> None:
    s = st.session_state
    job = run_action(
        "add",
        lambda conn: repo.add_job(
            conn,
            s["new_company"],
            s["new_title"],
            work_arrangement=s["new_work_arrangement"],
            salary_min=s["new_salary_min"],
            salary_max=s["new_salary_max"],
            **{name: s[f"new_{name}"] for name in TEXT_FORM_FIELDS},
        ),
    )
    if job is None:
        return  # error already flashed; keep the form contents so they can be fixed
    for key in ADD_FORM_KEYS:  # deleting a widget's key resets it to its default
        del s[key]
    s["selected_job_id"] = job.id
    flash("add", "success", f"Added {job.company} — {job.title}")


def update_status_callback(job_id: int, choice_key: str, note_key: str) -> None:
    s = st.session_state
    job = run_action(
        "status", lambda conn: repo.update_status(conn, job_id, s[choice_key], s.get(note_key))
    )
    if job is None:
        return
    s[note_key] = ""
    flash("status", "success", f"{job.company} moved to {label(job.status)}")


def undo_callback(job_id: int) -> None:
    job = run_action("status", lambda conn: repo.undo_last_status(conn, job_id))
    if job is not None:
        flash("status", "success", f"Undone: {job.company} is back to {label(job.status)}")


# --- Page -----------------------------------------------------------------------

st.set_page_config(page_title="Job Tracker", page_icon="💼", layout="wide")

db_path = db.default_db_path()
is_demo = db_path.resolve() == (db.PROJECT_ROOT / "data" / "demo.db").resolve()

st.title("Job application tracker")
if is_demo:
    st.badge("Demo data", icon=":material/science:", color="orange")
st.caption(f"Database: {db_path.name}")

# Sidebar: add a job.
with st.sidebar:
    st.header("Add job")
    show_flash("add")
    with st.form("add_job_form"):
        st.text_input("Company *", key="new_company")
        st.text_input("Job title *", key="new_title")
        st.text_input("Posting URL", key="new_url")
        st.text_input("Location", key="new_location")
        st.selectbox(
            "Work arrangement",
            [None, *WorkArrangement],
            format_func=lambda w: "—" if w is None else w.value.capitalize(),
            key="new_work_arrangement",
        )
        low, high = st.columns(2)
        low.number_input("Salary min", min_value=0, step=5_000, value=None, key="new_salary_min")
        high.number_input("Salary max", min_value=0, step=5_000, value=None, key="new_salary_max")
        st.text_input("Source", placeholder="e.g. company site, referral", key="new_source")
        st.text_input("Contact name", key="new_contact_name")
        st.text_input("Contact email", key="new_contact_email")
        st.text_area("Description", key="new_description")
        st.text_area("Notes", key="new_notes")
        st.form_submit_button("Add job", type="primary", on_click=add_job_callback)

with open_db() as conn:
    all_jobs = repo.list_jobs(conn)
    current = repo.current_status_counts(conn)
    ever = repo.ever_reached_counts(conn)

# Metrics.
cols = st.columns(6)
cols[0].metric("Tracked", len(all_jobs))
cols[1].metric("Applied", ever[Status.APPLIED], help="Jobs that have reached 'applied' at any point")
cols[2].metric("Interviews", ever[Status.INTERVIEW], help="Jobs that have reached 'interview' at any point")
cols[2].caption(f"{current[Status.INTERVIEW]} active")
cols[3].metric("Offers", current[Status.OFFER])
cols[4].metric("Rejections", current[Status.REJECTED])
cols[5].metric("Passed", current[Status.PASSED])

if not all_jobs:
    st.info("No jobs yet. Add one from the sidebar.")
    st.stop()

# Jobs table.
st.subheader("Jobs")
status_filter = st.selectbox(
    "Filter by status",
    [None, *Status],
    format_func=lambda s: f"All ({len(all_jobs)})" if s is None else f"{label(s)} ({current[s]})",
    key="status_filter",
)
jobs = all_jobs if status_filter is None else [j for j in all_jobs if j.status == status_filter]

if not jobs:
    st.info("No jobs in this status.")
    st.stop()

st.dataframe(
    [
        {
            "ID": j.id,
            "Company": j.company,
            "Title": j.title,
            "Status": label(j.status),
            "Arrangement": j.work_arrangement.value.capitalize() if j.work_arrangement else "",
            "Location": j.location or "",
            "Salary": salary_range(j),
            "Link": j.url,
            "Updated": local_time(j.updated_at, "%Y-%m-%d"),
        }
        for j in jobs
    ],
    hide_index=True,
    width="stretch",
    column_config={"Link": st.column_config.LinkColumn("Link", display_text="Open")},
)

# Update one job.
st.subheader("Update a job")
by_id = {j.id: j for j in jobs}
if st.session_state.get("selected_job_id") not in by_id:
    st.session_state.pop("selected_job_id", None)  # e.g. hidden by the filter
job_id = st.selectbox(
    "Job",
    list(by_id),
    format_func=lambda i: f"#{i} · {by_id[i].company} — {by_id[i].title} ({label(by_id[i].status)})",
    key="selected_job_id",
)
job = by_id[job_id]

with open_db() as conn:
    history = repo.get_history(conn, job.id)
    undoable = repo.get_undoable_change(conn, job.id)

show_flash("status")
st.markdown(f"Current status: **{label(job.status)}**")

options = next_statuses(job.status)
if options:
    # Keys include the status so the dropdown resets when the options change.
    choice_key = f"next_status_{job.id}_{job.status.value}"
    note_key = f"note_{job.id}"
    left, right = st.columns([1, 2])
    left.selectbox("Move to", options, format_func=label, key=choice_key)
    right.text_input("Note (optional)", placeholder="e.g. resume v2, referral from Sam", key=note_key)
    st.button(
        "Update status",
        type="primary",
        on_click=update_status_callback,
        args=(job.id, choice_key, note_key),
        key="update_status_button",
    )
else:
    st.info(f"'{label(job.status)}' is a final status. Use Undo to correct a mistake.")

undo_label = (
    f"Undo last change ({label(undoable.from_status)} → {label(undoable.to_status)})"
    if undoable
    else "Undo last change"
)
st.button(
    undo_label,
    disabled=undoable is None,
    on_click=undo_callback,
    args=(job.id,),
    key="undo_button",
    help=None if undoable else "Nothing to undo: this job hasn't changed status yet",
)

with st.expander(f"History ({len(history)} entries)"):
    st.dataframe(
        [
            {
                "When": local_time(change.changed_at),
                "From": label(change.from_status) if change.from_status else "(added)",
                "To": label(change.to_status),
                "Note": change.note or "",
            }
            for change in reversed(history)
        ],
        hide_index=True,
        width="stretch",
    )
