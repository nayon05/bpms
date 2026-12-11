"""Grid forecast (GF-1..GF-15): the hourly sum of the forecasts of the Grid's feeders, each feeder-hour counted only while the
feeder has a PBS assignment (GF-9a). Read-only. Scope (GF-8): only an ALL data scope reads Grids; any other scope gets an empty
list and 404 (existence not leaked)."""

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFound
from app.core.permissions import Principal, ScopeKind
from app.features.forecasting import aggregation_repository as arepo
from app.features.forecasting import aggregation_service as agg
from app.features.forecasting.aggregation import day_hours, grid_member
from app.features.forecasting.grid_schemas import GridForecastResponse, GridRef
from app.features.grids.models import Grid
from app.shared.operational_time import OPERATIONAL_TIMEZONE
from app.shared.pagination import Page, PageParams

NOTES = [
    "Grid forecast = sum of the forecasts of the Grid's feeders for each hour. A Grid and a PBS are two views of the same "
    "feeders: never add Grid totals to PBS totals.",
    *agg.common_notes("Grid"),
    "Hourly only: there is no daily Grid forecast.",
]


def _all_scope(p: Principal) -> bool:
    p.scope.ensure_visible()
    return p.scope.kind is ScopeKind.ALL


def list_grids(db: Session, p: Principal, params: PageParams) -> Page[GridRef]:
    items = (
        [
            GridRef(id=g.id, code=g.code, name=g.name, is_active=g.is_active)
            for g in db.scalars(select(Grid).order_by(Grid.code))
        ]
        if _all_scope(p)
        else []
    )
    return Page[GridRef](
        items=items[params.offset : params.offset + params.limit],
        total=len(items),
        limit=params.limit,
        offset=params.offset,
    )


def get_grid_forecast(
    db: Session,
    p: Principal,
    grid_id: int,
    *,
    forecast_date: date,
    target_definition_id: int,
    horizon: int,
) -> GridForecastResponse:
    if not _all_scope(p):
        raise NotFound("Grid not found")
    grid = db.get(Grid, grid_id)
    if grid is None:
        raise NotFound("Grid not found")
    target = agg.aggregatable_target(db, target_definition_id)
    feeders = arepo.feeders(db, grid_id=grid.id)
    loaded = agg.load(db, feeders, target.id, day_hours(forecast_date), horizon=horizon)
    member, static = grid_member(grid.id)
    result = agg.run(loaded, member, static)
    codes = agg.pbs_codes(db, agg.codes_for(result))
    fcodes = {f.id: f.code for f in feeders}
    return GridForecastResponse(
        grid_id=grid.id,
        grid_code=grid.code,
        grid_name=grid.name,
        grid_is_active=grid.is_active,
        forecast_date=forecast_date,
        timezone=OPERATIONAL_TIMEZONE,
        target=agg.target_brief(target),
        horizon_hours=horizon,
        feeders=agg.feeders_out(feeders),
        hours=[agg.hour_out(h, codes, fcodes) for h in result],
        summary=agg.summary(result),
        generated_at=agg.newest(result),
        notes=list(NOTES),
    )
