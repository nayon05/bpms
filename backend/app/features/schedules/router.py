"""Operational schedule administration (Task 5). Read needs schedules:read; every write needs schedules:manage AND the SUPER_ADMIN
role (checked again in the service). Nothing here takes authority, scope or 'today' from the client."""
from datetime import date

from typing import Literal

from fastapi import APIRouter, Response, status

from app.dependencies import Ctx, Db, ManageSchedules, ReadSchedules
from app.features.schedules import service
from app.features.schedules.schemas import (
    AssignMissingResult,
    OperationalAssignMissing,
    OperationalAssignmentChange,
    OperationalAssignmentCreate,
    OperationalAssignmentOut,
    OperationalScheduleOut,
    OperationalVersionCreate,
    OperationalVersionOut,
    ScheduleCoverageOut,
    ScheduleCreate,
)
from app.shared.pagination import Page, Pagination

router = APIRouter(tags=["operational-schedules"])


def _schedule_out(schedule, versions) -> OperationalScheduleOut:  # type: ignore[no-untyped-def]
    return OperationalScheduleOut(id=schedule.id, schedule_key=schedule.schedule_key, description=schedule.description,
                                  created_at=schedule.created_at,
                                  versions=[OperationalVersionOut.model_validate(v) for v in versions])


@router.get("/schedule-coverage", response_model=ScheduleCoverageOut)
def get_schedule_coverage(db: Db, p: ReadSchedules, params: Pagination, kind: Literal["OPERATIONAL", "TOU"] = "OPERATIONAL",
                          as_of: date | None = None) -> ScheduleCoverageOut:
    """PBS without a schedule of the given kind on a date (default today), with the reason; counts cover every PBS (U-7)."""
    return service.get_schedule_coverage(db, p, kind, as_of, params)


@router.get("/operational-schedules", response_model=Page[OperationalScheduleOut])
def list_operational_schedules(db: Db, p: ReadSchedules, params: Pagination) -> Page[OperationalScheduleOut]:
    items, total = service.list_schedules(db, p, params)
    return Page(items=[_schedule_out(s, vs) for s, vs in items], total=total, limit=params.limit, offset=params.offset)


@router.post("/operational-schedules", response_model=OperationalScheduleOut, status_code=status.HTTP_201_CREATED)
def create_operational_schedule(body: ScheduleCreate, db: Db, ctx: Ctx, p: ManageSchedules) -> OperationalScheduleOut:
    schedule, versions = service.create_schedule(db, ctx, p, body)
    return _schedule_out(schedule, versions)


@router.post("/operational-schedules/{schedule_id}/versions", response_model=OperationalVersionOut,
             status_code=status.HTTP_201_CREATED)
def create_operational_schedule_version(schedule_id: int, body: OperationalVersionCreate, db: Db, ctx: Ctx,
                                        p: ManageSchedules) -> OperationalVersionOut:
    return OperationalVersionOut.model_validate(service.create_version(db, ctx, p, schedule_id, body))


@router.get("/pbs-operational-assignments", response_model=Page[OperationalAssignmentOut])
def list_pbs_operational_assignments(db: Db, p: ReadSchedules, params: Pagination, pbs_id: int | None = None,
                                     schedule_version_id: int | None = None,
                                     as_of: date | None = None) -> Page[OperationalAssignmentOut]:
    items, total = service.list_assignments(db, p, params, pbs_id, schedule_version_id, as_of)
    return Page(items=[OperationalAssignmentOut.model_validate(i) for i in items], total=total, limit=params.limit,
                offset=params.offset)


@router.post("/pbs-operational-assignments", response_model=OperationalAssignmentOut, status_code=status.HTTP_201_CREATED)
def create_pbs_operational_assignment(body: OperationalAssignmentCreate, db: Db, ctx: Ctx,
                                      p: ManageSchedules) -> OperationalAssignmentOut:
    return OperationalAssignmentOut.model_validate(service.create_assignment(db, ctx, p, body))


@router.post("/pbs-operational-assignments/change", response_model=OperationalAssignmentOut, status_code=status.HTTP_201_CREATED)
def change_pbs_operational_assignment(body: OperationalAssignmentChange, db: Db, ctx: Ctx,
                                      p: ManageSchedules) -> OperationalAssignmentOut:
    return OperationalAssignmentOut.model_validate(service.change_assignment(db, ctx, p, body))


@router.post("/pbs-operational-assignments/assign-missing", response_model=list[AssignMissingResult])
def assign_missing_operational_schedules(body: OperationalAssignMissing, db: Db, ctx: Ctx,
                                         p: ManageSchedules) -> list[AssignMissingResult]:
    return [AssignMissingResult(**r) for r in service.assign_missing(db, ctx, p, body)]


@router.delete("/pbs-operational-assignments/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_pbs_operational_assignment(assignment_id: int, db: Db, ctx: Ctx, p: ManageSchedules) -> Response:
    service.delete_assignment(db, ctx, p, assignment_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
