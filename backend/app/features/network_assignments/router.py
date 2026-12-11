from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.dependencies import Ctx, Db, ManageMaster, ReadMaster
from app.features.network_assignments import service
from app.features.network_assignments.schemas import (
    AssignmentCreate,
    AssignmentOut,
    AssignmentUpdate,
    ReassignRequest,
)
from app.shared.pagination import Page, Pagination

router = APIRouter(prefix="/network-assignments", tags=["network-assignments"])


@router.get("", response_model=Page[AssignmentOut])
def list_assignments(
    db: Db,
    p: ReadMaster,
    params: Pagination,
    feeder_id: int | None = None,
    pbs_id: int | None = None,
    as_of: date | None = None,
    grid_id: int | None = None,
    q: Annotated[
        str | None,
        Query(
            max_length=100,
            description=(
                "Case-insensitive text in the feeder code or name, the grid code, or the PBS code or name"
            ),
        ),
    ] = None,
) -> Page[AssignmentOut]:
    """`feeder_id`, `pbs_id`, `as_of`, `grid_id` (the feeder's grid) and `q` narrow the list; every condition must hold."""
    items, total = service.list_assignments(
        db, p, params, feeder_id, pbs_id, as_of, grid_id=grid_id, q=q
    )
    return Page(
        items=[AssignmentOut.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.post("/reassign", response_model=AssignmentOut, status_code=status.HTTP_201_CREATED)
def reassign(body: ReassignRequest, db: Db, ctx: Ctx, p: ManageMaster) -> AssignmentOut:
    return AssignmentOut.model_validate(service.reassign_feeder(db, ctx, p, body))


@router.get("/{assignment_id}", response_model=AssignmentOut)
def get_assignment(assignment_id: int, db: Db, p: ReadMaster) -> AssignmentOut:
    return AssignmentOut.model_validate(service.get_assignment(db, p, assignment_id))


@router.post("", response_model=AssignmentOut, status_code=status.HTTP_201_CREATED)
def create_assignment(body: AssignmentCreate, db: Db, ctx: Ctx, p: ManageMaster) -> AssignmentOut:
    return AssignmentOut.model_validate(service.create_assignment(db, ctx, p, body))


@router.patch("/{assignment_id}", response_model=AssignmentOut)
def update_assignment(
    assignment_id: int, body: AssignmentUpdate, db: Db, ctx: Ctx, p: ManageMaster
) -> AssignmentOut:
    return AssignmentOut.model_validate(service.update_assignment(db, ctx, p, assignment_id, body))


@router.delete("/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_assignment(assignment_id: int, db: Db, ctx: Ctx, p: ManageMaster) -> Response:
    service.delete_assignment(db, ctx, p, assignment_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
