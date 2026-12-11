"""U-7 (B8): which PBS has no schedule on a date, and why (pure)."""

from datetime import date

from app.shared.schedule_coverage import CoverageStatus as S
from app.shared.schedule_coverage import Span, coverage_on

D = date
DAY = D(2026, 12, 4)


def test_a_pbs_with_no_assignment_at_all_is_never_assigned_and_unscheduled():
    c = coverage_on([], DAY)
    assert (c.status, c.unscheduled, c.next_start, c.last_end) == (
        S.NEVER_ASSIGNED,
        True,
        None,
        None,
    )


def test_an_open_ended_or_closed_range_covers_its_inclusive_bounds():
    assert coverage_on([Span(D(2026, 12, 4), None)], DAY).status is S.COVERED  # starts today
    assert (
        coverage_on([Span(D(2026, 1, 1), D(2026, 12, 4))], DAY).status is S.COVERED
    )  # ends today (inclusive)
    assert coverage_on([Span(D(2026, 1, 1), D(2026, 12, 4))], D(2026, 12, 5)).status is S.ENDED
    assert (
        coverage_on([Span(D(2026, 12, 5), None)], DAY).status is S.STARTS_LATER
    )  # starts tomorrow
    assert coverage_on([Span(D(2026, 1, 1), None)], DAY).unscheduled is False


def test_not_covered_dates_say_why_and_when_it_changes():
    later = coverage_on([Span(D(2027, 1, 1), None), Span(D(2027, 6, 1), None)], DAY)
    assert (later.status, later.next_start, later.last_end) == (
        S.STARTS_LATER,
        D(2027, 1, 1),
        None,
    )  # the earliest start
    ended = coverage_on(
        [Span(D(2025, 1, 1), D(2025, 6, 30)), Span(D(2025, 7, 1), D(2026, 3, 31))], DAY
    )
    assert (ended.status, ended.next_start, ended.last_end) == (
        S.ENDED,
        None,
        D(2026, 3, 31),
    )  # the latest end
    gap = coverage_on([Span(D(2025, 1, 1), D(2026, 3, 31)), Span(D(2027, 1, 1), None)], DAY)
    assert (gap.status, gap.next_start, gap.last_end) == (S.GAP, D(2027, 1, 1), D(2026, 3, 31))


def test_one_covering_range_among_many_is_enough_and_the_order_of_ranges_does_not_matter():
    spans = [
        Span(D(2027, 1, 1), None),
        Span(D(2025, 1, 1), D(2026, 1, 1)),
        Span(D(2026, 6, 1), D(2026, 12, 31)),
    ]
    assert coverage_on(spans, DAY).status is S.COVERED
    assert coverage_on(list(reversed(spans)), DAY).status is S.COVERED
    assert coverage_on(iter(spans), DAY).status is S.COVERED  # any iterable


def test_a_date_is_judged_on_its_own_not_on_today():
    spans = [Span(D(2026, 12, 10), None)]
    assert coverage_on(spans, D(2026, 12, 9)).status is S.STARTS_LATER
    assert coverage_on(spans, D(2026, 12, 10)).status is S.COVERED
