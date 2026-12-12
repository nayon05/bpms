import json
import re
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings
from app.core.exceptions import Invalid, NotFound
from app.core.permissions import Perm, Principal, ScopeKind
from app.features.eligibility import service as eligibility
from app.features.eligibility.service import ReportEligibility
from app.features.feeders import repository as feeders_repo
from app.features.grids import repository as grids_repo
from app.features.pbs import repository as pbs_repo
from app.features.reports import export, logic, tou_logic
from app.features.reports import repository as repo
from app.features.reports.logic import PlaceFilter, PlaceQuery
from app.features.reports.schemas import (
    CompletenessRow,
    DailyRow,
    DataQualityRow,
    HourlyRow,
    LateRow,
    MissingRow,
    MonthlyRow,
    PeriodRow,
    ReportFilters,
    ReportMeta,
    ReportPage,
    TouMeta,
    TouReportPage,
    TouRow,
)
from app.features.schedules import repository as schedules_repo
from app.features.zones import repository as zones_repo
from app.shared import holiday_calendar as cal
from app.shared.pagination import PageParams, paginate
from app.shared.timezone import business_today
from app.shared.tou import DayType, TimeBand, TouCategory, TouScheduleVersion


def _meta(
    entity: str,
    grain: str,
    elig: ReportEligibility,
    d_from: date,
    d_to: date,
    place: PlaceQuery,
    **kw: Any,
) -> ReportMeta:
    return ReportMeta(
        entity=entity,
        grain=grain,
        statuses=list(elig.statuses),
        eligibility_policy_version=elig.policy_version,
        statuses_overridden=elig.overridden,
        date_from=d_from,
        date_to=d_to,
        filters=_filters(place),
        warnings=_warnings(logic.WARNINGS, place),
        **kw,
    )


def _eligibility(db: Session, status: list[str] | None) -> ReportEligibility:
    """D-02: no statuses requested -> the central policy in force now; otherwise the caller's (validated) choice, recorded."""
    return eligibility.for_report(db, logic.parse_statuses(status, ()))


def _resolve_place(db: Session, p: Principal, place: PlaceQuery) -> PlaceFilter:
    """REP-2: every client-supplied id is checked against the server-side scope; an id outside it is 404 (existence is not
    leaked). None chosen = every readable PBS (D-04). The filters only narrow: the repositories apply the scope as well."""
    pbs_ids = p.scope.pbs_filter(place.pbs_id)
    checks = (
        (
            "PBS",
            place.pbs_id,
            lambda i: pbs_repo.get_row(db, p.scope, i),
        ),  # also for ALL: unknown -> 404
        ("Zone", place.zone_id, lambda i: zones_repo.get(db, p.scope, i)),
        ("Grid", place.grid_id, lambda i: grids_repo.get_row(db, p.scope, i)),
        ("Feeder", place.feeder_id, lambda i: feeders_repo.get(db, p.scope, i)),
    )
    for label, wanted, lookup in checks:
        if wanted is not None and lookup(wanted) is None:
            raise NotFound(f"{label} not found")
    return PlaceFilter(
        pbs_ids=pbs_ids,
        zone_id=place.zone_id,
        grid_id=place.grid_id,
        feeder_id=place.feeder_id,
        hours=place.hours,
    )


def _filters(place: PlaceQuery) -> ReportFilters:
    return ReportFilters(**place.as_dict())


def _warnings(base: tuple[str, ...], place: PlaceQuery) -> list[str]:
    """The report's standing caveats, plus R-1b's when an hour filter narrows the averages, maxima and completeness."""
    return [*base, *((logic.HOUR_WINDOW_WARNING,) if place.hours is not None else ())]


