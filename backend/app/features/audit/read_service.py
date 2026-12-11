from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import Invalid
from app.features.audit import repository as repo
from app.features.audit.logic import FilterError, normalize
from app.features.audit.schemas import AuditLogOut
from app.shared.pagination import PageParams


def search_logs(
    db: Session,
    params: PageParams,
    *,
    entity_type: str | None,
    entity_id: str | None,
    actor_user_id: int | None,
    action_prefix: str | None,
    request_id: str | None,
    occurred_from: datetime | None,
    occurred_to: datetime | None,
) -> tuple[list[AuditLogOut], int]:
    try:
        f = normalize(
            entity_type=entity_type,
            entity_id=entity_id,
            actor_user_id=actor_user_id,
            action_prefix=action_prefix,
            request_id=request_id,
            occurred_from=occurred_from,
            occurred_to=occurred_to,
        )
    except FilterError as exc:
        raise Invalid(str(exc)) from exc
    counted = repo.search_stmt(f).order_by(None).subquery()
    total = db.scalar(select(func.count()).select_from(counted)) or 0
    rows = repo.search(db, f, limit=params.limit, offset=params.offset)
    items = [
        AuditLogOut(
            id=a.id,
            occurred_at=a.occurred_at,
            actor_user_id=a.actor_user_id,
            actor_email=email,
            action=a.action,
            entity_type=a.entity_type,
            entity_id=a.entity_id,
            old_values=a.old_values,
            new_values=a.new_values,
            ip_address=str(a.ip_address) if a.ip_address is not None else None,
            user_agent=a.user_agent,
            request_id=a.request_id,
        )
        for a, email in rows
    ]
    return items, int(total)
