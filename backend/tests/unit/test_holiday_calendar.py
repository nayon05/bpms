"""U-9 (B5): the versioned national holiday calendar: pure replay and the retroactive-change rule."""

from datetime import date

import pytest

from app.shared import holiday_calendar as c
from app.shared.holiday_calendar import ADD, REVOKE, CalendarEvent

D = date


def ev(no, action, entry, day):
    return CalendarEvent(no, action, entry, day)


# 1: +A(02-21)  2: +B(03-26)  3: -A  4: +A2 (02-21 re-added, new entry)  5: +C(12-16)
LOG = [
    ev(1, ADD, 10, D(2027, 2, 21)),
    ev(2, ADD, 11, D(2027, 3, 26)),
    ev(3, REVOKE, 10, D(2027, 2, 21)),
    ev(4, ADD, 12, D(2027, 2, 21)),
    ev(5, ADD, 13, D(2027, 12, 16)),
]


def test_a_calendar_that_never_changed_is_revision_zero_and_empty():
    assert c.latest_revision([]) == 0
    assert c.holiday_dates_as_of([], 0) == frozenset()
    with pytest.raises(c.UnknownRevisionError):
        c.holiday_dates_as_of([], 1)


def test_the_calendar_as_of_each_revision_is_reproducible():
    assert c.latest_revision(LOG) == 5
    assert c.holiday_dates_as_of(LOG, 0) == frozenset()
    assert c.holiday_dates_as_of(LOG, 1) == {D(2027, 2, 21)}
    assert c.holiday_dates_as_of(LOG, 2) == {D(2027, 2, 21), D(2027, 3, 26)}
    assert c.holiday_dates_as_of(LOG, 3) == {
        D(2027, 3, 26)
    }  # a revoked date is gone from that revision on
    assert c.holiday_dates_as_of(LOG, 4) == {
        D(2027, 2, 21),
        D(2027, 3, 26),
    }  # re-added by a NEW entry
    assert c.holiday_dates_as_of(LOG, 5) == {D(2027, 2, 21), D(2027, 3, 26), D(2027, 12, 16)}


def test_an_older_revision_is_never_changed_by_later_amendments():
    before = c.holiday_dates_as_of(LOG[:2], 2)
    after = c.holiday_dates_as_of(LOG, 2)  # same revision, longer log
    assert before == after == {D(2027, 2, 21), D(2027, 3, 26)}


def test_active_entries_carry_their_ids_and_the_input_order_does_not_matter():
    assert c.active_entries_as_of(list(reversed(LOG)), 4) == {
        11: D(2027, 3, 26),
        12: D(2027, 2, 21),
    }


def test_unknown_or_negative_revisions_and_actions_are_refused():
    for bad in (6, 99, -1):
        with pytest.raises(c.UnknownRevisionError):
            c.active_entries_as_of(LOG, bad)
    with pytest.raises(ValueError):
        c.active_entries_as_of([ev(1, "RENAME", 1, D(2027, 1, 1))], 1)


def test_a_change_to_today_or_a_past_date_is_retroactive():
    today = D(2026, 12, 4)
    assert c.is_retroactive(D(2026, 12, 3), today) and c.is_retroactive(today, today)
    assert not c.is_retroactive(D(2026, 12, 5), today)


def test_a_retroactive_change_needs_an_explicit_reason_and_a_future_one_does_not():
    today = D(2026, 12, 4)
    for reason in (None, "", "   ", "\n\t"):
        assert "retroactive" in (c.retroactive_reason_problem(D(2026, 12, 4), today, reason) or "")
        assert "retroactive" in (c.retroactive_reason_problem(D(2026, 1, 1), today, reason) or "")
    assert c.retroactive_reason_problem(D(2026, 12, 4), today, "gazette notice 14/2026") is None
    for reason in (None, "", "   "):
        assert c.retroactive_reason_problem(D(2026, 12, 5), today, reason) is None
