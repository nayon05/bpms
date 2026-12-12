import logging
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.context import RequestContext
from app.core.exceptions import AppError, Conflict, Invalid, NotFound
from app.core.permissions import Principal, ScopeKind
from app.features.audit import service as audit
from app.features.data_entry import periods as pr
from app.features.data_entry import repository as repo
from app.features.data_entry import summary_logic
from app.features.data_entry import workflow as wf
from app.features.data_entry.models import HourlyPowerEntry as E
from app.features.data_entry.schemas import (
    BulkItem,
    BulkItemResult,
    BulkRequest,
    BulkResponse,
    EntryCreate,
    EntrySummaryOut,
    EntryUpdate,
    SummaryCountsOut,
    SummaryFeederOut,
    SummaryGridOut,
    SummaryPbsOut,
    SummaryPeriodOut,
    TransitionRequest,
)
from app.features.pbs.models import Pbs
from app.shared.db import translate_db_errors
from app.shared.operational_time import ScheduleProfile
from app.shared.pagination import PageParams, paginate

log = logging.getLogger(__name__)

_NOT_VISIBLE = "No assignment of this feeder is available to you on that date"


# ---- reads -----------------------------------------------------------------------------------
def list_entries(
    db: Session,
    p: Principal,
    params: PageParams,
    *,
    pbs_id: int | None,
    feeder_id: int | None,
    date_from: date | None,
    date_to: date | None,
    status: wf.Status | None,
    grid_id: int | None = None,
    zone_id: int | None = None,
    hour_from: int | None = None,
    hour_to: int | None = None,
    timezone: str = "Asia/Dhaka",
) -> tuple[list[E], int]:
    p.scope.ensure_visible()
    stmt = repo.scoped(p.scope)
    if pbs_id is not None:  # none chosen: every readable PBS (repo.scoped, D-04)
        stmt = stmt.where(
            E.pbs_id == p.scope.restrict_pbs_id(pbs_id)
        )  # a client filter can never widen the scope
    if feeder_id is not None:
        stmt = stmt.where(E.feeder_id == feeder_id)
    if grid_id is not None:  # the feeder's Grid (feeders.grid_id, rule 2); narrows only
        stmt = stmt.where(E.feeder_id.in_(repo.feeder_ids_of_grid(grid_id)))
    if zone_id is not None:  # the Zone of the entry's PBS (a PBS never moves Zone); narrows only
        stmt = stmt.where(E.pbs_id.in_(repo.pbs_ids_of_zone(zone_id)))
    if date_from is not None:
        stmt = stmt.where(E.entry_date >= date_from)
    if date_to is not None:
        stmt = stmt.where(E.entry_date <= date_to)
    if status is not None:
        stmt = stmt.where(E.status == status.value)
    hours = summary_logic.window_hours(hour_from, hour_to)  # same rule as the summary; narrows only
    if hours is not None:
        stmt = stmt.where(repo.local_start_hour(timezone).in_(sorted(hours)))
    rows, total = paginate(db, stmt, params)
    return [r[0] for r in rows], total


def _summary_counts(
    scheduled: bool,
    rows: list[Any],
    selected: list[pr.PeriodState],
    status_of: dict[tuple[int, datetime], str],
) -> SummaryCountsOut | None:
    """None without a schedule: the periods are unknown, so nothing is counted (never zero)."""
    if not scheduled:
        return None
    return SummaryCountsOut.model_validate(
        summary_logic.count([r.feeder_id for r in rows], selected, status_of)
    )


