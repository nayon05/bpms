from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Response

from app.config import Settings, get_settings
from app.core.context import RequestContext
from app.core.permissions import Perm, Principal
from app.dependencies import Db, get_request_context, require_permission
from app.features.audit import service as audit
from app.features.reports import export, service
from app.features.reports.schemas import (CompletenessRow, DailyRow, DataQualityRow, HourlyRow, MissingRow,
                                          ReportPage)
from app.shared.pagination import Pagination

router = APIRouter(prefix="/reports", tags=["reports"])
Reader = Annotated[Principal, Depends(require_permission(Perm.REPORTS_READ))]
Cfg = Annotated[Settings, Depends(get_settings)]
DateFrom = Annotated[date, Query()]
DateTo = Annotated[date, Query()]
Status = Annotated[list[str] | None, Query(description="Repeat to include several; default is the central eligibility policy in force (D-02)")]
Grain = Annotated[Literal["HOURLY", "DAILY"], Query()]


@router.get("/pbs", response_model=ReportPage[HourlyRow] | ReportPage[DailyRow])
def pbs_report(db: Db, p: Reader, cfg: Cfg, params: Pagination, date_from: DateFrom, date_to: DateTo,
               grain: Grain = "DAILY", status: Status = None, pbs_id: int | None = None) -> Any:
    return service.entity_report(db, p, cfg, entity="pbs", grain=grain, d_from=date_from, d_to=date_to,
                                 status=status, entity_id=pbs_id, params=params)


@router.get("/grids", response_model=ReportPage[HourlyRow] | ReportPage[DailyRow])
def grid_report(db: Db, p: Reader, cfg: Cfg, params: Pagination, date_from: DateFrom, date_to: DateTo,
                grain: Grain = "DAILY", status: Status = None, grid_id: int | None = None) -> Any:
    return service.entity_report(db, p, cfg, entity="grid", grain=grain, d_from=date_from, d_to=date_to,
                                 status=status, entity_id=grid_id, params=params)


@router.get("/zones", response_model=ReportPage[HourlyRow] | ReportPage[DailyRow])
def zone_report(db: Db, p: Reader, cfg: Cfg, params: Pagination, date_from: DateFrom, date_to: DateTo,
                grain: Grain = "DAILY", status: Status = None, zone_id: int | None = None) -> Any:
    return service.entity_report(db, p, cfg, entity="zone", grain=grain, d_from=date_from, d_to=date_to,
                                 status=status, entity_id=zone_id, params=params)


@router.get("/completeness", response_model=ReportPage[CompletenessRow])
def completeness(db: Db, p: Reader, cfg: Cfg, date_from: DateFrom, date_to: DateTo,
                 group_by: Annotated[Literal["pbs", "grid", "zone"], Query()] = "pbs", status: Status = None,
                 pbs_id: int | None = None) -> ReportPage[CompletenessRow]:
    return service.completeness_report(db, p, cfg, group_by=group_by, d_from=date_from, d_to=date_to,
                                       status=status, pbs_id=pbs_id)


@router.get("/missing-data", response_model=ReportPage[MissingRow])
def missing_data(db: Db, p: Reader, cfg: Cfg, params: Pagination, date_from: DateFrom, date_to: DateTo,
                 status: Status = None, pbs_id: int | None = None,
                 feeder_id: int | None = None) -> ReportPage[MissingRow]:
    return service.missing_report(db, p, cfg, d_from=date_from, d_to=date_to, status=status, pbs_id=pbs_id,
                                  feeder_id=feeder_id, params=params)


@router.get("/data-quality", response_model=ReportPage[DataQualityRow])
def data_quality(db: Db, p: Reader, cfg: Cfg, date_from: DateFrom, date_to: DateTo, status: Status = None,
                 pbs_id: int | None = None) -> ReportPage[DataQualityRow]:
    return service.data_quality_report(db, p, cfg, d_from=date_from, d_to=date_to, status=status, pbs_id=pbs_id)


@router.get("/export")
def export_report(db: Db, p: Reader, cfg: Cfg, ctx: Annotated[RequestContext, Depends(get_request_context)],
                  date_from: DateFrom, date_to: DateTo, entity: Annotated[Literal["pbs", "grid", "zone"], Query()] = "pbs",
                  file_format: Annotated[Literal["xlsx", "pdf"], Query(alias="format")] = "xlsx", grain: Grain = "DAILY",
                  status: Status = None, entity_id: int | None = None) -> Response:
    """G1: download the entity report as .xlsx or .pdf. Same scope, validation and rows as the JSON report endpoints."""
    report = service.export_entity_report(db, p, cfg, entity=entity, grain=grain, d_from=date_from, d_to=date_to,
                                          status=status, entity_id=entity_id)
    generated = datetime.now(UTC).astimezone(ZoneInfo(cfg.business_timezone))
    if file_format == "xlsx":
        body, mime = export.render_xlsx(report, generated), export.XLSX_MIME
    else:
        body, mime = export.render_pdf(report, generated), export.PDF_MIME
    audit.record(db, ctx, actor_user_id=p.user_id, action="reports.export", entity_type="report", entity_id=entity,
                 new={"format": file_format, "grain": grain, "date_from": date_from.isoformat(),
                      "date_to": date_to.isoformat(), "entity_id": entity_id, "rows": len(report.items)})
    db.commit()
    name = f"bpms-{entity}-{grain.lower()}-{date_from.isoformat()}-{date_to.isoformat()}.{file_format}"
    return Response(content=body, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"',
                                                            "Cache-Control": "no-store"})
