from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.dependencies import Ctx, Db, ManageMaster, ReadMaster
from app.features.feeders import service
from app.features.feeders.schemas import FeederCreate, FeederOut, FeederUpdate
from app.shared.pagination import Page, Pagination

router = APIRouter(prefix="/feeders", tags=["feeders"])


@router.get("", response_model=Page[FeederOut])
def list_feeders(
    db: Db,
    p: ReadMaster,
    params: Pagination,
    grid_id: int | None = None,
    q: Annotated[
        str | None, Query(max_length=100, description="Case-insensitive text in the code or name")
    ] = None,
    is_active: Annotated[
        bool | None, Query(description="true = active only, false = inactive only")
    ] = None,
) -> Page[FeederOut]:
    """`grid_id`, `q` and `is_active` narrow the list; every condition must hold."""
    items, total = service.list_feeders(db, p, params, grid_id, q=q, is_active=is_active)
    return Page(
        items=[FeederOut.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.get("/{feeder_id}", response_model=FeederOut)
def get_feeder(feeder_id: int, db: Db, p: ReadMaster) -> FeederOut:
    return FeederOut.model_validate(service.get_feeder(db, p, feeder_id))


@router.post("", response_model=FeederOut, status_code=status.HTTP_201_CREATED)
def create_feeder(body: FeederCreate, db: Db, ctx: Ctx, p: ManageMaster) -> FeederOut:
    return FeederOut.model_validate(service.create_feeder(db, ctx, p, body))


@router.patch("/{feeder_id}", response_model=FeederOut)
def update_feeder(
    feeder_id: int, body: FeederUpdate, db: Db, ctx: Ctx, p: ManageMaster
) -> FeederOut:
    return FeederOut.model_validate(service.update_feeder(db, ctx, p, feeder_id, body))


@router.delete("/{feeder_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_feeder(feeder_id: int, db: Db, ctx: Ctx, p: ManageMaster) -> Response:
    service.delete_feeder(db, ctx, p, feeder_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