def entry_summary(
    db: Session,
    p: Principal,
    settings: Settings,
    *,
    zone_id: int | None,
    pbs_id: int | None,
    grid_id: int | None,
    feeder_id: int | None,
    on: date | None,
    hour_from: int | None,
    hour_to: int | None,
) -> EntrySummaryOut:
    """Per PBS and per Grid: the feeders attributed on the date, the selected periods of the PBS's OWN schedule and what the
    cells hold (HE-1). Read-only. Scope comes from the account: an ALL scope must name one Zone (every request is bounded by
    a Zone); a PBS or GRANTED scope sees only its readable PBS (another PBS is 404). Period states use the server clock."""
    p.scope.ensure_visible()
    if p.scope.kind is ScopeKind.ALL and zone_id is None:
        raise Invalid("zone_id is required: the entry summary covers one Zone at a time")
    pbs_ids = p.scope.pbs_filter(pbs_id)  # 404 outside the scope; None = no PBS filter (ALL only)
    if p.scope.kind is ScopeKind.ALL and pbs_id is not None:
        chosen = db.get(Pbs, pbs_id)
        if chosen is None:
            raise NotFound("PBS not found")
        if chosen.zone_id != zone_id:
            raise Invalid("The PBS is not in the chosen Zone")
    hours = summary_logic.window_hours(hour_from, hour_to)
    now = server_now(db)
    day = on or now.astimezone(ZoneInfo(settings.business_timezone)).date()
    pbs_rows = repo.summary_pbs(db, zone_id=zone_id, pbs_ids=pbs_ids)
    feeder_rows = repo.summary_feeders(db, [x.id for x in pbs_rows], day, grid_id, feeder_id)
    status_of = {
        (r.feeder_id, r.period_start_at): r.status
        for r in repo.summary_statuses(db, [r.assignment_id for r in feeder_rows], day)
    }
    grace = repo.grace_versions(db)
    narrowed = grid_id is not None or feeder_id is not None
    out: list[SummaryPbsOut] = []
    for pbs in pbs_rows:
        mine = [r for r in feeder_rows if r.pbs_id == pbs.id]
        if narrowed and not mine:
            continue  # a Grid or feeder filter lists only the PBS it reaches
        version = repo.schedule_version_on(db, pbs.id, day)
        selected: list[pr.PeriodState] = []
        if version is not None:
            profile = pr.profile_from_version(version)
            selected = summary_logic.select_periods(
                pr.describe_day(profile, day, now, grace, takeover_at(db, pbs.id, day)),
                hours,
                profile.timezone,
            )

        grids: list[SummaryGridOut] = []
        for gid in dict.fromkeys(r.grid_id for r in mine):
            rows = [r for r in mine if r.grid_id == gid]
            grids.append(
                SummaryGridOut(
                    grid_id=gid,
                    grid_code=rows[0].grid_code,
                    grid_name=rows[0].grid_name,
                    feeders=[
                        SummaryFeederOut(
                            feeder_id=r.feeder_id,
                            feeder_code=r.feeder_code,
                            assignment_id=r.assignment_id,
                        )
                        for r in rows
                    ],
                    counts=_summary_counts(version is not None, rows, selected, status_of),
                )
            )
        out.append(
            SummaryPbsOut(
                pbs_id=pbs.id,
                pbs_code=pbs.code,
                pbs_name=pbs.name,
                zone_id=pbs.zone_id,
                schedule_missing=version is None,
                schedule_version_id=None if version is None else version.id,
                period_minutes=None if version is None else version.period_minutes,
                periods=[SummaryPeriodOut.model_validate(s) for s in selected],
                counts=_summary_counts(version is not None, mine, selected, status_of),
                grids=grids,
            )
        )
    tz = ZoneInfo(settings.business_timezone)
    return EntrySummaryOut(
        on=day,
        server_time=now.astimezone(tz),
        zone_id=zone_id,
        hour_from=None if hours is None else (hour_from if hour_from is not None else hour_to),
        hour_to=None if hours is None else (hour_to if hour_to is not None else hour_from),
        pbs=out,
    )


def get_entry(db: Session, p: Principal, entry_id: int) -> E:
    p.scope.ensure_visible()
    obj = repo.get(db, p.scope, entry_id)
    if obj is None:
        raise NotFound("Entry not found")
    return obj


def entry_revisions(db: Session, p: Principal, entry_id: int):  # type: ignore[no-untyped-def]
    get_entry(db, p, entry_id)
    return repo.revisions(db, entry_id)


# ---- helpers ---------------------------------------------------------------------------------
def server_now(db: Session) -> datetime:
    """The authoritative clock: the database server's wall clock, read ONCE per request (never a client value). Tests replace
    this function to control time; nothing else in the service reads a clock for availability or lateness."""
    return db.execute(text("SELECT clock_timestamp()")).scalar_one()  # type: ignore[no-any-return]


def _values(model: object, only_set: bool) -> dict[str, object]:
    """The component values a request writes. demand_mw is never among them: the schema refuses it and the database derives
    it on every write (DEM-1, trigger trg_entries_demand_derive), so a partial update cannot leave a stale demand."""
    names = model.model_fields_set if only_set else set(wf.VALUE_FIELDS)  # type: ignore[attr-defined]
    return {f: getattr(model, f) for f in wf.VALUE_FIELDS if f in names}


def _snap(e: E) -> dict[str, object]:
    return audit.snapshot(e)


def _set_reason(db: Session, reason: str | None) -> None:
    # Transaction-local setting read by the revision trigger. It MUST run before the entry is modified:
    # the Session autoflushes pending changes before executing any statement, so setting it afterwards
    # lets the UPDATE (and the revision trigger) run first and the reason is lost (NULL in the revision).
    db.execute(
        text("SELECT set_config('app.change_reason', :r, true)"), {"r": (reason or "").strip()}
    )


