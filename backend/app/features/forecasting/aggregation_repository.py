"""Database reads for feeder-based aggregation (GF, revision 2). Scope is decided by the services; nothing here writes."""

from collections.abc import Iterable
from datetime import date, datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.features.feeders.models import Feeder
from app.features.forecasting.aggregation import AssignmentSpan, DayStart, FeederForecast, FeederRef
from app.features.forecasting.models import ModelVersion, PowerForecast
from app.features.network_assignments.models import FeederPbsAssignment
from app.ml.extract import extract_day_starts


def feeders(
    db: Session, *, grid_id: int | None = None, ids: Iterable[int] | None = None
) -> list[FeederRef]:
    stmt = select(Feeder.id, Feeder.code, Feeder.name, Feeder.is_active, Feeder.grid_id).order_by(
        Feeder.code, Feeder.id
    )
    if grid_id is not None:
        stmt = stmt.where(Feeder.grid_id == grid_id)
    if ids is not None:
        wanted = sorted(set(ids))
        if not wanted:
            return []
        stmt = stmt.where(Feeder.id.in_(wanted))
    return [
        FeederRef(int(r.id), r.code, r.name, bool(r.is_active), int(r.grid_id))
        for r in db.execute(stmt).all()
    ]


def _overlapping(d_from: date, d_to: date):  # type: ignore[no-untyped-def]
    a = FeederPbsAssignment
    return (a.effective_from <= d_to, or_(a.effective_to.is_(None), a.effective_to >= d_from))


def assignments(
    db: Session, feeder_ids: Iterable[int], d_from: date, d_to: date
) -> list[AssignmentSpan]:
    """Every assignment of these feeders that touches [d_from, d_to] (the history as stored: a reassignment closes one row and
    opens the next, so past hours keep their PBS; GF-10)."""
    ids = sorted(set(feeder_ids))
    if not ids:
        return []
    a = FeederPbsAssignment
    rows = db.execute(
        select(a.feeder_id, a.pbs_id, a.effective_from, a.effective_to).where(
            a.feeder_id.in_(ids), *_overlapping(d_from, d_to)
        )
    ).all()
    return [
        AssignmentSpan(int(r.feeder_id), int(r.pbs_id), r.effective_from, r.effective_to)
        for r in rows
    ]


def feeder_ids_assigned_to(
    db: Session, pbs_ids: Iterable[int], d_from: date, d_to: date
) -> set[int]:
    ids = sorted(set(pbs_ids))
    if not ids:
        return set()
    a = FeederPbsAssignment
    return {
        int(x)
        for x in db.scalars(
            select(a.feeder_id).where(a.pbs_id.in_(ids), *_overlapping(d_from, d_to))
        )
    }


def day_start_lookup(db: Session, pbs_ids: Iterable[int]) -> DayStart:
    """(pbs, operational date) -> day start minute from the PBS operational schedule assignments; 0 without one (U-1)."""
    ids = sorted(set(pbs_ids))
    frame = extract_day_starts(db, ids) if ids else None
    rows = [] if frame is None or frame.empty else list(frame.itertuples())

    def lookup(pbs_id: int, day: date) -> int:
        for r in rows:
            if (
                r.pbs_id == pbs_id
                and r.effective_from <= day
                and (r.effective_to is None or day <= r.effective_to)
            ):
                return int(r.day_start_minute)
        return 0

    return lookup


def forecast_rows(
    db: Session,
    feeder_ids: Iterable[int],
    target_definition_id: int,
    start: datetime,
    end: datetime,
    *,
    horizon: int | None = None,
    origin: datetime | None = None,
) -> list[FeederForecast]:
    """Stored FEEDER forecasts (never PBS rows, GF-11) of one target with target hour in [start, end), at one lead time or from
    one forecast origin. The one-per-feeder-hour choice is `aggregation.select_forecasts`."""
    ids = sorted(set(feeder_ids))
    if not ids:
        return []
    pf = PowerForecast
    stmt = select(pf).where(
        pf.feeder_id.in_(ids),
        pf.target_definition_id == target_definition_id,
        pf.target_ts >= start,
        pf.target_ts < end,
    )
    if horizon is not None:
        stmt = stmt.where(pf.horizon_hours == horizon)
    if origin is not None:
        stmt = stmt.where(pf.forecast_origin == origin)
    return [as_feeder_forecast(r) for r in db.scalars(stmt)]


def as_feeder_forecast(r: PowerForecast) -> FeederForecast:
    assert r.feeder_id is not None
    return FeederForecast(
        forecast_id=r.id,
        feeder_id=r.feeder_id,
        target_definition_id=r.target_definition_id,
        target_ts=r.target_ts,
        horizon_hours=r.horizon_hours,
        predicted_mw=r.predicted_mw,
        model_version_id=r.model_version_id,
        generated_at=r.generated_at,
        forecast_origin=r.forecast_origin,
        data_quality_status=r.data_quality_status,
        input_cutoff=r.input_cutoff,
        holiday_calendar_revision=r.holiday_calendar_revision,
        holiday_coverage_version=r.holiday_coverage_version,
    )


def active_feeder_models(db: Session, feeder_ids: Iterable[int]) -> list[ModelVersion]:
    ids = sorted(set(feeder_ids))
    if not ids:
        return []
    return list(
        db.scalars(
            select(ModelVersion)
            .where(ModelVersion.feeder_id.in_(ids), ModelVersion.status == "ACTIVE")
            .order_by(ModelVersion.promoted_at.desc(), ModelVersion.id.desc())
        )
    )


def latest_origins(
    db: Session, feeder_ids: Iterable[int], target_definition_id: int, limit: int
) -> list[datetime]:
    """The newest distinct forecast origins (newest first) among these feeders' forecasts for the target (feeder rows only)."""
    ids = sorted(set(feeder_ids))
    if not ids:
        return []
    pf = PowerForecast
    return list(
        db.scalars(
            select(pf.forecast_origin)
            .where(pf.feeder_id.in_(ids), pf.target_definition_id == target_definition_id)
            .group_by(pf.forecast_origin)
            .order_by(pf.forecast_origin.desc())
            .limit(limit)
        )
    )


def forecast_targets(
    db: Session, feeder_ids: Iterable[int], start: datetime, end: datetime
) -> list[int]:
    ids = sorted(set(feeder_ids))
    if not ids:
        return []
    pf = PowerForecast
    return sorted(
        int(t)
        for t in db.scalars(
            select(pf.target_definition_id)
            .where(pf.feeder_id.in_(ids), pf.target_ts >= start, pf.target_ts < end)
            .distinct()
        )
    )
