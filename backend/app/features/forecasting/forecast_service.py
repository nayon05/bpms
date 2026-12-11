"""Read-side forecasting services: PBS forecast, actuals, accuracy, overview. All scope-checked server-side.

GF revision 2 (GF-11): a PBS forecast is the sum of the forecasts of the feeders assigned to the PBS; PBS-level models are retired.
"""

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.exceptions import AppError, Invalid, NotFound
from app.core.permissions import Principal
from app.features.forecasting import aggregation_repository as arepo
from app.features.forecasting import aggregation_service as agg
from app.features.forecasting.aggregation import (
    FeederRef,
    HourStatus,
    aggregate,
    pbs_member,
    select_forecasts,
    window_hours,
)
from app.features.forecasting.api_schemas import (
    AccuracyGroup,
    AccuracyResponse,
    ActualPoint,
    ActualsResponse,
    ForecastPoint,
    OverviewResponse,
    PbsForecastResponse,
    TargetRef,
)
from app.features.forecasting.models import TargetDefinition
from app.features.forecasting.scoring import dataset_config_for, load_target, window_bounds
from app.features.pbs import repository as pbs_repo
from app.ml import accuracy
from app.ml.extract import build_dataset
from app.ml.features import series_from_dataset
from app.shared.limits import MAX_ACCURACY_DAYS, MAX_ACTUALS_DAYS
from app.shared.timezone import business_today

ORIGIN_LOOKBACK = 48  # newest forecast origins examined for one attributed to the PBS

NOTES = [
    "PBS forecast = sum of the forecasts of the feeders assigned to this PBS in each hour (decision GF-11; no PBS-level model).",
    "PARTIAL: one or more feeder forecasts are missing, so the value is the sum of the available feeders only and is NOT a PBS "
    "total. MISSING: no value; a missing forecast is never counted as zero.",
    agg.INTERVAL_NOTE,
    "Forecasts are only as meaningful as the approved target definition they were trained on; this is not an accuracy claim.",
]


def _visible_pbs(db: Session, p: Principal, pbs_id: int) -> int:
    p.scope.ensure_visible()
    eff = p.scope.restrict_pbs_id(pbs_id)  # cross-PBS -> 404 (existence not leaked)
    if eff is None or pbs_repo.get_row(db, p.scope, eff) is None:
        raise NotFound("PBS not found")
    return eff


def _pbs_feeders(db: Session, pbs: int, d_from: date, d_to: date) -> list[FeederRef]:
    """Feeders with an assignment to this PBS touching [d_from, d_to]; the hour-by-hour attribution decides which hours count."""
    return arepo.feeders(db, ids=arepo.feeder_ids_assigned_to(db, [pbs], d_from, d_to))


def _target_ref(t: TargetDefinition) -> TargetRef:
    return TargetRef(id=t.id, name=t.name, version=t.version, status=t.status)