def _set_write_context(db: Session, reason: str | None, late: bool) -> None:
    """Transaction-local settings read by the revision trigger: the change reason and the late-write flag.

    Same ordering rule as _set_reason: it MUST run before the entry is created or modified (the Session autoflushes). It also
    runs on EVERY value-writing operation, on-time ones included, because set_config persists for the whole transaction:
    in a bulk request the previous item's reason and flag would otherwise leak into the next item's revision.
    """
    db.execute(
        text(
            "SELECT set_config('app.change_reason', :r, true), set_config('bpms.late_write', :l, true)"
        ),
        {"r": (reason or "").strip() if late else "", "l": "on" if late else "off"},
    )


def _profile_for_entry(db: Session, entry: E) -> ScheduleProfile:
    """The profile an existing entry was recorded under: its own stored version, else (legacy row) the one in force on its
    date. No schedule = fail closed.

    A legacy row's period was DERIVED under U-1 (period_backfilled, migrations 0034/0035); the version stamped on it states the
    interpretation, not a schedule the PBS had. So such a row is still gated by the PBS's own schedule in force on its date."""
    recorded = entry.schedule_version_id is not None and not entry.period_backfilled
    version = (
        repo.schedule_version(db, entry.schedule_version_id)
        if recorded
        else repo.schedule_version_on(db, entry.pbs_id, entry.entry_date)
    )
    if version is None:
        raise pr.OperationalScheduleMissing(
            f"No operational schedule applies to this PBS on {entry.entry_date.isoformat()}; the entry cannot be changed"
        )
    return pr.profile_from_version(version)


def takeover_at(db: Session, pbs_id: int, day: date) -> datetime | None:
    """U-5: when the PBS's next schedule version takes over after operational date `day` (None = no next version)."""
    nxt = repo.next_schedule_after(db, pbs_id, day)
    return None if nxt is None else pr.first_period_start(nxt[0], pr.profile_from_version(nxt[1]))


def _check_version(entry: E, version: int | None) -> None:
    if version is not None and entry.version != version:
        raise Conflict("The entry was modified by someone else; reload and retry")


# ---- create / update -------------------------------------------------------------------------
def _create(
    db: Session,
    p: Principal,
    settings: Settings,
    body: EntryCreate,
    now: datetime,
    reason: str | None,
) -> E:
    assignment = repo.assignment_on(db, body.feeder_id, body.entry_date)
    # The PBS comes from the assignment effective on the entry date, never from the client.
    if assignment is None or not p.scope.can_access_pbs(assignment.pbs_id):
        raise NotFound(_NOT_VISIBLE)
    version = repo.schedule_version_on(db, assignment.pbs_id, body.entry_date)
    if (
        version is None
    ):  # fail closed: an entry is never written without the schedule that gives it its period and deadline
        raise pr.OperationalScheduleMissing(
            f"No operational schedule applies to this PBS on {body.entry_date.isoformat()}; ask a Super Admin to assign one"
        )
    profile = pr.profile_from_version(version)
    period = pr.resolve_period(body.entry_date, body.entry_hour, body.period_start_at, profile)
    pr.check_not_superseded(period, takeover_at(db, assignment.pbs_id, body.entry_date))
    plan = pr.plan_write(period, profile, now, reason, repo.grace_versions(db))
    values = _values(body, only_set=False)
    if "loss_mw" not in body.model_fields_set or values.get("loss_mw") is None:
        values["loss_mw"] = Decimal(
            "0"
        )  # approved default for NEW entries; missing measurements are never defaulted
    _set_write_context(
        db, plan.late_reason, plan.is_late
    )  # before the entry exists (see _set_write_context)
    obj = E(
        assignment_id=assignment.id,
        feeder_id=assignment.feeder_id,
        pbs_id=assignment.pbs_id,
        entry_date=body.entry_date,
        entry_hour=period.period_number - 1 if profile.is_standard else None,
        entered_by=p.user_id,
        updated_by=p.user_id,
        period_start_at=period.start_at,
        period_end_at=period.end_at,
        operational_date=period.operational_date,
        period_number=period.period_number,
        schedule_version_id=version.id,
        period_kind="REGULAR",
        is_late=plan.is_late,
        late_reason=plan.late_reason,
        first_recorded_at=now,
        **values,
    )
    with translate_db_errors():
        db.add(obj)
        db.flush()
    return obj


