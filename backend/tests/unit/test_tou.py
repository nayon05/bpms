"""TOU classification engine (PURE).

IMPORTANT: every band range below is a TEST FIXTURE chosen only to exercise the engine. They are NOT business
defaults and must never be copied into configuration: the real ranges are entered by the Super Admin.
"""

import ast
import dataclasses
import inspect
import os
import random
import time as time_module
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.shared import tou
from app.shared.operational_time import (
    IrregularOperationalDayError,
    NaiveDatetimeError,
    period_for_number,
)
from app.shared.tou import (
    Classification,
    DayType,
    HolidayDateBasis,
    InvalidIntervalError,
    ProblemKind,
    Provenance,
    TimeBand,
    TouCategory,
    TouScheduleVersion,
    TouValidationError,
    UnsupportedHolidayBasisError,
    classify_interval,
    classify_period,
    validate_bands,
)

DHAKA = ZoneInfo("Asia/Dhaka")
BASIS = HolidayDateBasis.MINUTE_DATE
SOURCE_PATH = Path(__file__).resolve().parents[2] / "app/shared/tou.py"
PEAK, OFF, SUPER = TouCategory.PEAK, TouCategory.OFF_PEAK, TouCategory.SUPER_OFF_PEAK
N, H = DayType.NORMAL, DayType.HOLIDAY


def hm(hour, minute=0) -> int:
    return hour * 60 + minute


def band(day_type, category, start, end) -> TimeBand:
    """Band from clock times (hours*60+minutes); `end` <= `start` means it crosses midnight; 1440 = end of day."""
    return TimeBand(day_type, category, start, (end - start) % 1440 or 1440)


def at(y, m, d, h=0, mi=0, s=0, us=0) -> datetime:
    return datetime(y, m, d, h, mi, s, us, tzinfo=DHAKA)


# FIXTURE schedule A: hour-aligned NORMAL bands; HOLIDAY override bands.
NORMAL_A = (
    band(N, SUPER, hm(23), hm(6)),
    band(N, OFF, hm(6), hm(17)),
    band(N, PEAK, hm(17), hm(23)),
)
HOLIDAY_A = (band(H, SUPER, 0, hm(12)), band(H, OFF, hm(12), 1440))
SCHED = TouScheduleVersion(7, NORMAL_A + HOLIDAY_A)
SCHED_NO_HOLIDAY = TouScheduleVersion(8, NORMAL_A)
# FIXTURE schedule B: a PEAK band starting at 17:30 (a boundary inside an hourly period).
HALF = TouScheduleVersion(
    9,
    (
        band(N, SUPER, hm(23), hm(6)),
        band(N, OFF, hm(6), hm(17, 30)),
        band(N, PEAK, hm(17, 30), hm(23)),
    ),
)
MON, FRI, SAT, SUN = date(2026, 3, 2), date(2026, 3, 6), date(2026, 3, 7), date(2026, 3, 8)


def cls(start, end, sched=SCHED, holidays=frozenset()):
    return classify_interval(start, end, sched, holiday_basis=BASIS, holidays=holidays)


def shape(c):
    return [(s.category, s.start_at, s.end_at, s.provenance) for s in c.segments]


def oracle(instant, sched, holiday=False):
    """Independent per-minute lookup straight from the band definitions (no use of the engine's pieces)."""
    local = instant.astimezone(DHAKA)
    minute = local.hour * 60 + local.minute
    day_type = H if holiday and sched.has_holiday_bands else N
    for b in sched.bands:
        if b.day_type is day_type and (minute - b.start_minute) % 1440 < b.duration_minutes:
            return b.category
    raise AssertionError("uncovered minute")


# ---- schedule validation ----------------------------------------------------------------------------------
def test_a_fully_covering_schedule_is_accepted_and_immutable():
    assert (
        SCHED.version_id == 7 and SCHED.has_holiday_bands and not SCHED_NO_HOLIDAY.has_holiday_bands
    )
    assert validate_bands(SCHED.bands) == ()
    with pytest.raises(dataclasses.FrozenInstanceError):
        SCHED.version_id = 1
    listed = TouScheduleVersion(1, list(NORMAL_A))  # a list is converted to a tuple
    assert isinstance(listed.bands, tuple)


