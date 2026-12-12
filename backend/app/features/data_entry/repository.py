from datetime import date, datetime
from typing import Any

from sqlalchemy import ColumnElement, Select, func, or_, select
from sqlalchemy.orm import Session

from app.core.permissions import Scope, ScopeKind
from app.features.data_entry.models import HourlyPowerEntry as E
from app.features.data_entry.models import HourlyPowerEntryRevision as R
from app.features.feeders.models import Feeder
from app.features.grids.models import Grid
from app.features.network_assignments.models import FeederPbsAssignment as A
from app.features.operational_schedules.models import OperationalGraceVersion as GV
from app.features.operational_schedules.models import OperationalScheduleVersion as V
from app.features.operational_schedules.models import PbsOperationalScheduleAssignment as SA
from app.features.pbs.models import Pbs
from app.shared.grace import GraceVersion


def scoped(scope: Scope) -> Select[Any]:
    """entries.pbs_id is denormalized from the assignment (DB-enforced), so scope filtering is direct."""
    stmt = select(E).order_by(E.period_start_at, E.feeder_id)
    if scope.kind is not ScopeKind.ALL:
        stmt = stmt.where(E.pbs_id.in_(scope.readable_pbs_ids))
    return stmt


def local_start_hour(timezone: str) -> ColumnElement[Any]:
    """The wall-clock hour (0-23) of an entry's period start in `timezone` (HE-1 review filter; 15/30/60-minute grids alike)."""
    return func.extract("hour", func.timezone(timezone, E.period_start_at))


def get(db: Session, scope: Scope, entry_id: int) -> E | None:
    return db.scalars(scoped(scope).where(E.id == entry_id)).first()


def get_locked(db: Session, scope: Scope, entry_id: int) -> E | None:
    return db.scalars(scoped(scope).where(E.id == entry_id).with_for_update()).first()


def get_by_period_locked(db: Session, assignment_id: int, period_start_at: datetime) -> E | None:
    """The entry of a feeder assignment for one period (identity: UNIQUE (assignment_id, period_start_at), migration 0036)."""
    return db.scalars(
        select(E)
        .where(E.assignment_id == assignment_id, E.period_start_at == period_start_at)
        .with_for_update()
    ).first()


def assignment_on(db: Session, feeder_id: int, day: date) -> A | None:
    """The assignment effective on `day` (inclusive boundaries). Attribution always comes from here."""
    return db.scalars(
        select(A).where(
            A.feeder_id == feeder_id,
            A.effective_from <= day,
            or_(A.effective_to.is_(None), A.effective_to >= day),
        )
    ).first()


def revisions(db: Session, entry_id: int) -> list[R]:
    return list(db.scalars(select(R).where(R.entry_id == entry_id).order_by(R.revision_no)))


def schedule_version_on(db: Session, pbs_id: int, day: date) -> V | None:
    """The operational schedule version assigned to the PBS on `day` (inclusive boundaries); None = no schedule (fail closed)."""
    return db.scalars(
        select(V)
        .join(SA, SA.schedule_version_id == V.id)
        .where(
            SA.pbs_id == pbs_id,
            SA.effective_from <= day,
            or_(SA.effective_to.is_(None), SA.effective_to >= day),
        )
    ).first()


def next_schedule_after(db: Session, pbs_id: int, day: date) -> tuple[date, V] | None:
    """The PBS's next schedule assignment starting after operational date `day`: (its first operational date, its version).
    U-5: that version takes over at the start of its first operational day."""
    row = db.execute(
        select(SA.effective_from, V)
        .join(V, V.id == SA.schedule_version_id)
        .where(SA.pbs_id == pbs_id, SA.effective_from > day)
        .order_by(SA.effective_from)
        .limit(1)
    ).first()
    return None if row is None else (row[0], row[1])


def grace_versions(db: Session) -> list[GraceVersion]:
    """The global grace versions (U-10), oldest first, as pure values. A tiny table: read per write decision."""
    return [
        GraceVersion(
            version_no=g.version_no, effective_from=g.effective_from, grace_minutes=g.grace_minutes
        )
        for g in db.scalars(select(GV).order_by(GV.version_no))
    ]


def schedule_version(db: Session, version_id: int) -> V | None:
    return db.get(V, version_id)


# ---- GET /entries/summary (HE-1) ---------------------------------------------------------------------------------------------
def summary_pbs(db: Session, *, zone_id: int | None, pbs_ids: frozenset[int] | None) -> list[Pbs]:
    """The PBS a summary covers. `pbs_ids` is the scope-resolved set (None = every PBS, ALL scope only, bounded by the Zone)."""
    stmt = select(Pbs).order_by(Pbs.code)
    if zone_id is not None:
        stmt = stmt.where(Pbs.zone_id == zone_id)
    if pbs_ids is not None:
        stmt = stmt.where(Pbs.id.in_(pbs_ids))
    return list(db.scalars(stmt))


def summary_feeders(
    db: Session, pbs_ids: list[int], day: date, grid_id: int | None, feeder_id: int | None
) -> list[Any]:
    """Feeders attributed to the PBS on `day` by the assignment in force (inclusive boundaries), with their Grid."""
    stmt = (
        select(
            A.pbs_id,
            A.id.label("assignment_id"),
            Feeder.id.label("feeder_id"),
            Feeder.code.label("feeder_code"),
            Grid.id.label("grid_id"),
            Grid.code.label("grid_code"),
            Grid.name.label("grid_name"),
        )
        .join(Feeder, Feeder.id == A.feeder_id)
        .join(Grid, Grid.id == Feeder.grid_id)
        .where(
            A.pbs_id.in_(pbs_ids),
            A.effective_from <= day,
            or_(A.effective_to.is_(None), A.effective_to >= day),
        )
        .order_by(Grid.code, Feeder.code)
    )
    if grid_id is not None:
        stmt = stmt.where(Feeder.grid_id == grid_id)
    if feeder_id is not None:
        stmt = stmt.where(Feeder.id == feeder_id)
    return list(db.execute(stmt))


def summary_statuses(db: Session, assignment_ids: list[int], day: date) -> list[Any]:
    """(feeder_id, period_start_at, status) of every entry of those assignments on operational date `day`."""
    if not assignment_ids:
        return []
    return list(
        db.execute(
            select(E.feeder_id, E.period_start_at, E.status).where(
                E.assignment_id.in_(assignment_ids), E.operational_date == day
            )
        )
    )


def feeder_ids_of_grid(grid_id: int) -> Select[Any]:
    return select(Feeder.id).where(Feeder.grid_id == grid_id)


def pbs_ids_of_zone(zone_id: int) -> Select[Any]:
    return select(Pbs.id).where(Pbs.zone_id == zone_id)
