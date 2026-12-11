"""U-4 (approved 2026-12-03): every minute is classified by ITS OWN Asia/Dhaka calendar date.

Covers the register's required cases: normal weekday, weekend, national holiday, a period crossing INTO a holiday, crossing OUT of
a holiday, and crossing several TOU boundaries, plus a per-minute property test and the non-midnight (19:30) operational day.
Fixtures are labelled test data only (the engine has no default band ranges).
"""

import random
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.shared.tou import (
    DayType,
    HolidayDateBasis,
    Provenance,
    TimeBand,
    TouCategory,
    TouScheduleVersion,
    classify_interval,
)

DHAKA = ZoneInfo("Asia/Dhaka")
N, H = DayType.NORMAL, DayType.HOLIDAY
PEAK, OFF, SUPER = TouCategory.PEAK, TouCategory.OFF_PEAK, TouCategory.SUPER_OFF_PEAK
NORMAL, OVERRIDE, FALLBACK = (
    Provenance.NORMAL,
    Provenance.HOLIDAY_OVERRIDE,
    Provenance.NORMAL_FALLBACK,
)


def band(day_type, category, start_h, end_h):
    return TimeBand(day_type, category, start_h * 60, ((end_h - start_h) % 24 or 24) * 60)


NORMAL_BANDS = (band(N, SUPER, 23, 6), band(N, OFF, 6, 17), band(N, PEAK, 17, 23))
HOLIDAY_BANDS = (band(H, SUPER, 0, 12), band(H, OFF, 12, 24))
WITH_HOLIDAY_BANDS = TouScheduleVersion(1, NORMAL_BANDS + HOLIDAY_BANDS)
NO_HOLIDAY_BANDS = TouScheduleVersion(2, NORMAL_BANDS)
BASIS = HolidayDateBasis.MINUTE_DATE
FRI, SAT, SUN, MON = date(2026, 3, 6), date(2026, 3, 7), date(2026, 3, 8), date(2026, 3, 9)


def at(day, h=0, m=0):
    return datetime(day.year, day.month, day.day, h, m, tzinfo=DHAKA)


def cls(start, end, sched=WITH_HOLIDAY_BANDS, holidays=frozenset()):
    return classify_interval(start, end, sched, holiday_basis=BASIS, holidays=holidays)


def shape(c):
    return [
        (s.start_at.strftime("%a %H:%M"), s.end_at.strftime("%a %H:%M"), s.category, s.provenance)
        for s in c.segments
    ]


def test_a_normal_weekday_a_weekend_and_a_national_holiday_each_use_their_own_bands():
    weekday = cls(at(MON, 8), at(MON, 9))
    weekend = cls(at(SAT, 8), at(SAT, 9))  # weekends use the same bands (policy SAME)
    holiday = cls(at(MON, 8), at(MON, 9), holidays={MON})
    assert (weekday.category, weekend.category, holiday.category) == (OFF, OFF, SUPER)
    assert [
        s.provenance for s in (weekday.segments[0], weekend.segments[0], holiday.segments[0])
    ] == [NORMAL, NORMAL, OVERRIDE]
    assert (
        cls(at(SAT, 8), at(SAT, 9), holidays={SAT}).segments[0].provenance is OVERRIDE
    )  # a holiday on a weekend


def test_a_period_crossing_into_a_holiday_switches_bands_at_midnight_not_at_the_start_date():
    c = cls(at(FRI, 22, 30), at(SAT, 1, 30), holidays={SAT})
    assert shape(c) == [
        ("Fri 22:30", "Fri 23:00", PEAK, NORMAL),
        ("Fri 23:00", "Sat 00:00", SUPER, NORMAL),
        ("Sat 00:00", "Sat 01:30", SUPER, OVERRIDE),
    ]
    assert c.is_mixed and c.has_holiday_override


def test_a_period_crossing_out_of_a_holiday_switches_back_at_midnight():
    c = cls(at(FRI, 22, 30), at(SAT, 1, 30), holidays={FRI})
    assert shape(c) == [
        ("Fri 22:30", "Sat 00:00", OFF, OVERRIDE),
        ("Sat 00:00", "Sat 01:30", SUPER, NORMAL),
    ]