def test_a_gap_is_reported_with_its_minutes():
    with pytest.raises(TouValidationError) as e:
        TouScheduleVersion(1, (band(N, SUPER, hm(23), hm(6)), band(N, OFF, hm(6), hm(17))))
    assert [(p.kind, p.day_type, p.from_minute, p.to_minute) for p in e.value.problems] == [
        (ProblemKind.GAP, N, hm(17), hm(23))
    ]


def test_an_overlap_is_reported_with_its_minutes():
    with pytest.raises(TouValidationError) as e:
        TouScheduleVersion(1, NORMAL_A + (band(N, OFF, hm(16), hm(18)),))
    assert [(p.kind, p.from_minute, p.to_minute) for p in e.value.problems] == [
        (ProblemKind.OVERLAP, hm(16), hm(18))
    ]


def test_a_gap_cannot_hide_behind_an_overlap_even_when_total_length_is_1440():
    bands = (
        band(N, SUPER, hm(0), hm(10)),
        band(N, OFF, hm(8), hm(18)),
        band(N, PEAK, hm(20), 1440),
    )  # 600+600+240 = 1440
    problems = validate_bands(bands)
    assert {(p.kind, p.from_minute, p.to_minute) for p in problems} == {
        (ProblemKind.OVERLAP, hm(8), hm(10)),
        (ProblemKind.GAP, hm(18), hm(20)),
    }


def test_normal_bands_are_mandatory_and_the_holiday_set_must_also_cover_the_day():
    assert [p.kind for p in validate_bands(HOLIDAY_A)] == [ProblemKind.MISSING_NORMAL]
    with pytest.raises(TouValidationError):
        TouScheduleVersion(1, HOLIDAY_A)
    partial = NORMAL_A + (band(H, SUPER, 0, hm(12)),)
    assert [(p.kind, p.day_type, p.from_minute, p.to_minute) for p in validate_bands(partial)] == [
        (ProblemKind.GAP, H, hm(12), 1440)
    ]


def test_a_single_all_day_band_and_a_midnight_crossing_complement_are_valid():
    assert TouScheduleVersion(1, (TimeBand(N, PEAK, 0, 1440),)).bands
    assert TouScheduleVersion(1, (band(N, SUPER, hm(22), hm(6)), band(N, OFF, hm(6), hm(22)))).bands
    assert [
        p.kind for p in validate_bands((TimeBand(N, PEAK, 0, 1440), TimeBand(N, OFF, hm(5), 60)))
    ] == [ProblemKind.OVERLAP]


@pytest.mark.parametrize(
    "start,duration", [(1440, 60), (-1, 60), (0, 0), (0, 1441), (True, 60), (0, True), ("0", 60)]
)
def test_malformed_bands_are_rejected(start, duration):
    with pytest.raises(TouValidationError):
        TimeBand(N, PEAK, start, duration)


def test_wrong_types_and_unsupported_timezone_are_rejected():
    with pytest.raises(TouValidationError):
        TimeBand("NORMAL", PEAK, 0, 60)
    with pytest.raises(TouValidationError):
        TimeBand(N, "PEAK", 0, 60)
    with pytest.raises(TouValidationError):
        TouScheduleVersion(1, NORMAL_A, timezone="UTC")
    with pytest.raises(TouValidationError):
        TouScheduleVersion(1, ("not a band",))
    with pytest.raises(TouValidationError):
        TouScheduleVersion(True, NORMAL_A)


def test_band_order_does_not_change_the_result():
    shuffled = TouScheduleVersion(7, tuple(reversed(NORMAL_A + HOLIDAY_A)))
    a, b = at(2026, 3, 2, 5), at(2026, 3, 3, 3)
    assert shape(cls(a, b, SCHED)) == shape(cls(a, b, shuffled))


