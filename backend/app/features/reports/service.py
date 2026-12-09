from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings
from app.core.exceptions import Invalid, NotFound
from app.core.permissions import Principal
from app.features.eligibility import service as eligibility
from app.features.eligibility.service import ReportEligibility
from app.features.grids import repository as grids_repo
from app.features.reports import logic
from app.features.reports import repository as repo
from app.features.reports.schemas import (CompletenessRow, DailyRow, DataQualityRow, HourlyRow, MissingRow,
                                          ReportMeta, ReportPage)
from app.features.zones import repository as zones_repo
from app.shared.pagination import PageParams, paginate
from app.shared.timezone import business_today


def _meta(entity: str, grain: str, elig: ReportEligibility, d_from: date, d_to: date, **kw: Any) -> ReportMeta:
    return ReportMeta(entity=entity, grain=grain, statuses=list(elig.statuses), eligibility_policy_version=elig.policy_version,
                      statuses_overridden=elig.overridden, date_from=d_from, date_to=d_to, warnings=list(logic.WARNINGS), **kw)


def _eligibility(db: Session, status: list[str] | None) -> ReportEligibility:
    """D-02: no statuses requested -> the central policy in force now; otherwise the caller's (validated) choice, recorded."""
    return eligibility.for_report(db, logic.parse_statuses(status, ()))


def _resolve_entity_id(db: Session, p: Principal, entity: str, entity_id: int | None) -> int | None:
    """Client-supplied ids are checked against the server-side scope; out-of-scope ids are 404."""
    if entity == "pbs":   # none chosen: every readable PBS (the repository applies the scope set, D-04)
        return None if entity_id is None else p.scope.restrict_pbs_id(entity_id)
    if entity_id is None:
        return None
    visible = (grids_repo.get_row(db, p.scope, entity_id) if entity == "grid"
               else zones_repo.get(db, p.scope, entity_id))
    if visible is None:
        raise NotFound(f"{entity.capitalize()} not found")
    return entity_id


def entity_report(db: Session, p: Principal, settings: Settings, *, entity: str, grain: str, d_from: date,
                  d_to: date, status: list[str] | None, entity_id: int | None, params: PageParams) -> ReportPage[Any]:
    p.scope.ensure_visible()
    grain = grain.upper()
    logic.validate_range(d_from, d_to, grain)
    elig = _eligibility(db, status)
    statuses = elig.statuses
    eid = _resolve_entity_id(db, p, entity, entity_id)
    if grain == "HOURLY":
        rows, total = paginate(db, repo.hourly_query(entity, p.scope, statuses, d_from, d_to, eid), params)
        items: list[Any] = [HourlyRow(
            entity_id=r.entity_id, entity_code=r.entity_code, entity_name=r.entity_name, entry_date=r.entry_date,
            entry_hour=r.entry_hour, received_from_grid_mw=r.received, local_generation_mw=r.local,
            loadshed_mw=r.loadshed, loss_mw=r.loss, entered_demand_mw=r.demand, feeders_reporting=r.feeders,
            entries_count=r.entries) for r in rows]
    else:
        rows, total = paginate(db, repo.daily_query(entity, p.scope, statuses, d_from, d_to, eid), params)
        q = logic.q3
        items = [DailyRow(
            entity_id=r.entity_id, entity_code=r.entity_code, entity_name=r.entity_name, entry_date=r.entry_date,
            hours_reporting=r.hours, entries_count=int(r.entries),
            received_from_grid_avg_mw=q(r.received_avg), received_from_grid_peak_mw=r.received_peak,
            local_generation_avg_mw=q(r.local_avg), local_generation_peak_mw=r.local_peak,
            loadshed_avg_mw=q(r.loadshed_avg), loadshed_peak_mw=r.loadshed_peak,
            loss_avg_mw=q(r.loss_avg), loss_peak_mw=r.loss_peak,
            entered_demand_avg_mw=q(r.demand_avg), entered_demand_peak_mw=r.demand_peak) for r in rows]
    page_cls = ReportPage[HourlyRow] if grain == "HOURLY" else ReportPage[DailyRow]  # concrete type for validation
    return page_cls(meta=_meta(entity, grain, elig, d_from, d_to), items=items, total=total,
                    limit=params.limit, offset=params.offset)


def _completeness_range(settings: Settings, d_from: date, d_to: date) -> tuple[tuple[date, date] | None, date | None, str | None]:
    logic.validate_range(d_from, d_to, "SUMMARY")
    capped = logic.cap_range(d_from, d_to, business_today(settings.business_timezone))
    if capped is None:
        return None, None, "Nothing to evaluate: the current day and the future are excluded."
    note = None
    if capped[1] != d_to:
        note = ("The current day and the future are excluded because which hours are due today depends on the "
                "undecided hour convention.")
    return capped, capped[1] if capped[1] != d_to else None, note