def test_without_holiday_bands_the_holiday_side_falls_back_to_normal_and_says_so_per_minute():
    c = cls(at(FRI, 22, 30), at(SAT, 1, 30), sched=NO_HOLIDAY_BANDS, holidays={SAT})
    assert shape(c) == [
        ("Fri 22:30", "Fri 23:00", PEAK, NORMAL),
        ("Fri 23:00", "Sat 00:00", SUPER, NORMAL),
        ("Sat 00:00", "Sat 01:30", SUPER, FALLBACK),
    ]
    assert c.has_fallback and not c.has_holiday_override


def test_an_interval_crossing_several_tou_boundaries_and_midnight_splits_at_every_one():
    c = cls(at(FRI, 16, 30), at(SAT, 7, 30), holidays={SAT})
    assert shape(c) == [
        ("Fri 16:30", "Fri 17:00", OFF, NORMAL),
        ("Fri 17:00", "Fri 23:00", PEAK, NORMAL),
        ("Fri 23:00", "Sat 00:00", SUPER, NORMAL),
        ("Sat 00:00", "Sat 07:30", SUPER, OVERRIDE),
    ]
    assert sum((s.end_at - s.start_at for s in c.segments), timedelta()) == timedelta(hours=15)


def test_the_holiday_calendar_never_leaks_across_midnight_in_either_direction():
    both = cls(at(FRI, 23), at(SUN, 1), holidays={SAT})  # only the middle day is a holiday
    assert [(s.start_at.strftime("%a %H:%M"), s.provenance) for s in both.segments] == [
        ("Fri 23:00", NORMAL),
        ("Sat 00:00", OVERRIDE),
        ("Sat 12:00", OVERRIDE),
        ("Sun 00:00", NORMAL),
    ]  # the holiday bands split at 12:00
    none = cls(at(FRI, 23), at(SUN, 1), holidays={MON})
    assert {s.provenance for s in none.segments} == {NORMAL}


def test_a_non_midnight_operational_day_is_still_split_at_calendar_midnight_not_at_the_day_start():
    """A 19:30-to-19:30 operational day (designed, not yet enabled): the holiday decision still follows the calendar date."""
    c = cls(at(FRI, 19, 30), at(SAT, 19, 30), holidays={SAT})
    changes = [s.start_at.strftime("%a %H:%M") for s in c.segments if s.provenance is OVERRIDE][:1]
    assert changes == ["Sat 00:00"]
    assert all(s.provenance is NORMAL for s in c.segments if s.start_at < at(SAT))


def test_the_utc_date_never_decides_the_holiday():
    start = datetime(
        2026, 3, 6, 17, 30, tzinfo=ZoneInfo("UTC")
    )  # 23:30 Fri in Dhaka, still Friday in UTC
    c = classify_interval(
        start, start + timedelta(hours=1), WITH_HOLIDAY_BANDS, holiday_basis=BASIS, holidays={SAT}
    )
    assert [(s.start_at.strftime("%a %H:%M"), s.provenance) for s in c.segments] == [
        ("Fri 23:30", NORMAL),
        ("Sat 00:00", OVERRIDE),
    ]


def test_every_minute_agrees_with_an_independent_lookup_by_its_own_date_over_random_intervals():
    rng = random.Random(20261204)
    days = [date(2026, 3, 5) + timedelta(days=i) for i in range(6)]
    for _ in range(200):
        holidays = frozenset(d for d in days if rng.random() < 0.4)
        start = at(days[0]) + timedelta(minutes=rng.randrange(0, 3 * 1440))
        end = start + timedelta(minutes=rng.randrange(1, 2 * 1440))
        sched = rng.choice([WITH_HOLIDAY_BANDS, NO_HOLIDAY_BANDS])
        c = cls(start, end, sched, holidays)
        assert c.segments[0].start_at == start and c.segments[-1].end_at == end
        assert all(a.end_at == b.start_at for a, b in zip(c.segments, c.segments[1:], strict=False))
        for seg in c.segments:
            minute = seg.start_at
            while minute < seg.end_at:
                own_day = minute.astimezone(DHAKA).date()
                is_holiday = own_day in holidays
                day_type = H if is_holiday and sched.has_holiday_bands else N
                expected = next(
                    b.category
                    for b in sched.bands
                    if b.day_type is day_type
                    and (minute.hour * 60 + minute.minute - b.start_minute) % 1440
                    < b.duration_minutes
                )
                assert seg.category is expected, (minute, holidays)
                want = (
                    OVERRIDE
                    if is_holiday and sched.has_holiday_bands
                    else FALLBACK
                    if is_holiday
                    else NORMAL
                )
                assert seg.provenance is want, (minute, holidays)
                minute += timedelta(minutes=1)
