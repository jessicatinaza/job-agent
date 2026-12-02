"""Properties of the status transition rules."""

from job_agent.tracker.models import ALLOWED_TRANSITIONS, Status, can_transition, next_statuses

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