def _bucket_fields(r: Any) -> dict[str, Any]:
    """The fields Monthly and Whole-period rows share (repository._bucket_cols plus the day count)."""
    q = logic.q3
    return dict(
        entity_id=r.entity_id,
        entity_code=r.entity_code,
        entity_name=r.entity_name,
        days_reporting=int(r.days),
        hours_reporting=int(r.hours),
        entries_count=int(r.entries),
        received_from_grid_avg_mw=q(r.received_avg),
        received_from_grid_max_mw=q(r.received_peak),
        local_generation_avg_mw=q(r.local_avg),
        local_generation_max_mw=q(r.local_peak),
        loadshed_avg_mw=q(r.loadshed_avg),
        loadshed_max_mw=q(r.loadshed_peak),
        loss_avg_mw=q(r.loss_avg),
        loss_max_mw=q(r.loss_peak),
        entered_demand_avg_mw=q(r.demand_avg),
        entered_demand_max_mw=q(r.demand_peak),
        official_demand_avg_mw=q(r.official_avg),
        peak_demand_mw=q(r.official_peak),
        peak_demand_date=r.peak_date,
        peak_demand_hour=r.peak_hour,
        demand_hours_complete=int(r.official_hours),
        demand_hours_incomplete=int(r.hours) - int(r.official_hours),
    )


