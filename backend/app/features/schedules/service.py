"""Operational schedule administration (Task 5). SUPER_ADMIN only: every write starts with rules.require_manage (permission AND
role); reads need schedules:read. Each change writes its audit row in the SAME transaction. Authority and today's date never come
from the client. The pure decisions live in rules.py; the database constraints and triggers (0021) are the backstop."""

from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.context import RequestContext
from app.core.exceptions import AppError, NotFound
from app.core.permissions import Principal
from app.features.audit import service as audit
from app.features.operational_schedules.models import (
    OperationalSchedule,
    OperationalScheduleVersion,
    PbsOperationalScheduleAssignment,
)
from app.features.schedules import repository as repo
from app.features.schedules import rules
from app.features.schedules.schemas import (
    OperationalAssignMissing,
    OperationalAssignmentChange,
    OperationalAssignmentCreate,
    OperationalVersionCreate,
    ScheduleCoverageOut,
    ScheduleCreate,
    UnscheduledPbsOut,
)
from app.shared.db import translate_db_errors
from app.shared.pagination import PageParams, paginate
from app.shared.schedule_coverage import coverage_on
from app.shared.timezone import business_today

A = PbsOperationalScheduleAssignment
V = OperationalScheduleVersion


def _today(today: date | None) -> date:
    return today if today is not None else business_today(get_settings().business_timezone)


def _spans(rows: list[A]) -> list[rules.Span]:
    return [rules.Span(a.id, a.schedule_version_id, a.effective_from, a.effective_to) for a in rows]


def _require_pbs(db: Session, pbs_id: int) -> None:
    if repo.lock_pbs(db, pbs_id) is None:
        raise NotFound("PBS not found")


def _require_version(db: Session, version_id: int) -> V:
    version = db.get(V, version_id)
    if version is None:
        raise NotFound("Operational schedule version not found")
    return version


# ---- schedules and versions ----------------------------------------------------------------------------------------------------------
def list_schedules(
    db: Session, p: Principal, params: PageParams
) -> tuple[list[tuple[OperationalSchedule, list[V]]], int]:
    rules.require_read(p)
    rows, total = paginate(db, repo.operational_schedules(), params)
    schedules = [r[0] for r in rows]
    by_schedule: dict[int, list[V]] = {}
    for v in repo.operational_versions_for(db, [s.id for s in schedules]):
        by_schedule.setdefault(v.schedule_id, []).append(v)
    return [(s, by_schedule.get(s.id, [])) for s in schedules], total


def create_schedule(
    db: Session, ctx: RequestContext, p: Principal, body: ScheduleCreate
) -> tuple[OperationalSchedule, list[V]]:
    rules.require_manage(p)
    obj = OperationalSchedule(
        schedule_key=body.schedule_key, description=body.description, created_by=p.user_id
    )
    with translate_db_errors():
        db.add(obj)
        db.flush()
    db.refresh(obj)
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="schedule.create",
        entity_type="operational_schedule",
        entity_id=obj.id,
        new=audit.snapshot(obj),
    )
    db.commit()
    return obj, []


def create_version(
    db: Session, ctx: RequestContext, p: Principal, schedule_id: int, body: OperationalVersionCreate
) -> V:
    rules.require_manage(p)
    # No row lock: the runtime role may not lock the (SELECT/INSERT-only) parent; a version-number race is stopped by
    # uq_operational_schedule_version and reported as a conflict.
    if db.get(OperationalSchedule, schedule_id) is None:
        raise NotFound("Operational schedule not found")
    profile = rules.build_profile(
        timezone=body.timezone,
        day_start=body.day_start,
        period_minutes=body.period_minutes,
        period_convention=body.period_convention,
        grace_minutes=body.grace_minutes,
        late_entry_policy=body.late_entry_policy,
    )
    version = V(
        schedule_id=schedule_id,
        version_no=repo.next_operational_version_no(db, schedule_id),
        timezone=profile.timezone,
        day_start_minute=rules.day_start_minute(profile),
        period_minutes=profile.period_minutes,
        period_convention=profile.convention.value,
        grace_minutes=profile.grace_minutes,
        late_entry_policy=profile.late_entry_policy.value,
        description=body.description,
        created_by=p.user_id,
    )
    with translate_db_errors():
        db.add(version)
        db.flush()  # ck_schedule_profile_gate is the database backstop of the profile rule
    db.refresh(version)
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="schedule_version.create",
        entity_type="operational_schedule_version",
        entity_id=version.id,
        new=audit.snapshot(version),
    )
    db.commit()
    return version


# ---- PBS assignments ----------------------------------------------------------------------------------------------------------------
def list_assignments(
    db: Session,
    p: Principal,
    params: PageParams,
    pbs_id: int | None,
    version_id: int | None,
    as_of: date | None,
) -> tuple[list[A], int]:
    rules.require_read(p)
    rows, total = paginate(db, repo.operational_assignments(pbs_id, version_id, as_of), params)
    return [r[0] for r in rows], total


