"""Queries for schedule administration. Administration is global (SUPER_ADMIN), so there is no PBS scope filter here; the
service refuses anyone else before any query runs. Rows that are about to be changed are locked FOR UPDATE."""

from datetime import date, datetime
from typing import Any

from sqlalchemy import Select, exists, func, or_, select, text
from sqlalchemy.orm import Session

from app.features.data_entry.models import HourlyPowerEntry
from app.features.network_assignments.models import FeederPbsAssignment
from app.features.operational_schedules.models import (
    OperationalGraceVersion,
    OperationalSchedule,
    OperationalScheduleVersion,
    PbsOperationalScheduleAssignment,
)
from app.features.pbs.models import Pbs
from app.features.tou_schedules.models import (
    PbsTouAssignment,
    PbsTouAssignmentHistory,
    TouHolidayEntry,
    TouHolidayRevision,
    TouSchedule,
    TouScheduleVersionRow,
    TouTimeBandRow,
)
from app.shared.assignment_history import HistoryEvent
from app.shared.holiday_calendar import CalendarEvent
from app.shared.schedule_coverage import Span


# ---- PBS facts the assignment rules need ----------------------------------------------------------------------------------------
def lock_pbs(db: Session, pbs_id: int) -> Pbs | None:
    """Serializes concurrent assignment changes for one PBS."""
    return db.scalars(select(Pbs).where(Pbs.id == pbs_id).with_for_update()).first()


def pbs_has_entries(db: Session, pbs_id: int) -> bool:
    return bool(db.scalar(select(exists().where(HourlyPowerEntry.pbs_id == pbs_id))))


def earliest_feeder_date(db: Session, pbs_id: int) -> date | None:
    return db.scalar(
        select(func.min(FeederPbsAssignment.effective_from)).where(
            FeederPbsAssignment.pbs_id == pbs_id
        )
    )


# ---- operational schedules --------------------------------------------------------------------------------------------------------------
def operational_schedules() -> Select[Any]:
    return select(OperationalSchedule).order_by(OperationalSchedule.schedule_key)


def operational_versions_for(
    db: Session, schedule_ids: list[int]
) -> list[OperationalScheduleVersion]:
    if not schedule_ids:
        return []
    return list(
        db.scalars(
            select(OperationalScheduleVersion)
            .where(OperationalScheduleVersion.schedule_id.in_(schedule_ids))
            .order_by(OperationalScheduleVersion.schedule_id, OperationalScheduleVersion.version_no)
        )
    )


def next_operational_version_no(db: Session, schedule_id: int) -> int:
    top = db.scalar(
        select(func.max(OperationalScheduleVersion.version_no)).where(
            OperationalScheduleVersion.schedule_id == schedule_id
        )
    )
    return (top or 0) + 1


def operational_assignments(
    pbs_id: int | None, version_id: int | None, as_of: date | None
) -> Select[Any]:
    A = PbsOperationalScheduleAssignment
    stmt = select(A).order_by(A.pbs_id, A.effective_from)
    if pbs_id is not None:
        stmt = stmt.where(A.pbs_id == pbs_id)
    if version_id is not None:
        stmt = stmt.where(A.schedule_version_id == version_id)
    if as_of is not None:  # inclusive bounds, NULL end = open-ended
        stmt = stmt.where(
            A.effective_from <= as_of, or_(A.effective_to.is_(None), A.effective_to >= as_of)
        )
    return stmt


def operational_assignments_for_pbs(
    db: Session, pbs_id: int
) -> list[PbsOperationalScheduleAssignment]:
    A = PbsOperationalScheduleAssignment
    return list(
        db.scalars(select(A).where(A.pbs_id == pbs_id).order_by(A.effective_from).with_for_update())
    )


def pbs_ids_without_operational_assignment(db: Session) -> list[int]:
    A = PbsOperationalScheduleAssignment
    return list(
        db.scalars(select(Pbs.id).where(~exists().where(A.pbs_id == Pbs.id)).order_by(Pbs.id))
    )


