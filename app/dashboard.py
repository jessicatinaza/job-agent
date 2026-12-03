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
from dataclasses import dataclass
from datetime import datetime
from typing import TypeVar

import streamlit as st

from job_agent.tracker import db
from job_agent.tracker import repository as repo
from job_agent.tracker.models import (
    InvalidTransitionError,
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


def money(amount: int) -> str:
    """Compact dollars: 50000 -> $50K, 52500 -> $52.5K, 1200000 -> $1.2M."""
    for size, suffix in ((1_000_000, "M"), (1_000, "K")):
        if amount >= size:
            return f"${amount / size:.1f}".removesuffix(".0") + suffix
    return f"${amount}"


def salary_text(low: int | None, high: int | None) -> str:
    """One readable salary range; an em dash when there is no salary (never 'None')."""
    if low is not None and high is not None:
        return money(low) if low == high else f"{money(low)}–{money(high)}"
    if low is not None:
        return f"{money(low)}+"
    if high is not None:
        return f"Up to {money(high)}"
    return "—"


# --- Status colors: the one place they are defined ------------------------------

@dataclass(frozen=True)
class StatusStyle:
    badge: str  # named color for st.badge, which only has an 8-color palette
    fill: str   # cell color in tables, which accept any CSS color
    icon: str   # Material icon on the "Current status" chip


# Fill colors are the theme's light palette from .streamlit/config.toml, so table
# cells and badges match. Every badge also shows its text label, so meaning never
# depends on color alone.
STATUS_STYLE: dict[Status, StatusStyle] = {
    Status.FOUND: StatusStyle("gray", "#64748B", ":material/bookmark:"),
    Status.TAILORED: StatusStyle("violet", "#7C3AED", ":material/edit_note:"),
    Status.APPROVED: StatusStyle("blue", "#1D4ED8", ":material/verified:"),
    Status.APPLIED: StatusStyle("orange", "#EA580C", ":material/send:"),
    Status.INTERVIEW: StatusStyle("yellow", "#D97706", ":material/forum:"),
    Status.OFFER: StatusStyle("green", "#059669", ":material/celebration:"),
    Status.REJECTED: StatusStyle("red", "#DC2626", ":material/cancel:"),
    # Badges have no lighter gray, so the chip uses standard gray (its icon and
    # text still tell it apart from Found); table cells get the dimmer gray.
    Status.PASSED: StatusStyle("gray", "#94A3B8", ":material/skip_next:"),
}


def status_badge(status: Status) -> None:
    style = STATUS_STYLE[status]
    st.badge(label(status), icon=style.icon, color=style.badge)


def status_column(title: str, **kwargs) -> st.column_config.MultiselectColumn:
    """A read-only table column that shows statuses as colored, labelled pills.
    Cell values are lists of labels: [] for no status, ["Applied"] for one."""
    return st.column_config.MultiselectColumn(
        title,
        options=[label(s) for s in Status],
        color=[STATUS_STYLE[s].fill for s in Status],
        **kwargs,
    )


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

st.set_page_config(page_title="Job Tracker", page_icon=":material/work:", layout="wide")

db_path = db.default_db_path()
is_demo = db_path.resolve() == (db.PROJECT_ROOT / "data" / "demo.db").resolve()

st.title("Job application tracker", icon=":material/work:")
with st.container(horizontal=True, vertical_alignment="center"):
    if is_demo:
        st.badge("Demo data", icon=":material/science:", color="orange")
    st.caption(f"Database: {db_path.name}")  # file name only, never the full path

# Sidebar: add a job.
with st.sidebar:
    st.header("Add job", icon=":material/add_circle:")
    show_flash("add")
    with st.form("add_job_form"):
        st.text_input("Company *", key="new_company")
        st.text_input("Job title *", key="new_title")
        st.text_input("Posting URL", key="new_url")
        with st.expander("More details", icon=":material/tune:"):  # collapsed by default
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

# Metrics: six compact bordered cards on one row; wraps only on very narrow screens.
metrics = st.grid(6, min_column_width=110)
metrics.metric("Tracked", len(all_jobs), border=True, height="stretch")
metrics.metric(
    "Applied", ever[Status.APPLIED], border=True, height="stretch",
    help="Jobs that have reached 'applied' at any point",
)
metrics.metric(
    "Interviews", ever[Status.INTERVIEW], border=True, height="stretch",
    delta=f"{current[Status.INTERVIEW]} active", delta_color="off", delta_arrow="off",
    help="Jobs that have reached 'interview' at any point",
)
metrics.metric("Offers", current[Status.OFFER], border=True, height="stretch")
metrics.metric("Rejections", current[Status.REJECTED], border=True, height="stretch")
metrics.metric("Passed", current[Status.PASSED], border=True, height="stretch")

if not all_jobs:
    st.info("No jobs yet. Add one from the sidebar.")
    st.stop()

table_col, update_col = st.columns([3, 2], gap="medium")

# Left: jobs table.
with table_col:
    st.subheader("Jobs", icon=":material/table_chart:")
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
                "Status": [label(j.status)],  # one-item list -> one colored pill
                "Base salary": salary_text(j.salary_min, j.salary_max),
                "Updated": j.updated_at.astimezone().date(),  # local date
                "Link": j.url,
            }
            for j in jobs
        ],
        alt="Tracked job applications, most recently updated first",
        hide_index=True,
        width="stretch",
        # Set widths (pixels) add up to about 670, so the table fits beside the update card.
        column_config={
            "ID": None,  # hidden; the job picker shows #id
            "Company": st.column_config.TextColumn(pinned=True, width=140),
            "Title": st.column_config.TextColumn(width=190),
            "Status": status_column("Status", width=100),
            "Base salary": st.column_config.TextColumn(width=105),
            "Updated": st.column_config.DateColumn(format="MMM D", width=80),
            "Link": st.column_config.LinkColumn("Link", display_text="Open", width=55),
        },
    )

