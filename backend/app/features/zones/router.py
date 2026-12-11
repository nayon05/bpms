from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.dependencies import Ctx, Db, ManageMaster, ReadMaster
from app.features.zones import service
from app.features.zones.schemas import ZoneCreate, ZoneOut, ZoneUpdate
from app.shared.pagination import Page, Pagination

router = APIRouter(prefix="/zones", tags=["zones"])


@router.get("", response_model=Page[ZoneOut])
def list_zones(
    db: Db,
    p: ReadMaster,
    params: Pagination,
    q: Annotated[
        str | None, Query(max_length=100, description="Case-insensitive text in the code or name")
    ] = None,
) -> Page[ZoneOut]:
    items, total = service.list_zones(db, p, params, q=q)
    return Page(
        items=[ZoneOut.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.get("/{zone_id}", response_model=ZoneOut)
def get_zone(zone_id: int, db: Db, p: ReadMaster) -> ZoneOut:
    return ZoneOut.model_validate(service.get_zone(db, p, zone_id))


@router.post("", response_model=ZoneOut, status_code=status.HTTP_201_CREATED)
def create_zone(body: ZoneCreate, db: Db, ctx: Ctx, p: ManageMaster) -> ZoneOut:
    return ZoneOut.model_validate(service.create_zone(db, ctx, p, body))


@router.patch("/{zone_id}", response_model=ZoneOut)
def update_zone(zone_id: int, body: ZoneUpdate, db: Db, ctx: Ctx, p: ManageMaster) -> ZoneOut:
    return ZoneOut.model_validate(service.update_zone(db, ctx, p, zone_id, body))


@router.delete("/{zone_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_zone(zone_id: int, db: Db, ctx: Ctx, p: ManageMaster) -> Response:
    service.delete_zone(db, ctx, p, zone_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
