"""G1: Excel (.xlsx) and PDF renderings of an entity report. Pure: takes a ReportPage, returns bytes; no database, no HTTP.

Rules shared by both formats
* The caveats the API attaches to a report (`meta.warnings`, statuses, aggregation, range note) are printed, never dropped.
* A missing value stays empty ("-" in the PDF); it is never written as 0.
* Text that a person controls (entity names/codes) cannot become a spreadsheet formula or PDF markup.
* Everything is produced in memory with no network access (openpyxl, reportlab).
"""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from typing import TYPE_CHECKING, Any
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

if TYPE_CHECKING:  # the module only reads attributes, so it is testable without the web stack
    from app.features.reports.schemas import ReportPage

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF_MIME = "application/pdf"
HOURLY_NOTE = (
    "Values are sums of the eligible feeder entries. Official demand = Local Generation + Received from Grid + "
    "Load Shed + Loss, shown only where every entry has all four components. Entered demand (*) is historical "
    "operator-entered demand only, blank where any entry's demand is server-derived. "
    "MW values are instantaneous readings; no energy is derived. Hours are Asia/Dhaka clock hours; with periods shorter "
    "than 60 minutes a feeder's hour is the mean of its periods, used only when all of them are present."
)


@dataclass(frozen=True)
class Column:
    header: str
    attr: str
    numeric: bool = True
    decimals: int = 3


HOURLY = (
    Column("Code", "entity_code", False),
    Column("Name", "entity_name", False),
    Column("Date", "entry_date", False),
    Column("Hour", "entry_hour", True, 0),
    Column("Received (MW)", "received_from_grid_mw"),
    Column("Local generation (MW)", "local_generation_mw"),
    Column("Load-shedding (MW)", "loadshed_mw"),
    Column("System loss (MW)", "loss_mw"),
    Column("Official demand (MW)", "official_demand_mw"),
    Column("Entered demand (MW)*", "entered_demand_mw"),
    Column("Feeders reporting", "feeders_reporting", True, 0),
    Column("Entries", "entries_count", True, 0),
    Column("Partial feeder-hours (excluded)", "partial_feeder_hours", True, 0),
)
_DEMAND = (
    Column("Official demand avg", "official_demand_avg_mw"),
    Column("Peak demand (official)", "peak_demand_mw"),
)
_HOURS = (
    Column("Hours with official demand", "demand_hours_complete", True, 0),
    Column("Hours missing a component", "demand_hours_incomplete", True, 0),
)
DAILY = (
    Column("Code", "entity_code", False),
    Column("Name", "entity_name", False),
    Column("Date", "entry_date", False),
    Column("Hours reporting", "hours_reporting", True, 0),
    Column("Entries", "entries_count", True, 0),
    Column("Received avg", "received_from_grid_avg_mw"),
    Column("Received max", "received_from_grid_peak_mw"),
    Column("Local gen avg", "local_generation_avg_mw"),
    Column("Local gen max", "local_generation_peak_mw"),
    Column("Load-shed avg", "loadshed_avg_mw"),
    Column("Load-shed max", "loadshed_peak_mw"),
    Column("Loss avg", "loss_avg_mw"),
    Column("Loss max", "loss_peak_mw"),
    Column("Entered demand avg*", "entered_demand_avg_mw"),
    Column("Entered demand max*", "entered_demand_peak_mw"),
    *_DEMAND,
    Column("Peak hour", "peak_demand_hour", True, 0),
    *_HOURS,
)
MONTHLY = (
    Column("Code", "entity_code", False),
    Column("Name", "entity_name", False),
    Column("Month", "month", False),
    Column("Days reporting", "days_reporting", True, 0),
    Column("Hours reporting", "hours_reporting", True, 0),
    Column("Entries", "entries_count", True, 0),
    Column("Received avg", "received_from_grid_avg_mw"),
    Column("Received max", "received_from_grid_max_mw"),
    Column("Local gen avg", "local_generation_avg_mw"),
    Column("Local gen max", "local_generation_max_mw"),
    Column("Load-shed avg", "loadshed_avg_mw"),
    Column("Load-shed max", "loadshed_max_mw"),
    Column("Loss avg", "loss_avg_mw"),
    Column("Loss max", "loss_max_mw"),
    Column("Entered demand avg*", "entered_demand_avg_mw"),
    Column("Entered demand max*", "entered_demand_max_mw"),
    *_DEMAND,
    Column("Peak date", "peak_demand_date", False),
    Column("Peak hour", "peak_demand_hour", True, 0),
    *_HOURS,
)


# REP-2-Q1: with an hour filter the highest official demand is the highest hour INSIDE the selection, not the U-13 day peak,
# so it is never labelled "Peak demand" then.
_WINDOW_LABELS = {
    "peak_demand_mw": "Highest in selected hours",
    "peak_demand_date": "Date of highest",
    "peak_demand_hour": "Hour of highest",
}


# REP-2 whole period: the monthly columns without the month (one row per entity for the requested range).
PERIOD = tuple(c for c in MONTHLY if c.attr != "month")


def columns_for(grain: str, hour_window: bool = False) -> tuple[Column, ...]:
    cols = {"HOURLY": HOURLY, "MONTHLY": MONTHLY, "PERIOD": PERIOD}.get(grain.upper(), DAILY)
    if not hour_window:
        return cols
    return tuple(
        Column(_WINDOW_LABELS[c.attr], c.attr, c.numeric, c.decimals)
        if c.attr in _WINDOW_LABELS
        else c
        for c in cols
    )


