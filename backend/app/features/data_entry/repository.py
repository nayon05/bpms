from datetime import date
from typing import Any

from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session

from app.core.permissions import Scope, ScopeKind
from app.shared.grace import GraceVersion
from app.features.data_entry.models import HourlyPowerEntry as E
from app.features.data_entry.models import HourlyPowerEntryRevision as R
from app.features.network_assignments.models import FeederPbsAssignment as A
from app.features.operational_schedules.models import OperationalGraceVersion as GV
from app.features.operational_schedules.models import OperationalScheduleVersion as V
from app.features.operational_schedules.models import PbsOperationalScheduleAssignment as SA


def scoped(scope: Scope) -> Select[Any]:
    """entries.pbs_id is denormalized from the assignment (DB-enforced), so scope filtering is direct."""
    stmt = select(E).order_by(E.entry_date, E.entry_hour, E.feeder_id)
    if scope.kind is not ScopeKind.ALL:
        stmt = stmt.where(E.pbs_id.in_(scope.readable_pbs_ids))
    return stmt


def get(db: Session, scope: Scope, entry_id: int) -> E | None:
    return db.scalars(scoped(scope).where(E.id == entry_id)).first()


def get_locked(db: Session, scope: Scope, entry_id: int) -> E | None:
    return db.scalars(scoped(scope).where(E.id == entry_id).with_for_update()).first()


def get_by_key_locked(db: Session, assignment_id: int, day: date, hour: int) -> E | None:
    return db.scalars(select(E).where(E.assignment_id == assignment_id, E.entry_date == day,
                                      E.entry_hour == hour).with_for_update()).first()


def assignment_on(db: Session, feeder_id: int, day: date) -> A | None:
    """The assignment effective on `day` (inclusive boundaries). Attribution always comes from here."""
    return db.scalars(select(A).where(A.feeder_id == feeder_id, A.effective_from <= day,
                                      or_(A.effective_to.is_(None), A.effective_to >= day))).first()


def revisions(db: Session, entry_id: int) -> list[R]:
    return list(db.scalars(select(R).where(R.entry_id == entry_id).order_by(R.revision_no)))


def schedule_version_on(db: Session, pbs_id: int, day: date) -> V | None:
    """The operational schedule version assigned to the PBS on `day` (inclusive boundaries); None = no schedule (fail closed)."""
    return db.scalars(select(V).join(SA, SA.schedule_version_id == V.id)
                      .where(SA.pbs_id == pbs_id, SA.effective_from <= day,
                             or_(SA.effective_to.is_(None), SA.effective_to >= day))).first()


def grace_versions(db: Session) -> list[GraceVersion]:
    """The global grace versions (U-10), oldest first, as pure values. A tiny table: read per write decision."""
    return [GraceVersion(version_no=g.version_no, effective_from=g.effective_from, grace_minutes=g.grace_minutes)
            for g in db.scalars(select(GV).order_by(GV.version_no))]


def schedule_version(db: Session, version_id: int) -> V | None:
    return db.get(V, version_id)
