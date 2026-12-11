"""U-12 (B7): reconstruct TOU assignments as known at an instant (pure)."""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.shared import assignment_history as ah
from app.shared.assignment_history import HistoryEvent

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def ev(aid, no, event, pbs, ver, frm, to, mins):
    return HistoryEvent(aid, no, event, pbs, ver, frm, to, T0 + timedelta(minutes=mins))


# assignment 1 (PBS 7): created open-ended at +0, ended 2027-03-31 at +10; assignment 2 (v2) created at +10; assignment 3 created at +20
# and cancelled at +30
LOG = [
    ev(1, 1, "CREATED", 7, 100, date(2026, 12, 1), None, 0),
    ev(1, 2, "ENDED", 7, 100, date(2026, 12, 1), date(2027, 3, 31), 10),
    ev(2, 1, "CREATED", 7, 200, date(2027, 4, 1), None, 10),
    ev(3, 1, "CREATED", 8, 100, date(2026, 12, 5), None, 20),
    ev(3, 2, "CANCELLED", 8, 100, date(2026, 12, 5), None, 30),
]


def known(minutes, pbs=None):
    return ah.assignments_as_known_at(LOG, T0 + timedelta(minutes=minutes), pbs)


def test_nothing_is_known_before_the_first_record():
    assert known(-1) == []


def test_an_assignment_is_known_in_the_state_it_had_at_that_instant():
    assert [(k.assignment_id, k.effective_to) for k in known(5)] == [
        (1, None)
    ]  # before it was ended
    assert [(k.assignment_id, k.effective_to) for k in known(10)] == [
        (1, date(2027, 3, 31)),
        (2, None),
    ]  # a record applies from its instant
    assert [(k.assignment_id) for k in known(25)] == [1, 2, 3]
    assert [(k.assignment_id) for k in known(30)] == [1, 2]  # cancelled assignments disappear


def test_later_changes_never_alter_an_earlier_reconstruction():
    short = ah.assignments_as_known_at(LOG[:2], T0 + timedelta(minutes=5))
    full = ah.assignments_as_known_at(LOG, T0 + timedelta(minutes=5))
    assert short == full


def test_one_pbs_can_be_selected_and_the_result_is_ordered():
    assert [k.assignment_id for k in known(25, pbs=7)] == [1, 2]
    assert [k.assignment_id for k in known(25, pbs=8)] == [3]
    assert [(k.pbs_id, k.effective_from) for k in known(25)] == sorted(
        (k.pbs_id, k.effective_from) for k in known(25)
    )


def test_the_assignment_covering_a_date_is_found_with_inclusive_bounds_and_gaps_are_none():
    k = known(15)
    assert (
        ah.assignment_on(k, 7, date(2027, 3, 31)).assignment_id == 1
    )  # the last day of the first assignment
    assert (
        ah.assignment_on(k, 7, date(2027, 4, 1)).assignment_id == 2
    )  # the day after belongs to the next one
    assert ah.assignment_on(k, 7, date(2026, 11, 30)) is None  # before any assignment: unscheduled
    assert ah.assignment_on(k, 99, date(2027, 1, 1)) is None


def test_overlapping_records_are_reported_not_guessed():
    clash = ah.assignments_as_known_at(
        [
            ev(1, 1, "CREATED", 7, 1, date(2026, 1, 1), None, 0),
            ev(2, 1, "CREATED", 7, 2, date(2026, 6, 1), None, 0),
        ],
        T0 + timedelta(minutes=1),
    )
    with pytest.raises(ah.AmbiguousAssignmentError):
        ah.assignment_on(clash, 7, date(2026, 7, 1))


def test_naive_instants_are_refused():
    with pytest.raises(ValueError):
        ah.assignments_as_known_at(LOG, datetime(2026, 12, 1, 9, 5))
