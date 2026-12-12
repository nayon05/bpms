from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse

from app.config import Settings, get_settings
from app.core.context import RequestContext
from app.core.permissions import Perm, Principal
from app.dependencies import Db, get_request_context, require_permission
from app.features.audit import service as audit
from app.features.reports import export, service
from app.features.reports.logic import PlaceQuery
from app.features.reports.schemas import (
    CompletenessRow,
    DailyRow,
    DataQualityRow,
    HourlyRow,
    LateRow,
    MissingRow,
    MonthlyRow,
    PeriodRow,
    ReportPage,
    TouReportPage,
)
from app.shared.pagination import Pagination

router = APIRouter(prefix="/reports", tags=["reports"])
Reader = Annotated[Principal, Depends(require_permission(Perm.REPORTS_READ))]
Cfg = Annotated[Settings, Depends(get_settings)]
DateFrom = Annotated[date, Query()]
DateTo = Annotated[date, Query()]
Status = Annotated[
    list[str] | None,
    Query(
        description="Repeat to include several; default is the central eligibility policy in force (D-02)"
    ),
]
Grain = Annotated[
    Literal["HOURLY", "DAILY", "MONTHLY", "PERIOD"],
    Query(description="PERIOD = one row per entity for the whole range (REP-2)"),
]
EntityPage = (
    ReportPage[HourlyRow] | ReportPage[DailyRow] | ReportPage[MonthlyRow] | ReportPage[PeriodRow]
)


# REP-2 place filters, shared by every report. They narrow the caller's scope; an id outside it is 404. They stay plain
# parameters of each route (not a dependency) so the route security audit sees every client-supplied id.
ZoneId = Annotated[int | None, Query(description="Only PBS of this Zone")]
PbsId = Annotated[int | None, Query(description="Only this PBS")]
GridId = Annotated[int | None, Query(description="Only feeders on this Grid")]
FeederId = Annotated[int | None, Query(description="Only this feeder")]
HourFrom = Annotated[
    int | None,
    Query(ge=0, le=23, description="Asia/Dhaka clock hour of the period start (alone = that hour)"),
]
HourTo = Annotated[
    int | None,
    Query(ge=0, le=23, description="Last hour included; before hour_from wraps past midnight"),
]


@router.get("/pbs", response_model=EntityPage)
def pbs_report(
    db: Db,
    p: Reader,
    cfg: Cfg,
    params: Pagination,
    date_from: DateFrom,
    date_to: DateTo,
    grain: Grain = "DAILY",
    status: Status = None,
    zone_id: ZoneId = None,
    pbs_id: PbsId = None,
    grid_id: GridId = None,
    feeder_id: FeederId = None,
    hour_from: HourFrom = None,
    hour_to: HourTo = None,
) -> Any:
    return service.entity_report(
        db,
        p,
        cfg,
        entity="pbs",
        grain=grain,
        d_from=date_from,
        d_to=date_to,
        status=status,
        place=PlaceQuery(
            zone_id=zone_id,
            pbs_id=pbs_id,
            grid_id=grid_id,
            feeder_id=feeder_id,
            hour_from=hour_from,
            hour_to=hour_to,
        ),
        params=params,
    )


@router.get("/grids", response_model=EntityPage)
def grid_report(
    db: Db,
    p: Reader,
    cfg: Cfg,
    params: Pagination,
    date_from: DateFrom,
    date_to: DateTo,
    grain: Grain = "DAILY",
    status: Status = None,
    zone_id: ZoneId = None,
    pbs_id: PbsId = None,
    grid_id: GridId = None,
    feeder_id: FeederId = None,
    hour_from: HourFrom = None,
    hour_to: HourTo = None,
) -> Any:
    return service.entity_report(
        db,
        p,
        cfg,
        entity="grid",
        grain=grain,
        d_from=date_from,
        d_to=date_to,
        status=status,
        place=PlaceQuery(
            zone_id=zone_id,
            pbs_id=pbs_id,
            grid_id=grid_id,
            feeder_id=feeder_id,
            hour_from=hour_from,
            hour_to=hour_to,
        ),
        params=params,
    )


@router.get("/zones", response_model=EntityPage)
def zone_report(
    db: Db,
    p: Reader,
    cfg: Cfg,
    params: Pagination,
    date_from: DateFrom,
    date_to: DateTo,
    grain: Grain = "DAILY",
    status: Status = None,
    zone_id: ZoneId = None,
    pbs_id: PbsId = None,
    grid_id: GridId = None,
    feeder_id: FeederId = None,
    hour_from: HourFrom = None,
    hour_to: HourTo = None,
) -> Any:
    return service.entity_report(
        db,
        p,
        cfg,
        entity="zone",
        grain=grain,
        d_from=date_from,
        d_to=date_to,
        status=status,
        place=PlaceQuery(
            zone_id=zone_id,
            pbs_id=pbs_id,
            grid_id=grid_id,
            feeder_id=feeder_id,
            hour_from=hour_from,
            hour_to=hour_to,
        ),
        params=params,
    )


