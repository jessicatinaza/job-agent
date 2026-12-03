"""Build data/demo.db: a fictional dataset for screenshots and demos.

Run:  uv run python scripts/seed_demo.py

Safety rules:
- The only file this script ever writes or deletes is <project root>/data/demo.db
  (plus SQLite's own sidecar files for it). It ignores $JOB_AGENT_DB entirely,
  so a stray setting can't redirect it to the real database.
- It refuses (exit code 2) if the target isn't exactly that path, including when
  data/demo.db is a symlink, which could point at the real data/jobs.db.

All data is invented: fictional company names, example.com URLs, no contact
details. Jobs are created through the repository (add_job / update_status), so
the status rules apply and history is real, backdated with aware UTC times.
Every run deletes and rebuilds demo.db from the same fixed data and dates, so
the result is identical each time.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from job_agent.tracker import db
from job_agent.tracker import repository as repo
from job_agent.tracker.models import Status

S = Status

# Fixed "today" for the dataset, so every run produces identical data.
ANCHOR = datetime(2026, 11, 27, 17, 0, tzinfo=UTC)


class UnsafeTargetError(Exception):
    """The target is not <project root>/data/demo.db."""


# --- Target safety --------------------------------------------------------------

def demo_db_path(project_root: Path) -> Path:
    return project_root.resolve() / "data" / "demo.db"


def check_target(target: Path, project_root: Path) -> Path:
    """Return the safe target path, or raise UnsafeTargetError.

    Only the parent folders are resolved. The file itself must not be a
    symlink, because resolving it would follow the link (e.g. to jobs.db).
    """
    expected = demo_db_path(project_root)
    target = Path(target)
    if target.is_symlink():
        raise UnsafeTargetError(f"{target} is a symlink; refusing to write through it")
    candidate = target.parent.resolve() / target.name
    if candidate != expected:
        raise UnsafeTargetError(f"Target must be exactly {expected}, got {candidate}")
    if candidate.exists() and not candidate.is_file():
        raise UnsafeTargetError(f"{candidate} exists but is not a regular file")
    return candidate


def remove_demo_files(target: Path) -> None:
    """Delete demo.db and SQLite's sidecar files for it. Call only after check_target."""
    for path in (target, *(target.with_name(target.name + s) for s in ("-journal", "-wal", "-shm"))):
        path.unlink(missing_ok=True)


# --- Fictional dataset ----------------------------------------------------------

@dataclass(frozen=True)
class Step:
    status: Status
    day: float          # days after the job was added
    note: str | None = None


@dataclass(frozen=True)
class DemoJob:
    company: str
    title: str
    added_days_ago: int
    fields: dict = field(default_factory=dict)
    steps: tuple[Step, ...] = ()


TAILOR, APPROVE, APPLY = S.TAILORED, S.APPROVED, S.APPLIED


def posting(slug: str, n: int) -> str:
    return f"https://careers.example.com/{slug}/{n}"


