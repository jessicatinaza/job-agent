"""Properties of the status transition rules and derived numbers."""

import math
from fractions import Fraction

import pytest

from job_agent.tracker.models import (
    ACTIVE_STATUSES,
    ALLOWED_TRANSITIONS,
    TERMINAL_STATUSES,
    Status,
    can_transition,
    interview_rate,
    next_statuses,
)

S = Status


def sources_of(target: Status) -> set[Status]:
    """Every status that may move directly to `target`."""
    return {s for s, targets in ALLOWED_TRANSITIONS.items() if target in targets}


def test_every_status_has_rules() -> None:
    assert set(ALLOWED_TRANSITIONS) == set(S)


def test_applied_reachable_only_from_approved() -> None:
    # Intentionally independent of the table: the expected set is written by hand,
    # so an edit to ALLOWED_TRANSITIONS that opens another route to APPLIED (and
    # bypasses approval) fails here instead of being silently accepted.
    assert sources_of(S.APPLIED) == {S.APPROVED}


def test_rejected_reachable_only_after_applying() -> None:
    assert sources_of(S.REJECTED) == {S.APPLIED, S.INTERVIEW}


def test_passed_reachable_only_before_applying() -> None:
    assert sources_of(S.PASSED) == {S.FOUND, S.TAILORED, S.APPROVED}


def test_interview_only_from_applied_and_offer_only_from_interview() -> None:
    assert sources_of(S.INTERVIEW) == {S.APPLIED}
    assert sources_of(S.OFFER) == {S.INTERVIEW}


def test_terminal_statuses_have_no_exits() -> None:
    for status in (S.REJECTED, S.OFFER, S.PASSED):
        assert ALLOWED_TRANSITIONS[status] == frozenset()


def test_no_status_transitions_to_itself() -> None:
    for status in S:
        assert not can_transition(status, status)


def test_next_statuses_are_in_pipeline_order() -> None:
    assert next_statuses(S.TAILORED) == [S.FOUND, S.APPROVED, S.PASSED]
    assert next_statuses(S.OFFER) == []


# --- Derived numbers --------------------------------------------------------

def test_terminal_and_active_statuses_written_by_hand() -> None:
    # Hand-written like the APPLIED test above: a table edit that makes a final
    # status movable (or the reverse) must show up here.
    assert TERMINAL_STATUSES == {S.REJECTED, S.OFFER, S.PASSED}
    assert ACTIVE_STATUSES == (S.FOUND, S.TAILORED, S.APPROVED, S.APPLIED, S.INTERVIEW)


@pytest.mark.parametrize(
    ("interviewed", "applied", "expected"),
    [
        (1, 8, 13),   # 12.5% rounds up; round(12.5) would give 12
        (5, 8, 63),   # 62.5% rounds up; round(62.5) would give 62
        (3, 8, 38),   # 37.5% (round() agrees here: 38 is even)
        (1, 3, 33),   # 33.33...%
        (2, 3, 67),   # 66.66...%
        (0, 5, 0),
        (5, 5, 100),
        (4, 8, 50),   # exact
        (1, 7, 14),   # 14.28...%
    ],
)
def test_interview_rate_rounds_halves_up(interviewed: int, applied: int, expected: int) -> None:
    assert interview_rate(interviewed, applied) == expected


def test_interview_rate_differs_from_python_round_on_halves() -> None:
    assert round(100 * 1 / 8) == 12  # documents why round() isn't used
    assert interview_rate(1, 8) == 13


def test_interview_rate_is_none_before_any_application() -> None:
    assert interview_rate(0, 0) is None


@pytest.mark.parametrize(("interviewed", "applied"), [(-1, 3), (1, -3), (4, 3)])
def test_interview_rate_rejects_impossible_counts(interviewed: int, applied: int) -> None:
    with pytest.raises(ValueError):
        interview_rate(interviewed, applied)


def test_interview_rate_matches_exact_half_up_for_small_counts() -> None:
    for applied in range(1, 60):
        for interviewed in range(applied + 1):
            exact = math.floor(Fraction(100 * interviewed, applied) + Fraction(1, 2))
            assert interview_rate(interviewed, applied) == exact, (interviewed, applied)