@router.get("/feeders", response_model=EntityPage)
def feeder_report(
    db: Db,
    p: Reader,
    cfg: Cfg,
    params: Pagination,
    date_from: DateFrom,
    date_to: DateTo,
    grain: Grain = "DAILY",
    status: Status = None,
    zone_id: ZoneId = None,
    pbs_id: PbsId = None,
    grid_id: GridId = None,
    feeder_id: FeederId = None,
    hour_from: HourFrom = None,
    hour_to: HourTo = None,
) -> Any:
    return service.entity_report(
        db,
        p,
        cfg,
        entity="feeder",
        grain=grain,
        d_from=date_from,
        d_to=date_to,
        status=status,
        place=PlaceQuery(
            zone_id=zone_id,
            pbs_id=pbs_id,
            grid_id=grid_id,
            feeder_id=feeder_id,
            hour_from=hour_from,
            hour_to=hour_to,
        ),
        params=params,
    )


@router.get("/tou", response_model=TouReportPage)
def tou_report(
    db: Db,
    p: Reader,
    params: Pagination,
    date_from: DateFrom,
    date_to: DateTo,
    entity: Annotated[Literal["pbs", "grid", "zone", "feeder"], Query()] = "pbs",
    grain: Annotated[Literal["SUMMARY", "DAILY", "MONTHLY", "HOUR_OF_DAY"], Query()] = "SUMMARY",
    status: Status = None,
    entity_id: int | None = None,
    holiday_revision: Annotated[
        int | None, Query(ge=0, description="Holiday calendar revision; default: current")
    ] = None,
    zone_id: ZoneId = None,
    pbs_id: PbsId = None,
    grid_id: GridId = None,
    feeder_id: FeederId = None,
    hour_from: HourFrom = None,
    hour_to: HourTo = None,
) -> TouReportPage:
    """Time-of-use breakdown: each entry is classified by its own PBS's TOU schedule on that date and the national holiday
    calendar (pinned revision, echoed in meta). MW averages and maxima only (no energy); MIXED/UNCLASSIFIED are never allocated."""
    return service.tou_report(
        db,
        p,
        entity=entity,
        grain=grain,
        d_from=date_from,
        d_to=date_to,
        status=status,
        place=PlaceQuery(
            zone_id=zone_id,
            pbs_id=pbs_id,
            grid_id=grid_id,
            feeder_id=feeder_id,
            hour_from=hour_from,
            hour_to=hour_to,
        ).with_entity_id(entity, entity_id),
        holiday_revision=holiday_revision,
        params=params,
    )


@router.get("/completeness", response_model=ReportPage[CompletenessRow])
def completeness(
    db: Db,
    p: Reader,
    cfg: Cfg,
    date_from: DateFrom,
    date_to: DateTo,
    group_by: Annotated[Literal["pbs", "grid", "zone"], Query()] = "pbs",
    status: Status = None,
    zone_id: ZoneId = None,
    pbs_id: PbsId = None,
    grid_id: GridId = None,
    feeder_id: FeederId = None,
    hour_from: HourFrom = None,
    hour_to: HourTo = None,
) -> ReportPage[CompletenessRow]:
    return service.completeness_report(
        db,
        p,
        cfg,
        group_by=group_by,
        d_from=date_from,
        d_to=date_to,
        status=status,
        place=PlaceQuery(
            zone_id=zone_id,
            pbs_id=pbs_id,
            grid_id=grid_id,
            feeder_id=feeder_id,
            hour_from=hour_from,
            hour_to=hour_to,
        ),
    )


@router.get("/missing-data", response_model=ReportPage[MissingRow])
def missing_data(
    db: Db,
    p: Reader,
    cfg: Cfg,
    params: Pagination,
    date_from: DateFrom,
    date_to: DateTo,
    status: Status = None,
    zone_id: ZoneId = None,
    pbs_id: PbsId = None,
    grid_id: GridId = None,
    feeder_id: FeederId = None,
    hour_from: HourFrom = None,
    hour_to: HourTo = None,
) -> ReportPage[MissingRow]:
    return service.missing_report(
        db,
        p,
        cfg,
        d_from=date_from,
        d_to=date_to,
        status=status,
        place=PlaceQuery(
            zone_id=zone_id,
            pbs_id=pbs_id,
            grid_id=grid_id,
            feeder_id=feeder_id,
            hour_from=hour_from,
            hour_to=hour_to,
        ),
        params=params,
    )


@router.get("/late-entries", response_model=ReportPage[LateRow])
def late_entries(
    db: Db,
    p: Reader,
    params: Pagination,
    date_from: DateFrom,
    date_to: DateTo,
    status: Status = None,
    zone_id: ZoneId = None,
    pbs_id: PbsId = None,
    grid_id: GridId = None,
    feeder_id: FeederId = None,
    hour_from: HourFrom = None,
    hour_to: HourTo = None,
) -> ReportPage[LateRow]:
    """REP-2 R-7: late writes per PBS and operational date, with the latest late reasons. Needs reports:read AND entries:read
    (403 otherwise, REP-2-Q2). With no statuses chosen every status counts."""
    return service.late_report(
        db,
        p,
        d_from=date_from,
        d_to=date_to,
        status=status,
        place=PlaceQuery(
            zone_id=zone_id,
            pbs_id=pbs_id,
            grid_id=grid_id,
            feeder_id=feeder_id,
            hour_from=hour_from,
            hour_to=hour_to,
        ),
        params=params,
    )


