from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.config import Settings, get_settings
from app.core.permissions import Perm, Principal
from app.dependencies import Ctx, Db, require_permission
from app.features.forecasting import models_service as ms
from app.features.forecasting import registry_service as reg
from app.features.forecasting.api_schemas import (
    ModelDetail,
    ModelOut,
    PromoteRequest,
    RejectRequest,
    TrainingRequest,
    TrainingRunOut,
)
from app.ml.acceptance import AcceptanceCriteria
from app.shared.pagination import Page, Pagination

router = APIRouter(prefix="/forecasting", tags=["forecasting"])
Cfg = Annotated[Settings, Depends(get_settings)]
Reader = Annotated[Principal, Depends(require_permission(Perm.FORECAST_READ))]
Trainer = Annotated[Principal, Depends(require_permission(Perm.FORECAST_TRAIN))]
Promoter = Annotated[Principal, Depends(require_permission(Perm.FORECAST_PROMOTE))]


@router.get("/models", response_model=Page[ModelOut])
def list_models(
    db: Db,
    p: Reader,
    params: Pagination,
    pbs_id: int | None = None,
    status_filter: str | None = None,
    target_definition_id: int | None = None,
) -> Page[ModelOut]:
    items, total = ms.list_models(
        db,
        p,
        params,
        pbs_id=pbs_id,
        status=status_filter,
        target_definition_id=target_definition_id,
    )
    return Page(items=items, total=total, limit=params.limit, offset=params.offset)


@router.get("/models/{model_id}", response_model=ModelDetail)
def get_model(model_id: int, db: Db, p: Reader) -> ModelDetail:
    return ms.get_model_detail(db, p, model_id)


@router.post("/models/{model_id}/promote", response_model=ModelOut)
def promote(
    model_id: int, body: PromoteRequest, db: Db, ctx: Ctx, p: Promoter, cfg: Cfg
) -> ModelOut:
    """Promote a CANDIDATE. 409 unless the target is approved, the artifact verifies and the criteria PASS."""
    criteria = AcceptanceCriteria(
        min_relative_wape_improvement_pct=body.min_relative_wape_improvement_pct,
        max_abs_bias_pct=body.max_abs_bias_pct,
        min_folds=body.min_folds,
        min_test_rows=body.min_test_rows,
        required_horizons=tuple(body.required_horizons),
    )
    return ms.model_out(reg.promote_model(db, ctx, p, cfg, model_id, criteria))


@router.post("/models/{model_id}/rollback", response_model=ModelOut)
def rollback(model_id: int, db: Db, ctx: Ctx, p: Promoter, cfg: Cfg) -> ModelOut:
    """Roll back FROM this ACTIVE model to the version it superseded; returns the restored version."""
    return ms.model_out(reg.rollback_model(db, ctx, p, cfg, model_id))


@router.post("/models/{model_id}/reject", response_model=ModelOut)
def reject(model_id: int, body: RejectRequest, db: Db, ctx: Ctx, p: Promoter) -> ModelOut:
    return ms.model_out(reg.reject_model(db, ctx, p, model_id, body.reason))


@router.post("/training-runs", response_model=TrainingRunOut, status_code=status.HTTP_202_ACCEPTED)
def request_training(
    body: TrainingRequest, response: Response, db: Db, ctx: Ctx, p: Trainer, cfg: Cfg
) -> TrainingRunOut:
    """Queue a training run (never executed inside the request). Poll the Location URL for progress."""
    overrides = body.eval_overrides.model_dump(exclude_none=True) if body.eval_overrides else None
    run = reg.request_training(
        db,
        ctx,
        p,
        cfg,
        target_definition_id=body.target_definition_id,
        pbs_id=body.pbs_id,
        feeder_id=body.feeder_id,
        date_from=body.date_from,
        date_to=body.date_to,
        model_name=body.model_name,
        eval_overrides=overrides,
    )
    response.headers["Location"] = f"/api/v1/forecasting/training-runs/{run.id}"
    return ms.run_out(db, run)


@router.get("/training-runs", response_model=Page[TrainingRunOut])
def list_runs(
    db: Db,
    p: Reader,
    params: Pagination,
    pbs_id: int | None = None,
    status_filter: str | None = None,
) -> Page[TrainingRunOut]:
    items, total = ms.list_runs(db, p, params, pbs_id=pbs_id, status=status_filter)
    return Page(items=items, total=total, limit=params.limit, offset=params.offset)


@router.get("/training-runs/{run_id}", response_model=TrainingRunOut)
def get_run(run_id: int, db: Db, p: Reader) -> TrainingRunOut:
    return ms.get_run_out(db, p, run_id)
