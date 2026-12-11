"""Read-side forecasting services: latest forecast, actuals, accuracy. All scope-checked server-side."""

from datetime import UTC, date, datetime, timedelta

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.exceptions import AppError, Invalid, NotFound
from app.core.permissions import Principal
from app.features.forecasting.api_schemas import (
    AccuracyGroup,
    AccuracyResponse,
    ActualPoint,
    ActualsResponse,
    DriftFinding,
    ForecastPoint,
    ModelBrief,
    OverviewResponse,
    PbsForecastResponse,
)
from app.features.forecasting.models import ModelVersion, PowerForecast, TargetDefinition
from app.features.forecasting.scoring import (
    dataset_config_for,
    drift_policy,
    load_target,
    score_pbs_window,
)
from app.features.pbs import repository as pbs_repo
from app.ml import accuracy, drift
from app.ml.extract import build_dataset
from app.shared.limits import MAX_ACCURACY_DAYS, MAX_ACTUALS_DAYS
from app.shared.timezone import business_today

_BASE_NOTE = "Forecasts are only as meaningful as the approved target definition they were trained on; this is not an accuracy claim."
NOTES = [
    "Prediction intervals are not available (switched off, or this model's measured coverage did not meet the publication rule).",
    _BASE_NOTE,
]


def notes_for(level: float | None) -> list[str]:
    """The notes that accompany forecast points; the interval note appears only when bounds are actually present."""
    if level is None:
        return list(NOTES)
    return [
        f"Prediction intervals ({float(level):.0%}) are estimated from this model's earlier forecast errors (split-conformal). Their "
        "coverage was measured on held-out weeks (see the model's evaluation) and is advisory: errors are larger at peak hours than "
        "the one width per horizon allows for.",
        _BASE_NOTE,
    ]


def _visible_pbs(db: Session, p: Principal, pbs_id: int) -> int:
    p.scope.ensure_visible()
    eff = p.scope.restrict_pbs_id(pbs_id)  # cross-PBS -> 404 (existence not leaked)
    if eff is None or pbs_repo.get_row(db, p.scope, eff) is None:
        raise NotFound("PBS not found")
    return eff


def _brief(mv: ModelVersion, t: TargetDefinition) -> ModelBrief:
    return ModelBrief(
        id=mv.id,
        algorithm=mv.algorithm,
        status=mv.status,
        target_definition_id=t.id,
        target_name=t.name,
        target_version=t.version,
        promoted_at=mv.promoted_at,
        dataset_hash=mv.dataset_hash,
    )


def get_pbs_forecast(
    db: Session,
    p: Principal,
    settings: Settings,
    pbs_id: int,
    *,
    target_definition_id: int | None,
    horizon: int | None,
    now: datetime | None = None,
) -> PbsForecastResponse:
    return _forecast(
        db,
        settings,
        _visible_pbs(db, p, pbs_id),
        target_definition_id=target_definition_id,
        horizon=horizon,
        now=now,
    )


def _forecast(
    db: Session,
    settings: Settings,
    pbs: int,
    *,
    target_definition_id: int | None,
    horizon: int | None,
    now: datetime | None,
) -> PbsForecastResponse:
    """Scope-free body: callers MUST have resolved `pbs` through _visible_pbs."""
    now = now or datetime.now(UTC)
    stmt = (
        select(ModelVersion, TargetDefinition)
        .join(TargetDefinition, TargetDefinition.id == ModelVersion.target_definition_id)
        .where(ModelVersion.pbs_id == pbs, ModelVersion.status == "ACTIVE")
        .order_by(ModelVersion.promoted_at.desc())
    )
    if target_definition_id is not None:
        stmt = stmt.where(ModelVersion.target_definition_id == target_definition_id)
    active = db.execute(stmt).all()
    empty = dict(
        pbs_id=pbs,
        forecast_origin=None,
        generated_at=None,
        input_cutoff=None,
        data_quality_status=None,
        stale=None,
        points=[],
        notes=NOTES,
    )
    if not active:
        return PbsForecastResponse(
            availability="NO_ACTIVE_MODEL", forecast_model=None, other_active_models=0, **empty
        )
    mv, target = active[0]  # deterministic: the most recently promoted ACTIVE model
    brief, others = _brief(mv, target), len(active) - 1
    origin = db.scalar(
        select(func.max(PowerForecast.forecast_origin)).where(
            PowerForecast.model_version_id == mv.id, PowerForecast.pbs_id == pbs
        )
    )
    if origin is None:
        return PbsForecastResponse(
            availability="NO_FORECAST_YET",
            forecast_model=brief,
            other_active_models=others,
            **empty,
        )
    q = (
        select(PowerForecast)
        .where(
            PowerForecast.model_version_id == mv.id,
            PowerForecast.pbs_id == pbs,
            PowerForecast.forecast_origin == origin,
        )
        .order_by(PowerForecast.horizon_hours)
    )
    if horizon is not None:
        q = q.where(PowerForecast.horizon_hours == horizon)
    rows = list(db.scalars(q))
    level = next(
        (r.interval_level for r in rows if r.lower_mw is not None and r.upper_mw is not None), None
    )
    generated = max(r.generated_at for r in rows) if rows else None
    return PbsForecastResponse(
        pbs_id=pbs,
        availability="OK",
        forecast_model=brief,
        other_active_models=others,
        forecast_origin=origin,
        generated_at=generated,
        input_cutoff=rows[0].input_cutoff if rows else None,
        data_quality_status=rows[0].data_quality_status if rows else None,
        stale=(now - generated) > timedelta(minutes=settings.forecast_stale_after_minutes)
        if generated
        else None,
        points=[
            ForecastPoint(
                horizon_hours=r.horizon_hours,
                target_ts=r.target_ts,
                predicted_mw=r.predicted_mw,
                lower_mw=r.lower_mw,
                upper_mw=r.upper_mw,
                data_quality_status=r.data_quality_status,
            )
            for r in rows
        ],
        intervals_available=level is not None,
        interval_level=level,
        holiday_calendar_revision=rows[0].holiday_calendar_revision if rows else None,
        holiday_coverage_version=rows[0].holiday_coverage_version if rows else None,
        notes=notes_for(None if level is None else float(level)),
    )


