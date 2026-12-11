"""D-07: the holiday calendar and its declared coverage AS IN FORCE AT an instant (training: extraction; forecast: now)."""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.features.holiday_coverage.models import HolidayCoverageVersion as V
from app.features.schedules import repository as calendar_repo
from app.ml.holidays import HolidayContext
from app.shared import holiday_calendar as cal

LOCK_KEY = 20261212  # serialises coverage changes


def coverage_at(db: Session, at: datetime) -> V | None:
    return db.scalar(select(V).where(V.effective_from <= at).order_by(V.version_no.desc()).limit(1))


def latest(db: Session) -> V | None:
    return db.scalar(select(V).order_by(V.version_no.desc()).limit(1))


def versions(db: Session) -> list[V]:
    return list(db.scalars(select(V).order_by(V.version_no.desc())))


def context_at(db: Session, at: datetime, timezone: str) -> HolidayContext:
    """The calendar revision and the coverage both as they stood at `at`; the holidays are those of that revision."""
    revision = calendar_repo.holiday_revision_at(db, at)
    events = calendar_repo.holiday_events(db, revision)
    holidays = cal.holiday_dates_as_of(events, revision) if events else frozenset()
    cov = coverage_at(db, at)
    return HolidayContext(
        holidays=holidays,
        covered_from=cov.covered_from if cov else None,
        covered_to=cov.covered_to if cov else None,
        calendar_revision=revision,
        coverage_version=cov.version_no if cov else None,
        timezone=timezone,
    )


def lock_changes(db: Session) -> None:
    db.execute(select(func.pg_advisory_xact_lock(LOCK_KEY)))
