from datetime import date

import pytest

from app.core.exceptions import Conflict
from app.features.network_assignments.planning import AssignmentView as A
from app.features.network_assignments.planning import plan_reassignment, ranges_overlap

D = date


def test_open_ended_is_closed_the_day_before() -> None:
    plan = plan_reassignment([A(1, 10, D(2026, 1, 1), None)], 20, D(2026, 4, 1))
    assert (plan.truncate_id, plan.truncate_to, plan.new_from, plan.new_to) == (
        1,
        D(2026, 3, 31),
        D(2026, 4, 1),
        None,
    )


def test_finite_current_assignment_is_truncated() -> None:
    plan = plan_reassignment([A(1, 10, D(2026, 1, 1), D(2026, 12, 31))], 20, D(2026, 6, 15))
    assert plan.truncate_to == D(2026, 6, 14)


def test_same_pbs_and_same_start_rejected() -> None:
    with pytest.raises(Conflict):
        plan_reassignment([A(1, 10, D(2026, 1, 1), None)], 10, D(2026, 4, 1))
    with pytest.raises(Conflict):
        plan_reassignment([A(1, 10, D(2026, 4, 1), None)], 20, D(2026, 4, 1))


def test_gap_means_nothing_to_truncate() -> None:
    plan = plan_reassignment([A(1, 10, D(2026, 1, 1), D(2026, 2, 28))], 20, D(2026, 4, 1))
    assert plan.truncate_id is None


def test_later_assignment_blocks_open_ended_but_not_bounded_new_period() -> None:
    later = A(2, 30, D(2026, 9, 1), None)
    cur = A(1, 10, D(2026, 1, 1), D(2026, 8, 31))
    with pytest.raises(Conflict):
        plan_reassignment([cur, later], 20, D(2026, 4, 1))
    ok = plan_reassignment([cur, later], 20, D(2026, 4, 1), D(2026, 8, 31))
    assert ok.truncate_id == 1


def test_inverted_new_range_rejected() -> None:
    with pytest.raises(Conflict):
        plan_reassignment([], 20, D(2026, 4, 1), D(2026, 3, 1))


def test_overlap_semantics_are_inclusive_and_adjacent_is_fine() -> None:
    assert ranges_overlap(D(2026, 1, 1), D(2026, 3, 31), D(2026, 3, 31), None)
    assert not ranges_overlap(D(2026, 1, 1), D(2026, 3, 31), D(2026, 4, 1), None)
    assert ranges_overlap(D(2026, 1, 1), None, D(2030, 1, 1), D(2030, 2, 1))
