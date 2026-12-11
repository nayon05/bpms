"""TOU schedule administration (Task 5): schedules, DRAFT -> ACTIVE -> RETIRED versions, bands, the holiday calendar and PBS
assignments. SUPER_ADMIN only (rules.require_manage on every write). Activation re-checks coverage with the SAME pure rule the
engine and the database use. Nothing here classifies time or allocates values: that is the engine's and the reports' job."""

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.context import RequestContext
from app.core.exceptions import AppError, NotFound
from app.core.permissions import Principal
from app.features.audit import service as audit
from app.features.schedules import repository as repo
from app.features.schedules import rules
from app.features.schedules.schemas import (
    BandIn,
    BandsReplace,
    CalendarHolidayOut,
    HolidayCalendarOut,
    HolidayCreate,
    HolidayRevoke,
    TouAssignmentChange,
    TouAssignmentCreate,
    TouAssignMissing,
    TouScheduleCreate,
    TouVersionCreate,
)
from app.features.tou_schedules.models import (
    PbsTouAssignment,
    TouHolidayEntry,
    TouSchedule,
    TouScheduleVersionRow,
    TouTimeBandRow,
)
from app.shared import assignment_history as ah
from app.shared import holiday_calendar as cal
from app.shared.db import translate_db_errors
from app.shared.operational_time import OPERATIONAL_TIMEZONE
from app.shared.pagination import PageParams, paginate
from app.shared.timezone import business_today
from app.shared.tou import DayType, TimeBand, TouCategory

A = PbsTouAssignment
V = TouScheduleVersionRow
B = TouTimeBandRow


def _today(today: date | None) -> date:
    return today if today is not None else business_today(get_settings().business_timezone)


def _specs(items: list[BandIn]) -> list[rules.BandSpec]:
    return [
        rules.BandSpec(b.day_type, b.category, b.start_minute, b.duration_minutes) for b in items
    ]


def _to_bands(rows: list[B]) -> list[TimeBand]:
    return [
        TimeBand(DayType(r.day_type), TouCategory(r.category), r.start_minute, r.duration_minutes)
        for r in rows
    ]


def _add_bands(db: Session, version_id: int, items: list[BandIn]) -> None:
    bands = rules.build_bands(_specs(items))
    db.add_all(
        [
            B(
                tou_schedule_version_id=version_id,
                day_type=b.day_type.value,
                category=b.category.value,
                start_minute=b.start_minute,
                duration_minutes=b.duration_minutes,
            )
            for b in bands
        ]
    )
    db.flush()  # band guard trigger: only while the version is DRAFT


def _snap_bands(rows: list[B]) -> list[dict[str, Any]]:
    return [
        {
            "day_type": r.day_type,
            "category": r.category,
            "start_minute": r.start_minute,
            "duration_minutes": r.duration_minutes,
        }
        for r in rows
    ]


def _locked_version(db: Session, version_id: int) -> V:
    version = db.get(V, version_id, with_for_update=True)
    if version is None:
        raise NotFound("TOU schedule version not found")
    return version


# ---- schedules and versions ---------------------------------------------------------------------------------------------------------
def list_schedules(
    db: Session, p: Principal, params: PageParams
) -> tuple[list[tuple[TouSchedule, list[V]]], int]:
    rules.require_read(p)
    rows, total = paginate(db, repo.tou_schedules(), params)
    schedules = [r[0] for r in rows]
    by_schedule: dict[int, list[V]] = {}
    for v in repo.tou_versions_for(db, [s.id for s in schedules]):
        by_schedule.setdefault(v.tou_schedule_id, []).append(v)
    return [(s, by_schedule.get(s.id, [])) for s in schedules], total


def get_schedule(db: Session, p: Principal, schedule_id: int) -> tuple[TouSchedule, list[V]]:
    rules.require_read(p)
    schedule = db.get(TouSchedule, schedule_id)
    if schedule is None:
        raise NotFound("TOU schedule not found")
    return schedule, repo.tou_versions_for(db, [schedule_id])


def get_version(db: Session, p: Principal, version_id: int) -> tuple[V, list[B]]:
    rules.require_read(p)
    version = db.get(V, version_id)
    if version is None:
        raise NotFound("TOU schedule version not found")
    return version, repo.tou_bands(db, version_id)