def completeness_report(db: Session, p: Principal, settings: Settings, *, group_by: str, d_from: date, d_to: date,
                        status: list[str] | None, pbs_id: int | None) -> ReportPage[CompletenessRow]:
    p.scope.ensure_visible()
    elig = _eligibility(db, status)
    statuses = elig.statuses
    eff_pbs = p.scope.pbs_filter(pbs_id)   # D-04: none chosen = every readable PBS; another PBS -> 404
    capped, capped_to, note = _completeness_range(settings, d_from, d_to)
    items: list[CompletenessRow] = []
    if capped is not None:
        for r in repo.completeness(db, group_by, statuses, capped[0], capped[1], eff_pbs):
            items.append(CompletenessRow(
                entity_id=r.entity_id, entity_code=r.entity_code, entity_name=r.entity_name,
                expected_hours=int(r.expected_hours), present_hours=int(r.present_hours),
                any_status_hours=int(r.any_status_hours),
                completeness_pct=logic.completeness_pct(int(r.present_hours), int(r.expected_hours))))
    meta = _meta(group_by, "SUMMARY", elig, d_from, d_to, range_capped_to=capped_to, note=note)
    return ReportPage(meta=meta, items=items, total=len(items), limit=len(items) or 1, offset=0)


def missing_report(db: Session, p: Principal, settings: Settings, *, d_from: date, d_to: date,
                   status: list[str] | None, pbs_id: int | None, feeder_id: int | None,
                   params: PageParams) -> ReportPage[MissingRow]:
    p.scope.ensure_visible()
    elig = _eligibility(db, status)
    statuses = elig.statuses
    eff_pbs = p.scope.pbs_filter(pbs_id)   # D-04: none chosen = every readable PBS; another PBS -> 404
    capped, capped_to, note = _completeness_range(settings, d_from, d_to)
    items: list[MissingRow] = []
    total = 0
    if capped is not None:
        rows, total = repo.missing(db, statuses, capped[0], capped[1], eff_pbs, feeder_id, params.limit, params.offset)
        for r in rows:
            miss = logic.missing_hours(r.present_hours)
            items.append(MissingRow(
                entry_date=r.entry_date, pbs_id=r.pbs_id, pbs_code=r.pbs_code, grid_id=r.grid_id,
                grid_code=r.grid_code, feeder_id=r.feeder_id, feeder_code=r.feeder_code,
                hours_present=int(r.present), hours_missing=len(miss), missing_hours=miss,
                missing_hours_compact=logic.compress_hours(miss),
                hours_in_other_statuses=max(int(r.any_present) - int(r.present), 0)))
    meta = _meta("feeder", "MISSING", elig, d_from, d_to, range_capped_to=capped_to, note=note)
    return ReportPage(meta=meta, items=items, total=total, limit=params.limit, offset=params.offset)


def data_quality_report(db: Session, p: Principal, settings: Settings, *, d_from: date, d_to: date,
                        status: list[str] | None, pbs_id: int | None) -> ReportPage[DataQualityRow]:
    p.scope.ensure_visible()
    elig = _eligibility(db, status)
    statuses = elig.statuses
    eff_pbs = p.scope.pbs_filter(pbs_id)   # D-04: none chosen = every readable PBS; another PBS -> 404
    capped, capped_to, note = _completeness_range(settings, d_from, d_to)
    comp = ({r.entity_id: r for r in repo.completeness(db, "pbs", statuses, capped[0], capped[1], eff_pbs)}
            if capped else {})
    stats = {r.pbs_id: r for r in repo.entry_stats(db, statuses, d_from, d_to, eff_pbs)}
    items: list[DataQualityRow] = []
    for pid, c in comp.items():
        s = stats.get(pid)
        items.append(DataQualityRow(
            entity_id=pid, entity_code=c.entity_code, entity_name=c.entity_name,
            expected_hours=int(c.expected_hours), present_hours=int(c.present_hours),
            completeness_pct=logic.completeness_pct(int(c.present_hours), int(c.expected_hours)),
            total_entries=int(s.total_entries) if s else 0, eligible_entries=int(s.eligible_entries) if s else 0,
            status_counts={k: int(getattr(s, f"s_{k.lower()}")) if s else 0
                           for k in ("DRAFT", "SUBMITTED", "APPROVED", "CORRECTED", "LOCKED")},
            eligible_null_counts={k: int(getattr(s, f"null_{k}")) if s else 0
                                  for k in ("received", "local", "loadshed", "demand", "loss")},
            revised_entries=int(s.revised_entries) if s else 0))
    note = (note + " " if note else "") + "Entry counts and null counts cover the whole requested range; completeness covers the evaluated range."
    meta = _meta("pbs", "DATA_QUALITY", elig, d_from, d_to, range_capped_to=capped_to, note=note)
    return ReportPage(meta=meta, items=items, total=len(items), limit=len(items) or 1, offset=0)


MAX_EXPORT_ROWS = 20_000


def export_entity_report(db: Session, p: Principal, settings: Settings, *, entity: str, grain: str, d_from: date,
                         d_to: date, status: list[str] | None, entity_id: int | None) -> ReportPage[Any]:
    """G1: the whole entity report (same rows, scope and rules as the paged endpoint) for a file export.

    Reuses entity_report with one big page rather than a second query path, so an export can never show data the screen
    would not. More than MAX_EXPORT_ROWS rows is refused with a request to narrow the filters (the files are built in memory).
    """
    report = entity_report(db, p, settings, entity=entity, grain=grain, d_from=d_from, d_to=d_to, status=status,
                           entity_id=entity_id, params=PageParams(limit=MAX_EXPORT_ROWS + 1, offset=0))
    if report.total > MAX_EXPORT_ROWS:
        raise Invalid(f"This export would have {report.total} rows; the limit is {MAX_EXPORT_ROWS}. "
                      "Narrow the date range or filter to one entity.")
    return report
