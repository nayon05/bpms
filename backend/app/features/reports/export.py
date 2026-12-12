"""G1: Excel (.xlsx) and PDF renderings of an entity report. Pure: takes a ReportPage, returns bytes; no database, no HTTP.

Rules shared by both formats
* The caveats the API attaches to a report (`meta.warnings`, statuses, aggregation, range note) are printed, never dropped.
* A missing value stays empty ("-" in the PDF); it is never written as 0.
* Text that a person controls (entity names/codes) cannot become a spreadsheet formula or PDF markup.
* Everything is produced in memory with no network access (openpyxl, reportlab).
"""

import csv
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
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
    get: Callable[[Any], Any] | None = (
        None  # a computed value (dict entries, labels); default: getattr(item, attr)
    )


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
        Column(_WINDOW_LABELS[c.attr], c.attr, c.numeric, c.decimals, c.get)
        if c.attr in _WINDOW_LABELS
        else c
        for c in cols
    )


def _filters_of(meta: Any) -> Any:
    return getattr(meta, "filters", None)


def _has_window(meta: Any) -> bool:
    f = _filters_of(meta)
    return f is not None and (f.hour_from is not None or f.hour_to is not None)


def _has_hour_window(report: "ReportPage[Any]") -> bool:
    return _has_window(report.meta)


def window_line(meta: Any) -> str | None:
    """The selected clock hours, e.g. "Hours: 17:00 to 23:59 (Asia/Dhaka clock hour of the period start)"; None = whole day."""
    if not _has_window(meta):
        return None
    f = _filters_of(meta)
    a = f.hour_from if f.hour_from is not None else f.hour_to
    b = f.hour_to if f.hour_to is not None else f.hour_from
    assert a is not None and b is not None
    wrap = " (past midnight)" if b < a else ""
    return f"Hours: {a:02d}:00 to {b:02d}:59{wrap} (Asia/Dhaka clock hour of the period start)"


def hours_line(report: "ReportPage[Any]") -> str | None:
    return window_line(report.meta)


def title_for(report: "ReportPage[Any]") -> str:
    grain = "whole-period" if report.meta.grain.upper() == "PERIOD" else report.meta.grain.lower()
    return f"{report.meta.entity.upper()} {grain} report"


@dataclass(frozen=True)
class ExportContext:
    """REP-2: what the file must say beyond the report's own meta: the filters as codes and the account's reach."""

    filters: str = "none: everything you may read"
    scope: str = ""


def _common_lines(
    meta: Any,
    rows: int,
    generated_at: datetime,
    context: ExportContext | None,
    extra: Sequence[str] = (),
) -> list[str]:
    lines = [
        f"Period: {meta.date_from.isoformat()} to {meta.date_to.isoformat()}",
        f"Entry statuses included: {', '.join(meta.statuses)}",
        f"Eligibility policy: version {meta.eligibility_policy_version}"
        + (
            " (statuses chosen for this report differ from the policy)"
            if meta.statuses_overridden
            else ""
        ),
        *extra,
        f"Rows: {rows}    Generated: {generated_at.strftime('%Y-%m-%d %H:%M %Z').strip()}",
    ]
    if context is not None:
        lines.append(f"Filters: {context.filters}")
        if context.scope:
            lines.append(f"Data you may read: {context.scope}")
    hours = window_line(meta)
    if hours:
        lines.append(hours)
    capped = getattr(meta, "range_capped_to", None)
    if capped:
        lines.append(f"Range capped to {capped.isoformat()}.")
    note = getattr(meta, "note", None)
    if note:
        lines.append(note)
    lines.extend(f"Warning: {w}" for w in meta.warnings)
    return lines


def header_lines(
    report: "ReportPage[Any]", generated_at: datetime, context: ExportContext | None = None
) -> list[str]:
    m = report.meta
    return _common_lines(
        m,
        len(report.items),
        generated_at,
        context,
        [f"Aggregation: {m.aggregation}. {HOURLY_NOTE}"],
    )


@dataclass(frozen=True)
class ExportTable:
    """One report as a file: the same title, caveat lines, columns and rows in every format (xlsx, pdf, csv)."""

    title: str
    lines: list[str]
    columns: tuple[Column, ...]
    rows: Sequence[Any] = field(default_factory=list)


def entity_table(
    report: "ReportPage[Any]", generated_at: datetime, context: ExportContext | None = None
) -> ExportTable:
    return ExportTable(
        title_for(report),
        header_lines(report, generated_at, context),
        columns_for(report.meta.grain, _has_hour_window(report)),
        report.items,
    )


