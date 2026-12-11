from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.dependencies import Ctx, Db, ManageMaster, ReadMaster
from app.features.pbs import service
from app.features.pbs.schemas import PbsCreate, PbsOut, PbsUpdate
from app.shared.pagination import Page, Pagination
from app.shared.spatial import NearFilter

router = APIRouter(prefix="/pbs", tags=["pbs"])


@router.get("", response_model=Page[PbsOut])
def list_pbs(
    db: Db,
    p: ReadMaster,
    params: Pagination,
    near: NearFilter,
    zone_id: int | None = None,
    q: Annotated[
        str | None,
        Query(max_length=100, description="Case-insensitive text in the code, name or district"),
    ] = None,
    is_active: Annotated[
        bool | None, Query(description="true = active only, false = inactive only")
    ] = None,
) -> Page[PbsOut]:
    """Optionally only offices within radius_km of (near_lat, near_lon), nearest first. PBS without a point never match.
    `zone_id`, `q` and `is_active` narrow the list further; every condition must hold."""
    items, total = service.list_pbs(db, p, params, zone_id, near, q=q, is_active=is_active)
    return Page(items=items, total=total, limit=params.limit, offset=params.offset)


@router.get("/{pbs_id}", response_model=PbsOut)
def get_pbs(pbs_id: int, db: Db, p: ReadMaster) -> PbsOut:
    return service.get_pbs(db, p, pbs_id)


@router.post("", response_model=PbsOut, status_code=status.HTTP_201_CREATED)
def create_pbs(body: PbsCreate, db: Db, ctx: Ctx, p: ManageMaster) -> PbsOut:
    return service.create_pbs(db, ctx, p, body)


@router.patch("/{pbs_id}", response_model=PbsOut)
def update_pbs(pbs_id: int, body: PbsUpdate, db: Db, ctx: Ctx, p: ManageMaster) -> PbsOut:
    return service.update_pbs(db, ctx, p, pbs_id, body)


@router.delete("/{pbs_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_pbs(pbs_id: int, db: Db, ctx: Ctx, p: ManageMaster) -> Response:
    service.delete_pbs(db, ctx, p, pbs_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
