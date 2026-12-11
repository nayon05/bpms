"""Zone and BREB forecasts (C6, ZF-1..ZF-4; GF revision 2, GF-10..GF-15). Read-only: nothing is written, rescaled or invented.

Zone = sum of its PBS forecasts, where every PBS forecast is the sum of the feeders assigned to it in that hour; it is computed
in ONE pass over the feeder-hours attributed to the Zone's PBS (never by adding stored PBS numbers), so every feeder-hour counts
once and the per-PBS breakdown adds up to the Zone value. BREB (GF-12) = every attributed feeder-hour, broken down by Zone.

Scope (ZF-3): an ALL scope reads every Zone; any other scope reads a Zone only when the Zone has at least one PBS and EVERY PBS of
the Zone is readable; otherwise 404. BREB: `forecast:zone_read` AND an ALL scope only (GF-12); otherwise 404."""

from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.core.exceptions import NotFound
from app.core.permissions import Principal, Scope, ScopeKind
from app.features.forecasting import aggregation_repository as arepo
from app.features.forecasting import aggregation_service as agg
from app.features.forecasting import zone_repository as repo
from app.features.forecasting.aggregation import breb_member, day_hours, pbs_member, zone_member
from app.features.forecasting.zone_repository import ZonePbs
from app.features.forecasting.zone_schemas import (
    BrebForecastResponse,
    DailyZoneForecast,
    ZoneForecastResponse,
    ZonePbsOut,
    ZoneRef,
)
from app.shared.operational_time import OPERATIONAL_TIMEZONE
from app.shared.pagination import Page, PageParams

DAILY_REASON = (
    "Daily Zone forecast is not available: forecasts are hourly MW values only, and hourly MW values may not be added up "
    "into a daily figure (decision U-6, MW-only)."
)
ZONE_NOTES = [
    "Zone forecast = sum of the PBS forecasts of the Zone, each PBS forecast being the sum of the forecasts of the feeders "
    "assigned to it in that hour. The per-PBS breakdown shows each PBS's own status.",
    *agg.common_notes("Zone"),
]
BREB_NOTES = [
    "BREB forecast = sum of all PBS forecasts (every feeder forecast counted once, under the PBS it was assigned to in that "
    "hour). The per-Zone breakdown shows each Zone's own status.",
    *agg.common_notes("BREB"),
    "Hourly only: there is no daily BREB forecast.",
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


def _pbs_out(m: ZonePbs) -> ZonePbsOut:
    return ZonePbsOut(id=m.id, code=m.code, name=m.name, is_active=m.is_active)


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
    target = agg.aggregatable_target(db, target_definition_id)
    pbs_ids = frozenset(m.id for m in members)
    feeders = arepo.feeders(
        db,
        ids=arepo.feeder_ids_assigned_to(
            db, pbs_ids, forecast_date - timedelta(days=1), forecast_date + timedelta(days=1)
        ),
    )
    loaded = agg.load(db, feeders, target.id, day_hours(forecast_date), horizon=horizon)
    result = agg.run(loaded, zone_member(pbs_ids))
    per_pbs = {m.id: agg.run(loaded, pbs_member(m.id)) for m in members}
    codes = {m.id: m.code for m in members}
    fcodes = {f.id: f.code for f in feeders}
    hours = [
        agg.hour_out(
            h,
            codes,
            fcodes,
            [agg.group_out("PBS", m.id, m.code, per_pbs[m.id][i]) for m in members],
        )
        for i, h in enumerate(result)
    ]
    return ZoneForecastResponse(
        zone_id=zone.id,
        zone_code=zone.code,
        zone_name=zone.name,
        forecast_date=forecast_date,
        timezone=OPERATIONAL_TIMEZONE,
        target=agg.target_brief(target),
        horizon_hours=horizon,
        pbs=[_pbs_out(m) for m in members],
        hours=hours,
        summary=agg.summary(result),
        daily=DailyZoneForecast(reason=DAILY_REASON),
        generated_at=agg.newest(result),
        notes=list(ZONE_NOTES),
    )


def get_breb_forecast(
    db: Session, p: Principal, *, forecast_date: date, target_definition_id: int, horizon: int
) -> BrebForecastResponse:
    p.scope.ensure_visible()
    if p.scope.kind is not ScopeKind.ALL:
        raise NotFound("BREB forecast not found")
    target = agg.aggregatable_target(db, target_definition_id)
    zones = repo.zones_with_pbs(db)
    feeders = arepo.feeders(db)
    loaded = agg.load(db, feeders, target.id, day_hours(forecast_date), horizon=horizon)
    member, static = breb_member()
    result = agg.run(loaded, member, static)
    per_zone = {z.id: agg.run(loaded, zone_member(pbs)) for z, pbs in zones}
    codes = agg.pbs_codes(db, agg.codes_for(result))
    fcodes = {f.id: f.code for f in feeders}
    hours = [
        agg.hour_out(
            h,
            codes,
            fcodes,
            [agg.group_out("ZONE", z.id, z.code, per_zone[z.id][i]) for z, _ in zones],
        )
        for i, h in enumerate(result)
    ]
    return BrebForecastResponse(
        forecast_date=forecast_date,
        timezone=OPERATIONAL_TIMEZONE,
        target=agg.target_brief(target),
        horizon_hours=horizon,
        zones=[ZoneRef(id=z.id, code=z.code, name=z.name) for z, _ in zones],
        hours=hours,
        summary=agg.summary(result),
        generated_at=agg.newest(result),
        notes=list(BREB_NOTES),
    )
