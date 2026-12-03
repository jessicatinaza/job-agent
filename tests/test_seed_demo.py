"""Tests for scripts/seed_demo.py.

Every test passes a temporary directory as the "project root", so the script's
target is <tmp>/data/demo.db. Nothing here touches the real data/ folder.
"""

from __future__ import annotations

import importlib.util
import sqlite3
import sys
from datetime import timedelta
from pathlib import Path

import pytest

from job_agent.tracker import db
from job_agent.tracker import repository as repo
from job_agent.tracker.models import Status, can_transition

S = Status
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "seed_demo.py"

# scripts/ isn't a package, so load the script as a module by file path. It must
# be registered in sys.modules before running: @dataclass looks the module up there.
_spec = importlib.util.spec_from_file_location("seed_demo", SCRIPT)
seed_demo = importlib.util.module_from_spec(_spec)
sys.modules["seed_demo"] = seed_demo
_spec.loader.exec_module(seed_demo)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A fake project root with a fake 'real' database that must never change."""
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "jobs.db").write_bytes(b"REAL DATA - DO NOT TOUCH")
    return tmp_path


def real_db_untouched(root: Path) -> bool:
    return (root / "data" / "jobs.db").read_bytes() == b"REAL DATA - DO NOT TOUCH"


def dump(path: Path) -> tuple[list, list]:
    """Everything in a demo database, as plain values, for comparison."""
    conn = db.connect(path)
    try:
        jobs = repo.list_jobs(conn)
        history = [repo.get_history(conn, j.id) for j in jobs]
        return jobs, history
    finally:
        conn.close()


# --- Target safety --------------------------------------------------------------

def test_default_target_for_real_project_is_data_demo_db() -> None:
    assert seed_demo.demo_db_path(db.PROJECT_ROOT) == db.PROJECT_ROOT.resolve() / "data" / "demo.db"


@pytest.mark.parametrize(
    "relative",
    ["data/jobs.db", "demo.db", "other/demo.db", "data/demo.sqlite", "data/sub/demo.db", "data/../demo.db"],
)
def test_refuses_any_other_target(root: Path, relative: str, capsys) -> None:
    target = root / relative
    assert seed_demo.main(target, project_root=root) == 2
    assert "Refusing to run" in capsys.readouterr().err
    assert real_db_untouched(root)
    assert not (root / "data" / "demo.db").exists()
    if relative != "data/jobs.db":
        assert not target.exists()


def test_refuses_symlink_named_demo_db(root: Path, capsys) -> None:
    link = root / "data" / "demo.db"
    link.symlink_to(root / "data" / "jobs.db")
    assert seed_demo.main(link, project_root=root) == 2
    assert "symlink" in capsys.readouterr().err
    assert real_db_untouched(root)
    assert link.is_symlink()  # not deleted either


def test_build_function_checks_target_too(root: Path) -> None:
    """Defense in depth: calling build_demo_db directly is also guarded."""
    with pytest.raises(seed_demo.UnsafeTargetError):
        seed_demo.build_demo_db(root / "data" / "jobs.db", project_root=root)
    assert real_db_untouched(root)


def test_ignores_job_agent_db_env_var(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stray = root / "data" / "jobs.db"
    monkeypatch.setenv(db.DB_ENV_VAR, str(stray))
    assert seed_demo.main(project_root=root) == 0
    assert (root / "data" / "demo.db").is_file()
    assert real_db_untouched(root)


# --- Dataset contents -----------------------------------------------------------

@pytest.fixture
def demo(root: Path) -> Path:
    assert seed_demo.main(project_root=root) == 0
    return root / "data" / "demo.db"


def test_every_status_is_present(demo: Path) -> None:
    conn = db.connect(demo)
    counts = repo.current_status_counts(conn)
    conn.close()
    assert all(counts[s] >= 1 for s in S), counts
    assert counts[S.OFFER] == 1


def test_counts_add_up(demo: Path) -> None:
    conn = db.connect(demo)
    current = repo.current_status_counts(conn)
    ever = repo.ever_reached_counts(conn)
    jobs = repo.list_jobs(conn)
    conn.close()

    assert sum(current.values()) == len(jobs) == len(seed_demo.DEMO_JOBS)
    assert ever[S.FOUND] == len(jobs)  # every job starts as found
    # Everything past "applied" must have applied first.
    assert ever[S.APPLIED] >= current[S.APPLIED] + current[S.INTERVIEW] + current[S.OFFER] + current[S.REJECTED]
    # At least one interview ended in rejection, so ever > currently interviewing + offers.
    assert ever[S.INTERVIEW] > current[S.INTERVIEW] + current[S.OFFER]


def test_includes_interview_then_rejected_and_passed(demo: Path) -> None:
    jobs, histories = dump(demo)
    paths = {j.company: [h.to_status for h in hist] for j, hist in zip(jobs, histories)}
    assert any(p[-1] == S.REJECTED and S.INTERVIEW in p for p in paths.values())
    assert any(p[-1] == S.PASSED for p in paths.values())


def test_history_is_valid_backdated_utc(demo: Path) -> None:
    jobs, histories = dump(demo)
    all_times = [h.changed_at for hist in histories for h in hist]
    assert all(t.utcoffset() == timedelta(0) for t in all_times)
    assert max(all_times) <= seed_demo.ANCHOR
    assert max(all_times) - min(all_times) >= timedelta(days=14)  # spread across weeks

    for hist in histories:
        assert hist[0].from_status is None and hist[0].to_status == S.FOUND
        for earlier, later in zip(hist, hist[1:]):
            assert earlier.changed_at <= later.changed_at
            assert later.from_status == earlier.to_status
            assert can_transition(later.from_status, later.to_status)


def test_data_is_fictional(demo: Path) -> None:
    jobs, _ = dump(demo)
    for job in jobs:
        assert job.url is None or job.url.startswith("https://careers.example.com/")
        assert job.contact_name is None and job.contact_email is None
    assert len({j.company for j in jobs}) == len(jobs)


# --- Idempotence ----------------------------------------------------------------

def test_running_twice_gives_identical_result(root: Path) -> None:
    demo = root / "data" / "demo.db"
    assert seed_demo.main(project_root=root) == 0
    first = dump(demo)

    # Add a stray job, then rebuild: it must be gone and everything else identical.
    conn = db.connect(demo)
    repo.add_job(conn, "Stray Co", "Leftover")
    conn.close()

    assert seed_demo.main(project_root=root) == 0
    assert dump(demo) == first
    assert real_db_untouched(root)


def test_rebuild_removes_sqlite_sidecar_files(root: Path) -> None:
    demo = root / "data" / "demo.db"
    stale = demo.with_name("demo.db-journal")
    stale.write_bytes(b"stale")
    assert seed_demo.main(project_root=root) == 0
    assert not stale.exists()
    with sqlite3.connect(demo) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
