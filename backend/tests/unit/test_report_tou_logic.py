"""Pure TOU reporting rules: the (version, holiday, hour) -> bucket table is built with the real engine."""

from datetime import date

import pytest

from app.core.exceptions import Invalid
from app.features.reports import tou_logic as tl
from app.shared.tou import DayType, TimeBand, TouCategory, TouScheduleVersion

N, H = DayType.NORMAL, DayType.HOLIDAY
PEAK, OFF, SUPER = TouCategory.PEAK, TouCategory.OFF_PEAK, TouCategory.SUPER_OFF_PEAK


def version(vid: int, *bands: TimeBand) -> TouScheduleVersion:
    return TouScheduleVersion(version_id=vid, bands=bands)


def table(v: TouScheduleVersion) -> dict[tuple[bool, int], tuple[str, bool]]:
    return {(c.is_holiday, c.hour): (c.bucket, c.holiday_fallback) for c in tl.hour_table([v])}


# normal: super off-peak 23:00-06:00 (crosses midnight), off-peak 06:00-17:00, peak 17:00-23:00
NORMAL = (
    TimeBand(N, SUPER, 23 * 60, 7 * 60),
    TimeBand(N, OFF, 6 * 60, 11 * 60),
    TimeBand(N, PEAK, 17 * 60, 6 * 60),
)


def test_whole_hours_take_their_band_and_midnight_crossing_bands_cover_both_ends() -> None:
    t = table(version(1, *NORMAL))
    assert len(t) == 48
    assert t[(False, 0)] == ("SUPER_OFF_PEAK", False) and t[(False, 5)] == ("SUPER_OFF_PEAK", False)
    assert t[(False, 6)] == ("OFF_PEAK", False) and t[(False, 16)] == ("OFF_PEAK", False)
    assert t[(False, 17)] == ("PEAK", False) and t[(False, 22)] == ("PEAK", False)
    assert t[(False, 23)] == ("SUPER_OFF_PEAK", False)


def test_an_hour_split_by_a_band_boundary_is_mixed_never_allocated() -> None:
    v = version(2, TimeBand(N, OFF, 0, 17 * 60 + 30), TimeBand(N, PEAK, 17 * 60 + 30, 6 * 60 + 30))
    t = table(v)
    assert t[(False, 17)] == ("MIXED", False)
    assert t[(False, 16)] == ("OFF_PEAK", False) and t[(False, 18)] == ("PEAK", False)


def test_holiday_uses_holiday_bands_when_present_and_flags_the_normal_fallback_otherwise() -> None:
    with_holiday = table(version(3, *NORMAL, TimeBand(H, OFF, 0, 1440)))
    assert with_holiday[(True, 18)] == ("OFF_PEAK", False)  # override
    assert with_holiday[(False, 18)] == ("PEAK", False)
    without = table(version(4, *NORMAL))
    assert without[(True, 18)] == ("PEAK", True)  # NORMAL bands applied, marked as fallback
    assert without[(False, 18)] == ("PEAK", False)


def test_every_version_gets_its_own_rows() -> None:
    rows = tl.hour_table(
        [version(5, TimeBand(N, PEAK, 0, 1440)), version(6, TimeBand(N, OFF, 0, 1440))]
    )
    assert {(r.version_id, r.bucket) for r in rows} == {(5, "PEAK"), (6, "OFF_PEAK")}
    assert len(rows) == 96


def test_the_table_is_per_clock_hour_and_no_longer_depends_on_the_period_length() -> None:
    """Task 10: reports classify clock hours built from any grid (GATE-2), so the 60-minute refusal is gone."""
    assert not hasattr(tl, "ProfileNotSupported") and not hasattr(tl, "PERIOD_MINUTES")
    half = tl.hour_table([version(7, TimeBand(N, PEAK, 0, 30), TimeBand(N, OFF, 30, 1410))])
    assert {r.hour: r.bucket for r in half if not r.is_holiday}[
        0
    ] == "MIXED"  # a 30-minute peak inside hour 0: not allocated


def test_validation_of_grain_and_range() -> None:
    tl.validate("SUMMARY", date(2026, 1, 1), date(2026, 12, 31))
    tl.validate("HOUR_OF_DAY", date(2025, 1, 1), date(2025, 12, 31))
    with pytest.raises(Invalid, match="at most 366"):
        tl.validate("DAILY", date(2025, 1, 1), date(2026, 1, 2))
    with pytest.raises(Invalid, match="before"):
        tl.validate("DAILY", date(2026, 1, 2), date(2026, 1, 1))
    with pytest.raises(Invalid, match="Unknown grain"):
        tl.validate("HOURLY", date(2026, 1, 1), date(2026, 1, 1))
    assert tl.BUCKETS == ("PEAK", "OFF_PEAK", "SUPER_OFF_PEAK", "MIXED", "UNCLASSIFIED")
