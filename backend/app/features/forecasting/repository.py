from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.features.forecasting.models import TargetDefinition as T


def list_stmt(name: str | None, status: str | None) -> Select[Any]:
    stmt = select(T).order_by(T.name, T.version.desc())
    if name:
        stmt = stmt.where(T.name == name)
    if status:
        stmt = stmt.where(T.status == status)
    return stmt


def get(db: Session, target_id: int, *, lock: bool = False) -> T | None:
    stmt = select(T).where(T.id == target_id)
    return db.scalars(stmt.with_for_update() if lock else stmt).first()


def next_version(db: Session, name: str) -> int:
    return (
        int(db.scalar(select(func.coalesce(func.max(T.version), 0)).where(T.name == name)) or 0) + 1
    )