@router.get("/data-quality", response_model=ReportPage[DataQualityRow])
def data_quality(
    db: Db,
    p: Reader,
    cfg: Cfg,
    date_from: DateFrom,
    date_to: DateTo,
    status: Status = None,
    zone_id: ZoneId = None,
    pbs_id: PbsId = None,
    grid_id: GridId = None,
    feeder_id: FeederId = None,
    hour_from: HourFrom = None,
    hour_to: HourTo = None,
) -> ReportPage[DataQualityRow]:
    return service.data_quality_report(
        db,
        p,
        cfg,
        d_from=date_from,
        d_to=date_to,
        status=status,
        place=PlaceQuery(
            zone_id=zone_id,
            pbs_id=pbs_id,
            grid_id=grid_id,
            feeder_id=feeder_id,
            hour_from=hour_from,
            hour_to=hour_to,
        ),
    )


@router.get("/export")
def export_report(
    db: Db,
    p: Reader,
    cfg: Cfg,
    ctx: Annotated[RequestContext, Depends(get_request_context)],
    date_from: DateFrom,
    date_to: DateTo,
    kind: Annotated[
        Literal["entity", "tou", "completeness", "missing", "quality", "late"],
        Query(
            description="Which report: entity (PBS/Grid/Zone/Feeder), tou, completeness, missing, quality, late "
            "(late also needs entries:read)"
        ),
    ] = "entity",
    entity: Annotated[Literal["pbs", "grid", "zone", "feeder"], Query()] = "pbs",
    file_format: Annotated[Literal["xlsx", "pdf", "csv"], Query(alias="format")] = "xlsx",
    grain: Grain = "DAILY",
    tou_grain: Annotated[
        Literal["SUMMARY", "DAILY", "MONTHLY", "HOUR_OF_DAY"], Query(description="kind=tou")
    ] = "SUMMARY",
    group_by: Annotated[
        Literal["pbs", "grid", "zone"], Query(description="kind=completeness")
    ] = "pbs",
    holiday_revision: Annotated[int | None, Query(ge=0, description="kind=tou")] = None,
    status: Status = None,
    entity_id: int | None = None,
    zone_id: ZoneId = None,
    pbs_id: PbsId = None,
    grid_id: GridId = None,
    feeder_id: FeederId = None,
    hour_from: HourFrom = None,
    hour_to: HourTo = None,
) -> Response:
    """G1 / REP-2 R-4: download the WHOLE report of any kind as .xlsx, .pdf or .csv, for the same filters as the screen. Same
    scope, validation and rows as the JSON endpoints; row limits CSV 200,000, Excel 20,000, PDF 5,000 (422 above them, asking to
    narrow the filters). Every download is audited (`reports.export`: kind, format, detail, dates, statuses, filters, rows; never
    the values)."""
    place = PlaceQuery(
        zone_id=zone_id,
        pbs_id=pbs_id,
        grid_id=grid_id,
        feeder_id=feeder_id,
        hour_from=hour_from,
        hour_to=hour_to,
    )
    if kind in ("entity", "tou"):  # entity_id names the filter of the report's own entity
        place = place.with_entity_id(entity, entity_id)
    generated = datetime.now(UTC).astimezone(ZoneInfo(cfg.business_timezone))
    result = service.export_report(
        db,
        p,
        cfg,
        kind=kind,
        fmt=file_format,
        d_from=date_from,
        d_to=date_to,
        status=status,
        place=place,
        entity=entity,
        grain=grain,
        tou_grain=tou_grain,
        group_by=group_by,
        holiday_revision=holiday_revision,
        generated_at=generated,
    )
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="reports.export",
        entity_type="report",
        entity_id=entity if kind == "entity" else kind,
        new={
            "kind": kind,
            "format": file_format,
            "grain": result.grain,
            "entity": entity if kind in ("entity", "tou") else None,
            "date_from": date_from.isoformat(),
            "date_to": date_to.isoformat(),
            "statuses": status,  # as requested; None = the eligibility policy in force (printed in the file)
            "entity_id": entity_id,
            "filters": place.as_dict(),
            "rows": result.rows,
        },
    )
    db.commit()  # the audit row is written before any byte of the file is sent
    headers = {
        "Content-Disposition": f'attachment; filename="{result.filename}"',
        "Cache-Control": "no-store",
    }
    if file_format == "csv":
        return StreamingResponse(
            export.iter_csv(result.table), media_type=export.CSV_MIME, headers=headers
        )
    if file_format == "xlsx":
        body, mime = export.render_xlsx(result.table), export.XLSX_MIME
    else:
        body, mime = export.render_pdf(result.table), export.PDF_MIME
    return Response(content=body, media_type=mime, headers=headers)
