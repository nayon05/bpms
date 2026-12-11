from datetime import date, datetime

from sqlalchemy import ColumnElement, Select, func, select, text
from sqlalchemy.orm import Session

from app.features.report_access.models import ReportViewerPbsGrant as G

# The business date is Asia/Dhaka (CLAUDE.md section 8); valid_to is an inclusive business date. Database clock, like the trigger.
_TODAY = text("(clock_timestamp() AT TIME ZONE 'Asia/Dhaka')::date")


def in_force_clause() -> ColumnElement[bool]:
    return (G.revoked_at.is_(None)) & (G.valid_to.is_(None) | (G.valid_to >= _TODAY))


def active_granted_pbs_ids(db: Session, user_id: int) -> frozenset[int]:
    """The granted PBS that apply NOW (not revoked, not past their end date; database clock, evaluated on every request)."""
    return frozenset(db.scalars(select(G.pbs_id).where(G.user_id == user_id, in_force_clause())))


def listing(user_id: int | None, pbs_id: int | None, include_ended: bool) -> Select:  # type: ignore[type-arg]
    stmt = select(G)
    if user_id is not None:
        stmt = stmt.where(G.user_id == user_id)
    if pbs_id is not None:
        stmt = stmt.where(G.pbs_id == pbs_id)
    if not include_ended:
        stmt = stmt.where(in_force_clause())
    return stmt.order_by(G.user_id, G.pbs_id, G.id.desc())


def unrevoked(db: Session, user_id: int, pbs_id: int) -> G | None:
    """The one unrevoked grant of (viewer, PBS), possibly past its end date (the unique index allows one)."""
    return db.scalar(
        select(G)
        .where(G.user_id == user_id, G.pbs_id == pbs_id, G.revoked_at.is_(None))
        .with_for_update()
    )


def get(db: Session, grant_id: int, for_update: bool = False) -> G | None:
    return db.get(G, grant_id, with_for_update=for_update)


def today(db: Session) -> date:
    """The business date now (Asia/Dhaka), on the database clock."""
    value = db.scalar(select(_TODAY))
    if not isinstance(value, date):
        raise RuntimeError("the database did not return a business date")
    return value


def now(db: Session) -> datetime:
    value = db.scalar(select(func.clock_timestamp()))
    if not isinstance(value, datetime):
        raise RuntimeError("the database did not return a timestamp")
    return value


def count_unrevoked(db: Session, user_id: int) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(G).where(G.user_id == user_id, G.revoked_at.is_(None))
        )
        or 0
    )
