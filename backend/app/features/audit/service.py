from typing import Any

from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.features.audit.models import AuditLog
from app.features.audit.sanitize import sanitize


def record(
    db: Session,
    ctx: RequestContext,
    *,
    actor_user_id: int | None,
    action: str,
    entity_type: str,
    entity_id: object | None = None,
    old: dict[str, Any] | None = None,
    new: dict[str, Any] | None = None,
) -> None:
    """Add an audit row to the CALLER's transaction (commits/rolls back together with the change).

    Values are sanitized: secrets are redacted and everything is made JSON-safe.
    """
    db.add(
        AuditLog(
            actor_user_id=actor_user_id,
            action=action,
            entity_type=entity_type,
            entity_id=None if entity_id is None else str(entity_id),
            old_values=None if old is None else sanitize(old),
            new_values=None if new is None else sanitize(new),
            ip_address=ctx.ip,
            user_agent=(ctx.user_agent or "")[:500] or None,
            request_id=ctx.request_id,
        )
    )


def snapshot(obj: Any, exclude: frozenset[str] | set[str] = frozenset()) -> dict[str, Any]:
    """Column values of an ORM row for old/new audit snapshots (geometry and timestamps excluded)."""
    from sqlalchemy import inspect

    skip = {"created_at", "updated_at"} | set(exclude)
    return {
        a.key: getattr(obj, a.key) for a in inspect(obj).mapper.column_attrs if a.key not in skip
    }