def create_schedule(
    db: Session, ctx: RequestContext, p: Principal, body: TouScheduleCreate
) -> tuple[V, list[B]]:
    """A new schedule with its first version, a DRAFT. No default band ranges exist: the Super Admin supplies every band."""
    rules.require_manage(p)
    schedule = TouSchedule(
        schedule_key=body.schedule_key, description=body.description, created_by=p.user_id
    )
    with translate_db_errors():
        db.add(schedule)
        db.flush()
        version = V(
            tou_schedule_id=schedule.id,
            version_no=1,
            timezone=OPERATIONAL_TIMEZONE,
            created_by=p.user_id,
        )
        db.add(version)
        db.flush()
        _add_bands(db, version.id, body.bands)
    db.refresh(version)
    bands = repo.tou_bands(db, version.id)
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="tou.create",
        entity_type="tou_schedule",
        entity_id=schedule.id,
        new={
            "schedule_key": schedule.schedule_key,
            "version_id": version.id,
            "bands": _snap_bands(bands),
        },
    )
    db.commit()
    return version, bands


def create_version(
    db: Session, ctx: RequestContext, p: Principal, schedule_id: int, body: TouVersionCreate
) -> tuple[V, list[B]]:
    rules.require_manage(p)
    # No row lock on the parent (the role has no UPDATE there): uq_tou_schedule_version stops a version-number race.
    if db.get(TouSchedule, schedule_id) is None:
        raise NotFound("TOU schedule not found")
    version = V(
        tou_schedule_id=schedule_id,
        version_no=repo.next_tou_version_no(db, schedule_id),
        timezone=OPERATIONAL_TIMEZONE,
        description=body.description,
        created_by=p.user_id,
    )
    with translate_db_errors():
        db.add(version)
        db.flush()
        if body.bands:
            _add_bands(db, version.id, body.bands)
    db.refresh(version)
    bands = repo.tou_bands(db, version.id)
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="tou.version_create",
        entity_type="tou_schedule_version",
        entity_id=version.id,
        new={
            "schedule_id": schedule_id,
            "version_no": version.version_no,
            "bands": _snap_bands(bands),
        },
    )
    db.commit()
    return version, bands


def replace_bands(
    db: Session, ctx: RequestContext, p: Principal, version_id: int, body: BandsReplace
) -> tuple[V, list[B]]:
    rules.require_manage(p)
    version = _locked_version(db, version_id)
    rules.require_draft(version.status)
    old = _snap_bands(repo.tou_bands(db, version_id))
    with translate_db_errors():
        db.execute(delete(B).where(B.tou_schedule_version_id == version_id))
        _add_bands(db, version_id, body.bands)
    bands = repo.tou_bands(db, version_id)
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="tou.bands_replace",
        entity_type="tou_schedule_version",
        entity_id=version_id,
        old={"bands": old},
        new={"bands": _snap_bands(bands)},
    )
    db.commit()
    return version, bands


def validate_version(db: Session, p: Principal, version_id: int) -> list[dict[str, object]]:
    """Dry run of the activation rule; changes nothing."""
    rules.require_manage(p)
    version = db.get(V, version_id)
    if version is None:
        raise NotFound("TOU schedule version not found")
    return rules.problems_as_dicts(_to_bands(repo.tou_bands(db, version_id)))


def activate_version(
    db: Session, ctx: RequestContext, p: Principal, version_id: int
) -> tuple[V, list[B]]:
    rules.require_manage(p)
    version = _locked_version(db, version_id)
    rules.require_activatable(version.status)
    bands = repo.tou_bands(db, version_id)
    rules.require_covered(
        _to_bands(bands)
    )  # 422 with the gaps/overlaps; the database trigger re-checks as the backstop
    old = {"status": version.status}
    with translate_db_errors():
        version.status = "ACTIVE"
        version.activated_by = p.user_id
        version.activated_at = datetime.now(UTC)
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="tou.activate",
        entity_type="tou_schedule_version",
        entity_id=version_id,
        old=old,
        new={"status": "ACTIVE", "bands": _snap_bands(bands)},
    )
    db.commit()
    return version, bands