_target = load_target  # one definition, shared with the scheduled drift check (scoring.py)


def get_actuals(
    db: Session,
    p: Principal,
    settings: Settings,
    pbs_id: int,
    *,
    target_definition_id: int,
    d_from: date,
    d_to: date,
    now: datetime | None = None,
) -> ActualsResponse:
    return _actuals(
        db,
        _visible_pbs(db, p, pbs_id),
        target_definition_id=target_definition_id,
        d_from=d_from,
        d_to=d_to,
        now=now,
    )


def _actuals(
    db: Session,
    pbs: int,
    *,
    target_definition_id: int,
    d_from: date,
    d_to: date,
    now: datetime | None,
) -> ActualsResponse:
    """Scope-free body: callers MUST have resolved `pbs` through _visible_pbs."""
    if d_to < d_from:
        raise Invalid("date_to must not be before date_from")
    if (d_to - d_from).days + 1 > MAX_ACTUALS_DAYS:
        raise Invalid(f"At most {MAX_ACTUALS_DAYS} days per request")
    target = _target(db, target_definition_id)
    now = now or datetime.now(UTC)
    ds = build_dataset(db, dataset_config_for(target), [pbs], d_from, d_to, now)
    f = ds.frame
    points = [
        ActualPoint(
            ts=r.ts.to_pydatetime(),
            value_mw=None if pd.isna(r.value) else float(r.value),
            status=r.status,
            feeders_expected=int(r.feeders_expected),
            feeders_reporting=int(r.feeders_reporting),
        )
        for r in f[f["pbs_id"] == pbs].itertuples()
    ]
    official = target.status == "APPROVED"
    warnings = [
        "Values are the target definition applied to entries as known now (eligible statuses only); gaps are null, never filled.",
        "A SUM over partially reporting feeders is shown as null (status PARTIAL) rather than an understated value.",
    ]
    if not official:
        warnings.insert(
            0,
            f"Target definition is {target.status}; these values are not an official demand figure.",
        )
    return ActualsResponse(
        pbs_id=pbs,
        target_definition_id=target.id,
        target_status=target.status,
        official=official,
        hour_convention=target.hour_convention,
        as_of=now,
        date_from=d_from,
        date_to=d_to,
        points=points,
        warnings=warnings,
    )


def get_accuracy(
    db: Session,
    p: Principal,
    settings: Settings,
    pbs_id: int,
    *,
    d_from: date,
    d_to: date,
    model_version_id: int | None,
    target_definition_id: int | None,
    now: datetime | None = None,
) -> AccuracyResponse:
    return _accuracy(
        db,
        settings,
        _visible_pbs(db, p, pbs_id),
        d_from=d_from,
        d_to=d_to,
        model_version_id=model_version_id,
        target_definition_id=target_definition_id,
        now=now,
    )


