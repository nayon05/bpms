"""D-02: the global entry-eligibility policy. Every route needs eligibility:configure; the service ALSO requires the SUPER_ADMIN
role. Everyone else sees the policy in force through /meta and in every report's `meta`."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.core.permissions import Perm, Principal
from app.dependencies import Ctx, Db, require_permission
from app.features.eligibility import service
from app.features.eligibility.schemas import (
    EligibilityOverview,
    EligibilityVersionCreate,
    EligibilityVersionOut,
)

router = APIRouter(prefix="/eligibility-policy", tags=["eligibility"])
Configurer = Annotated[Principal, Depends(require_permission(Perm.ELIGIBILITY_CONFIGURE))]


@router.get("", response_model=EligibilityOverview)
def get_eligibility_policy(db: Db, p: Configurer) -> EligibilityOverview:
    return service.overview(db, p)


@router.post("/versions", response_model=EligibilityVersionOut, status_code=status.HTTP_201_CREATED)
def create_eligibility_version(
    body: EligibilityVersionCreate, db: Db, ctx: Ctx, p: Configurer
) -> EligibilityVersionOut:
    return service.create_version(db, ctx, p, body)


@router.delete("/versions/{version_id}", status_code=status.HTTP_204_NO_CONTENT)
def cancel_eligibility_version(version_id: int, db: Db, ctx: Ctx, p: Configurer) -> Response:
    service.cancel_version(db, ctx, p, version_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