def create_entry(
    db: Session, ctx: RequestContext, p: Principal, settings: Settings, body: EntryCreate
) -> E:
    p.scope.ensure_visible()
    obj = _create(db, p, settings, body, server_now(db), body.late_reason)
    db.refresh(obj)  # report the stored NUMERIC(12,3) values, not what the client sent
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="entry.create",
        entity_type="hourly_power_entry",
        entity_id=obj.id,
        new=_snap(obj),
    )
    db.commit()
    return obj


def _update_draft(
    db: Session,
    p: Principal,
    settings: Settings,
    entry: E,
    values: dict[str, object],
    version: int | None,
    now: datetime,
    reason: str | None,
) -> pr.WritePlan | None:
    """Apply value changes to a DRAFT entry. Returns the write decision, or None if nothing changed.

    A change is a value-writing operation, so the availability/lateness rules apply to it again: a late edit needs a reason,
    which travels on the revision. A no-op is not a write and is never gated (nor does it need a schedule)."""
    _check_version(entry, version)
    if entry.status != wf.Status.DRAFT.value:
        raise Conflict(
            f"Only DRAFT entries can be edited (this one is {entry.status}); use a workflow action"
        )
    changed = {k: v for k, v in values.items() if getattr(entry, k) != v}
    if not changed:
        return None
    profile = _profile_for_entry(db, entry)
    plan = pr.plan_write(
        pr.stored_period(entry, profile), profile, now, reason, repo.grace_versions(db)
    )
    _set_write_context(db, plan.late_reason, plan.is_late)  # before the first change to `entry`
    for k, v in changed.items():
        setattr(entry, k, v)
    entry.updated_by = p.user_id
    entry.version += 1
    with translate_db_errors():
        db.flush()
    return plan


def update_entry(
    db: Session,
    ctx: RequestContext,
    p: Principal,
    settings: Settings,
    entry_id: int,
    body: EntryUpdate,
) -> E:
    p.scope.ensure_visible()
    entry = repo.get_locked(db, p.scope, entry_id)
    if entry is None:
        raise NotFound("Entry not found")
    old = _snap(entry)
    plan = _update_draft(
        db,
        p,
        settings,
        entry,
        _values(body, only_set=True),
        body.version,
        server_now(db),
        body.late_reason,
    )
    if plan is not None:
        db.refresh(entry)
        late = {"late_write": True, "late_write_reason": plan.late_reason} if plan.is_late else {}
        audit.record(
            db,
            ctx,
            actor_user_id=p.user_id,
            action="entry.update",
            entity_type="hourly_power_entry",
            entity_id=entry.id,
            old=old,
            new={**_snap(entry), **late},
        )
    db.commit()
    return entry


# ---- bulk upsert (DRAFT only; per-item savepoints, no silent overwrite of non-DRAFT rows) -----------
def bulk_upsert(
    db: Session, ctx: RequestContext, p: Principal, settings: Settings, body: BulkRequest
) -> BulkResponse:
    p.scope.ensure_visible()
    if len(body.items) > settings.bulk_entry_max_items:
        raise Invalid(f"At most {settings.bulk_entry_max_items} items per request")
    results: list[BulkItemResult] = []
    now = server_now(
        db
    )  # one reading for the whole request: every item is judged against the same instant
    for idx, item in enumerate(body.items):
        try:
            with db.begin_nested():
                results.append(_bulk_one(db, p, settings, idx, item, now, body.late_reason))
        except AppError as exc:
            results.append(
                BulkItemResult(
                    index=idx, outcome="rejected", error={"code": exc.code, "message": exc.message}
                )
            )
    counts = {
        o: sum(1 for r in results if r.outcome == o)
        for o in ("created", "updated", "unchanged", "rejected")
    }
    late_items = sum(1 for r in results if r.late)
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="entry.bulk_upsert",
        entity_type="hourly_power_entry",
        new={
            "items": len(body.items),
            **counts,
            "late_items": late_items,
            **(
                {"late_reason": body.late_reason.strip()} if late_items and body.late_reason else {}
            ),
        },
    )
    db.commit()
    return BulkResponse(results=results, **counts)