# Right: update one job.
update_card = update_col.container(border=True)
update_card.subheader("Update a job", icon=":material/edit:")
by_id = {j.id: j for j in jobs}
if st.session_state.get("selected_job_id") not in by_id:
    st.session_state.pop("selected_job_id", None)  # e.g. hidden by the filter
with update_card:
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

    with st.container(horizontal=True, vertical_alignment="center"):
        st.markdown("Current status:")
        status_badge(job.status)
    # Details that don't fit in the table, for the selected job only.
    details = [
        job.work_arrangement.value.capitalize() if job.work_arrangement else None,
        job.location,
        salary_text(job.salary_min, job.salary_max) if (job.salary_min, job.salary_max) != (None, None) else None,
    ]
    details = [d for i, d in enumerate(details) if d and d not in details[:i]]  # e.g. "Remote · Remote"
    if details:
        st.caption(" · ".join(details))

    update_tab, history_tab = st.tabs(
        [":material/swap_horiz: Update", f":material/history: History ({len(history)})"]
    )

    with update_tab:
        show_flash("status")
        options = next_statuses(job.status)
        if options:
            # Keys include the status so the dropdown resets when the options change.
            choice_key = f"next_status_{job.id}_{job.status.value}"
            note_key = f"note_{job.id}"
            st.selectbox("Move to", options, format_func=label, key=choice_key)
            st.text_input("Note (optional)", placeholder="e.g. resume v2, referral from Sam", key=note_key)
        else:
            st.info(f"'{label(job.status)}' is a final status. Use Undo to correct a mistake.")

        undo_label = (
            f"Undo last change ({label(undoable.from_status)} → {label(undoable.to_status)})"
            if undoable
            else "Undo last change"
        )
        with st.container(horizontal=True):
            if options:
                st.button(
                    "Update status",
                    type="primary",
                    on_click=update_status_callback,
                    args=(job.id, choice_key, note_key),
                    key="update_status_button",
                )
            st.button(
                undo_label,
                disabled=undoable is None,
                on_click=undo_callback,
                args=(job.id,),
                key="undo_button",
                help=None if undoable else "Nothing to undo: this job hasn't changed status yet",
            )

    with history_tab:
        st.dataframe(
            [
                {
                    "When": local_time(change.changed_at),
                    # The first entry has no "from" status: the job was just added.
                    "From": [label(change.from_status)] if change.from_status else [],
                    "To": [label(change.to_status)],
                    "Note": change.note or ("" if change.from_status else "Added to tracker"),
                }
                for change in reversed(history)
            ],
            alt="Status history for the selected job, newest first",
            hide_index=True,
            width="stretch",
            column_config={"From": status_column("From"), "To": status_column("To")},
        )