# ---- classification: pure intervals, boundaries, splitting ---------------------------------------------------
def test_an_interval_inside_one_band_is_that_category():
    for h, expected in ((8, OFF), (18, PEAK), (2, SUPER), (23, SUPER)):
        c = cls(at(2026, 3, 2, h), at(2026, 3, 2, h, 59, 59, 999999))
        assert (c.classification.value, c.category, len(c.segments), c.is_mixed) == (
            expected.value,
            expected,
            1,
            False,
        )
        assert (
            c.segments[0].provenance is Provenance.NORMAL
            and c.segments[0].tou_schedule_version_id == 7
        )


def test_intervals_are_half_open_at_band_boundaries():
    assert (
        cls(at(2026, 3, 2, 16), at(2026, 3, 2, 17)).category is OFF
    )  # ends exactly where PEAK starts
    assert (
        cls(at(2026, 3, 2, 17), at(2026, 3, 2, 18)).category is PEAK
    )  # starts exactly where PEAK starts
    one_more = cls(at(2026, 3, 2, 16), at(2026, 3, 2, 17, 0, 0, 1))
    assert one_more.is_mixed and [s.category for s in one_more.segments] == [OFF, PEAK]
    assert one_more.segments[1].duration == timedelta(microseconds=1)
    assert (
        cls(at(2026, 3, 2, 6), at(2026, 3, 2, 17)).category is OFF
        and len(cls(at(2026, 3, 2, 6), at(2026, 3, 2, 17)).segments) == 1
    )


def test_a_period_crossing_a_boundary_is_split_into_actual_segments_and_is_mixed():
    c = cls(at(2026, 3, 2, 17), at(2026, 3, 2, 18), HALF)
    assert [(s.category, s.start_at, s.end_at) for s in c.segments] == [
        (OFF, at(2026, 3, 2, 17), at(2026, 3, 2, 17, 30)),
        (PEAK, at(2026, 3, 2, 17, 30), at(2026, 3, 2, 18)),
    ]
    assert c.classification is Classification.MIXED and c.category is None
    assert sum((s.duration for s in c.segments), timedelta()) == timedelta(
        hours=1
    )  # nothing is apportioned or lost


def test_an_interval_crossing_several_boundaries_has_one_segment_per_stretch():
    c = cls(at(2026, 3, 2, 16), at(2026, 3, 2, 23, 30))
    assert [(s.category, s.start_at.hour, s.end_at.hour) for s in c.segments] == [
        (OFF, 16, 17),
        (PEAK, 17, 23),
        (SUPER, 23, 23),
    ] and c.is_mixed


def test_a_midnight_crossing_band_is_one_merged_segment():
    c = cls(at(2026, 3, 2, 23), at(2026, 3, 3, 1))
    assert (c.classification, len(c.segments)) == (Classification.SUPER_OFF_PEAK, 1)
    assert (c.segments[0].start_at, c.segments[0].end_at) == (at(2026, 3, 2, 23), at(2026, 3, 3, 1))
    wide = cls(at(2026, 3, 2, 22), at(2026, 3, 3, 7))
    assert [(s.category, s.start_at, s.end_at) for s in wide.segments] == [
        (PEAK, at(2026, 3, 2, 22), at(2026, 3, 2, 23)),
        (SUPER, at(2026, 3, 2, 23), at(2026, 3, 3, 6)),
        (OFF, at(2026, 3, 3, 6), at(2026, 3, 3, 7)),
    ]


def test_two_whole_days_are_covered_exactly_with_the_midnight_band_merged_once():
    c = cls(at(2026, 3, 2), at(2026, 3, 4))
    assert [s.category for s in c.segments] == [SUPER, OFF, PEAK, SUPER, OFF, PEAK, SUPER]
    assert c.segments[0].start_at == at(2026, 3, 2) and c.segments[-1].end_at == at(2026, 3, 4)
    assert c.segments[3].start_at == at(2026, 3, 2, 23) and c.segments[3].end_at == at(
        2026, 3, 3, 6
    )


