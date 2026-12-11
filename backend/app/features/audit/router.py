from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query

from app.dependencies import Db, ReadAudit
from app.features.audit import read_service
from app.features.audit.schemas import AuditLogOut
from app.shared.pagination import Page, Pagination

router = APIRouter(prefix="/audit-logs", tags=["audit"])


@router.get("", response_model=Page[AuditLogOut])
def list_audit_logs(
    db: Db,
    _: ReadAudit,
    params: Pagination,
    entity_type: Annotated[str | None, Query(max_length=100)] = None,
    entity_id: Annotated[str | None, Query(max_length=100)] = None,
    actor_user_id: int | None = None,
    action_prefix: Annotated[str | None, Query(max_length=100)] = None,
    request_id: Annotated[str | None, Query(max_length=64)] = None,
    occurred_from: datetime | None = None,
    occurred_to: datetime | None = None,
) -> Page[AuditLogOut]:
    """Newest first. Read-only: the audit table is append-only at the database level."""
    items, total = read_service.search_logs(
        db,
        params,
        entity_type=entity_type,
        entity_id=entity_id,
        actor_user_id=actor_user_id,
        action_prefix=action_prefix,
        request_id=request_id,
        occurred_from=occurred_from,
        occurred_to=occurred_to,
    )
    return Page(items=items, total=total, limit=params.limit, offset=params.offset)