# ---- the other report kinds (REP-2 R-4) ----------------------------------------------------------------------------------------------
_BUCKETS = {
    "PEAK": "Peak",
    "OFF_PEAK": "Off-peak",
    "SUPER_OFF_PEAK": "Super off-peak",
    "MIXED": "Mixed (not allocated)",
    "UNCLASSIFIED": "No TOU schedule",
}
_MEASURE_AVG_MAX = (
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
)


def tou_columns(grain: str, hour_window: bool = False) -> tuple[Column, ...]:
    g = grain.upper()
    period: tuple[Column, ...] = {
        "DAILY": (Column("Date", "period_date", False),),
        "MONTHLY": (
            Column("Month", "period_date", False, get=lambda r: r.period_date.isoformat()[:7]),
        ),
        "HOUR_OF_DAY": (Column("Hour", "hour_of_day", True, 0),),
    }.get(g, ())
    peak_date = (
        () if g in ("DAILY", "HOUR_OF_DAY") else (Column("Peak date", "peak_demand_date", False),)
    )
    cols = (
        Column("Code", "entity_code", False),
        Column("Name", "entity_name", False),
        *period,
        Column("Day type", "day_type", False, get=lambda r: r.day_type.capitalize()),
        Column("TOU category", "bucket", False, get=lambda r: _BUCKETS.get(r.bucket, r.bucket)),
        Column("Hours", "hours_count", True, 0),
        Column("Entries", "entries_count", True, 0),
        *_DEMAND,
        *peak_date,
        Column("Peak hour", "peak_demand_hour", True, 0),
        *_HOURS,
        *_MEASURE_AVG_MAX,
        Column("Holiday hours on normal bands", "holiday_fallback_hours", True, 0),
    )
    if not hour_window:
        return cols
    return tuple(
        Column(_WINDOW_LABELS[c.attr], c.attr, c.numeric, c.decimals, c.get)
        if c.attr in _WINDOW_LABELS
        else c
        for c in cols
    )


def tou_table(report: Any, generated_at: datetime, context: ExportContext | None) -> ExportTable:
    m = report.meta
    versions = ", ".join(f"#{v}" for v in m.tou_schedule_version_ids) or "none"
    extra = [
        f"Holiday calendar revision {m.holiday_calendar_revision}"
        + (" (current)" if m.holiday_calendar_is_current else " (not the current revision)"),
        f"TOU schedule versions used: {versions}",
        "MW averages and maxima only (no energy); MIXED and UNCLASSIFIED hours are shown, never allocated.",
    ]
    grain = {"SUMMARY": "whole period", "HOUR_OF_DAY": "hour-of-day"}.get(m.grain, m.grain.lower())
    return ExportTable(
        f"{m.entity.upper()} time-of-use report, {grain}",
        _common_lines(m, len(report.items), generated_at, context, extra),
        tou_columns(m.grain, _has_window(m)),
        report.items,
    )


COMPLETENESS = (
    Column("Code", "entity_code", False),
    Column("Name", "entity_name", False),
    Column("Expected periods", "expected_periods", True, 0),
    Column("Eligible periods present", "present_periods", True, 0),
    Column("Periods in any status", "any_status_periods", True, 0),
    Column("Completeness (%)", "completeness_pct", True, 2),
)
MISSING = (
    Column("Date", "entry_date", False),
    Column("PBS", "pbs_code", False),
    Column("Grid", "grid_code", False),
    Column("Feeder", "feeder_code", False),
    Column("Period (min)", "period_minutes", True, 0),
    Column("Periods expected", "periods_expected", True, 0),
    Column("Periods present", "periods_present", True, 0),
    Column("Periods missing", "periods_missing", True, 0),
    Column("Missing (Asia/Dhaka time)", "missing_periods_compact", False),
    Column("Present in other statuses", "periods_in_other_statuses", True, 0),
)


def _count(name: str, key: str) -> Callable[[Any], Any]:
    return lambda r: getattr(r, name).get(key, 0)


QUALITY = (
    Column("Code", "entity_code", False),
    Column("Name", "entity_name", False),
    Column("Expected periods", "expected_periods", True, 0),
    Column("Eligible periods present", "present_periods", True, 0),
    Column("Completeness (%)", "completeness_pct", True, 2),
    Column("Entries", "total_entries", True, 0),
    Column("Eligible entries", "eligible_entries", True, 0),
    *(
        Column(k.capitalize(), f"status_{k.lower()}", True, 0, _count("status_counts", k))
        for k in ("DRAFT", "SUBMITTED", "APPROVED", "CORRECTED", "LOCKED")
    ),
    *(
        Column(label, f"null_{k}", True, 0, _count("eligible_null_counts", k))
        for k, label in (
            ("received", "Missing received"),
            ("local", "Missing local gen."),
            ("loadshed", "Missing load-shed"),
            ("demand", "Missing demand"),
            ("loss", "Missing loss"),
        )
    ),
    Column("Revised entries", "revised_entries", True, 0),
)