def entity_report(
    db: Session,
    p: Principal,
    settings: Settings,
    *,
    entity: str,
    grain: str,
    d_from: date,
    d_to: date,
    status: list[str] | None,
    place: PlaceQuery,
    params: PageParams,
) -> ReportPage[Any]:
    p.scope.ensure_visible()
    grain = grain.upper()
    logic.validate_range(d_from, d_to, grain)
    elig = _eligibility(db, status)
    statuses = elig.statuses
    where = _resolve_place(db, p, place)
    q = (
        logic.q3
    )  # MW precision; a no-op on the 00:00/60 grid, rounds the means of sub-hour periods (GATE-2)
    if grain == "HOURLY":
        rows, total = paginate(
            db, repo.hourly_query(entity, p.scope, statuses, d_from, d_to, where), params
        )
        items: list[Any] = [
            HourlyRow(
                entity_id=r.entity_id,
                entity_code=r.entity_code,
                entity_name=r.entity_name,
                entry_date=r.entry_date,
                entry_hour=r.entry_hour,
                hour_start_at=r.hour_start_at,
                received_from_grid_mw=q(r.received),
                local_generation_mw=q(r.local),
                loadshed_mw=q(r.loadshed),
                loss_mw=q(r.loss),
                entered_demand_mw=q(r.demand),
                official_demand_mw=q(r.official),
                official_demand_incomplete_entries=int(r.incomplete),
                feeders_reporting=int(r.feeders),
                entries_count=int(r.entries),
                partial_feeder_hours=int(r.partial),
            )
            for r in rows
        ]
    elif grain in ("MONTHLY", "PERIOD"):
        query = repo.monthly_query if grain == "MONTHLY" else repo.period_query
        rows, total = paginate(db, query(entity, p.scope, statuses, d_from, d_to, where), params)
        items = [
            MonthlyRow(month=r.month, **_bucket_fields(r))
            if grain == "MONTHLY"
            else PeriodRow(**_bucket_fields(r))
            for r in rows
        ]
    else:
        rows, total = paginate(
            db, repo.daily_query(entity, p.scope, statuses, d_from, d_to, where), params
        )
        q = logic.q3
        items = [
            DailyRow(
                entity_id=r.entity_id,
                entity_code=r.entity_code,
                entity_name=r.entity_name,
                entry_date=r.entry_date,
                hours_reporting=r.hours,
                entries_count=int(r.entries),
                received_from_grid_avg_mw=q(r.received_avg),
                received_from_grid_peak_mw=q(r.received_peak),
                local_generation_avg_mw=q(r.local_avg),
                local_generation_peak_mw=q(r.local_peak),
                loadshed_avg_mw=q(r.loadshed_avg),
                loadshed_peak_mw=q(r.loadshed_peak),
                loss_avg_mw=q(r.loss_avg),
                loss_peak_mw=q(r.loss_peak),
                entered_demand_avg_mw=q(r.demand_avg),
                entered_demand_peak_mw=q(r.demand_peak),
                official_demand_avg_mw=q(r.official_avg),
                peak_demand_mw=q(r.official_peak),
                peak_demand_hour=r.peak_hour,
                demand_hours_complete=int(r.official_hours),
                demand_hours_incomplete=int(r.hours) - int(r.official_hours),
            )
            for r in rows
        ]
    pages: dict[str, type[ReportPage[Any]]] = {
        "HOURLY": ReportPage[HourlyRow],
        "MONTHLY": ReportPage[MonthlyRow],
        "PERIOD": ReportPage[PeriodRow],
    }
    page_cls = pages.get(grain, ReportPage[DailyRow])
    return page_cls(
        meta=_meta(entity, grain, elig, d_from, d_to, place),
        items=items,
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


def _completeness_range(
    settings: Settings, d_from: date, d_to: date
) -> tuple[tuple[date, date] | None, date | None, str | None]:
    logic.validate_range(d_from, d_to, "SUMMARY")
    capped = logic.cap_range(d_from, d_to, business_today(settings.business_timezone))
    if capped is None:
        return None, None, "Nothing to evaluate: the current day and the future are excluded."
    note = None
    if capped[1] != d_to:
        note = "The current day and the future are excluded because not all of today's periods are due yet."
    return capped, capped[1] if capped[1] != d_to else None, note


def completeness_report(
    db: Session,
    p: Principal,
    settings: Settings,
    *,
    group_by: str,
    d_from: date,
    d_to: date,
    status: list[str] | None,
    place: PlaceQuery,
) -> ReportPage[CompletenessRow]:
    p.scope.ensure_visible()
    elig = _eligibility(db, status)
    statuses = elig.statuses
    where = _resolve_place(db, p, place)  # D-04: none chosen = every readable PBS; outside -> 404
    capped, capped_to, note = _completeness_range(settings, d_from, d_to)
    items: list[CompletenessRow] = []
    if capped is not None:
        for r in repo.completeness(
            db, group_by, statuses, capped[0], capped[1], where.pbs_ids, where
        ):
            items.append(
                CompletenessRow(
                    entity_id=r.entity_id,
                    entity_code=r.entity_code,
                    entity_name=r.entity_name,
                    expected_periods=int(r.expected_periods),
                    present_periods=int(r.present_periods),
                    any_status_periods=int(r.any_status_periods),
                    completeness_pct=logic.completeness_pct(
                        int(r.present_periods), int(r.expected_periods)
                    ),
                )
            )
    meta = _meta(
        group_by,
        "SUMMARY",
        elig,
        d_from,
        d_to,
        place,
        range_capped_to=capped_to,
        note=note,
    )
    return ReportPage(meta=meta, items=items, total=len(items), limit=len(items) or 1, offset=0)


def late_report(
    db: Session,
    p: Principal,
    *,
    d_from: date,
    d_to: date,
    status: list[str] | None,
    place: PlaceQuery,
    params: PageParams,
) -> ReportPage[LateRow]:
    """REP-2 R-7: late writes per PBS and operational date. It shows operators' free-text late reasons, which are entry data,
    so it needs entries:read on top of reports:read (REP-2-Q2); a REB report viewer (no entries:read) gets 403. Scope and
    filters are those of every report. With no statuses chosen every status counts (lateness is about recording)."""
    p.require(Perm.ENTRIES_READ)
    p.scope.ensure_visible()
    logic.validate_range(d_from, d_to, "SUMMARY")
    elig = _eligibility(db, status)
    if not status:
        elig = replace(elig, statuses=logic.STATUS_VALUES)
    where = _resolve_place(db, p, place)
    rows, total = repo.late_entries(
        db, elig.statuses, d_from, d_to, where.pbs_ids, where, params.limit, params.offset
    )
    items = [
        LateRow(
            entry_date=r.entry_date,
            pbs_id=r.pbs_id,
            pbs_code=r.pbs_code,
            pbs_name=r.pbs_name,
            entries=int(r.entries),
            entries_not_judged=int(r.not_judged),
            late_first_recordings=int(r.late_first),
            late_pct=logic.late_pct(int(r.late_first), int(r.entries) - int(r.not_judged)),
            late_edits=int(r.late_edits),
            latest_late_at=r.latest_late_at,
            late_reasons=list(r.late_reasons or []),
        )
        for r in rows
    ]
    meta = ReportMeta(
        entity="pbs",
        grain="LATE",
        statuses=list(elig.statuses),
        eligibility_policy_version=elig.policy_version,
        statuses_overridden=False,  # every status by design, or the caller's explicit choice; never the policy's
        date_from=d_from,
        date_to=d_to,
        aggregation="COUNT_OF_WRITES",
        filters=_filters(place),
        warnings=[
            *logic.LATE_WARNINGS,
            *((logic.HOUR_WINDOW_WARNING,) if place.hours is not None else ()),
        ],
    )
    return ReportPage(meta=meta, items=items, total=total, limit=params.limit, offset=params.offset)


def missing_report(
    db: Session,
    p: Principal,
    settings: Settings,
    *,
    d_from: date,
    d_to: date,
    status: list[str] | None,
    place: PlaceQuery,
    params: PageParams,
) -> ReportPage[MissingRow]:
    p.scope.ensure_visible()
    elig = _eligibility(db, status)
    statuses = elig.statuses
    where = _resolve_place(db, p, place)  # D-04: none chosen = every readable PBS; outside -> 404
    capped, capped_to, note = _completeness_range(settings, d_from, d_to)
    items: list[MissingRow] = []
    total = 0
    if capped is not None:
        rows, total = repo.missing(
            db, statuses, capped[0], capped[1], where.pbs_ids, where, params.limit, params.offset
        )
        for r in rows:
            have = set(r.present_periods or [])
            window = logic.periods_in_window(
                int(r.expected_day), int(r.day_start_minute), int(r.period_minutes), where.hours
            )
            miss = [n for n in window if n not in have]
            items.append(
                MissingRow(
                    entry_date=r.entry_date,
                    pbs_id=r.pbs_id,
                    pbs_code=r.pbs_code,
                    grid_id=r.grid_id,
                    grid_code=r.grid_code,
                    feeder_id=r.feeder_id,
                    feeder_code=r.feeder_code,
                    period_minutes=int(r.period_minutes),
                    periods_expected=int(r.expected),
                    periods_present=int(r.present),
                    periods_missing=len(miss),
                    missing_periods=miss,
                    missing_periods_compact=logic.period_ranges(
                        miss, int(r.day_start_minute), int(r.period_minutes)
                    ),
                    periods_in_other_statuses=max(int(r.any_present) - int(r.present), 0),
                )
            )
    meta = _meta(
        "feeder",
        "MISSING",
        elig,
        d_from,
        d_to,
        place,
        range_capped_to=capped_to,
        note=note,
    )
    return ReportPage(meta=meta, items=items, total=total, limit=params.limit, offset=params.offset)


def data_quality_report(
    db: Session,
    p: Principal,
    settings: Settings,
    *,
    d_from: date,
    d_to: date,
    status: list[str] | None,
    place: PlaceQuery,
) -> ReportPage[DataQualityRow]:
    p.scope.ensure_visible()
    elig = _eligibility(db, status)
    statuses = elig.statuses
    where = _resolve_place(db, p, place)  # D-04: none chosen = every readable PBS; outside -> 404
    capped, capped_to, note = _completeness_range(settings, d_from, d_to)
    comp = (
        {
            r.entity_id: r
            for r in repo.completeness(
                db, "pbs", statuses, capped[0], capped[1], where.pbs_ids, where
            )
        }
        if capped
        else {}
    )
    stats = {
        r.pbs_id: r for r in repo.entry_stats(db, statuses, d_from, d_to, where.pbs_ids, where)
    }
    items: list[DataQualityRow] = []
    for pid, c in comp.items():
        s = stats.get(pid)
        items.append(
            DataQualityRow(
                entity_id=pid,
                entity_code=c.entity_code,
                entity_name=c.entity_name,
                expected_periods=int(c.expected_periods),
                present_periods=int(c.present_periods),
                completeness_pct=logic.completeness_pct(
                    int(c.present_periods), int(c.expected_periods)
                ),
                total_entries=int(s.total_entries) if s else 0,
                eligible_entries=int(s.eligible_entries) if s else 0,
                status_counts={
                    k: int(getattr(s, f"s_{k.lower()}")) if s else 0
                    for k in ("DRAFT", "SUBMITTED", "APPROVED", "CORRECTED", "LOCKED")
                },
                eligible_null_counts={
                    k: int(getattr(s, f"null_{k}")) if s else 0
                    for k in ("received", "local", "loadshed", "demand", "loss")
                },
                revised_entries=int(s.revised_entries) if s else 0,
            )
        )
    note = (
        (note + " " if note else "")
        + "Entry counts and null counts cover the whole requested range; completeness covers the evaluated range."
    )
    meta = _meta(
        "pbs",
        "DATA_QUALITY",
        elig,
        d_from,
        d_to,
        place,
        range_capped_to=capped_to,
        note=note,
    )
    return ReportPage(meta=meta, items=items, total=len(items), limit=len(items) or 1, offset=0)


# ---- exports (G1, REP-2 R-4) --------------------------------------------------------------------------------------------------------
# REP-2-Q4: row limits per format (the files are built from rows held in memory; CSV is streamed as it is written).
MAX_EXPORT_ROWS = 20_000  # Excel
MAX_CSV_ROWS = 200_000
MAX_PDF_ROWS = 5_000
EXPORT_KINDS = ("entity", "tou", "completeness", "missing", "quality", "late")
_FORMAT_LABEL = {"xlsx": "Excel", "pdf": "PDF", "csv": "CSV"}


def row_limit(fmt: str) -> int:
    """Read at call time, so a test (or a later setting) can change a limit."""
    return {"csv": MAX_CSV_ROWS, "xlsx": MAX_EXPORT_ROWS, "pdf": MAX_PDF_ROWS}[fmt]


@dataclass(frozen=True)
class ExportFile:
    table: export.ExportTable
    rows: int
    filename: str
    grain: str  # what the audit records as the report's detail


def _code(text: str | None, fallback: int) -> str:
    """A code safe in a filename: letters, digits and '-' only (a code is free text an administrator typed)."""
    safe = re.sub(r"[^A-Za-z0-9-]", "", text or "")[:40]
    return safe or str(fallback)


def _place_codes(db: Session, p: Principal, place: PlaceQuery) -> list[tuple[str, str, str]]:
    """(label, code, filename slug) of every place filter; each id has already passed the scope check."""
    out: list[tuple[str, str, str]] = []
    if place.zone_id is not None:
        z = zones_repo.get(db, p.scope, place.zone_id)
        out.append(("Zone", z.code if z else str(place.zone_id), "zone"))
    if place.pbs_id is not None:
        row = pbs_repo.get_row(db, p.scope, place.pbs_id)
        out.append(("PBS", row[0].code if row else str(place.pbs_id), "pbs"))
    if place.grid_id is not None:
        row = grids_repo.get_row(db, p.scope, place.grid_id)
        out.append(("Grid", row[0].code if row else str(place.grid_id), "grid"))
    if place.feeder_id is not None:
        f = feeders_repo.get(db, p.scope, place.feeder_id)
        out.append(("Feeder", f.code if f else str(place.feeder_id), "feeder"))
    return out


def _scope_text(db: Session, p: Principal) -> str:
    if p.scope.kind is ScopeKind.ALL:
        return "all PBS"
    codes = [row[0].code for row in db.execute(pbs_repo.scoped(p.scope)).all()]
    if p.scope.kind is ScopeKind.PBS:
        return f"PBS {', '.join(codes)} only (Grid and Zone figures include only its feeders)"
    return f"the PBS granted to you: {', '.join(codes) or 'none'}"


def export_report(
    db: Session,
    p: Principal,
    settings: Settings,
    *,
    kind: str,
    fmt: str,
    d_from: date,
    d_to: date,
    status: list[str] | None,
    place: PlaceQuery,
    entity: str = "pbs",
    grain: str = "DAILY",
    tou_grain: str = "SUMMARY",
    group_by: str = "pbs",
    holiday_revision: int | None = None,
    generated_at: datetime,
) -> ExportFile:
    """G1 / REP-2 R-4: the WHOLE report of any kind as a file. Each kind calls the same service function as the screen with one
    big page, so a file can never show a row the screen would not (same scope, validation and filters). Above the format's row
    limit the export is refused with a request to narrow the filters (REP-2-Q4)."""
    limit = row_limit(fmt)
    page = PageParams(limit=limit + 1, offset=0)
    report: Any
    if kind == "entity":
        report = entity_report(
            db,
            p,
            settings,
            entity=entity,
            grain=grain,
            d_from=d_from,
            d_to=d_to,
            status=status,
            place=place,
            params=page,
        )
        slug, detail = f"{entity}-{grain.lower()}", grain
    elif kind == "tou":
        report = tou_report(
            db,
            p,
            entity=entity,
            grain=tou_grain,
            d_from=d_from,
            d_to=d_to,
            status=status,
            place=place,
            holiday_revision=holiday_revision,
            params=page,
        )
        slug, detail = f"{entity}-tou-{tou_grain.lower()}", tou_grain
    elif kind == "completeness":
        report = completeness_report(
            db, p, settings, group_by=group_by, d_from=d_from, d_to=d_to, status=status, place=place
        )
        slug, detail = f"completeness-{group_by}", group_by.upper()
    elif kind == "missing":
        report = missing_report(
            db, p, settings, d_from=d_from, d_to=d_to, status=status, place=place, params=page
        )
        slug, detail = "missing-data", "MISSING"
    elif kind == "late":  # late_report itself requires entries:read (REP-2-Q2)
        report = late_report(
            db, p, d_from=d_from, d_to=d_to, status=status, place=place, params=page
        )
        slug, detail = "late-entries", "LATE"
    else:
        report = data_quality_report(
            db, p, settings, d_from=d_from, d_to=d_to, status=status, place=place
        )
        slug, detail = "data-quality", "DATA_QUALITY"
    total = max(report.total, len(report.items))
    if total > limit:
        alternative = " or use Excel or CSV" if fmt == "pdf" else ""
        raise Invalid(
            f"This export would have {total} rows; the {_FORMAT_LABEL[fmt]} limit is {limit}. "
            f"Narrow the date range or the filters{alternative}."
        )
    codes = _place_codes(db, p, place)
    window = export.window_line(report.meta)
    parts = [f"{label} {code}" for label, code, _ in codes]
    if window:
        parts.append(window.removeprefix("Hours: ").split(" (")[0])
    context = export.ExportContext(
        filters=", ".join(parts) if parts else "none: everything you may read",
        scope=_scope_text(db, p),
    )
    if kind == "entity":
        table = export.entity_table(report, generated_at, context)
    elif kind == "tou":
        table = export.tou_table(report, generated_at, context)
    else:
        table = export.coverage_table(kind, report, generated_at, context)
    name_parts = [slug, *(f"{s}-{_code(c, 0)}" for _, c, s in codes)]
    if place.hours is not None:
        name_parts.append(
            f"h{place.hour_from if place.hour_from is not None else place.hour_to}-{place.hour_to if place.hour_to is not None else place.hour_from}"
        )
    filename = f"bpms-{'-'.join(name_parts)}-{d_from.isoformat()}-{d_to.isoformat()}.{fmt}"
    return ExportFile(table=table, rows=len(report.items), filename=filename, grain=detail)


# ---- TOU report (Task 8) -------------------------------------------------------------------------------------------------------------
def _hour_table_json(db: Session, d_from: date, d_to: date) -> str:
    """The (version, holiday, hour) -> bucket table of every TOU version assigned in the range, built with the engine."""
    versions = []
    for vid in repo.tou_versions_overlapping(db, d_from, d_to):
        bands = tuple(
            TimeBand(
                DayType(b.day_type), TouCategory(b.category), b.start_minute, b.duration_minutes
            )
            for b in schedules_repo.tou_bands(db, vid)
        )
        versions.append(
            TouScheduleVersion(version_id=vid, bands=bands)
        )  # an assigned version is ACTIVE/RETIRED: valid
    return json.dumps(
        [
            {
                "version_id": c.version_id,
                "is_holiday": c.is_holiday,
                "hour": c.hour,
                "bucket": c.bucket,
                "holiday_fallback": c.holiday_fallback,
            }
            for c in tou_logic.hour_table(versions)
        ]
    )


def _holidays(
    db: Session, revision: int | None, d_from: date, d_to: date
) -> tuple[list[date], int, bool]:
    """The national calendar at `revision` (default: current), limited to the range. Unknown revision -> 404."""
    events = schedules_repo.holiday_events(db)
    current = cal.latest_revision(events)
    wanted = current if revision is None else revision
    try:
        dates = cal.holiday_dates_as_of(events, wanted) if wanted > 0 else frozenset()
    except cal.UnknownRevisionError as exc:
        raise NotFound("Holiday calendar revision not found") from exc
    if wanted > current or wanted < 0:
        raise NotFound("Holiday calendar revision not found")
    return sorted(d for d in dates if d_from <= d <= d_to), wanted, wanted == current


def tou_report(
    db: Session,
    p: Principal,
    *,
    entity: str,
    grain: str,
    d_from: date,
    d_to: date,
    status: list[str] | None,
    place: PlaceQuery,
    holiday_revision: int | None,
    params: PageParams,
) -> TouReportPage:
    p.scope.ensure_visible()
    grain = grain.upper()
    tou_logic.validate(grain, d_from, d_to)
    elig = _eligibility(db, status)
    where = _resolve_place(db, p, place)
    pbs_ids = repo.scoped_pbs_ids(p.scope, where.pbs_ids)
    holidays, revision, is_current = _holidays(db, holiday_revision, d_from, d_to)
    rows, total, versions = repo.tou_report(
        db,
        entity,
        grain,
        elig.statuses,
        d_from,
        d_to,
        pbs_ids,
        where,
        _hour_table_json(db, d_from, d_to),
        holidays,
        params.limit,
        params.offset,
    )
    q = logic.q3
    items = [
        TouRow(
            entity_id=r.entity_id,
            entity_code=r.entity_code,
            entity_name=r.entity_name,
            period_date=r.period_date,
            hour_of_day=r.hour_of_day,
            day_type=r.day_type,
            bucket=r.bucket,
            hours_count=int(r.hours),
            entries_count=int(r.entries),
            holiday_fallback_hours=int(r.fallback_hours),
            received_from_grid_avg_mw=q(r.received_avg),
            received_from_grid_max_mw=q(r.received_max),
            local_generation_avg_mw=q(r.local_avg),
            local_generation_max_mw=q(r.local_max),
            loadshed_avg_mw=q(r.loadshed_avg),
            loadshed_max_mw=q(r.loadshed_max),
            loss_avg_mw=q(r.loss_avg),
            loss_max_mw=q(r.loss_max),
            entered_demand_avg_mw=q(r.demand_avg),
            entered_demand_max_mw=q(r.demand_max),
            official_demand_avg_mw=q(r.official_avg),
            peak_demand_mw=q(r.official_peak),
            peak_demand_date=r.peak_date,
            peak_demand_hour=r.peak_hour,
            demand_hours_complete=int(r.official_hours),
            demand_hours_incomplete=int(r.hours) - int(r.official_hours),
        )
        for r in rows
    ]
    meta = TouMeta(
        entity=entity,
        grain=grain,
        statuses=list(elig.statuses),
        eligibility_policy_version=elig.policy_version,
        statuses_overridden=elig.overridden,
        date_from=d_from,
        date_to=d_to,
        holiday_calendar_revision=revision,
        holiday_calendar_is_current=is_current,
        tou_schedule_version_ids=versions,
        buckets=list(tou_logic.BUCKETS),
        filters=_filters(place),
        warnings=_warnings(tou_logic.WARNINGS, place),
    )
    return TouReportPage(
        meta=meta, items=items, total=total, limit=params.limit, offset=params.offset
    )