# ---- TOU --------------------------------------------------------------------------------------------------------------------------------
def tou_schedules() -> Select[Any]:
    return select(TouSchedule).order_by(TouSchedule.schedule_key)


def tou_versions_for(db: Session, schedule_ids: list[int]) -> list[TouScheduleVersionRow]:
    if not schedule_ids:
        return []
    V = TouScheduleVersionRow
    return list(
        db.scalars(
            select(V)
            .where(V.tou_schedule_id.in_(schedule_ids))
            .order_by(V.tou_schedule_id, V.version_no)
        )
    )


def next_tou_version_no(db: Session, schedule_id: int) -> int:
    V = TouScheduleVersionRow
    return (
        db.scalar(select(func.max(V.version_no)).where(V.tou_schedule_id == schedule_id)) or 0
    ) + 1


def tou_bands(db: Session, version_id: int) -> list[TouTimeBandRow]:
    B = TouTimeBandRow
    return list(
        db.scalars(
            select(B)
            .where(B.tou_schedule_version_id == version_id)
            .order_by(B.day_type, B.start_minute)
        )
    )


def holidays(include_revoked: bool, year: int | None) -> Select[Any]:
    H = TouHolidayEntry
    stmt = select(H).order_by(H.holiday_date, H.id)
    if not include_revoked:
        stmt = stmt.where(H.revoked_at.is_(None))
    if year is not None:
        stmt = stmt.where(H.holiday_date >= date(year, 1, 1), H.holiday_date <= date(year, 12, 31))
    return stmt


def active_holiday_on(db: Session, day: date) -> bool:
    H = TouHolidayEntry
    return bool(db.scalar(select(exists().where(H.holiday_date == day, H.revoked_at.is_(None)))))


def tou_assignments(pbs_id: int | None, version_id: int | None, as_of: date | None) -> Select[Any]:
    A = PbsTouAssignment
    stmt = select(A).order_by(A.pbs_id, A.effective_from)
    if pbs_id is not None:
        stmt = stmt.where(A.pbs_id == pbs_id)
    if version_id is not None:
        stmt = stmt.where(A.tou_schedule_version_id == version_id)
    if as_of is not None:
        stmt = stmt.where(
            A.effective_from <= as_of, or_(A.effective_to.is_(None), A.effective_to >= as_of)
        )
    return stmt


def tou_assignments_for_pbs(db: Session, pbs_id: int) -> list[PbsTouAssignment]:
    A = PbsTouAssignment
    return list(
        db.scalars(select(A).where(A.pbs_id == pbs_id).order_by(A.effective_from).with_for_update())
    )


def pbs_ids_without_tou_assignment(db: Session) -> list[int]:
    A = PbsTouAssignment
    return list(
        db.scalars(select(Pbs.id).where(~exists().where(A.pbs_id == Pbs.id)).order_by(Pbs.id))
    )


# ---- global grace versions (B1) ---------------------------------------------------------------------------------------------
def grace_versions(db: Session) -> list[OperationalGraceVersion]:
    """Every grace version, oldest first (a tiny table: the baseline plus the few changes ever made)."""
    return list(
        db.scalars(select(OperationalGraceVersion).order_by(OperationalGraceVersion.version_no))
    )


def grace_version(db: Session, version_id: int) -> OperationalGraceVersion | None:
    return db.get(OperationalGraceVersion, version_id)


GRACE_LOCK_KEY = 20261204  # arbitrary constant: the transaction-scoped advisory lock that serialises grace changes


def lock_grace_changes(db: Session) -> None:
    """Serialise concurrent grace changes with an advisory lock (released at commit/rollback). Chosen over FOR UPDATE so the
    runtime role needs no UPDATE privilege on an immutable table."""
    db.execute(select(func.pg_advisory_xact_lock(GRACE_LOCK_KEY)))


# ---- holiday calendar revisions (B5) ------------------------------------------------------------------------------------------------
def holiday_revisions() -> Select[Any]:
    """Newest first. Written by the trigger of migration 0027, never by application code."""
    R = TouHolidayRevision
    return select(R).order_by(R.revision_no.desc())


