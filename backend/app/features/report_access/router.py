"""D-04 (amended by 0039): PBS grants for REB report viewers. Every route needs report_access:manage; the service ALSO requires the role SUPER_ADMIN or REB_ADMIN."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.permissions import Perm, Principal
from app.dependencies import Ctx, Db, require_permission
from app.features.report_access import service
from app.features.report_access.schemas import GrantCreate, GrantOut, GrantRevoke
from app.shared.pagination import Page, PageParams, page_params

router = APIRouter(prefix="/report-viewer-access", tags=["report-access"])
Manager = Annotated[Principal, Depends(require_permission(Perm.REPORT_ACCESS_MANAGE))]


@router.get("", response_model=Page[GrantOut])
def list_report_viewer_grants(db: Db, p: Manager, params: Annotated[PageParams, Depends(page_params)],
                              user_id: int | None = None, pbs_id: int | None = None,
                              include_ended: Annotated[bool, Query()] = False) -> Page[GrantOut]:
    items, total = service.list_grants(db, p, params, user_id=user_id, pbs_id=pbs_id, include_ended=include_ended)
    return Page(items=items, total=total, limit=params.limit, offset=params.offset)


@router.post("", response_model=GrantOut, status_code=status.HTTP_201_CREATED)
def grant_report_viewer_pbs(body: GrantCreate, db: Db, ctx: Ctx, p: Manager) -> GrantOut:
    return service.grant(db, ctx, p, body)


@router.post("/{grant_id}/revoke", response_model=GrantOut)
def revoke_report_viewer_pbs(grant_id: int, body: GrantRevoke, db: Db, ctx: Ctx, p: Manager) -> GrantOut:
    return service.revoke(db, ctx, p, grant_id, body.reason)
