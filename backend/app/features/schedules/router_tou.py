"""TOU schedule administration (Task 5): schedules and versions, bands, activation, the holiday calendar and PBS assignments.
Read needs schedules:read; every write (including the activation dry run) needs schedules:manage AND the SUPER_ADMIN role."""

from datetime import date

from fastapi import APIRouter, Query, Response, status
from pydantic import AwareDatetime

from app.dependencies import Ctx, Db, ManageSchedules, ReadSchedules
from app.features.schedules import service_tou as service
from app.features.schedules.schemas import (
    AssignMissingResult,
    BandOut,
    BandsReplace,
    HolidayCalendarOut,
    HolidayCreate,
    HolidayOut,
    HolidayRevisionOut,
    HolidayRevoke,
    KnownAssignmentOut,
    ProblemOut,
    TouAssignmentChange,
    TouAssignmentCreate,
    TouAssignmentHistoryOut,
    TouAssignmentOut,
    TouAssignMissing,
    TouScheduleCreate,
    TouScheduleOut,
    TouVersionCreate,
    TouVersionOut,
    ValidationOut,
)
from app.shared.pagination import Page, Pagination

router = APIRouter(tags=["tou-schedules"])


def _version_out(version, bands=()) -> TouVersionOut:  # type: ignore[no-untyped-def]
    out = TouVersionOut.model_validate(version)
    out.bands = [BandOut.model_validate(b) for b in bands]
    return out


def _tou_schedule_out(schedule, versions) -> TouScheduleOut:  # type: ignore[no-untyped-def]
    return TouScheduleOut(
        id=schedule.id,
        schedule_key=schedule.schedule_key,
        description=schedule.description,
        created_at=schedule.created_at,
        versions=[_version_out(v) for v in versions],
    )


