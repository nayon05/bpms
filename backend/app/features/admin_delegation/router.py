"""D-05: delegated user administration. GET /current needs users:manage; the rest needs admin_delegation:manage, and the
service ALSO requires the SUPER_ADMIN role."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.permissions import Perm, Principal
from app.dependencies import Ctx, Db, require_permission
from app.features.admin_delegation import service
from app.features.admin_delegation.schemas import (
    DelegationChange,
    DelegationCurrent,
    DelegationOverview,
    DelegationVersionOut,
)

router = APIRouter(prefix="/admin-delegation", tags=["admin-delegation"])
Manager = Annotated[Principal, Depends(require_permission(Perm.ADMIN_DELEGATION_MANAGE))]
UserManager = Annotated[Principal, Depends(require_permission(Perm.USERS_MANAGE))]


@router.get("/current", response_model=DelegationCurrent)
def get_current_admin_delegation(db: Db, p: UserManager) -> DelegationCurrent:
    return service.current(db, p)


@router.get("", response_model=DelegationOverview)
def get_admin_delegation(db: Db, p: Manager) -> DelegationOverview:
    return service.overview(db, p)


@router.post("/versions", response_model=DelegationVersionOut, status_code=201)
def change_admin_delegation(
    body: DelegationChange, db: Db, ctx: Ctx, p: Manager
) -> DelegationVersionOut:
    return service.change(db, ctx, p, body)