def test_segments_exactly_cover_random_intervals_and_agree_with_an_independent_oracle():
    rng = random.Random(20261128)
    base = at(2026, 3, 1)
    for _ in range(300):
        start = base + timedelta(
            seconds=rng.randrange(0, 4 * 86400), microseconds=rng.choice((0, 1, 999999))
        )
        end = start + timedelta(
            seconds=rng.randrange(1, 40 * 3600), microseconds=rng.choice((0, 1, 999999))
        )
        c = cls(start, end, SCHED)
        segs = c.segments
        assert segs[0].start_at == start and segs[-1].end_at == end
        assert all(
            a.end_at == b.start_at for a, b in zip(segs, segs[1:], strict=False)
        )  # no gap, no overlap
        for s in segs:
            assert s.start_at < s.end_at
            assert (
                oracle(s.start_at, SCHED)
                is s.category
                is oracle(s.end_at - timedelta(microseconds=1), SCHED)
            )
        for a, b in zip(segs, segs[1:], strict=False):
            assert (a.category, a.provenance) != (b.category, b.provenance)  # neighbours are merged
        assert c.is_mixed is (len({s.category for s in segs}) > 1)


# ---- weekends and holidays -------------------------------------------------------------------------------------
def test_weekends_use_the_same_bands_as_weekdays():
    def day_shape(d):
        c = cls(at(d.year, d.month, d.day, 4), at(d.year, d.month, d.day, 20))
        return [(s.category, s.start_at.time(), s.end_at.time(), s.provenance) for s in c.segments]

    assert day_shape(FRI) == day_shape(SAT) == day_shape(SUN) == day_shape(MON)
    assert all(s[3] is Provenance.NORMAL for s in day_shape(SAT))


def test_a_holiday_uses_the_override_bands_with_override_provenance():
    c = cls(at(2026, 3, 2, 8), at(2026, 3, 2, 13), SCHED, {MON})
    assert [(s.category, s.provenance) for s in c.segments] == [
        (SUPER, Provenance.HOLIDAY_OVERRIDE),
        (OFF, Provenance.HOLIDAY_OVERRIDE),
    ]
    assert c.has_holiday_override and not c.has_fallback and c.is_mixed
    assert (
        cls(at(2026, 3, 2, 8), at(2026, 3, 2, 13), SCHED).category is OFF
    )  # the same hours on a normal day
    assert (
        cls(at(2026, 3, 8, 8), at(2026, 3, 8, 9), SCHED, {SUN}).category is SUPER
    )  # a holiday on a weekend


def test_a_holiday_without_override_bands_falls_back_to_normal_and_says_so():
    c = cls(at(2026, 3, 2, 17), at(2026, 3, 2, 18), SCHED_NO_HOLIDAY, {MON})
    assert c.category is PEAK  # NOT super-off-peak: holidays are not blanket off-peak
    assert [s.provenance for s in c.segments] == [Provenance.NORMAL_FALLBACK]
    assert c.has_fallback and not c.has_holiday_override
    plain = cls(at(2026, 3, 2, 17), at(2026, 3, 2, 18), SCHED_NO_HOLIDAY)
    assert (
        plain.category is c.category
        and plain.segments[0].provenance is Provenance.NORMAL
        and not plain.has_fallback
    )


def test_provenance_changes_split_segments_even_when_the_category_is_the_same():
    c = cls(at(2026, 3, 2, 23), at(2026, 3, 3, 2), SCHED, {date(2026, 3, 3)})
    assert [(s.category, s.provenance, s.start_at, s.end_at) for s in c.segments] == [
        (SUPER, Provenance.NORMAL, at(2026, 3, 2, 23), at(2026, 3, 3)),
        (SUPER, Provenance.HOLIDAY_OVERRIDE, at(2026, 3, 3), at(2026, 3, 3, 2)),
    ]
    assert c.classification is Classification.SUPER_OFF_PEAK and c.has_holiday_override
    mixed = cls(at(2026, 3, 2, 22), at(2026, 3, 3, 2), SCHED, {date(2026, 3, 3)})
    assert mixed.is_mixed and [s.category for s in mixed.segments] == [PEAK, SUPER, SUPER]


