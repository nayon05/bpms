"""D-07: declared coverage of the national holiday calendar (what forecasting may rely on). Reading: schedules:read;
changing: schedules:manage, and the service ALSO requires the SUPER_ADMIN role."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.permissions import Perm, Principal
from app.dependencies import Ctx, Db, require_permission
from app.features.holiday_coverage import service
from app.features.holiday_coverage.schemas import (
    CoverageChange,
    CoverageOverview,
    CoverageVersionOut,
)

router = APIRouter(prefix="/holiday-coverage", tags=["holiday-coverage"])
Reader = Annotated[Principal, Depends(require_permission(Perm.SCHEDULES_READ))]
Manager = Annotated[Principal, Depends(require_permission(Perm.SCHEDULES_MANAGE))]


@router.get("", response_model=CoverageOverview)
def get_holiday_coverage(db: Db, p: Reader) -> CoverageOverview:
    return service.overview(db, p)


@router.post("/versions", response_model=CoverageVersionOut, status_code=201)
def change_holiday_coverage(
    body: CoverageChange, db: Db, ctx: Ctx, p: Manager
) -> CoverageVersionOut:
    return service.change(db, ctx, p, body)
