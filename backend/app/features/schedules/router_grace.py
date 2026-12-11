"""Global grace period (B1: U-5, U-10). Read needs schedules:read; changes need schedules:manage AND the SUPER_ADMIN role
(checked again in the service). The grace is global: no PBS or schedule is accepted anywhere in this API."""

from fastapi import APIRouter, Response, status

from app.dependencies import Ctx, Db, ManageSchedules, ReadSchedules
from app.features.schedules import service_grace as service
from app.features.schedules.schemas import GraceOverview, GraceVersionCreate, GraceVersionOut

router = APIRouter(tags=["operational-grace"])


@router.get("/operational-grace", response_model=GraceOverview)
def get_operational_grace(db: Db, p: ReadSchedules) -> GraceOverview:
    return service.overview(db, p)


@router.post(
    "/operational-grace/versions",
    response_model=GraceVersionOut,
    status_code=status.HTTP_201_CREATED,
)
def create_operational_grace_version(
    body: GraceVersionCreate, db: Db, ctx: Ctx, p: ManageSchedules
) -> GraceVersionOut:
    return service.create_version(db, ctx, p, body)


@router.delete("/operational-grace/versions/{version_id}", status_code=status.HTTP_204_NO_CONTENT)
def cancel_operational_grace_version(
    version_id: int, db: Db, ctx: Ctx, p: ManageSchedules
) -> Response:
    service.cancel_version(db, ctx, p, version_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