def test_holidays_outside_the_interval_have_no_effect_and_any_collection_works():
    base = shape(cls(at(2026, 3, 2, 8), at(2026, 3, 2, 13)))
    for holidays in (
        {date(2026, 3, 5)},
        frozenset({date(2026, 3, 5)}),
        [date(2026, 3, 5)],
        (date(2026, 3, 5),),
    ):
        assert shape(cls(at(2026, 3, 2, 8), at(2026, 3, 2, 13), SCHED, holidays)) == base
    mutable = {MON, date(2026, 3, 9)}
    cls(at(2026, 3, 2, 8), at(2026, 3, 2, 13), SCHED, mutable)
    assert mutable == {MON, date(2026, 3, 9)}  # the caller's collection is untouched


def test_the_holiday_date_basis_is_a_required_explicit_choice():
    with pytest.raises(TypeError):
        classify_interval(at(2026, 3, 2, 8), at(2026, 3, 2, 9), SCHED)  # type: ignore[call-arg]
    for bad in ("MINUTE_DATE", None, "BAND_START_DATE"):
        with pytest.raises(UnsupportedHolidayBasisError):
            classify_interval(at(2026, 3, 2, 8), at(2026, 3, 2, 9), SCHED, holiday_basis=bad)  # type: ignore[arg-type]
    assert [m.value for m in HolidayDateBasis] == ["MINUTE_DATE"]  # U-4 approves exactly one basis


# ---- unclassified, inputs, timezones ------------------------------------------------------------------------------
def test_no_schedule_means_unclassified_with_no_segments():
    c = classify_interval(at(2026, 3, 2, 8), at(2026, 3, 2, 9), None, holiday_basis=BASIS)
    assert (c.classification, c.segments, c.tou_schedule_version_id, c.category) == (
        Classification.UNCLASSIFIED,
        (),
        None,
        None,
    )
    assert not c.is_mixed and not c.has_fallback and c.start_at == at(2026, 3, 2, 8)


def test_equivalent_instants_in_any_timezone_classify_identically():
    ref = shape(cls(at(2026, 3, 2, 16), at(2026, 3, 2, 18)))
    for tz in (UTC, ZoneInfo("America/New_York"), timezone(timedelta(hours=-5))):
        got = cls(at(2026, 3, 2, 16).astimezone(tz), at(2026, 3, 2, 18).astimezone(tz))
        assert shape(got) == ref
        assert all(s.start_at.tzinfo == DHAKA for s in got.segments)  # outputs are Asia/Dhaka-aware
    utc_day = cls(
        datetime(2026, 3, 1, 18, 0, tzinfo=UTC), datetime(2026, 3, 1, 19, 0, tzinfo=UTC)
    )  # 00:00-01:00 Dhaka Mar 2
    assert utc_day.category is SUPER and utc_day.start_at == at(2026, 3, 2, 0)


def test_the_holiday_is_judged_by_the_local_dhaka_date_not_the_utc_date():
    utc_start = datetime(2026, 3, 1, 19, 0, tzinfo=UTC)  # 2026-03-02 01:00 Dhaka
    c = cls(utc_start, utc_start + timedelta(hours=1), SCHED, {MON})
    assert c.segments[0].provenance is Provenance.HOLIDAY_OVERRIDE
    assert (
        cls(utc_start, utc_start + timedelta(hours=1), SCHED, {date(2026, 3, 1)})
        .segments[0]
        .provenance
        is Provenance.NORMAL
    )


def test_invalid_intervals_and_naive_datetimes_are_rejected():
    ok = at(2026, 3, 2, 8)
    with pytest.raises(NaiveDatetimeError):
        cls(datetime(2026, 3, 2, 8), ok + timedelta(hours=1))
    with pytest.raises(NaiveDatetimeError):
        cls(ok, datetime(2026, 3, 2, 9))
    for end in (ok, ok - timedelta(microseconds=1)):
        with pytest.raises(InvalidIntervalError):
            cls(ok, end)