@router.get("/tou-schedules", response_model=Page[TouScheduleOut])
def list_tou_schedules(db: Db, p: ReadSchedules, params: Pagination) -> Page[TouScheduleOut]:
    items, total = service.list_schedules(db, p, params)
    return Page(
        items=[_tou_schedule_out(s, vs) for s, vs in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.post("/tou-schedules", response_model=TouVersionOut, status_code=status.HTTP_201_CREATED)
def create_tou_schedule(
    body: TouScheduleCreate, db: Db, ctx: Ctx, p: ManageSchedules
) -> TouVersionOut:
    version, bands = service.create_schedule(db, ctx, p, body)
    return _version_out(version, bands)


@router.get("/tou-schedules/{schedule_id}", response_model=TouScheduleOut)
def get_tou_schedule(schedule_id: int, db: Db, p: ReadSchedules) -> TouScheduleOut:
    schedule, versions = service.get_schedule(db, p, schedule_id)
    return _tou_schedule_out(schedule, versions)


@router.post(
    "/tou-schedules/{schedule_id}/versions",
    response_model=TouVersionOut,
    status_code=status.HTTP_201_CREATED,
)
def create_tou_schedule_version(
    schedule_id: int, body: TouVersionCreate, db: Db, ctx: Ctx, p: ManageSchedules
) -> TouVersionOut:
    version, bands = service.create_version(db, ctx, p, schedule_id, body)
    return _version_out(version, bands)


@router.get("/tou-schedule-versions/{version_id}", response_model=TouVersionOut)
def get_tou_schedule_version(version_id: int, db: Db, p: ReadSchedules) -> TouVersionOut:
    version, bands = service.get_version(db, p, version_id)
    return _version_out(version, bands)


@router.put("/tou-schedule-versions/{version_id}/bands", response_model=TouVersionOut)
def replace_tou_bands(
    version_id: int, body: BandsReplace, db: Db, ctx: Ctx, p: ManageSchedules
) -> TouVersionOut:
    version, bands = service.replace_bands(db, ctx, p, version_id, body)
    return _version_out(version, bands)


@router.post("/tou-schedule-versions/{version_id}/validate", response_model=ValidationOut)
def validate_tou_version(version_id: int, db: Db, p: ManageSchedules) -> ValidationOut:
    problems = service.validate_version(db, p, version_id)
    return ValidationOut(valid=not problems, problems=[ProblemOut(**x) for x in problems])


@router.post("/tou-schedule-versions/{version_id}/activate", response_model=TouVersionOut)
def activate_tou_version(version_id: int, db: Db, ctx: Ctx, p: ManageSchedules) -> TouVersionOut:
    version, bands = service.activate_version(db, ctx, p, version_id)
    return _version_out(version, bands)


@router.post("/tou-schedule-versions/{version_id}/retire", response_model=TouVersionOut)
def retire_tou_version(version_id: int, db: Db, ctx: Ctx, p: ManageSchedules) -> TouVersionOut:
    version, bands = service.retire_version(db, ctx, p, version_id)
    return _version_out(version, bands)


@router.get("/tou-holidays", response_model=Page[HolidayOut])
def list_tou_holidays(
    db: Db,
    p: ReadSchedules,
    params: Pagination,
    year: int | None = None,
    include_revoked: bool = False,
) -> Page[HolidayOut]:
    items, total = service.list_holidays(db, p, params, year, include_revoked)
    return Page(
        items=[HolidayOut.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.get("/tou-holidays/revisions", response_model=Page[HolidayRevisionOut])
def list_tou_holiday_revisions(
    db: Db, p: ReadSchedules, params: Pagination
) -> Page[HolidayRevisionOut]:
    """The append-only change log of the national holiday calendar (newest first)."""
    items, total = service.list_revisions(db, p, params)
    return Page(
        items=[HolidayRevisionOut.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.get("/tou-holidays/calendar", response_model=HolidayCalendarOut)
def get_tou_holiday_calendar(
    db: Db, p: ReadSchedules, revision: int | None = Query(default=None, ge=0)
) -> HolidayCalendarOut:
    """The calendar as it stood after `revision` (default: the current revision). Reports pin the revision they used."""
    return service.get_calendar_as_of(db, p, revision)


@router.post("/tou-holidays", response_model=HolidayOut, status_code=status.HTTP_201_CREATED)
def add_tou_holiday(body: HolidayCreate, db: Db, ctx: Ctx, p: ManageSchedules) -> HolidayOut:
    return HolidayOut.model_validate(service.add_holiday(db, ctx, p, body))


@router.post("/tou-holidays/{holiday_id}/revoke", response_model=HolidayOut)
def revoke_tou_holiday(
    holiday_id: int, body: HolidayRevoke, db: Db, ctx: Ctx, p: ManageSchedules
) -> HolidayOut:
    return HolidayOut.model_validate(service.revoke_holiday(db, ctx, p, holiday_id, body))


@router.get("/pbs-tou-assignments", response_model=Page[TouAssignmentOut])
def list_pbs_tou_assignments(
    db: Db,
    p: ReadSchedules,
    params: Pagination,
    pbs_id: int | None = None,
    tou_schedule_version_id: int | None = None,
    as_of: date | None = None,
) -> Page[TouAssignmentOut]:
    items, total = service.list_assignments(db, p, params, pbs_id, tou_schedule_version_id, as_of)
    return Page(
        items=[TouAssignmentOut.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.post(
    "/pbs-tou-assignments", response_model=TouAssignmentOut, status_code=status.HTTP_201_CREATED
)
def create_pbs_tou_assignment(
    body: TouAssignmentCreate, db: Db, ctx: Ctx, p: ManageSchedules
) -> TouAssignmentOut:
    return TouAssignmentOut.model_validate(service.create_assignment(db, ctx, p, body))


@router.post(
    "/pbs-tou-assignments/change",
    response_model=TouAssignmentOut,
    status_code=status.HTTP_201_CREATED,
)
def change_pbs_tou_assignment(
    body: TouAssignmentChange, db: Db, ctx: Ctx, p: ManageSchedules
) -> TouAssignmentOut:
    return TouAssignmentOut.model_validate(service.change_assignment(db, ctx, p, body))


@router.post("/pbs-tou-assignments/assign-missing", response_model=list[AssignMissingResult])
def assign_missing_tou_schedules(
    body: TouAssignMissing, db: Db, ctx: Ctx, p: ManageSchedules
) -> list[AssignMissingResult]:
    return [AssignMissingResult(**r) for r in service.assign_missing(db, ctx, p, body)]


@router.get("/pbs-tou-assignments/history", response_model=Page[TouAssignmentHistoryOut])
def list_pbs_tou_assignment_history(
    db: Db,
    p: ReadSchedules,
    params: Pagination,
    pbs_id: int | None = None,
    assignment_id: int | None = None,
) -> Page[TouAssignmentHistoryOut]:
    """Every recorded change of the PBS TOU assignments (created, ended, modified, cancelled), newest first (U-12)."""
    items, total = service.list_assignment_history(db, p, params, pbs_id, assignment_id)
    return Page(
        items=[TouAssignmentHistoryOut.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.get("/pbs-tou-assignments/as-known", response_model=list[KnownAssignmentOut])
def get_pbs_tou_assignments_as_known(
    db: Db, p: ReadSchedules, at: AwareDatetime, pbs_id: int | None = None, on: date | None = None
) -> list[KnownAssignmentOut]:
    """The assignments exactly as the history knew them at `at` (a timezone is required); `on` keeps those covering that date."""
    return [
        KnownAssignmentOut(**k.__dict__)
        for k in service.get_assignments_as_known(db, p, at, pbs_id, on)
    ]


@router.delete("/pbs-tou-assignments/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_pbs_tou_assignment(
    assignment_id: int,
    db: Db,
    ctx: Ctx,
    p: ManageSchedules,
    reason: str = Query(min_length=3, max_length=500),
) -> Response:
    """Cancel an assignment that has not started. The reason is required and is kept in the assignment history."""
    service.delete_assignment(db, ctx, p, assignment_id, reason)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
