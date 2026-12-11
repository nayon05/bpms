from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.features.audit.logic import AuditFilters
from app.features.audit.models import AuditLog
from app.features.users.models import User


def search_stmt(f: AuditFilters) -> Select[Any]:
    """Newest first. The actor's email is joined for display (actors cannot be deleted)."""
    stmt = select(AuditLog, User.email).outerjoin(User, User.id == AuditLog.actor_user_id)
    if f.entity_type:
        stmt = stmt.where(AuditLog.entity_type == f.entity_type)
    if f.entity_id:
        stmt = stmt.where(AuditLog.entity_id == f.entity_id)
    if f.actor_user_id is not None:
        stmt = stmt.where(AuditLog.actor_user_id == f.actor_user_id)
    if f.action_prefix:
        stmt = stmt.where(AuditLog.action.startswith(f.action_prefix, autoescape=True))
    if f.request_id:
        stmt = stmt.where(AuditLog.request_id == f.request_id)
    if f.occurred_from is not None:
        stmt = stmt.where(AuditLog.occurred_at >= f.occurred_from)
    if f.occurred_to is not None:
        stmt = stmt.where(AuditLog.occurred_at < f.occurred_to)
    return stmt.order_by(AuditLog.occurred_at.desc(), AuditLog.id.desc())


def search(
    db: Session,
    f: AuditFilters,
    *,
    limit: int,
    offset: int,
) -> list[tuple[AuditLog, str | None]]:
    return [(row[0], row[1]) for row in db.execute(search_stmt(f).limit(limit).offset(offset))]
