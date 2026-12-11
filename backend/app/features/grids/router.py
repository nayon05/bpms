from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.dependencies import Ctx, Db, ManageMaster, ReadMaster
from app.features.grids import service
from app.features.grids.schemas import GridCreate, GridOut, GridUpdate
from app.shared.pagination import Page, Pagination
from app.shared.spatial import NearFilter

router = APIRouter(prefix="/grids", tags=["grids"])


@router.get("", response_model=Page[GridOut])
def list_grids(
    db: Db,
    p: ReadMaster,
    params: Pagination,
    near: NearFilter,
    q: Annotated[
        str | None,
        Query(max_length=100, description="Case-insensitive text in the code, name or district"),
    ] = None,
) -> Page[GridOut]:
    """Optionally only grid sites within radius_km of (near_lat, near_lon), nearest first. Grids without a point never match.
    `q` narrows by code, name or district and combines with the location filter."""
    items, total = service.list_grids(db, p, params, near, q=q)
    return Page(items=items, total=total, limit=params.limit, offset=params.offset)


@router.get("/{grid_id}", response_model=GridOut)
def get_grid(grid_id: int, db: Db, p: ReadMaster) -> GridOut:
    return service.get_grid(db, p, grid_id)


@router.post("", response_model=GridOut, status_code=status.HTTP_201_CREATED)
def create_grid(body: GridCreate, db: Db, ctx: Ctx, p: ManageMaster) -> GridOut:
    return service.create_grid(db, ctx, p, body)


@router.patch("/{grid_id}", response_model=GridOut)
def update_grid(grid_id: int, body: GridUpdate, db: Db, ctx: Ctx, p: ManageMaster) -> GridOut:
    return service.update_grid(db, ctx, p, grid_id, body)


@router.delete("/{grid_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_grid(grid_id: int, db: Db, ctx: Ctx, p: ManageMaster) -> Response:
    service.delete_grid(db, ctx, p, grid_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