def retire_version(
    db: Session, ctx: RequestContext, p: Principal, version_id: int
) -> tuple[V, list[B]]:
    rules.require_manage(p)
    version = _locked_version(db, version_id)
    rules.require_retirable(version.status)
    with translate_db_errors():
        version.status = "RETIRED"
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="tou.retire",
        entity_type="tou_schedule_version",
        entity_id=version_id,
        old={"status": "ACTIVE"},
        new={"status": "RETIRED"},
    )
    db.commit()
    return version, repo.tou_bands(db, version_id)


# ---- holiday calendar -----------------------------------------------------------------------------------------------------------------
def list_holidays(
    db: Session, p: Principal, params: PageParams, year: int | None, include_revoked: bool
) -> tuple[list[TouHolidayEntry], int]:
    rules.require_read(p)
    rows, total = paginate(db, repo.holidays(include_revoked, year), params)
    return [r[0] for r in rows], total


def add_holiday(
    db: Session, ctx: RequestContext, p: Principal, body: HolidayCreate
) -> TouHolidayEntry:
    rules.require_manage(p)
    if repo.active_holiday_on(db, body.holiday_date):
        raise rules.CodedConflict(
            rules.HOLIDAY_EXISTS, "A holiday is already registered for this date"
        )
    today = business_today(
        OPERATIONAL_TIMEZONE
    )  # the same zone the revision trigger uses to flag retroactive changes
    problem = cal.retroactive_reason_problem(body.holiday_date, today, body.reason)
    if problem:
        raise rules.CodedInvalid(rules.RETROACTIVE_REASON_REQUIRED, problem)
    obj = TouHolidayEntry(
        holiday_date=body.holiday_date, name=body.name, add_reason=body.reason, added_by=p.user_id
    )
    with translate_db_errors():
        db.add(obj)
        db.flush()  # uq_tou_holiday_active_date is the backstop of the check above
    db.refresh(obj)
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="holiday.add",
        entity_type="tou_holiday",
        entity_id=obj.id,
        new={**audit.snapshot(obj), "retroactive": cal.is_retroactive(obj.holiday_date, today)},
    )
    db.commit()
    return obj


def revoke_holiday(
    db: Session, ctx: RequestContext, p: Principal, holiday_id: int, body: HolidayRevoke
) -> TouHolidayEntry:
    rules.require_manage(p)
    obj = db.get(TouHolidayEntry, holiday_id, with_for_update=True)
    if obj is None:
        raise NotFound("Holiday not found")
    if obj.revoked_at is not None:
        raise rules.CodedConflict(
            rules.HOLIDAY_ALREADY_REVOKED, "This holiday entry has already been revoked"
        )
    old = audit.snapshot(obj)
    retroactive = cal.is_retroactive(obj.holiday_date, business_today(OPERATIONAL_TIMEZONE))
    with translate_db_errors():
        obj.revoked_at = datetime.now(UTC)
        obj.revoked_by = p.user_id
        obj.revoke_reason = body.reason
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="holiday.revoke",
        entity_type="tou_holiday",
        entity_id=holiday_id,
        old=old,
        new={**audit.snapshot(obj), "retroactive": retroactive},
    )
    db.commit()
    return obj


def list_revisions(db: Session, p: Principal, params: PageParams) -> tuple[list[Any], int]:
    """The append-only change log of the calendar, newest first."""
    rules.require_read(p)
    rows, total = paginate(db, repo.holiday_revisions(), params)
    return [r[0] for r in rows], total


def list_assignment_history(
    db: Session, p: Principal, params: PageParams, pbs_id: int | None, assignment_id: int | None
) -> tuple[list[Any], int]:
    """Every recorded change of the PBS TOU assignments, newest first."""
    rules.require_read(p)
    rows, total = paginate(db, repo.tou_assignment_history(pbs_id, assignment_id), params)
    return [r[0] for r in rows], total


