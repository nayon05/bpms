"""Zone forecast service (C6; ZF-1..ZF-4). Read-only: it never writes, rescales or invents a forecast.

Scope (ZF-3): an ALL scope reads every Zone. Any other scope reads a Zone only when the Zone has at least one PBS and EVERY PBS of
the Zone (active or not) is readable; otherwise the Zone does not exist for the caller (404, existence not leaked). A Zone total
never mixes in PBS the caller may not read, and a partial view of a Zone is never offered as the Zone."""

from datetime import date, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core.exceptions import NotFound
from app.core.permissions import Principal, Scope, ScopeKind
from app.features.forecasting import zone_repository as repo
from app.features.forecasting.zone_logic import ZoneHourStatus, ZonePbs, aggregate_day, day_hours
from app.features.forecasting.zone_schemas import (
    DailyZoneForecast,
    TargetBrief,
    ZoneForecastHour,
    ZoneForecastResponse,
    ZoneForecastSource,
    ZoneForecastSummary,
    ZonePbsOut,
    ZoneRef,
)
from app.shared.operational_time import OPERATIONAL_TIMEZONE
from app.shared.pagination import Page, PageParams

DAILY_REASON = (
    "Daily Zone forecast is not available: PBS forecasts are hourly MW values only, there is no PBS daily forecast, "
    "and hourly MW values may not be added up into a daily figure (decision U-6, MW-only)."
)
NOTES = [
    "Zone forecast = sum of the PBS forecasts of the Zone for each hour (no weighting, no averaging).",
    "PARTIAL: one or more PBS forecasts are missing, so the value is the sum of the available PBS only and is NOT a Zone total.",
    "MISSING: no PBS forecast exists for that hour; there is no value. A missing forecast is never counted as zero.",
    "Every PBS contributes the forecast made the chosen number of hours before the hour, for the chosen target definition.",
    "Forecasts are only as meaningful as the target definition they were trained on; this is not an accuracy claim.",
]


def zone_readable(scope: Scope, pbs_ids: frozenset[int]) -> bool:
    if scope.kind is ScopeKind.ALL:
        return True
    return bool(pbs_ids) and pbs_ids <= scope.readable_pbs_ids


def list_zones(db: Session, p: Principal, params: PageParams) -> Page[ZoneRef]:
    p.scope.ensure_visible()
    items = [
        ZoneRef(id=z.id, code=z.code, name=z.name)
        for z, members in repo.zones_with_pbs(db)
        if zone_readable(p.scope, members)
    ]
    return Page[ZoneRef](
        items=items[params.offset : params.offset + params.limit],
        total=len(items),
        limit=params.limit,
        offset=params.offset,
    )


def get_zone_forecast(
    db: Session,
    p: Principal,
    zone_id: int,
    *,
    forecast_date: date,
    target_definition_id: int,
    horizon: int,
) -> ZoneForecastResponse:
    p.scope.ensure_visible()
    zone = repo.get_zone(db, zone_id)
    members = repo.zone_pbs(db, zone_id) if zone is not None else []
    if zone is None or not zone_readable(p.scope, frozenset(m.id for m in members)):
        raise NotFound("Zone not found")
    target = repo.get_target(db, target_definition_id)
    if target is None:
        raise NotFound("Target definition not found")
    hours = day_hours(forecast_date)
    found = repo.hour_forecasts(
        db,
        (m.id for m in members),
        target.id,
        horizon,
        hours[0],
        hours[-1] + timedelta(hours=1),
    )
    result = aggregate_day(hours, members, found)
    used = [f for h in result for _, f in h.sources]
    tz = ZoneInfo(OPERATIONAL_TIMEZONE)

    def pbs_out(m: ZonePbs) -> ZonePbsOut:
        return ZonePbsOut(id=m.id, code=m.code, name=m.name, is_active=m.is_active)

    out_hours = [
        ZoneForecastHour(
            hour_start_at=h.hour_start_at,
            local_hour=h.hour_start_at.astimezone(tz).hour,
            status=h.status.value,
            forecast_mw=h.forecast_mw,
            available_pbs_count=h.available_pbs_count,
            total_pbs_count=h.total_pbs_count,
            missing_pbs=[pbs_out(m) for m in h.missing],
            sources=[
                ZoneForecastSource(
                    pbs_id=m.id,
                    pbs_code=m.code,
                    predicted_mw=f.predicted_mw,
                    model_version_id=f.model_version_id,
                    generated_at=f.generated_at,
                )
                for m, f in h.sources
            ],
        )
        for h in result
    ]
    count = {s: sum(1 for h in result if h.status is s) for s in ZoneHourStatus}
    return ZoneForecastResponse(
        zone_id=zone.id,
        zone_code=zone.code,
        zone_name=zone.name,
        forecast_date=forecast_date,
        timezone=OPERATIONAL_TIMEZONE,
        target=TargetBrief(
            id=target.id, name=target.name, version=target.version, status=target.status
        ),
        horizon_hours=horizon,
        pbs=[pbs_out(m) for m in members],
        hours=out_hours,
        summary=ZoneForecastSummary(
            complete_hours=count[ZoneHourStatus.COMPLETE],
            partial_hours=count[ZoneHourStatus.PARTIAL],
            missing_hours=count[ZoneHourStatus.MISSING],
        ),
        daily=DailyZoneForecast(reason=DAILY_REASON),
        generated_at=max((f.generated_at for f in used), default=None),
        notes=list(NOTES),
    )