def _has_hour_window(report: "ReportPage[Any]") -> bool:
    f = report.meta.filters
    return f.hour_from is not None or f.hour_to is not None


def hours_line(report: "ReportPage[Any]") -> str | None:
    """The selected clock hours, e.g. "Hours: 17:00 to 23:59 (Asia/Dhaka, period start)"; None for the whole day."""
    f = report.meta.filters
    if not _has_hour_window(report):
        return None
    a = f.hour_from if f.hour_from is not None else f.hour_to
    b = f.hour_to if f.hour_to is not None else f.hour_from
    assert a is not None and b is not None
    wrap = " (past midnight)" if b < a else ""
    return f"Hours: {a:02d}:00 to {b:02d}:59{wrap} (Asia/Dhaka clock hour of the period start)"


def title_for(report: "ReportPage[Any]") -> str:
    grain = "whole-period" if report.meta.grain.upper() == "PERIOD" else report.meta.grain.lower()
    return f"{report.meta.entity.upper()} {grain} report"


def header_lines(report: "ReportPage[Any]", generated_at: datetime) -> list[str]:
    m = report.meta
    lines = [
        f"Period: {m.date_from.isoformat()} to {m.date_to.isoformat()}",
        f"Entry statuses included: {', '.join(m.statuses)}",
        f"Eligibility policy: version {m.eligibility_policy_version}"
        + (
            " (statuses chosen for this report differ from the policy)"
            if m.statuses_overridden
            else ""
        ),
        f"Aggregation: {m.aggregation}. {HOURLY_NOTE}",
        f"Rows: {len(report.items)}    Generated: {generated_at.strftime('%Y-%m-%d %H:%M %Z').strip()}",
    ]
    hours = hours_line(report)
    if hours:
        lines.append(hours)
    if m.range_capped_to:
        lines.append(f"Range capped to {m.range_capped_to.isoformat()}.")
    if m.note:
        lines.append(m.note)
    lines.extend(f"Warning: {w}" for w in m.warnings)
    return lines


def _value(item: Any, col: Column) -> Any:
    return getattr(item, col.attr)


def _text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return str(v)


def _number(v: Any) -> float | int | None:
    if v is None:
        return None
    return int(v) if isinstance(v, int) else float(v)


def render_xlsx(report: "ReportPage[Any]", generated_at: datetime) -> bytes:
    cols = columns_for(report.meta.grain, _has_hour_window(report))
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Report"
    ws.append([title_for(report)])
    ws["A1"].font = Font(bold=True, size=14)
    for line in header_lines(report, generated_at):
        ws.append([line])
    ws.append([])
    head_row = ws.max_row + 1
    ws.append([c.header for c in cols])
    for cell in ws[head_row]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="334155")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for item in report.items:
        row = []
        for c in cols:
            v = _value(item, c)
            row.append(_number(v) if c.numeric else _text(v))
        ws.append(row)
        r = ws.max_row
        for i, c in enumerate(cols, start=1):
            cell = ws.cell(row=r, column=i)
            if c.numeric and cell.value is not None:
                cell.number_format = "0" if c.decimals == 0 else "0." + "0" * c.decimals
            elif not c.numeric:
                cell.data_type = "s"  # a name starting with = + - @ must stay text, never a formula
    for i, c in enumerate(cols, start=1):
        ws.column_dimensions[get_column_letter(i)].width = (
            28 if c.attr == "entity_name" else max(12, min(24, len(c.header) + 2))
        )
    ws.freeze_panes = ws.cell(row=head_row + 1, column=1).coordinate
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def render_pdf(report: "ReportPage[Any]", generated_at: datetime) -> bytes:
    cols = columns_for(report.meta.grain, _has_hour_window(report))
    styles = getSampleStyleSheet()
    small = styles["BodyText"].clone("small", fontSize=7.5, leading=9.5)
    out = BytesIO()
    doc = SimpleDocTemplate(
        out,
        pagesize=landscape(A4),
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=10 * mm,
        bottomMargin=12 * mm,
        title=title_for(report),
        author="BPMS",
    )
    story: list[Any] = [Paragraph(escape(title_for(report)), styles["Title"])]
    story += [Paragraph(escape(line), small) for line in header_lines(report, generated_at)]
    story.append(Spacer(1, 4 * mm))
    data: list[list[str]] = [[c.header for c in cols]]
    for item in report.items:
        row = []
        for c in cols:
            v = _value(item, c)
            row.append(
                "-"
                if v is None
                else (f"{Decimal(str(v)):.{c.decimals}f}" if c.numeric else _text(v))
            )
        data.append(row)
    if len(data) == 1:
        story.append(Paragraph("No rows for the selected period and filters.", small))
    else:
        table = LongTable(data, repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("FONTSIZE", (0, 0), (-1, -1), 7),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    (
                        "ROWBACKGROUNDS",
                        (0, 1),
                        (-1, -1),
                        [colors.white, colors.HexColor("#f1f5f9")],
                    ),
                    ("ALIGN", (0, 0), (-1, -1), "LEFT"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    *[("ALIGN", (i, 1), (i, -1), "RIGHT") for i, c in enumerate(cols) if c.numeric],
                ]
            )
        )
        story.append(table)

    def footer(canvas: Any, d: Any) -> None:
        canvas.setFont("Helvetica", 7)
        canvas.drawRightString(d.pagesize[0] - 10 * mm, 6 * mm, f"Page {d.page}")

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()
