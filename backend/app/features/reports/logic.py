"""Pure helpers for reporting (no framework or DB imports)."""
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable

from app.core.exceptions import Invalid

STATUS_VALUES = ("DRAFT", "SUBMITTED", "APPROVED", "CORRECTED", "LOCKED")
MAX_DAYS = {"HOURLY": 31, "DAILY": 366, "SUMMARY": 366}

WARNINGS = (
    "Feeder entries are summed as independent contributions; this is unconfirmed (open decision #4).",
    "entered_demand_* is operator-entered and its definition is not approved; do not treat it as official demand.",
)


def validate_range(date_from: date, date_to: date, kind: str) -> None:
    if date_to < date_from:
        raise Invalid("date_to must not be before date_from")
    span = (date_to - date_from).days + 1
    if span > MAX_DAYS[kind]:
        raise Invalid(f"Range too large for a {kind.lower()} report: at most {MAX_DAYS[kind]} days (got {span})")


def cap_range(date_from: date, date_to: date, today: date) -> tuple[date, date] | None:
    """Exclude the current day (and the future) from completeness: which hours are 'due' today depends on the
    undecided hour convention. Returns None when nothing remains."""
    capped_to = min(date_to, today - timedelta(days=1))
    return None if capped_to < date_from else (date_from, capped_to)


def parse_statuses(raw: Iterable[str] | None, default: Iterable[str]) -> tuple[str, ...]:
    values = [v.strip().upper() for v in (raw or []) if v and v.strip()] or [v.strip().upper() for v in default]
    bad = [v for v in values if v not in STATUS_VALUES]
    if bad:
        raise Invalid(f"Unknown status: {', '.join(sorted(set(bad)))}")
    seen: list[str] = []
    for v in values:
        if v not in seen:
            seen.append(v)
    return tuple(seen)


def q3(value: Decimal | float | int | None) -> Decimal | None:
    """Round to 3 decimals (MW precision) for presentation of averages."""
    if value is None:
        return None
    return Decimal(str(value)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def completeness_pct(present: int, expected: int) -> Decimal | None:
    """None when nothing is expected (never report 100% or 0% for an empty denominator)."""
    if expected <= 0:
        return None
    return (Decimal(present) * 100 / Decimal(expected)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def missing_hours(present: Iterable[int] | None) -> list[int]:
    have = {h for h in (present or []) if 0 <= h <= 23}
    return [h for h in range(24) if h not in have]


def compress_hours(hours: Iterable[int]) -> str:
    """[0,1,2,5,7,8] -> '0-2,5,7-8'"""
    hs = sorted(set(hours))
    if not hs:
        return ""
    parts: list[str] = []
    start = prev = hs[0]
    for h in hs[1:]:
        if h == prev + 1:
            prev = h
            continue
        parts.append(f"{start}-{prev}" if prev > start else str(start))
        start = prev = h
    parts.append(f"{start}-{prev}" if prev > start else str(start))
    return ",".join(parts)