def _one(values: list[int | None]) -> int | None:
    """The common value of the sources, or None when they differ or are absent."""
    distinct = set(values)
    return distinct.pop() if len(distinct) == 1 else None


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
    """Scope-free body: callers MUST have resolved `pbs` through _visible_pbs.

    GF-11: the PBS forecast is ONLY the sum of the forecasts of the feeders assigned to the PBS (no PBS-level model). The latest
    forecast = the newest forecast origin among those feeders; each hour after it is aggregated from the feeders' forecasts made
    from that origin (lead time = hours after the origin), with the shared rules (one forecast per feeder-hour, GF-10
    attribution, GF-9a, COMPLETE / PARTIAL / MISSING)."""
    now = now or datetime.now(UTC)
    today = business_today(settings.business_timezone, now)
    feeders = _pbs_feeders(db, pbs, today - timedelta(days=2), today + timedelta(days=2))
    models = arepo.active_feeder_models(db, (f.id for f in feeders))
    if target_definition_id is not None:
        models = [m for m in models if m.target_definition_id == target_definition_id]
    empty = dict(
        pbs_id=pbs,
        forecast_origin=None,
        generated_at=None,
        input_cutoff=None,
        data_quality_status=None,
        stale=None,
        points=[],
        notes=list(NOTES),
    )
    if not models:
        target = (
            db.get(TargetDefinition, target_definition_id)
            if target_definition_id is not None
            else None
        )
        return PbsForecastResponse(
            availability="NO_ACTIVE_MODEL",
            target=_target_ref(target) if target else None,
            active_feeder_models=0,
            other_active_targets=0,
            **empty,
        )
    chosen = (
        models[0].target_definition_id
    )  # deterministic: the target of the most recently promoted ACTIVE feeder model
    target = agg.aggregatable_target(db, chosen)
    mine = [m for m in models if m.target_definition_id == chosen]
    others = len({m.target_definition_id for m in models}) - 1
    # the latest forecast = the newest origin with at least one feeder forecast attributed to THIS PBS (GF-10): a feeder that has
    # since moved to another PBS may have newer forecasts that belong there, never here
    history = _pbs_feeders(db, pbs, date.min, today + timedelta(days=2))
    origin: datetime | None = None
    loaded: agg.Loaded | None = None
    for candidate in arepo.latest_origins(db, (f.id for f in history), chosen, ORIGIN_LOOKBACK):
        rows = arepo.forecast_rows(
            db,
            (f.id for f in history),
            chosen,
            candidate,
            candidate + timedelta(hours=25),
            origin=candidate,
        )
        trial = agg.load(db, history, chosen, sorted({r.target_ts for r in rows}), origin=candidate)
        if any(trial.attribution.get(k) == pbs for k in trial.forecasts):
            origin, loaded = candidate, trial
            break
    if origin is None or loaded is None:
        return PbsForecastResponse(
            availability="NO_FORECAST_YET",
            target=_target_ref(target),
            active_feeder_models=len(mine),
            other_active_targets=others,
            **empty,
        )
    if horizon is not None:
        wanted = origin + timedelta(hours=horizon)
        loaded = agg.Loaded(
            [h for h in loaded.hours if h == wanted],
            loaded.feeders,
            loaded.attribution,
            {k: v for k, v in loaded.forecasts.items() if k[1] == wanted},
        )
    # hours of the origin in which none of this PBS's feeders was assigned to it are not part of its forecast
    result = [h for h in agg.run(loaded, pbs_member(pbs)) if h.total_feeder_count]
    codes = agg.pbs_codes(db, {pbs})
    fcodes = {f.id: f.code for f in history}
    used = [s.forecast for h in result for s in h.sources]
    generated = agg.newest(result)
    points = []
    for h in result:
        out = agg.hour_out(h, codes, fcodes)
        quality = sorted({s.forecast.data_quality_status for s in h.sources})
        points.append(
            ForecastPoint(
                horizon_hours=int((h.hour_start_at - origin) / timedelta(hours=1)),
                target_ts=h.hour_start_at,
                status=h.status.value,
                predicted_mw=h.forecast_mw,
                data_quality_status=None
                if not quality
                else ("OK" if quality == ["OK"] else next(q for q in quality if q != "OK")),
                available_feeder_count=h.available_feeder_count,
                total_feeder_count=h.total_feeder_count,
                missing_feeders=out.missing_feeders,
                sources=out.sources,
            )
        )
    statuses = sorted({fc.data_quality_status for fc in used})
    cutoffs = [fc.input_cutoff for fc in used if fc.input_cutoff is not None]
    return PbsForecastResponse(
        pbs_id=pbs,
        availability="OK",
        target=_target_ref(target),
        active_feeder_models=len(mine),
        other_active_targets=others,
        forecast_origin=origin,
        generated_at=generated,
        input_cutoff=min(cutoffs) if cutoffs else None,
        data_quality_status=None
        if not statuses
        else ("OK" if statuses == ["OK"] else next(q for q in statuses if q != "OK")),
        stale=(now - generated) > timedelta(minutes=settings.forecast_stale_after_minutes)
        if generated
        else None,
        points=points,
        intervals_available=False,
        interval_level=None,
        holiday_calendar_revision=_one([fc.holiday_calendar_revision for fc in used]),
        holiday_coverage_version=_one([fc.holiday_coverage_version for fc in used]),
        notes=list(NOTES),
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
    target_definition_id: int | None,
    now: datetime | None = None,
) -> AccuracyResponse:
    return _accuracy(
        db,
        settings,
        _visible_pbs(db, p, pbs_id),
        d_from=d_from,
        d_to=d_to,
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
    target_definition_id: int | None,
    now: datetime | None,
) -> AccuracyResponse:
    """Scope-free body: callers MUST have resolved `pbs` through _visible_pbs.

    GF-14 / GF-15: the PBS aggregate (sum of its feeders' forecasts, the same selection and attribution as the forecast view) is
    scored against the PBS actuals per target and lead time, on COMPLETE hours only; hours with a missing feeder forecast are
    counted in `incomplete_hours_excluded`. Monitoring only: it never blocks a feeder model's promotion."""
    if d_to < d_from:
        raise Invalid("date_to must not be before date_from")
    if (d_to - d_from).days + 1 > MAX_ACCURACY_DAYS:
        raise Invalid(f"At most {MAX_ACCURACY_DAYS} days per request")
    now = now or datetime.now(UTC)
    start, end = window_bounds(settings, d_from, d_to)
    feeders = _pbs_feeders(db, pbs, d_from - timedelta(days=1), d_to + timedelta(days=1))
    ids = [f.id for f in feeders]
    hours = window_hours(start, end)
    targets = (
        [target_definition_id]
        if target_definition_id is not None
        else arepo.forecast_targets(db, ids, start, end)
    )
    groups: list[dict[str, Any]] = []
    pending = 0
    member = pbs_member(pbs)
    for tid in targets:
        target = agg.aggregatable_target(db, tid)
        base = agg.load(
            db, feeders, tid, hours
        )  # attribution only; forecasts are chosen per lead time below
        rows = arepo.forecast_rows(db, ids, tid, start, end)
        horizons = sorted({r.horizon_hours for r in rows})
        records: list[dict[str, Any]] = []
        excluded: dict[int, int] = {}
        for hz in horizons:
            chosen = select_forecasts(r for r in rows if r.horizon_hours == hz)
            for h in aggregate(hours, feeders, base.attribution, chosen, member):
                if h.status is HourStatus.COMPLETE and h.forecast_mw is not None:
                    records.append(
                        {
                            "model_version_id": 0,
                            "algorithm": "feeder_sum",
                            "target_definition_id": tid,
                            "horizon_hours": hz,
                            "target_ts": h.hour_start_at,
                            "predicted_mw": float(h.forecast_mw),
                        }
                    )
                elif h.status is HourStatus.PARTIAL:
                    excluded[hz] = excluded.get(hz, 0) + 1
        if not records:
            for hz, n in sorted(excluded.items()):
                groups.append(_empty_group(tid, hz, n))
            continue
        ds = build_dataset(
            db,
            dataset_config_for(target),
            [pbs],
            d_from - timedelta(days=1),
            d_to + timedelta(days=1),
            now,
        )
        actual = (
            series_from_dataset(ds.frame, pbs)
            if not ds.frame.empty
            else pd.Series(dtype=float, index=pd.DatetimeIndex([], tz=settings.business_timezone))
        )
        scored, pend = accuracy.score_forecasts(pd.DataFrame(records), actual, pd.Timestamp(now))
        pending += pend
        for g in scored:
            hz = g["horizon_hours"]
            g["model_version_id"] = None
            g["incomplete_hours_excluded"] = (
                sum(excluded.values()) if hz is None else excluded.get(hz, 0)
            )
        groups += scored
    warnings = [
        "PBS accuracy scores the sum of the feeders' forecasts against the PBS actuals (the target definition applied to entries "
        "as known now), on COMPLETE hours only: an hour with a missing feeder forecast is never scored "
        "(incomplete_hours_excluded).",
        "Only forecasts whose target interval has completed are scored; this is not an accuracy claim for any other period.",
        "Monitoring only: PBS accuracy never blocks a feeder model's promotion (GF-14). Drift checks run per feeder model.",
    ]
    if any(g["small_sample"] for g in groups):
        warnings.append(
            f"Groups marked small_sample have fewer than {accuracy.SMALL_SAMPLE} matched forecasts: treat as anecdotal."
        )
    return AccuracyResponse(
        pbs_id=pbs,
        date_from=d_from,
        date_to=d_to,
        as_of=now,
        groups=[AccuracyGroup(**g) for g in groups],
        forecasts_pending=pending,
        warnings=warnings,
        drift=[],
    )


def _empty_group(tid: int, hz: int, excluded: int) -> dict[str, Any]:
    return {
        "model_version_id": None,
        "algorithm": "feeder_sum",
        "target_definition_id": tid,
        "horizon_hours": hz,
        "n_forecasts": 0,
        "n_matched": 0,
        "matched_pct": None,
        "mae": None,
        "rmse": None,
        "wape": None,
        "bias": None,
        "bias_pct": None,
        "small_sample": True,
        "incomplete_hours_excluded": excluded,
    }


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

    forecast is always present. actuals is null when no feeder of the PBS has an ACTIVE model (no target definition to apply);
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
    if forecast.target is not None:
        try:
            actuals = _actuals(
                db,
                pbs,
                target_definition_id=forecast.target.id,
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
                target_definition_id=forecast.target.id if forecast.target else None,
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