def _accuracy(
    db: Session,
    settings: Settings,
    pbs: int,
    *,
    d_from: date,
    d_to: date,
    model_version_id: int | None,
    target_definition_id: int | None,
    now: datetime | None,
) -> AccuracyResponse:
    """Scope-free body: callers MUST have resolved `pbs` through _visible_pbs."""
    if d_to < d_from:
        raise Invalid("date_to must not be before date_from")
    if (d_to - d_from).days + 1 > MAX_ACCURACY_DAYS:
        raise Invalid(f"At most {MAX_ACCURACY_DAYS} days per request")
    now = now or datetime.now(UTC)
    groups, pending = score_pbs_window(
        db,
        settings,
        pbs,
        d_from,
        d_to,
        now,
        model_version_id=model_version_id,
        target_definition_id=target_definition_id,
    )
    warnings = [
        "Actuals are the target definition applied to entries as known now; forecasts without a usable actual are "
        "counted in n_forecasts/matched_pct but excluded from the error metrics.",
        "Only forecasts whose target interval has completed are scored; this is not an accuracy claim for any other period.",
    ]
    if any(g["n_interval"] and g["interval_small_sample"] for g in groups):
        warnings.append(
            f"Interval coverage in groups with fewer than {accuracy.SMALL_SAMPLE} bounded forecasts is anecdotal; it is live "
            "coverage and may differ from the coverage measured when the model was trained."
        )
    if any(g["small_sample"] for g in groups):
        warnings.append(
            f"Groups marked small_sample have fewer than {accuracy.SMALL_SAMPLE} matched forecasts: treat as anecdotal."
        )
    model_ids = sorted({int(g["model_version_id"]) for g in groups})
    evaluations = (
        {
            m.id: m.evaluation
            for m in db.scalars(select(ModelVersion).where(ModelVersion.id.in_(model_ids)))
        }
        if model_ids
        else {}
    )
    findings = drift.assess_groups(groups, evaluations, drift_policy(settings))
    if findings:
        warnings.append(
            "Drift findings compare this window with each model's own training-time evaluation. They are advisory, never change "
            "a model's status, and a single window can be unusual for ordinary reasons (holidays, outages, a short window)."
        )
    return AccuracyResponse(
        pbs_id=pbs,
        date_from=d_from,
        date_to=d_to,
        as_of=now,
        groups=[AccuracyGroup(**g) for g in groups],
        forecasts_pending=pending,
        warnings=warnings,
        drift=[DriftFinding(**f) for f in findings],
    )


def get_overview(
    db: Session,
    p: Principal,
    settings: Settings,
    pbs_id: int,
    *,
    horizon: int | None,
    actuals_days: int,
    accuracy_days: int,
    now: datetime | None = None,
) -> OverviewResponse:
    """G2: everything the forecast dashboard shows, in one request and one scope check.

    forecast is always present. actuals is null when the PBS has no ACTIVE model (no target definition to apply);
    accuracy is always attempted. A failure of one OPTIONAL section (a validation or data problem reported by the
    service layer, i.e. an AppError) is reported in `errors` under that section's name instead of failing the whole
    response, so the UI can show it; anything unexpected still raises. Windows end today in the business timezone.
    """
    if not 1 <= actuals_days <= MAX_ACTUALS_DAYS:
        raise Invalid(f"actuals_days must be between 1 and {MAX_ACTUALS_DAYS}")
    if not 1 <= accuracy_days <= MAX_ACCURACY_DAYS:
        raise Invalid(f"accuracy_days must be between 1 and {MAX_ACCURACY_DAYS}")
    pbs = _visible_pbs(db, p, pbs_id)
    now = now or datetime.now(UTC)
    today = business_today(settings.business_timezone, now)
    forecast = _forecast(db, settings, pbs, target_definition_id=None, horizon=horizon, now=now)
    errors: dict[str, str] = {}
    actuals: ActualsResponse | None = None
    if forecast.forecast_model is not None:
        try:
            actuals = _actuals(
                db,
                pbs,
                target_definition_id=forecast.forecast_model.target_definition_id,
                d_from=today - timedelta(days=actuals_days - 1),
                d_to=today,
                now=now,
            )
        except AppError as exc:
            errors["actuals"] = exc.message
    accuracy_out: AccuracyResponse | None = None
    if forecast.availability == "OK":
        try:
            accuracy_out = _accuracy(
                db,
                settings,
                pbs,
                d_from=today - timedelta(days=accuracy_days - 1),
                d_to=today,
                model_version_id=None,
                target_definition_id=None,
                now=now,
            )
        except AppError as exc:
            errors["accuracy"] = exc.message
    return OverviewResponse(
        pbs_id=pbs,
        as_of=now,
        forecast=forecast,
        actuals=actuals,
        accuracy=accuracy_out,
        errors=errors,
    )
