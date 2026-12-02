"""Shared pytest fixtures. Every test uses an in-memory database."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest

from job_agent.tracker import db


@pytest.fixture(autouse=True)
def _never_use_real_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any test that would fall back to the default path (data/jobs.db)."""

    def refuse() -> None:
        raise AssertionError("Tests must not open the default database; pass ':memory:'")

    monkeypatch.setattr(db, "default_db_path", refuse)


@pytest.fixture
def conn() -> Iterator:
    connection = db.connect(":memory:")
    yield connection
    connection.close()


class Clock:
    """Deterministic aware-UTC time: each call returns one minute later."""

    def __init__(self) -> None:
        self.current = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        self.current += timedelta(minutes=1)
        return self.current


@pytest.fixture
def clock() -> Clock:
    return Clock()
