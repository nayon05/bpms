"""Zone forecast aggregation rules (C6-R, ZF-1..ZF-4): pure logic, no database."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from app.features.forecasting.zone_logic import (
    PbsHourForecast,
    ZoneHourStatus,
    ZonePbs,
    aggregate_day,
    aggregate_hour,
    day_hours,
)

T = datetime(2026, 1, 10, 4, 0, tzinfo=UTC)  # 10:00 Asia/Dhaka
G = datetime(2026, 1, 10, 3, 0, tzinfo=UTC)
P1, P2, P3 = (
    ZonePbs(1, "PBS-1", "One", True),
    ZonePbs(2, "PBS-2", "Two", True),
    ZonePbs(3, "PBS-3", "Three", True),
)
OFF = ZonePbs(4, "PBS-4", "Four", False)


def fc(pbs: int, mw: str, model: int = 10) -> PbsHourForecast:
    return PbsHourForecast(pbs, Decimal(mw), model, G)


def test_all_available_is_the_complete_exact_sum() -> None:
    h = aggregate_hour(
        T, [P1, P2, P3], {1: fc(1, "100.125"), 2: fc(2, "150.250"), 3: fc(3, "0.001")}
    )
    assert h.status is ZoneHourStatus.COMPLETE and h.forecast_mw == Decimal("250.376")
    assert (h.available_pbs_count, h.total_pbs_count, h.missing) == (3, 3, ())


def test_the_owner_example_one_missing_is_partial_250() -> None:
    h = aggregate_hour(T, [P1, P2, P3], {1: fc(1, "100"), 2: fc(2, "150")})
    assert h.status is ZoneHourStatus.PARTIAL and h.forecast_mw == Decimal("250")
    assert (h.available_pbs_count, h.total_pbs_count) == (2, 3)
    assert [p.code for p in h.missing] == ["PBS-3"]


def test_several_missing_are_all_named() -> None:
    h = aggregate_hour(T, [P1, P2, P3], {2: fc(2, "150")})
    assert h.status is ZoneHourStatus.PARTIAL and h.forecast_mw == Decimal("150")
    assert [p.code for p in h.missing] == ["PBS-1", "PBS-3"] and h.available_pbs_count == 1


def test_all_missing_has_no_number_never_zero() -> None:
    h = aggregate_hour(T, [P1, P2, P3], {})
    assert h.status is ZoneHourStatus.MISSING and h.forecast_mw is None
    assert (h.available_pbs_count, h.total_pbs_count, len(h.missing)) == (0, 3, 3)


def test_a_zero_forecast_is_a_real_value_not_a_missing_one() -> None:
    h = aggregate_hour(T, [P1, P2], {1: fc(1, "0"), 2: fc(2, "0")})
    assert h.status is ZoneHourStatus.COMPLETE and h.forecast_mw == Decimal("0")


def test_an_empty_zone_is_missing_with_nothing_expected() -> None:
    h = aggregate_hour(T, [], {})
    assert h.status is ZoneHourStatus.MISSING and h.forecast_mw is None and h.total_pbs_count == 0


def test_inactive_pbs_is_expected_only_when_it_has_a_forecast() -> None:
    without = aggregate_hour(T, [P1, OFF], {1: fc(1, "5")})
    assert without.status is ZoneHourStatus.COMPLETE and without.total_pbs_count == 1  # ZF-4
    with_it = aggregate_hour(T, [P1, OFF], {1: fc(1, "5"), 4: fc(4, "7")})
    assert with_it.status is ZoneHourStatus.COMPLETE and with_it.forecast_mw == Decimal("12")
    assert (with_it.available_pbs_count, with_it.total_pbs_count) == (2, 2)


def test_a_forecast_from_another_zone_is_refused_never_summed() -> None:
    with pytest.raises(ValueError, match="does not belong"):
        aggregate_hour(T, [P1, P2], {1: fc(1, "1"), 9: fc(9, "999")})
    with pytest.raises(ValueError, match="does not belong"):
        aggregate_hour(T, [P1, P2], {1: fc(2, "1")})  # keyed under the wrong PBS


def test_a_pbs_listed_twice_is_refused() -> None:
    with pytest.raises(ValueError, match="twice"):
        aggregate_hour(T, [P1, P1], {1: fc(1, "1")})


def test_sources_keep_the_stored_values() -> None:
    h = aggregate_hour(T, [P1, P2], {1: fc(1, "12.345", model=7), 2: fc(2, "1.000", model=8)})
    assert [(p.id, f.predicted_mw, f.model_version_id) for p, f in h.sources] == [
        (1, Decimal("12.345"), 7),
        (2, Decimal("1.000"), 8),
    ]


def test_day_hours_are_the_24_dhaka_clock_hours() -> None:
    hours = day_hours(date(2026, 1, 10))
    assert len(hours) == 24
    assert hours[0] == datetime(2026, 1, 9, 18, 0, tzinfo=UTC)  # 00:00 Asia/Dhaka (UTC+6)
    assert hours[-1] == datetime(2026, 1, 10, 17, 0, tzinfo=UTC)  # 23:00
    assert all(b - a == timedelta(hours=1) for a, b in zip(hours, hours[1:], strict=False))


def test_each_hour_has_its_own_status() -> None:
    hours = day_hours(date(2026, 1, 10))
    found = {(1, hours[0]): fc(1, "10"), (2, hours[0]): fc(2, "20"), (1, hours[1]): fc(1, "11")}
    day = aggregate_day(hours, [P1, P2], found)
    assert [h.status for h in day[:3]] == [
        ZoneHourStatus.COMPLETE,
        ZoneHourStatus.PARTIAL,
        ZoneHourStatus.MISSING,
    ]
    assert [h.forecast_mw for h in day[:3]] == [Decimal("30"), Decimal("11"), None]
    assert all(h.status is ZoneHourStatus.MISSING for h in day[2:])


def test_a_forecast_outside_the_day_is_refused() -> None:
    hours = day_hours(date(2026, 1, 10))
    with pytest.raises(ValueError, match="outside"):
        aggregate_day(hours, [P1], {(1, hours[-1] + timedelta(hours=1)): fc(1, "1")})