def create_assignment(
    db: Session,
    ctx: RequestContext,
    p: Principal,
    body: OperationalAssignmentCreate,
    today: date | None = None,
) -> A:
    rules.require_manage(p)
    today = _today(today)
    _require_pbs(db, body.pbs_id)  # also locks the PBS: concurrent changes for one PBS serialize
    _require_version(db, body.schedule_version_id)
    existing = repo.operational_assignments_for_pbs(db, body.pbs_id)
    rules.check_effective_from(
        body.effective_from,
        today,
        first_assignment=not existing,
        has_entries=repo.pbs_has_entries(db, body.pbs_id),
        earliest_feeder_date=repo.earliest_feeder_date(db, body.pbs_id),
    )
    rules.check_range_free(_spans(existing), body.effective_from, body.effective_to)
    obj = A(
        pbs_id=body.pbs_id,
        schedule_version_id=body.schedule_version_id,
        effective_from=body.effective_from,
        effective_to=body.effective_to,
        created_by=p.user_id,
        updated_by=p.user_id,
    )
    with translate_db_errors():
        db.add(obj)
        db.flush()  # the exclusion constraint rejects overlap even if a concurrent request slipped past the check
    db.refresh(obj)
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="schedule_assignment.create",
        entity_type="pbs_operational_schedule_assignment",
        entity_id=obj.id,
        new=audit.snapshot(obj),
    )
    db.commit()
    return obj


def change_assignment(
    db: Session,
    ctx: RequestContext,
    p: Principal,
    body: OperationalAssignmentChange,
    today: date | None = None,
) -> A:
    """From effective_from the PBS uses another version: the covering assignment ends the day before; ONE transaction."""
    rules.require_manage(p)
    today = _today(today)
    _require_pbs(db, body.pbs_id)
    _require_version(db, body.schedule_version_id)
    existing = repo.operational_assignments_for_pbs(db, body.pbs_id)
    rules.check_effective_from(
        body.effective_from,
        today,
        first_assignment=not existing,
        has_entries=repo.pbs_has_entries(db, body.pbs_id),
        earliest_feeder_date=repo.earliest_feeder_date(db, body.pbs_id),
    )
    plan = rules.plan_change(_spans(existing), body.schedule_version_id, body.effective_from)
    old_snapshot: dict[str, Any] | None = None
    with translate_db_errors():
        if plan.close_id is not None:
            current = next(a for a in existing if a.id == plan.close_id)
            old_snapshot = audit.snapshot(current)
            current.effective_to = plan.close_to
            current.updated_by = p.user_id
            db.flush()  # must precede the insert: the exclusion constraint is checked per statement
        new = A(
            pbs_id=body.pbs_id,
            schedule_version_id=body.schedule_version_id,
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
        action="schedule_assignment.change",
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
    body: OperationalAssignMissing,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Explicit bulk action: assign the version to every PBS that has NO operational assignment yet (U-7: nothing is implicit)."""
    rules.require_manage(p)
    today = _today(today)
    _require_version(db, body.schedule_version_id)
    results: list[dict[str, Any]] = []
    for pbs_id in repo.pbs_ids_without_operational_assignment(db):
        repo.lock_pbs(db, pbs_id)
        try:
            rules.check_effective_from(
                body.effective_from,
                today,
                first_assignment=True,
                has_entries=repo.pbs_has_entries(db, pbs_id),
                earliest_feeder_date=repo.earliest_feeder_date(db, pbs_id),
            )
            obj = A(
                pbs_id=pbs_id,
                schedule_version_id=body.schedule_version_id,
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
            action="schedule_assignment.assign_missing",
            entity_type="pbs_operational_schedule_assignment",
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
    db: Session, ctx: RequestContext, p: Principal, assignment_id: int, today: date | None = None
) -> None:
    rules.require_manage(p)
    today = _today(today)
    obj = db.get(A, assignment_id, with_for_update=True)
    if obj is None:
        raise NotFound("Assignment not found")
    rules.check_deletable(
        rules.Span(obj.id, obj.schedule_version_id, obj.effective_from, obj.effective_to), today
    )
    old = audit.snapshot(obj)
    with translate_db_errors():
        db.delete(obj)
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="schedule_assignment.delete",
        entity_type="pbs_operational_schedule_assignment",
        entity_id=assignment_id,
        old=old,
    )
    db.commit()


def get_schedule_coverage(
    db: Session, p: Principal, kind: str, as_of: date | None, params: PageParams
) -> ScheduleCoverageOut:
    """U-7: which PBS have NO schedule of this kind on `as_of` (default today), and why. Read-only: nothing is ever assigned here.
    A PBS is never given a schedule automatically; an administrator assigns one explicitly (create, change or assign-missing)."""
    rules.require_read(p)
    day = _today(as_of)
    spans = repo.assignment_spans_by_pbs(db, kind)
    everyone = repo.pbs_basics(db)
    gaps: list[UnscheduledPbsOut] = []
    for pbs_id, code, name in everyone:
        cov = coverage_on(spans.get(pbs_id, []), day)
        if cov.unscheduled:
            gaps.append(
                UnscheduledPbsOut(
                    pbs_id=pbs_id,
                    code=code,
                    name=name,
                    status=cov.status.value,
                    next_start=cov.next_start,
                    last_end=cov.last_end,
                )
            )
    page = gaps[params.offset : params.offset + params.limit]
    return ScheduleCoverageOut(
        kind=kind,
        as_of=day,
        pbs_total=len(everyone),
        covered_total=len(everyone) - len(gaps),
        unscheduled_total=len(gaps),
        limit=params.limit,
        offset=params.offset,
        items=page,
    )
