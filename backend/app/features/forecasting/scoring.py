"""Scoring of stored forecasts against actuals for one PBS and window (DB + pandas; no FastAPI, no Principal).

Shared by the accuracy API (forecast_service.get_accuracy, which adds the permission check and the response) and the scheduled drift
check (drift_job), so there is ONE implementation of "match forecasts to actuals and score them". Neither caller changes any data.
"""

from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.exceptions import Invalid, NotFound
from app.features.forecasting.models import ModelVersion, PowerForecast, TargetDefinition
from app.ml import accuracy, drift
from app.ml.dataset import DatasetConfig
from app.ml.extract import build_dataset, build_feeder_dataset
from app.ml.features import series_of

FORECAST_COLUMNS = [
    "model_version_id",
    "algorithm",
    "target_definition_id",
    "horizon_hours",
    "target_ts",
    "predicted_mw",
    "lower_mw",
    "upper_mw",
]


def dataset_config_for(target: TargetDefinition, partial_policy: str = "drop") -> DatasetConfig:
    return DatasetConfig(
        target_spec=target.spec,
        feeder_aggregation=target.feeder_aggregation,
        eligible_statuses=tuple(target.eligible_statuses),
        hour_convention=target.hour_convention or "",
        timezone=target.timezone,
        partial_policy=partial_policy,
    )


def load_target(db: Session, target_definition_id: int) -> TargetDefinition:
    t = db.get(TargetDefinition, target_definition_id)
    if t is None:
        raise NotFound("Target definition not found")
    if not t.hour_convention:
        raise Invalid(
            "This target definition has no hour convention yet; approve it first (use /forecasting/data-quality to explore)"
        )
    return t


def drift_policy(settings: Settings) -> drift.DriftPolicy:
    return drift.DriftPolicy(
        min_matched=settings.drift_min_matched,
        wape_margin=settings.drift_wape_margin,
        min_training_folds=settings.drift_min_training_folds,
        bias_shift_points=settings.drift_bias_shift_points,
        coverage_tolerance=settings.drift_coverage_tolerance,
        min_interval_points=settings.drift_min_interval_points,
    )


def window_bounds(settings: Settings, d_from: date, d_to: date) -> tuple[datetime, datetime]:
    """[start, end) instants of the inclusive business-date window."""
    tz = ZoneInfo(settings.business_timezone)
    return datetime.combine(d_from, time.min, tzinfo=tz), datetime.combine(
        d_to + timedelta(days=1), time.min, tzinfo=tz
    )


def score_pbs_window(
    db: Session,
    settings: Settings,
    pbs: int,
    d_from: date,
    d_to: date,
    now: datetime,
    *,
    model_version_id: int | None = None,
    target_definition_id: int | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """(accuracy groups, forecasts still pending) for the PBS's stored forecasts whose target hour falls in [d_from, d_to] (business
    dates). Since GF-11 only retired PBS-level models have such rows; kept for their drift history."""
    return score_subject_window(
        db,
        settings,
        d_from,
        d_to,
        now,
        pbs=pbs,
        model_version_id=model_version_id,
        target_definition_id=target_definition_id,
    )


def score_subject_window(
    db: Session,
    settings: Settings,
    d_from: date,
    d_to: date,
    now: datetime,
    *,
    pbs: int | None = None,
    feeder_id: int | None = None,
    model_version_id: int | None = None,
    target_definition_id: int | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """(accuracy groups, forecasts still pending) for ONE subject's stored forecasts (a PBS, or a feeder: GF-1) scored against that
    subject's own actuals (the same target definition applied to entries as known now)."""
    if (pbs is None) == (feeder_id is None):
        raise ValueError("score exactly one subject: a PBS or a feeder")
    tz = ZoneInfo(settings.business_timezone)
    start, end = window_bounds(settings, d_from, d_to)
    stmt = (
        select(PowerForecast, ModelVersion.algorithm)
        .join(ModelVersion, ModelVersion.id == PowerForecast.model_version_id)
        .where(
            PowerForecast.pbs_id == pbs
            if pbs is not None
            else PowerForecast.feeder_id == feeder_id,
            PowerForecast.target_ts >= start,
            PowerForecast.target_ts < end,
        )
    )
    if model_version_id is not None:
        stmt = stmt.where(PowerForecast.model_version_id == model_version_id)
    if target_definition_id is not None:
        stmt = stmt.where(PowerForecast.target_definition_id == target_definition_id)
    rows = db.execute(stmt).all()
    frame = pd.DataFrame(
        [
            {
                "model_version_id": r.model_version_id,
                "algorithm": algo,
                "target_definition_id": r.target_definition_id,
                "horizon_hours": r.horizon_hours,
                "target_ts": r.target_ts,
                "predicted_mw": float(r.predicted_mw),
                "lower_mw": None if r.lower_mw is None else float(r.lower_mw),
                "upper_mw": None if r.upper_mw is None else float(r.upper_mw),
            }
            for r, algo in rows
        ],
        columns=FORECAST_COLUMNS,
    )
    groups: list[dict[str, Any]] = []
    pending = 0
    for tid in sorted(frame["target_definition_id"].unique()) if not frame.empty else []:
        target = load_target(db, int(tid))
        cfg = dataset_config_for(target)
        if pbs is not None:
            ds = build_dataset(
                db, cfg, [pbs], d_from - timedelta(days=1), d_to + timedelta(days=1), now
            )
            subject_frame = ds.frame[ds.frame["pbs_id"] == pbs] if not ds.frame.empty else ds.frame
        else:
            assert feeder_id is not None
            ds = build_feeder_dataset(
                db, cfg, feeder_id, d_from - timedelta(days=1), d_to + timedelta(days=1), now
            )
            subject_frame = ds.frame
        actual_series = (
            series_of(subject_frame)
            if not subject_frame.empty
            else pd.Series(dtype=float, index=pd.DatetimeIndex([], tz=tz))
        )
        g, pend = accuracy.score_forecasts(
            frame[frame["target_definition_id"] == tid], actual_series, pd.Timestamp(now)
        )
        groups += g
        pending += pend
    return groups, pending