def get_assignments_as_known(
    db: Session, p: Principal, at: datetime, pbs_id: int | None, on: date | None
) -> list[ah.KnownAssignment]:
    """The assignments as the history stood at `at`; with `on`, only those covering that business date."""
    rules.require_read(p)
    known = ah.assignments_as_known_at(repo.tou_history_events(db, pbs_id), at, pbs_id)
    if on is None:
        return known
    return [
        k
        for k in known
        if k.effective_from <= on and (k.effective_to is None or on <= k.effective_to)
    ]


def get_calendar_as_of(db: Session, p: Principal, revision: int | None) -> HolidayCalendarOut:
    """The calendar after `revision` (default: the current one). A report pins the number it used to stay reproducible."""
    rules.require_read(p)
    events = repo.holiday_events(db)
    current = cal.latest_revision(events)
    wanted = current if revision is None else revision
    try:
        active = cal.active_entries_as_of(events, wanted)
    except cal.UnknownRevisionError as exc:
        raise NotFound("Holiday calendar revision not found") from exc
    names = repo.holiday_entries_by_id(db, list(active))
    items = sorted(
        (
            CalendarHolidayOut(entry_id=i, holiday_date=d, name=names[i].name)
            for i, d in active.items()
        ),
        key=lambda h: (h.holiday_date, h.entry_id),
    )
    return HolidayCalendarOut(
        revision=wanted, current_revision=current, is_current=wanted == current, holidays=items
    )


# ---- PBS TOU assignments ----------------------------------------------------------------------------------------------------------------
def _spans(rows: list[A]) -> list[rules.Span]:
    return [
        rules.Span(a.id, a.tou_schedule_version_id, a.effective_from, a.effective_to) for a in rows
    ]


def _require_pbs(db: Session, pbs_id: int) -> None:
    if repo.lock_pbs(db, pbs_id) is None:
        raise NotFound("PBS not found")


def _require_active_version(db: Session, version_id: int) -> V:
    version = db.get(V, version_id)
    if version is None:
        raise NotFound("TOU schedule version not found")
    rules.require_active_for_assignment(version.status)
    return version


def list_assignments(
    db: Session,
    p: Principal,
    params: PageParams,
    pbs_id: int | None,
    version_id: int | None,
    as_of: date | None,
) -> tuple[list[A], int]:
    rules.require_read(p)
    rows, total = paginate(db, repo.tou_assignments(pbs_id, version_id, as_of), params)
    return [r[0] for r in rows], total


def create_assignment(
    db: Session,
    ctx: RequestContext,
    p: Principal,
    body: TouAssignmentCreate,
    today: date | None = None,
) -> A:
    rules.require_manage(p)
    today = _today(today)
    _require_pbs(db, body.pbs_id)
    _require_active_version(db, body.tou_schedule_version_id)
    existing = repo.tou_assignments_for_pbs(db, body.pbs_id)
    rules.check_tou_effective_from(
        body.effective_from,
        today,
        first_assignment=not existing,
        has_entries=repo.pbs_has_entries(db, body.pbs_id),
        earliest_feeder_date=repo.earliest_feeder_date(db, body.pbs_id),
    )
    rules.check_range_free(_spans(existing), body.effective_from, body.effective_to)
    repo.set_assignment_context(
        db, p.user_id, body.reason
    )  # before the first mutation: the history trigger reads it
    obj = A(
        pbs_id=body.pbs_id,
        tou_schedule_version_id=body.tou_schedule_version_id,
        effective_from=body.effective_from,
        effective_to=body.effective_to,
        created_by=p.user_id,
        updated_by=p.user_id,
    )
    with translate_db_errors():
        db.add(obj)
        db.flush()
    db.refresh(obj)
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="tou_assignment.create",
        entity_type="pbs_tou_schedule_assignment",
        entity_id=obj.id,
        new={**audit.snapshot(obj), "reason": body.reason},
    )
    db.commit()
    return obj