LATE = (
    Column("Date", "entry_date", False),
    Column("PBS", "pbs_code", False),
    Column("PBS name", "pbs_name", False),
    Column("Entries", "entries", True, 0),
    Column("Not judged (legacy)", "entries_not_judged", True, 0),
    Column("Late first recordings", "late_first_recordings", True, 0),
    Column("Late (%)", "late_pct", True, 2),
    Column("Late edits", "late_edits", True, 0),
    Column("Latest late write", "latest_late_at", False),
    Column("Latest late reasons", "late_reasons", False, get=lambda r: " | ".join(r.late_reasons)),
)


def coverage_table(
    kind: str, report: Any, generated_at: datetime, context: ExportContext | None
) -> ExportTable:
    """Completeness (grouped by PBS, Grid or Zone), Missing data (feeder-days), Data quality (PBS) or Late entries."""
    m = report.meta
    title, cols = {
        "completeness": (f"Completeness by {m.entity.upper()}", COMPLETENESS),
        "missing": ("Missing data (feeder-days with missing periods)", MISSING),
        "quality": ("Data quality by PBS", QUALITY),
        "late": ("Late entries by PBS and day", LATE),
    }[kind]
    return ExportTable(
        title, _common_lines(m, len(report.items), generated_at, context), cols, report.items
    )


# ---- rendering ---------------------------------------------------------------------------------------------------------------------
def _value(item: Any, col: Column) -> Any:
    return col.get(item) if col.get is not None else getattr(item, col.attr)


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


def _table(obj: "ReportPage[Any] | ExportTable", generated_at: datetime | None) -> ExportTable:
    if isinstance(obj, ExportTable):
        return obj
    assert generated_at is not None
    return entity_table(obj, generated_at)


def render_xlsx(
    report: "ReportPage[Any] | ExportTable", generated_at: datetime | None = None
) -> bytes:
    t = _table(report, generated_at)
    cols = t.columns
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Report"
    ws.append([t.title])
    ws["A1"].font = Font(bold=True, size=14)
    for line in t.lines:
        ws.append([line])
    ws.append([])
    head_row = ws.max_row + 1
    ws.append([c.header for c in cols])
    for cell in ws[head_row]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="334155")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for item in t.rows:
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
    about = wb.create_sheet(
        "About"
    )  # REP-2: the caveats again, on their own sheet, so they survive a copied table
    about.append([t.title])
    about["A1"].font = Font(bold=True, size=14)
    for line in t.lines:
        about.append([line])
        about.cell(row=about.max_row, column=1).data_type = "s"
    about.column_dimensions["A"].width = 120
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def render_pdf(
    report: "ReportPage[Any] | ExportTable", generated_at: datetime | None = None
) -> bytes:
    t = _table(report, generated_at)
    cols = t.columns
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
        title=t.title,
        author="BPMS",
    )
    story: list[Any] = [Paragraph(escape(t.title), styles["Title"])]
    story += [Paragraph(escape(line), small) for line in t.lines]
    story.append(Spacer(1, 4 * mm))
    data: list[list[str]] = [[c.header for c in cols]]
    for item in t.rows:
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


# ---- CSV (REP-2 R-4) ---------------------------------------------------------------------------------------------------------------
CSV_MIME = "text/csv; charset=utf-8"
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value: Any, numeric: bool) -> str:
    """A text cell that a spreadsheet would read as a formula gets a leading ' (the same guard as the screen's CSV,
    frontend lib/reports.csvSafe). Numbers are written plainly; a missing value stays empty, never 0."""
    if value is None:
        return ""
    if numeric:
        return str(value)
    text = _text(value)
    return "'" + text if text.startswith(_FORMULA_START) else text


class _Line:
    """A csv.writer target that hands back each written line."""

    def __init__(self) -> None:
        self.value = ""

    def write(self, s: str) -> int:
        self.value = s
        return len(s)


def iter_csv(t: ExportTable) -> Iterator[str]:
    """The table as CSV lines (RFC 4180, CRLF): '#'-prefixed caveat lines, the header, then the rows, produced one line at a
    time so a large file is streamed rather than held in memory as text. Starts with a UTF-8 BOM so Excel reads the encoding."""
    buf = _Line()
    w = csv.writer(buf, lineterminator="\r\n")
    yield "\ufeff"
    w.writerow([f"# {t.title}"])
    yield buf.value
    for line in t.lines:
        w.writerow([csv_safe(f"# {line}", False)])
        yield buf.value
    w.writerow([c.header for c in t.columns])
    yield buf.value
    for item in t.rows:
        w.writerow([csv_safe(_value(item, c), c.numeric) for c in t.columns])
        yield buf.value