def holiday_events(db: Session, up_to_revision: int | None = None) -> list[CalendarEvent]:
    R = TouHolidayRevision
    stmt = select(R).order_by(R.revision_no)
    if up_to_revision is not None:
        stmt = stmt.where(R.revision_no <= up_to_revision)
    return [
        CalendarEvent(
            revision_no=r.revision_no,
            action=r.action,
            entry_id=r.holiday_entry_id,
            holiday_date=r.holiday_date,
        )
        for r in db.scalars(stmt)
    ]


def holiday_revision_at(db: Session, at: datetime) -> int:
    """D-07: the newest calendar revision written at or before `at` (0 = never changed). Revisions are gapless and written in
    time order under an advisory lock (0027), so this is the calendar as it stood at `at`."""
    R = TouHolidayRevision
    return int(
        db.scalar(select(func.coalesce(func.max(R.revision_no), 0)).where(R.changed_at <= at)) or 0
    )


def holiday_entries_by_id(db: Session, ids: list[int]) -> dict[int, TouHolidayEntry]:
    if not ids:
        return {}
    H = TouHolidayEntry
    return {h.id: h for h in db.scalars(select(H).where(H.id.in_(ids)))}


# ---- TOU assignment history (B7) --------------------------------------------------------------------------------------------------
def tou_assignment_history(pbs_id: int | None, assignment_id: int | None) -> Select[Any]:
    """Newest first. Written by the trigger of migration 0028, never by application code."""
    H = PbsTouAssignmentHistory
    q = select(H).order_by(H.recorded_at.desc(), H.id.desc())
    if pbs_id is not None:
        q = q.where(H.pbs_id == pbs_id)
    if assignment_id is not None:
        q = q.where(H.assignment_id == assignment_id)
    return q


def tou_history_events(db: Session, pbs_id: int | None) -> list[HistoryEvent]:
    H = PbsTouAssignmentHistory
    q = select(H).order_by(H.assignment_id, H.revision_no)
    if pbs_id is not None:
        q = q.where(H.pbs_id == pbs_id)
    return [
        HistoryEvent(
            h.assignment_id,
            h.revision_no,
            h.event,
            h.pbs_id,
            h.tou_schedule_version_id,
            h.effective_from,
            h.effective_to,
            h.recorded_at,
        )
        for h in db.scalars(q)
    ]


def set_assignment_context(db: Session, actor_id: int, reason: str | None) -> None:
    """Tell the history trigger who is acting and why. MUST run before the first mutation of an assignment in the request
    (SQLAlchemy autoflushes pending changes before any other statement), and again for every operation (the settings last for
    the whole transaction)."""
    db.execute(
        text(
            "SELECT set_config('bpms.assign_actor', :a, true), set_config('bpms.assign_reason', :r, true)"
        ),
        {"a": str(actor_id), "r": (reason or "").strip()},
    )


# ---- schedule coverage (B8) -----------------------------------------------------------------------------------------------------------
def pbs_basics(db: Session) -> list[tuple[int, str, str]]:
    """(id, code, name) of every PBS, ordered by code. A read of the organisation list only."""
    return [
        (r[0], r[1], r[2])
        for r in db.execute(select(Pbs.id, Pbs.code, Pbs.name).order_by(Pbs.code, Pbs.id))
    ]


def assignment_spans_by_pbs(db: Session, kind: str) -> dict[int, list[Span]]:
    """Every assignment range per PBS for one kind ("OPERATIONAL" or "TOU"), in two queries' worth of rows, never per PBS."""
    if kind == "OPERATIONAL":
        A: Any = PbsOperationalScheduleAssignment
    elif kind == "TOU":
        A = PbsTouAssignment
    else:
        raise ValueError(f"unknown schedule kind {kind!r}")
    out: dict[int, list[Span]] = {}
    for pbs_id, frm, to in db.execute(select(A.pbs_id, A.effective_from, A.effective_to)):
        out.setdefault(pbs_id, []).append(Span(frm, to))
    return out
