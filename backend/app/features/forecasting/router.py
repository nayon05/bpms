from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response, status

from app.config import Settings, get_settings
from app.core.permissions import Perm, Principal
from app.dependencies import Ctx, Db, require_permission
from app.features.forecasting import service
from app.features.forecasting.schemas import (
    ApproveRequest,
    DataQualityResponse,
    RetireRequest,
    TargetCreate,
    TargetOut,
    TargetUpdate,
)
from app.shared.pagination import Page, Pagination

router = APIRouter(prefix="/forecasting", tags=["forecasting"])
Cfg = Annotated[Settings, Depends(get_settings)]
Reader = Annotated[Principal, Depends(require_permission(Perm.FORECAST_READ))]
Manager = Annotated[Principal, Depends(require_permission(Perm.FORECAST_TARGET_MANAGE))]
Approver = Annotated[Principal, Depends(require_permission(Perm.FORECAST_TARGET_APPROVE))]


@router.get("/target-definitions", response_model=Page[TargetOut])
def list_targets(
    db: Db,
    p: Reader,
    params: Pagination,
    name: str | None = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
) -> Page[TargetOut]:
    items, total = service.list_targets(db, params, name, status_filter)
    return Page(
        items=[TargetOut.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.post("/target-definitions", response_model=TargetOut, status_code=status.HTTP_201_CREATED)
def create_target(body: TargetCreate, db: Db, ctx: Ctx, p: Manager) -> TargetOut:
    return TargetOut.model_validate(service.create_target(db, ctx, p, body))


@router.get("/target-definitions/{target_id}", response_model=TargetOut)
def get_target(target_id: int, db: Db, p: Reader) -> TargetOut:
    return TargetOut.model_validate(service.get_target(db, target_id))


@router.patch("/target-definitions/{target_id}", response_model=TargetOut)
def update_target(target_id: int, body: TargetUpdate, db: Db, ctx: Ctx, p: Manager) -> TargetOut:
    return TargetOut.model_validate(service.update_target(db, ctx, p, target_id, body))


@router.post("/target-definitions/{target_id}/approve", response_model=TargetOut)
def approve_target(
    target_id: int, body: ApproveRequest, db: Db, ctx: Ctx, p: Approver, cfg: Cfg
) -> TargetOut:
    return TargetOut.model_validate(service.approve_target(db, ctx, p, cfg, target_id, body))


@router.post("/target-definitions/{target_id}/retire", response_model=TargetOut)
def retire_target(target_id: int, body: RetireRequest, db: Db, ctx: Ctx, p: Approver) -> TargetOut:
    return TargetOut.model_validate(service.retire_target(db, ctx, p, target_id, body))


@router.delete("/target-definitions/{target_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_target(target_id: int, db: Db, ctx: Ctx, p: Manager) -> Response:
    service.delete_target(db, ctx, p, target_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/data-quality", response_model=DataQualityResponse)
def data_quality(
    db: Db,
    p: Reader,
    target_definition_id: int,
    date_from: date,
    date_to: date,
    pbs_id: int | None = None,
    as_of: datetime | None = None,
    hour_convention: Literal["HOUR_BEGINNING", "HOUR_ENDING"] | None = None,
    partial_policy: Literal["drop", "keep"] = "drop",
) -> DataQualityResponse:
    return service.data_quality(
        db,
        p,
        pbs_id=pbs_id,
        target_definition_id=target_definition_id,
        d_from=date_from,
        d_to=date_to,
        as_of=as_of,
        hour_convention=hour_convention,
        partial_policy=partial_policy,
    )
