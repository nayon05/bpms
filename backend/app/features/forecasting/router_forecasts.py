from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.config import Settings, get_settings
from app.core.permissions import Perm, Principal
from app.dependencies import Db, require_permission
from app.features.forecasting import forecast_service as svc
from app.features.forecasting.api_schemas import (
    AccuracyResponse,
    ActualsResponse,
    OverviewResponse,
    PbsForecastResponse,
)
from app.features.forecasting.monitoring import pipeline_status

router = APIRouter(prefix="/forecasting", tags=["forecasting"])
Cfg = Annotated[Settings, Depends(get_settings)]
Reader = Annotated[Principal, Depends(require_permission(Perm.FORECAST_READ))]
Ops = Annotated[Principal, Depends(require_permission(Perm.FORECAST_TRAIN))]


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
    model_version_id: int | None = None,
    target_definition_id: int | None = None,
) -> AccuracyResponse:
    return svc.get_accuracy(
        db,
        p,
        cfg,
        pbs_id,
        d_from=date_from,
        d_to=date_to,
        model_version_id=model_version_id,
        target_definition_id=target_definition_id,
    )


@router.get("/status")
def pipeline_health(db: Db, p: Ops, cfg: Cfg) -> dict:  # type: ignore[type-arg]
    """Operational status (workers, queue, last successful runs, alerts). Restricted: it exposes infrastructure details."""
    return pipeline_status(db, cfg)