def change_assignment(
    db: Session,
    ctx: RequestContext,
    p: Principal,
    body: TouAssignmentChange,
    today: date | None = None,
) -> A:
    rules.require_manage(p)
    today = _today(today)
    _require_pbs(db, body.pbs_id)
    _require_active_version(db, body.tou_schedule_version_id)
    existing = repo.tou_assignments_for_pbs(db, body.pbs_id)
    rules.check_tou_effective_from(
        body.effective_from,
        today,
        first_assignment=not existing,
        has_entries=repo.pbs_has_entries(db, body.pbs_id),
        earliest_feeder_date=repo.earliest_feeder_date(db, body.pbs_id),
    )
    plan = rules.plan_change(_spans(existing), body.tou_schedule_version_id, body.effective_from)
    old_snapshot: dict[str, Any] | None = None
    repo.set_assignment_context(
        db, p.user_id, body.reason
    )  # before the first mutation: the history trigger reads it
    with translate_db_errors():
        if plan.close_id is not None:
            current = next(a for a in existing if a.id == plan.close_id)
            old_snapshot = audit.snapshot(current)
            current.effective_to = plan.close_to
            current.updated_by = p.user_id
            db.flush()
        new = A(
            pbs_id=body.pbs_id,
            tou_schedule_version_id=body.tou_schedule_version_id,
            effective_from=plan.new_from,
            effective_to=None,
            created_by=p.user_id,
            updated_by=p.user_id,
        )
        db.add(new)
        db.flush()
    db.refresh(new)
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="tou_assignment.change",
        entity_type="pbs",
        entity_id=body.pbs_id,
        old=old_snapshot,
        new={"new_assignment": audit.snapshot(new), "reason": body.reason},
    )
    db.commit()
    return new


def assign_missing(
    db: Session,
    ctx: RequestContext,
    p: Principal,
    body: TouAssignMissing,
    today: date | None = None,
) -> list[dict[str, Any]]:
    rules.require_manage(p)
    today = _today(today)
    _require_active_version(db, body.tou_schedule_version_id)
    results: list[dict[str, Any]] = []
    for pbs_id in repo.pbs_ids_without_tou_assignment(db):
        repo.lock_pbs(db, pbs_id)
        try:
            rules.check_tou_effective_from(
                body.effective_from,
                today,
                first_assignment=True,
                has_entries=repo.pbs_has_entries(db, pbs_id),
                earliest_feeder_date=repo.earliest_feeder_date(db, pbs_id),
            )
            repo.set_assignment_context(
                db, p.user_id, body.reason
            )  # per PBS: the settings last for the whole transaction
            obj = A(
                pbs_id=pbs_id,
                tou_schedule_version_id=body.tou_schedule_version_id,
                effective_from=body.effective_from,
                effective_to=None,
                created_by=p.user_id,
                updated_by=p.user_id,
            )
            with translate_db_errors(), db.begin_nested():
                db.add(obj)
                db.flush()
        except AppError as exc:
            results.append(
                {
                    "pbs_id": pbs_id,
                    "outcome": "SKIPPED",
                    "assignment_id": None,
                    "code": exc.code,
                    "message": exc.message,
                }
            )
            continue
        audit.record(
            db,
            ctx,
            actor_user_id=p.user_id,
            action="tou_assignment.assign_missing",
            entity_type="pbs_tou_schedule_assignment",
            entity_id=obj.id,
            new=audit.snapshot(obj),
        )
        results.append(
            {
                "pbs_id": pbs_id,
                "outcome": "CREATED",
                "assignment_id": obj.id,
                "code": None,
                "message": None,
            }
        )
    db.commit()
    return results


def delete_assignment(
    db: Session,
    ctx: RequestContext,
    p: Principal,
    assignment_id: int,
    reason: str,
    today: date | None = None,
) -> None:
    """Cancel an assignment that has not started yet. The reason is mandatory (U-12) and is kept in the history."""
    rules.require_manage(p)
    today = _today(today)
    obj = db.get(A, assignment_id, with_for_update=True)
    if obj is None:
        raise NotFound("Assignment not found")
    rules.check_deletable(
        rules.Span(obj.id, obj.tou_schedule_version_id, obj.effective_from, obj.effective_to), today
    )
    old = audit.snapshot(obj)
    repo.set_assignment_context(
        db, p.user_id, reason
    )  # before the delete: OLD.updated_by is not the person deleting
    with translate_db_errors():
        db.delete(obj)
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="tou_assignment.delete",
        entity_type="pbs_tou_schedule_assignment",
        entity_id=assignment_id,
        old=old,
        new={"reason": reason},
    )
    db.commit()