# Salaries are annual base pay (sales roles usually add commission on top).
DEMO_JOBS: tuple[DemoJob, ...] = (
    # --- offer ---
    DemoJob("Quillmoss Software", "Account Executive", 26,
            {"url": posting("quillmoss", 101), "work_arrangement": "remote", "location": "Remote",
             "salary_min": 75_000, "salary_max": 95_000, "source": "Company site"},
            (Step(TAILOR, 1, "Resume v3: emphasized quota attainment"), Step(APPROVE, 1.5), Step(APPLY, 2),
             Step(S.INTERVIEW, 8, "Phone screen booked"), Step(S.OFFER, 21, "Verbal offer"))),
    # --- interview, then rejected ---
    DemoJob("Brindlecove Analytics", "Sales Development Representative", 24,
            {"url": posting("brindlecove", 202), "work_arrangement": "hybrid", "location": "Riverton",
             "salary_min": 55_000, "salary_max": 65_000, "source": "Job board"},
            (Step(TAILOR, 1), Step(APPROVE, 2), Step(APPLY, 2.5),
             Step(S.INTERVIEW, 9, "Mock cold call with sales manager"),
             Step(S.REJECTED, 16, "Went with another candidate"))),
    # --- applied, then rejected ---
    DemoJob("Saltmarrow Logistics", "Inside Sales Representative", 22,
            {"url": posting("saltmarrow", 303), "work_arrangement": "onsite", "location": "Port Alder",
             "salary_min": 50_000, "salary_max": 60_000},
            (Step(TAILOR, 1), Step(APPROVE, 1.2), Step(APPLY, 2), Step(S.REJECTED, 12, "Form rejection email"))),
    # --- interview (active) ---
    DemoJob("Fernhollow Health", "Account Manager", 20,
            {"url": posting("fernhollow", 404), "work_arrangement": "remote", "location": "Remote",
             "salary_min": 65_000, "salary_max": 80_000, "source": "Referral"},
            (Step(TAILOR, 1, "Highlighted renewal and upsell results"), Step(APPROVE, 1.5), Step(APPLY, 2),
             Step(S.INTERVIEW, 10, "Final-round panel next week"))),
    DemoJob("Copperloom Studio", "Business Development Representative", 18,
            {"url": posting("copperloom", 505), "work_arrangement": "hybrid", "location": "Riverton"},
            (Step(TAILOR, 1), Step(APPROVE, 3), Step(APPLY, 3.5), Step(S.INTERVIEW, 12, "Recruiter call"))),
    # --- applied (waiting) ---
    DemoJob("Pebblewick Games", "Customer Success Manager", 15,
            {"url": posting("pebblewick", 606), "work_arrangement": "onsite", "location": "Lakeside",
             "source": "Job board"},
            (Step(TAILOR, 1), Step(APPROVE, 2), Step(APPLY, 2.5))),
    DemoJob("Hazelrook Systems", "Sales Engineer", 12,
            {"url": posting("hazelrook", 707), "work_arrangement": "remote", "location": "Remote",
             "salary_min": 95_000, "salary_max": 120_000},
            (Step(TAILOR, 0.5), Step(APPROVE, 1), Step(APPLY, 1.2))),
    DemoJob("Mistvale Energy", "Account Executive, SMB", 10,
            {"url": posting("mistvale", 808), "work_arrangement": "hybrid", "location": "Port Alder"},
            (Step(TAILOR, 1), Step(APPROVE, 2, "Tweaked summary"), Step(APPLY, 2.2))),
    # --- approved (ready to apply), one with a back-and-forth in history ---
    DemoJob("Glimmerfold AI", "Sales Development Representative", 9,
            {"url": posting("glimmerfold", 909), "work_arrangement": "remote", "location": "Remote"},
            (Step(TAILOR, 1), Step(APPROVE, 2), Step(TAILOR, 3, "Added pipeline and meetings-booked numbers"),
             Step(APPROVE, 4))),
    DemoJob("Wrenfield Education", "Account Manager", 6,
            {"url": posting("wrenfield", 111), "work_arrangement": "onsite", "location": "Lakeside",
             "salary_min": 60_000, "salary_max": 72_000},
            (Step(TAILOR, 1), Step(APPROVE, 2))),
    # --- tailored (awaiting review) ---
    DemoJob("Oakspindle Labs", "Customer Success Manager", 5,
            {"url": posting("oakspindle", 222), "work_arrangement": "hybrid", "location": "Riverton"},
            (Step(TAILOR, 1),)),
    DemoJob("Ambercrest Mobility", "Account Executive", 4,
            {"url": posting("ambercrest", 333), "work_arrangement": "remote", "location": "Remote",
             "source": "Company site"},
            (Step(TAILOR, 1, "Emphasized new-territory growth"),)),
    # --- passed ---
    DemoJob("Thistlepoint Bank", "Senior Enterprise Account Executive", 8,
            {"url": posting("thistlepoint", 444), "work_arrangement": "onsite", "location": "Port Alder",
             "notes": "Needs 8+ years of closing experience"},
            (Step(S.PASSED, 0.5, "Too senior for now"),)),
    # --- found (just saved) ---
    DemoJob("Driftmere Retail", "Inside Sales Representative", 3,
            {"url": posting("driftmere", 555), "work_arrangement": "hybrid", "location": "Lakeside"}),
    DemoJob("Lumenpike Security", "Sales Development Representative", 2,
            {"url": posting("lumenpike", 666), "work_arrangement": "remote", "location": "Remote",
             "salary_min": 50_000, "salary_max": 60_000}),
    DemoJob("Bramblewood Media", "Business Development Representative", 1,
            {"url": posting("bramblewood", 777), "work_arrangement": "onsite", "location": "Riverton"}),
)


# --- Build ----------------------------------------------------------------------

def build_demo_db(
    target: Path | None = None,
    *,
    project_root: Path = db.PROJECT_ROOT,
    anchor: datetime = ANCHOR,
) -> dict[Status, int]:
    """Delete and rebuild the demo database. Returns current status counts."""
    target = check_target(target if target is not None else demo_db_path(project_root), project_root)
    remove_demo_files(target)

    conn = db.connect(target)
    try:
        for job_spec in DEMO_JOBS:
            added = anchor - timedelta(days=job_spec.added_days_ago)
            job = repo.add_job(conn, job_spec.company, job_spec.title, now=added, **job_spec.fields)
            for step in job_spec.steps:
                repo.update_status(conn, job.id, step.status, step.note,
                                   now=added + timedelta(days=step.day))
        return repo.current_status_counts(conn)
    finally:
        conn.close()


def main(target: Path | None = None, *, project_root: Path = db.PROJECT_ROOT) -> int:
    try:
        counts = build_demo_db(target, project_root=project_root)
    except UnsafeTargetError as e:
        print(f"Refusing to run: {e}", file=sys.stderr)
        return 2
    summary = ", ".join(f"{status.value} {n}" for status, n in counts.items() if n)
    print(f"Built data/demo.db with {sum(counts.values())} fictional jobs ({summary}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
