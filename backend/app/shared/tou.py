"""Time-of-use (TOU) classification engine (PURE: standard library + app.shared.operational_time only).

Approved policy (docs/operational-time-tou-*.md): categories PEAK / OFF_PEAK / SUPER_OFF_PEAK; the band ranges are
configured by the Super Admin (NO default ranges exist anywhere in this module); weekends use the normal bands;
a holiday uses a configurable override set of bands and, when the schedule has none, the NORMAL bands with the
provenance NORMAL_FALLBACK; an interval that crosses a band boundary is split into actual segments; half-open
[start, end) everywhere; and **no energy or value is allocated here** - this module classifies time only. A
period whose segments belong to more than one category is MIXED; a period with no schedule is UNCLASSIFIED.

Bands are wall-clock minutes of the schedule timezone (Asia/Dhaka). A band may cross midnight (start + duration
> 1440). Each defined day type (NORMAL, HOLIDAY) must cover the 24 hours exactly once (no gap, no overlap).

DECISION U-4 (APPROVED, BPMS-DEC-001, 2026-12-03): every minute is classified by ITS OWN Asia/Dhaka calendar date. An interval or
band that crosses midnight is therefore split by calendar date for the holiday decision and is never classified from its
starting date alone; a holiday overrides (OVERRIDE) and a TOU boundary splits (SPLIT). `holiday_basis` stays a REQUIRED keyword so
the choice is explicit at every call site; MINUTE_DATE is the only approved value and any other is refused.

Purity contract: no database, HTTP, framework, clock, environment or machine-timezone access; datetimes are
aware (naive rejected); holidays arrive as an already-resolved collection of dates (the caller resolves the
holiday calendar "as of" whatever instant it needs).
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from app.shared.operational_time import (
    OPERATIONAL_TIMEZONE,
    OperationalPeriod,
    OperationalTimeError,
    local_day_start_utc,
    require_aware,
)

MINUTES_PER_DAY = 1440
_MINUTE = timedelta(minutes=1)


# ---- vocabulary ----------------------------------------------------------------------------------------
class TouCategory(StrEnum):
    PEAK = "PEAK"
    OFF_PEAK = "OFF_PEAK"
    SUPER_OFF_PEAK = "SUPER_OFF_PEAK"


class DayType(StrEnum):
    NORMAL = "NORMAL"  # every non-holiday day, weekends included
    HOLIDAY = "HOLIDAY"  # the configurable special (override) schedule


class Provenance(StrEnum):
    NORMAL = "NORMAL"  # not a holiday
    HOLIDAY_OVERRIDE = "HOLIDAY_OVERRIDE"  # a holiday classified by the schedule's HOLIDAY bands
    NORMAL_FALLBACK = "NORMAL_FALLBACK"  # a holiday with no HOLIDAY bands: the NORMAL bands applied


class Classification(StrEnum):
    PEAK = "PEAK"
    OFF_PEAK = "OFF_PEAK"
    SUPER_OFF_PEAK = "SUPER_OFF_PEAK"
    MIXED = "MIXED"  # segments of more than one category
    UNCLASSIFIED = "UNCLASSIFIED"  # no applicable TOU schedule


class HolidayDateBasis(StrEnum):
    MINUTE_DATE = (
        "MINUTE_DATE"  # every minute is judged by its own local calendar date (U-4, approved)
    )


class ProblemKind(StrEnum):
    GAP = "GAP"
    OVERLAP = "OVERLAP"
    MISSING_NORMAL = "MISSING_NORMAL"


# ---- errors (domain errors, not HTTP) ----------------------------------------------------------------------
@dataclass(frozen=True)
class BandProblem:
    """One coverage problem: [from_minute, to_minute) of a day type (both None for MISSING_NORMAL)."""

    kind: ProblemKind
    day_type: DayType
    from_minute: int | None
    to_minute: int | None


class TouValidationError(OperationalTimeError):
    """A band or schedule is invalid; `problems` lists coverage problems (empty for a malformed single band)."""

    def __init__(self, message: str, problems: Iterable[BandProblem] = ()) -> None:
        super().__init__(message)
        self.problems = tuple(problems)


class InvalidIntervalError(OperationalTimeError):
    """The interval is empty or reversed, or an argument has the wrong type."""


class UnsupportedHolidayBasisError(OperationalTimeError):
    """Only MINUTE_DATE is approved (U-4)."""


# ---- bands and schedule version ---------------------------------------------------------------------------------
def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True)
class TimeBand:
    """[start_minute, start_minute + duration_minutes) of the local day, modulo 24 hours (may cross midnight)."""

    day_type: DayType
    category: TouCategory
    start_minute: int
    duration_minutes: int

    def __post_init__(self) -> None:
        if not isinstance(self.day_type, DayType) or not isinstance(self.category, TouCategory):
            raise TouValidationError("day_type and category must be DayType / TouCategory members")
        if not _is_int(self.start_minute) or not 0 <= self.start_minute <= MINUTES_PER_DAY - 1:
            raise TouValidationError(
                f"start_minute must be an integer 0..{MINUTES_PER_DAY - 1}, got {self.start_minute!r}"
            )
        if not _is_int(self.duration_minutes) or not 1 <= self.duration_minutes <= MINUTES_PER_DAY:
            raise TouValidationError(
                f"duration_minutes must be an integer 1..{MINUTES_PER_DAY}, got {self.duration_minutes!r}"
            )

    @property
    def crosses_midnight(self) -> bool:
        return self.start_minute + self.duration_minutes > MINUTES_PER_DAY

    def pieces(self) -> tuple[tuple[int, int], ...]:
        """The band as non-wrapping [from, to) minute ranges within one day (two when it crosses midnight)."""
        end = self.start_minute + self.duration_minutes
        if end <= MINUTES_PER_DAY:
            return ((self.start_minute, end),)
        return ((self.start_minute, MINUTES_PER_DAY), (0, end - MINUTES_PER_DAY))


def _runs(flags: list[bool]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    start: int | None = None
    for minute, flag in enumerate(flags + [False]):
        if flag and start is None:
            start = minute
        elif not flag and start is not None:
            out.append((start, minute))
            start = None
    return out


def validate_bands(bands: Iterable[TimeBand]) -> tuple[BandProblem, ...]:
    """Coverage check, usable as a dry run: NORMAL must exist; every defined day type covers 1440 minutes exactly once."""
    by_type: dict[DayType, list[TimeBand]] = {}
    for band in bands:
        by_type.setdefault(band.day_type, []).append(band)
    problems: list[BandProblem] = []
    if DayType.NORMAL not in by_type:
        problems.append(BandProblem(ProblemKind.MISSING_NORMAL, DayType.NORMAL, None, None))
    for day_type in (DayType.NORMAL, DayType.HOLIDAY):
        if day_type not in by_type:
            continue
        cover = [0] * MINUTES_PER_DAY
        for band in by_type[day_type]:
            for lo, hi in band.pieces():
                for minute in range(lo, hi):
                    cover[minute] += 1
        problems += [
            BandProblem(ProblemKind.GAP, day_type, a, b) for a, b in _runs([c == 0 for c in cover])
        ]
        problems += [
            BandProblem(ProblemKind.OVERLAP, day_type, a, b)
            for a, b in _runs([c > 1 for c in cover])
        ]
    return tuple(problems)


@dataclass(frozen=True)
class TouScheduleVersion:
    """An immutable, validated TOU schedule version (the persistence layer will enforce activation/immutability)."""

    version_id: int
    bands: tuple[TimeBand, ...]
    timezone: str = OPERATIONAL_TIMEZONE

    def __post_init__(self) -> None:
        if not _is_int(self.version_id):
            raise TouValidationError("version_id must be an integer")
        if self.timezone != OPERATIONAL_TIMEZONE:
            raise TouValidationError(
                f"Unsupported TOU timezone {self.timezone!r}; only {OPERATIONAL_TIMEZONE} is supported"
            )
        bands = tuple(self.bands)
        if not all(isinstance(b, TimeBand) for b in bands):
            raise TouValidationError("bands must be TimeBand instances")
        object.__setattr__(self, "bands", bands)
        problems = validate_bands(bands)
        if problems:
            raise TouValidationError(
                "TOU schedule does not cover each defined day type exactly once: "
                + ", ".join(map(repr, problems)),
                problems,
            )

    @property
    def has_holiday_bands(self) -> bool:
        return any(b.day_type is DayType.HOLIDAY for b in self.bands)

    def pieces_for(self, day_type: DayType) -> tuple[tuple[int, int, TouCategory], ...]:
        """Non-wrapping, time-ordered [from, to, category) pieces of one day type."""
        out = [
            (lo, hi, b.category)
            for b in self.bands
            if b.day_type is day_type
            for lo, hi in b.pieces()
        ]
        return tuple(sorted(out, key=lambda piece: piece[0]))


# ---- results ---------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class TouSegment:
    """A maximal stretch of one category under one schedule version and one provenance. Half-open."""

    start_at: datetime
    end_at: datetime
    category: TouCategory
    tou_schedule_version_id: int
    provenance: Provenance

    @property
    def duration(self) -> timedelta:
        return self.end_at - self.start_at


@dataclass(frozen=True)
class TouClassification:
    start_at: datetime
    end_at: datetime
    classification: Classification
    segments: tuple[
        TouSegment, ...
    ]  # contiguous, ordered, exactly covering [start_at, end_at); empty if UNCLASSIFIED
    tou_schedule_version_id: int | None

    @property
    def category(self) -> TouCategory | None:
        """The single category of a pure interval; None for MIXED and UNCLASSIFIED (nothing is allocated)."""
        return (
            None
            if self.classification in (Classification.MIXED, Classification.UNCLASSIFIED)
            else TouCategory(self.classification.value)
        )

    @property
    def is_mixed(self) -> bool:
        return self.classification is Classification.MIXED

    @property
    def has_fallback(self) -> bool:
        return any(s.provenance is Provenance.NORMAL_FALLBACK for s in self.segments)

    @property
    def has_holiday_override(self) -> bool:
        return any(s.provenance is Provenance.HOLIDAY_OVERRIDE for s in self.segments)


# ---- classification ----------------------------------------------------------------------------------------------------
def classify_interval(
    start_at: datetime,
    end_at: datetime,
    schedule: TouScheduleVersion | None,
    *,
    holiday_basis: HolidayDateBasis,
    holidays: Collection[date] = frozenset(),
) -> TouClassification:
    """Split [start_at, end_at) into TOU segments and classify it.

    `schedule` is the version applicable to the interval (None -> UNCLASSIFIED); `holidays` is the already-resolved
    set of holiday dates (local calendar dates). `holiday_basis` is required and must be MINUTE_DATE (U-4). Pure and deterministic.
    """
    require_aware(start_at, "start_at")
    require_aware(end_at, "end_at")
    if end_at <= start_at:
        raise InvalidIntervalError(
            "end_at must be after start_at (intervals are half-open and must not be empty)"
        )
    if holiday_basis is not HolidayDateBasis.MINUTE_DATE:
        raise UnsupportedHolidayBasisError(
            f"Unsupported holiday date basis {holiday_basis!r}; U-4 approves only MINUTE_DATE"
        )
    zone = ZoneInfo(OPERATIONAL_TIMEZONE)
    s_utc, e_utc = start_at.astimezone(UTC), end_at.astimezone(UTC)
    if schedule is None:
        return TouClassification(
            start_at.astimezone(zone),
            end_at.astimezone(zone),
            Classification.UNCLASSIFIED,
            (),
            None,
        )

    segments: list[tuple[datetime, datetime, TouCategory, Provenance]] = []
    day = s_utc.astimezone(zone).date()
    last_day = (e_utc - timedelta(microseconds=1)).astimezone(zone).date()
    while day <= last_day:
        anchor = local_day_start_utc(
            day, schedule.timezone
        )  # rejects days that are not 24 hours long
        if day in holidays and schedule.has_holiday_bands:
            day_type, provenance = DayType.HOLIDAY, Provenance.HOLIDAY_OVERRIDE
        elif day in holidays:
            day_type, provenance = DayType.NORMAL, Provenance.NORMAL_FALLBACK
        else:
            day_type, provenance = DayType.NORMAL, Provenance.NORMAL
        for lo, hi, category in schedule.pieces_for(day_type):
            seg_s = max(s_utc, anchor + lo * _MINUTE)
            seg_e = min(e_utc, anchor + hi * _MINUTE)
            if seg_s >= seg_e:
                continue
            if (
                segments
                and segments[-1][1] == seg_s
                and segments[-1][2] is category
                and segments[-1][3] is provenance
            ):
                segments[-1] = (
                    segments[-1][0],
                    seg_e,
                    category,
                    provenance,
                )  # merge neighbours (e.g. across midnight)
            else:
                segments.append((seg_s, seg_e, category, provenance))
        day += timedelta(days=1)

    if (
        not segments
        or segments[0][0] != s_utc
        or segments[-1][1] != e_utc
        or any(a[1] != b[0] for a, b in zip(segments, segments[1:], strict=False))
    ):  # defensive: validation prevents this
        raise OperationalTimeError("internal error: TOU segments do not exactly cover the interval")
    result = tuple(
        TouSegment(a.astimezone(zone), b.astimezone(zone), cat, schedule.version_id, prov)
        for a, b, cat, prov in segments
    )
    categories = {s.category for s in result}
    classification = (
        Classification(next(iter(categories)).value)
        if len(categories) == 1
        else Classification.MIXED
    )
    return TouClassification(
        start_at.astimezone(zone),
        end_at.astimezone(zone),
        classification,
        result,
        schedule.version_id,
    )


def classify_period(
    period: OperationalPeriod,
    schedule: TouScheduleVersion | None,
    *,
    holiday_basis: HolidayDateBasis,
    holidays: Collection[date] = frozenset(),
) -> TouClassification:
    """Convenience: classify an operational period from the Task 1 engine."""
    return classify_interval(
        period.start_at, period.end_at, schedule, holiday_basis=holiday_basis, holidays=holidays
    )
