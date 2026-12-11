from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.config import Settings, get_settings
from app.core.permissions import Perm, Principal
from app.dependencies import Db, require_permission
from app.features.forecasting import forecast_service as svc
from app.features.forecasting import grid_service, zone_service
from app.features.forecasting.api_schemas import (
    AccuracyResponse,
    ActualsResponse,
    OverviewResponse,
    PbsForecastResponse,
)
from app.features.forecasting.grid_schemas import GridForecastResponse, GridRef
from app.features.forecasting.monitoring import pipeline_status
from app.features.forecasting.zone_schemas import (
    BrebForecastResponse,
    ZoneForecastResponse,
    ZoneRef,
)
from app.shared.pagination import Page, Pagination

router = APIRouter(prefix="/forecasting", tags=["forecasting"])
Cfg = Annotated[Settings, Depends(get_settings)]
Reader = Annotated[Principal, Depends(require_permission(Perm.FORECAST_READ))]
Ops = Annotated[Principal, Depends(require_permission(Perm.FORECAST_TRAIN))]
# forecast:zone_read is deliberately separate from (and not implied by) forecast:read.
ZoneReader = Annotated[Principal, Depends(require_permission(Perm.FORECAST_ZONE_READ))]
# forecast:grid_read (GF-7) likewise; the service also requires an ALL data scope (GF-8).
GridReader = Annotated[Principal, Depends(require_permission(Perm.FORECAST_GRID_READ))]


@router.get("/pbs/{pbs_id}", response_model=PbsForecastResponse)
def pbs_forecast(
    pbs_id: int,
    db: Db,
    p: Reader,
    cfg: Cfg,
    target_definition_id: int | None = None,
    horizon: Annotated[int | None, Query(ge=1, le=24)] = None,
) -> PbsForecastResponse:
    """Latest forecast of the PBS's ACTIVE model (most recently promoted if several targets are active)."""
    return svc.get_pbs_forecast(
        db, p, cfg, pbs_id, target_definition_id=target_definition_id, horizon=horizon
    )


@router.get("/pbs/{pbs_id}/overview", response_model=OverviewResponse)
def pbs_overview(
    pbs_id: int,
    db: Db,
    p: Reader,
    cfg: Cfg,
    horizon: Annotated[int | None, Query(ge=1, le=24)] = None,
    actuals_days: Annotated[int, Query(ge=1, le=31)] = 3,
    accuracy_days: Annotated[int, Query(ge=1, le=90)] = 14,
) -> OverviewResponse:
    """G2: forecast + recent actuals + recent accuracy for one PBS in one request (same data and rules as the three endpoints)."""
    return svc.get_overview(
        db, p, cfg, pbs_id, horizon=horizon, actuals_days=actuals_days, accuracy_days=accuracy_days
    )


@router.get("/pbs/{pbs_id}/actuals", response_model=ActualsResponse)
def pbs_actuals(
    pbs_id: int,
    db: Db,
    p: Reader,
    cfg: Cfg,
    target_definition_id: int,
    date_from: date,
    date_to: date,
) -> ActualsResponse:
    return svc.get_actuals(
        db,
        p,
        cfg,
        pbs_id,
        target_definition_id=target_definition_id,
        d_from=date_from,
        d_to=date_to,
    )


@router.get("/pbs/{pbs_id}/accuracy", response_model=AccuracyResponse)
def pbs_accuracy(
    pbs_id: int,
    db: Db,
    p: Reader,
    cfg: Cfg,
    date_from: date,
    date_to: date,
    target_definition_id: int | None = None,
) -> AccuracyResponse:
    """Accuracy of the PBS forecast (sum of its feeders' forecasts) on COMPLETE hours only (GF-14, GF-15)."""
    return svc.get_accuracy(
        db,
        p,
        cfg,
        pbs_id,
        d_from=date_from,
        d_to=date_to,
        target_definition_id=target_definition_id,
    )


@router.get("/zones", response_model=Page[ZoneRef])
def forecast_zones(db: Db, p: ZoneReader, params: Pagination) -> Page[ZoneRef]:
    """Zones whose forecast the caller may read: every Zone for an ALL scope, otherwise only Zones all of whose PBS are readable."""
    return zone_service.list_zones(db, p, params)


@router.get("/zones/{zone_id}", response_model=ZoneForecastResponse)
def zone_forecast(
    zone_id: int,
    db: Db,
    p: ZoneReader,
    forecast_date: date,
    target_definition_id: int,
    horizon: Annotated[int, Query(ge=1, le=24)] = 1,
) -> ZoneForecastResponse:
    """Hourly Zone forecast = sum of the Zone's PBS forecasts per hour, with COMPLETE / PARTIAL / MISSING per hour.
    The daily view is not available (see `daily.reason`)."""
    return zone_service.get_zone_forecast(
        db,
        p,
        zone_id,
        forecast_date=forecast_date,
        target_definition_id=target_definition_id,
        horizon=horizon,
    )


@router.get("/breb", response_model=BrebForecastResponse)
def breb_forecast(
    db: Db,
    p: ZoneReader,
    forecast_date: date,
    target_definition_id: int,
    horizon: Annotated[int, Query(ge=1, le=24)] = 1,
) -> BrebForecastResponse:
    """Hourly BREB forecast = sum of all PBS forecasts (every attributed feeder forecast once), with a per-Zone breakdown (GF-12).
    `forecast:zone_read` AND an all-PBS data scope; any other scope gets 404."""
    return zone_service.get_breb_forecast(
        db,
        p,
        forecast_date=forecast_date,
        target_definition_id=target_definition_id,
        horizon=horizon,
    )


@router.get("/grids", response_model=Page[GridRef])
def forecast_grids(db: Db, p: GridReader, params: Pagination) -> Page[GridRef]:
    """Grids whose forecast the caller may read: every Grid for an all-PBS account, none for any other scope (GF-8)."""
    return grid_service.list_grids(db, p, params)


@router.get("/grids/{grid_id}", response_model=GridForecastResponse)
def grid_forecast(
    grid_id: int,
    db: Db,
    p: GridReader,
    forecast_date: date,
    target_definition_id: int,
    horizon: Annotated[int, Query(ge=1, le=24)] = 1,
) -> GridForecastResponse:
    """Hourly Grid forecast = sum of the Grid's FEEDER forecasts per hour, with COMPLETE / PARTIAL / MISSING per hour (GF-1..GF-9).
    Hourly only: there is no daily Grid forecast (GF-4)."""
    return grid_service.get_grid_forecast(
        db,
        p,
        grid_id,
        forecast_date=forecast_date,
        target_definition_id=target_definition_id,
        horizon=horizon,
    )


@router.get("/status")
def pipeline_health(db: Db, p: Ops, cfg: Cfg) -> dict:  # type: ignore[type-arg]
    """Operational status (workers, queue, last successful runs, alerts). Restricted: it exposes infrastructure details."""
    return pipeline_status(db, cfg)