def _bulk_one(
    db: Session,
    p: Principal,
    settings: Settings,
    idx: int,
    item: BulkItem,
    now: datetime,
    reason: str | None,
) -> BulkItemResult:
    assignment = repo.assignment_on(db, item.feeder_id, item.entry_date)
    if assignment is None or not p.scope.can_access_pbs(assignment.pbs_id):
        raise NotFound(_NOT_VISIBLE)
    version = repo.schedule_version_on(db, assignment.pbs_id, item.entry_date)
    if version is None:
        raise pr.OperationalScheduleMissing(
            f"No operational schedule applies to this PBS on {item.entry_date.isoformat()}; ask a Super Admin to assign one"
        )
    period = pr.resolve_period(
        item.entry_date, item.entry_hour, item.period_start_at, pr.profile_from_version(version)
    )
    existing = repo.get_by_period_locked(db, assignment.id, period.start_at)
    if existing is None:
        obj = _create(db, p, settings, item, now, reason)
        return BulkItemResult(index=idx, outcome="created", entry_id=obj.id, late=obj.is_late)
    plan = _update_draft(
        db, p, settings, existing, _values(item, only_set=True), item.version, now, reason
    )
    return BulkItemResult(
        index=idx,
        outcome="unchanged" if plan is None else "updated",
        entry_id=existing.id,
        late=plan is not None and plan.is_late,
    )


def _audit_denied_approval(
    db: Session,
    ctx: RequestContext,
    actor_id: int,
    entry_id: int,
    current: wf.Status,
    denied: wf.SelfApprovalDenied,
) -> None:
    """D-03: record the refused self-approval. The refusal aborts the request, so the audit row cannot ride the request's
    transaction (it would be rolled back with it). Nothing has been changed yet at this point, so the transaction is ended
    first (releasing the row lock) and the audit row is committed on its own. Ids are plain values captured by the caller: a
    rollback expires every ORM object in the session. A failing audit write never turns the denial into another error."""
    db.rollback()
    try:
        audit.record(
            db,
            ctx,
            actor_user_id=actor_id,
            action="entry.approve_denied",
            entity_type="hourly_power_entry",
            entity_id=entry_id,
            new={
                "outcome": "denied",
                "rule": "separation_of_duties",
                "party": denied.party,
                "status": current.value,
            },
        )
        db.commit()
    except Exception:  # noqa: BLE001 - the original denial must reach the caller
        db.rollback()
        log.warning(
            "could not record the denied self-approval of entry %s", entry_id, exc_info=True
        )


# ---- workflow transitions ------------------------------------------------------------------------
def transition(
    db: Session,
    ctx: RequestContext,
    p: Principal,
    settings: Settings,
    entry_id: int,
    body: TransitionRequest,
) -> E:
    p.scope.ensure_visible()
    entry = repo.get_locked(db, p.scope, entry_id)
    if entry is None:
        raise NotFound("Entry not found")
    p.require(wf.action_permission(body.action))  # permission first: no state probing without it
    current = wf.Status(entry.status)
    t = wf.resolve(body.action, current)
    wf.check_reason(t, body.reason)
    _check_version(entry, body.version)
    try:
        wf.check_actor_rules(body.action, current, p.user_id, entry.submitted_by, entry.updated_by)
    except wf.SelfApprovalDenied as denied:
        _audit_denied_approval(db, ctx, p.user_id, entry_id, current, denied)
        raise

    old = _snap(entry)
    _set_reason(db, body.reason)  # before any change to `entry` (see _set_reason)
    if body.action is wf.Action.SUBMIT:
        problems = wf.submit_problems({f: getattr(entry, f) for f in wf.VALUE_FIELDS})
        if problems:
            raise Invalid("; ".join(problems))
        entry.submitted_by, entry.submitted_at = p.user_id, _now(db)
        entry.approved_by = entry.approved_at = None
    elif body.action is wf.Action.APPROVE:
        entry.approved_by, entry.approved_at = p.user_id, _now(db)
    elif body.action is wf.Action.RETURN:
        entry.submitted_by = entry.submitted_at = entry.approved_by = entry.approved_at = None
    elif body.action is wf.Action.CORRECT:
        if body.values is None:
            raise Invalid("values are required for a correction")
        new_values = _values(body.values, only_set=True)
        if not any(getattr(entry, k) != v for k, v in new_values.items()):
            raise Invalid("A correction must change at least one value")
        for k, v in new_values.items():
            setattr(entry, k, v)
        entry.approved_by = entry.approved_at = None  # needs re-approval
    # LOCK / UNLOCK change status only.
    entry.status = t.to.value
    entry.updated_by = p.user_id
    entry.version += 1
    with translate_db_errors():
        db.flush()
    db.refresh(entry)
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action=f"entry.{body.action.value.lower()}",
        entity_type="hourly_power_entry",
        entity_id=entry.id,
        old=old,
        new={**_snap(entry), "reason": body.reason},
    )
    db.commit()
    return entry


def _now(db: Session):  # type: ignore[no-untyped-def]
    return db.execute(text("SELECT now()")).scalar_one()