def test_days_that_are_not_24_hours_long_are_rejected_like_in_the_operational_engine():
    with pytest.raises(IrregularOperationalDayError):
        cls(datetime(2009, 6, 19, 10, tzinfo=DHAKA), datetime(2009, 6, 19, 11, tzinfo=DHAKA))
    assert cls(
        datetime(2026, 3, 2, 10, tzinfo=DHAKA), datetime(2026, 3, 2, 11, tzinfo=DHAKA)
    ).segments
    # 2009-06-20 01:00 Dhaka (+07:00) is still 2009-06-19 in UTC: only the Dhaka calendar day decides which day is evaluated.
    after = cls(datetime(2009, 6, 20, 1, tzinfo=DHAKA), datetime(2009, 6, 20, 2, tzinfo=DHAKA))
    assert after.category is SUPER and after.segments[0].start_at.date() == date(2009, 6, 20)


def test_operational_periods_from_task_1_classify_without_any_allocation():
    counts: dict[Classification, int] = {}
    for n in range(1, 25):
        c = classify_period(period_for_number(MON, n), SCHED, holiday_basis=BASIS)
        counts[c.classification] = counts.get(c.classification, 0) + 1
    assert counts == {
        Classification.SUPER_OFF_PEAK: 7,
        Classification.OFF_PEAK: 11,
        Classification.PEAK: 6,
    }
    mixed = [
        n
        for n in range(1, 25)
        if classify_period(period_for_number(MON, n), HALF, holiday_basis=BASIS).is_mixed
    ]
    assert mixed == [
        18
    ]  # only 17:00-18:00 contains the 17:30 boundary; its energy would stay unallocated
    names = set(inspect.signature(classify_interval).parameters)
    assert names == {
        "start_at",
        "end_at",
        "schedule",
        "holiday_basis",
        "holidays",
    }  # no value / energy input exists


# ---- determinism, purity, immutability ---------------------------------------------------------------------------
def test_identical_inputs_give_identical_results():
    a, b = cls(at(2026, 3, 2, 16), at(2026, 3, 3, 8)), cls(at(2026, 3, 2, 16), at(2026, 3, 3, 8))
    assert a == b and hash(a) == hash(b)
    with pytest.raises(dataclasses.FrozenInstanceError):
        a.classification = Classification.PEAK
    with pytest.raises(dataclasses.FrozenInstanceError):
        a.segments[0].category = PEAK


def test_results_do_not_depend_on_the_machine_timezone():
    if not hasattr(time_module, "tzset"):
        pytest.skip("time.tzset is unavailable on this platform (static guard below still applies)")
    ref = shape(cls(at(2026, 3, 2, 16), at(2026, 3, 3, 8), SCHED, {date(2026, 3, 3)}))
    old = os.environ.get("TZ")
    try:
        for zone in ("UTC", "America/Los_Angeles", "Pacific/Kiritimati"):
            os.environ["TZ"] = zone
            time_module.tzset()
            assert (
                shape(cls(at(2026, 3, 2, 16), at(2026, 3, 3, 8), SCHED, {date(2026, 3, 3)})) == ref
            )
    finally:
        if old is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = old
        time_module.tzset()


def test_module_is_pure_by_static_inspection():
    tree = ast.parse(SOURCE_PATH.read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert imported <= {
        "__future__",
        "collections.abc",
        "dataclasses",
        "datetime",
        "enum",
        "zoneinfo",
        "app.shared.operational_time",
    }, imported
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            assert node.attr not in {
                "now",
                "utcnow",
                "today",
                "fromtimestamp",
                "localtime",
                "getenv",
                "environ",
            }, node.attr
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "astimezone"
        ):
            assert node.args or node.keywords, (
                "astimezone() without an argument uses the machine timezone"
            )
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {"open", "print", "input", "eval", "exec"}


def test_no_default_band_ranges_exist_in_the_module():
    assert not [n for n in dir(tou) if "DEFAULT" in n.upper() or n.upper().startswith("STANDARD")]
