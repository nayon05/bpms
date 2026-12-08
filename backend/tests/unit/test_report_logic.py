from datetime import date
from decimal import Decimal

import pytest

from app.core.exceptions import Invalid
from app.features.reports.logic import (cap_range, completeness_pct, compress_hours, missing_hours, parse_statuses,
                                        q3, validate_range)

D = date


def test_range_validation() -> None:
    validate_range(D(2026, 1, 1), D(2026, 1, 31), "HOURLY")           # 31 days is the limit
    with pytest.raises(Invalid):
        validate_range(D(2026, 1, 1), D(2026, 2, 1), "HOURLY")        # 32 days
    validate_range(D(2026, 1, 1), D(2027, 1, 1), "DAILY")             # 366 days inclusive is the limit
    with pytest.raises(Invalid):
        validate_range(D(2026, 1, 1), D(2027, 1, 2), "DAILY")         # 367 days
    with pytest.raises(Invalid):
        validate_range(D(2026, 2, 1), D(2026, 1, 1), "SUMMARY")


def test_cap_range_excludes_today_and_future() -> None:
    assert cap_range(D(2026, 1, 1), D(2026, 1, 10), D(2026, 1, 10)) == (D(2026, 1, 1), D(2026, 1, 9))
    assert cap_range(D(2026, 1, 1), D(2026, 1, 5), D(2026, 3, 1)) == (D(2026, 1, 1), D(2026, 1, 5))
    assert cap_range(D(2026, 1, 10), D(2026, 1, 12), D(2026, 1, 10)) is None


def test_parse_statuses() -> None:
    default = ["APPROVED", "CORRECTED", "LOCKED"]
    assert parse_statuses(None, default) == ("APPROVED", "CORRECTED", "LOCKED")
    assert parse_statuses(["draft", "DRAFT", " locked "], default) == ("DRAFT", "LOCKED")
    assert parse_statuses([], default) == tuple(default)
    with pytest.raises(Invalid):
        parse_statuses(["BOGUS"], default)


def test_completeness_pct() -> None:
    assert completeness_pct(24, 48) == Decimal("50.00")
    assert completeness_pct(1, 3) == Decimal("33.33")
    assert completeness_pct(0, 0) is None            # no expectation -> no percentage
    assert completeness_pct(48, 48) == Decimal("100.00")


def test_missing_hours_and_compression() -> None:
    assert missing_hours(None) == list(range(24))
    assert missing_hours(list(range(24))) == []
    assert missing_hours([0, 1, 2, 5, 99, -1]) == [3, 4] + list(range(6, 24))
    assert compress_hours([0, 1, 2, 5, 7, 8]) == "0-2,5,7-8"
    assert compress_hours([]) == "" and compress_hours([4]) == "4" and compress_hours([3, 3, 4]) == "3-4"


def test_q3() -> None:
    assert q3(Decimal("1.00049")) == Decimal("1.000") and q3(Decimal("2.0005")) == Decimal("2.001")
    assert q3(None) is None
