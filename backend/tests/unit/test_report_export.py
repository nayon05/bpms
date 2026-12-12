"""G1: the XLSX/PDF renderers on pure data (no database, no web stack)."""

from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace as NS

import pytest

openpyxl = pytest.importorskip("openpyxl")
pytest.importorskip("reportlab")

from app.features.reports import export as ex  # noqa: E402

NOW = datetime(2026, 11, 26, 12, 0)


def filters(**over: object) -> NS:
    """The ReportMeta.filters of a report (REP-2): no filter by default."""
    base: dict[str, object] = dict(
        zone_id=None, pbs_id=None, grid_id=None, feeder_id=None, hour_from=None, hour_to=None
    )
    base.update(over)
    return NS(**base)


def meta(grain: str = "HOURLY", **over: object) -> NS:
    base = dict(
        entity="pbs",
        grain=grain,
        statuses=["APPROVED", "LOCKED"],
        eligibility_policy_version=1,
        statuses_overridden=False,
        date_from=date(2026, 1, 1),
        date_to=date(2026, 1, 2),
        aggregation="SUM_OF_FEEDER_ENTRIES",
        range_capped_to=None,
        note=None,
        filters=filters(),
        warnings=["Feeder values are treated as independent contributions."],
    )
    base.update(over)
    return NS(**base)


def hourly(name: str = "PBS A", loss: object = None, **over: object) -> NS:
    base = dict(
        entity_id=1,
        entity_code="PA",
        entity_name=name,
        entry_date=date(2026, 1, 1),
        entry_hour=5,
        received_from_grid_mw=Decimal("10.500"),
        local_generation_mw=Decimal("0.000"),
        loadshed_mw=None,
        loss_mw=loss,
        entered_demand_mw=None,
        official_demand_mw=None,
        feeders_reporting=2,
        entries_count=2,
        partial_feeder_hours=0,
    )
    base.update(over)
    return NS(**base)


def report(items: list[NS], grain: str = "HOURLY", **m: object) -> NS:
    return NS(meta=meta(grain, **m), items=items, total=len(items), limit=len(items), offset=0)


def sheet(data: bytes):  # type: ignore[no-untyped-def]
    return openpyxl.load_workbook(BytesIO(data)).active


def header_row(ws) -> int:  # type: ignore[no-untyped-def]
    return next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == "Code")


def test_xlsx_has_typed_numbers_blank_missing_values_and_the_caveats() -> None:
    ws = sheet(ex.render_xlsx(report([hourly(loss=Decimal("1.250"))]), NOW))
    text = "\n".join(
        str(c.value) for row in ws.iter_rows(max_row=header_row(ws) - 1) for c in row if c.value
    )
    assert "pbs hourly report".upper()[:3] in text.upper() and "2026-01-01 to 2026-01-02" in text
    assert (
        "APPROVED, LOCKED" in text
        and "independent contributions" in text
        and "operator-entered" in text
    )
    assert (
        "Official demand = Local Generation + Received from Grid + Load Shed + Loss" in text
        and "no energy" in text
    )
    r = header_row(ws) + 1
    row = {ws.cell(header_row(ws), c).value: ws.cell(r, c).value for c in range(1, 12)}
    assert row["Received (MW)"] == 10.5 and isinstance(row["Received (MW)"], float)
    assert row["System loss (MW)"] == 1.25 and row["Hour"] == 5
    assert (
        row["Load-shedding (MW)"] is None and row["Entered demand (MW)*"] is None
    )  # missing stays empty, never 0
    assert row["Local generation (MW)"] == 0  # a real zero stays a zero


def test_xlsx_text_that_looks_like_a_formula_stays_text() -> None:
    ws = sheet(
        ex.render_xlsx(
            report(
                [
                    hourly(name='=HYPERLINK("http://evil","x")'),
                    hourly(name="+1+1"),
                    hourly(name="@SUM(A1)"),
                ]
            ),
            NOW,
        )
    )
    r0 = header_row(ws) + 1
    for i in range(3):
        cell = ws.cell(r0 + i, 2)
        assert cell.data_type == "s" and str(cell.value)[0] in "=+@"


def test_xlsx_daily_grain_uses_the_daily_columns() -> None:
    item = NS(
        entity_id=1,
        entity_code="PA",
        entity_name="A",
        entry_date=date(2026, 1, 1),
        hours_reporting=24,
        entries_count=48,
        received_from_grid_avg_mw=Decimal("5.000"),
        received_from_grid_peak_mw=Decimal("9.000"),
        local_generation_avg_mw=None,
        local_generation_peak_mw=None,
        loadshed_avg_mw=None,
        loadshed_peak_mw=None,
        loss_avg_mw=None,
        loss_peak_mw=None,
        entered_demand_avg_mw=None,
        entered_demand_peak_mw=None,
        official_demand_avg_mw=None,
        peak_demand_mw=Decimal("215.000"),
        peak_demand_hour=19,
        demand_hours_complete=23,
        demand_hours_incomplete=1,
    )
    ws = sheet(ex.render_xlsx(report([item], grain="DAILY"), NOW))
    heads = [ws.cell(header_row(ws), c).value for c in range(1, 22)]
    assert ws.cell(header_row(ws) + 1, heads.index("Peak demand (official)") + 1).value == 215.0
    assert ws.cell(header_row(ws) + 1, heads.index("Hours missing a component") + 1).value == 1
    assert "Received max" in heads and "Hours reporting" in heads and "Hour" not in heads
    assert ws.cell(header_row(ws) + 1, heads.index("Received avg") + 1).value == 5.0


def test_empty_report_still_has_headers_and_a_caveat() -> None:
    ws = sheet(ex.render_xlsx(report([]), NOW))
    assert header_row(ws) > 0 and ws.max_row == header_row(ws)
    pdf = ex.render_pdf(report([]), NOW)
    assert pdf.startswith(b"%PDF-")


def test_pdf_is_a_valid_multi_page_document_for_a_large_report() -> None:
    items = [
        hourly(
            entry_hour=h % 24,
            entry_date=date(2026, 1, 1 + (h // 24) % 28),
            entity_code=f"P{h % 50}",
        )
        for h in range(3000)
    ]
    data = ex.render_pdf(report(items), NOW)
    assert data.startswith(b"%PDF-") and data.rstrip().endswith(b"%%EOF")
    assert (
        data.count(b"/Type /Page\n") + data.count(b"/Type /Page ") + data.count(b"/Type /Page/")
        >= 10
    )


def test_pdf_escapes_markup_in_names_and_warnings() -> None:
    bad = hourly(name="<b>x</b> & <script>")
    data = ex.render_pdf(
        report([bad], warnings=["a < b & <i>c</i>", "<b>never closed", "<font size='x'>"]), NOW
    )  # would raise on unescaped markup in a Paragraph
    assert data.startswith(b"%PDF-")


def test_xlsx_large_report_is_complete() -> None:
    items = [hourly(entry_hour=h % 24, entity_code=f"P{h}") for h in range(5000)]
    ws = sheet(ex.render_xlsx(report(items), NOW))
    assert ws.max_row - header_row(ws) == 5000


def test_the_header_names_the_eligibility_policy_version_and_says_when_statuses_were_overridden():
    """D-02: a printed report says which central policy was in force and whether other statuses were counted."""
    from datetime import UTC, datetime

    at = datetime(2026, 12, 9, 6, tzinfo=UTC)
    lines = ex.header_lines(report([], eligibility_policy_version=4), at)
    assert "Eligibility policy: version 4" in lines and not any("differ" in x for x in lines)
    lines = ex.header_lines(report([], eligibility_policy_version=4, statuses_overridden=True), at)
    assert (
        "Eligibility policy: version 4 (statuses chosen for this report differ from the policy)"
        in lines
    )


def test_monthly_and_daily_columns_name_only_the_official_maximum_peak_demand() -> None:
    """U-13: per-measure maxima are labelled "max"; only the official-formula maximum is "Peak demand"."""
    for grain in ("DAILY", "MONTHLY"):
        headers = [c.header for c in ex.columns_for(grain)]
        assert [h for h in headers if "peak" in h.lower()] == [
            "Peak demand (official)",
            *(["Peak date"] if grain == "MONTHLY" else []),
            "Peak hour",
        ]
        assert "Entered demand max*" in headers and "Official demand avg" in headers
    assert ex.columns_for("monthly")[2].header == "Month"
    assert "Official demand (MW)" in [c.header for c in ex.columns_for("HOURLY")]


def test_an_hour_filter_never_labels_the_highest_hour_peak_demand() -> None:
    """REP-2-Q1: inside an hour window the highest official demand is "Highest in selected hours", with its date and hour."""
    for grain in ("DAILY", "MONTHLY"):
        headers = [c.header for c in ex.columns_for(grain, hour_window=True)]
        assert "Peak demand (official)" not in headers and "Peak hour" not in headers
        assert "Highest in selected hours" in headers and "Hour of highest" in headers
        assert ("Date of highest" in headers) == (grain == "MONTHLY")
    assert [c.header for c in ex.columns_for("DAILY")] == [
        c.header for c in ex.columns_for("DAILY", hour_window=False)
    ]
    windowed = report([], "DAILY", filters=filters(hour_from=22, hour_to=2))
    lines = ex.header_lines(windowed, NOW)
    assert (
        "Hours: 22:00 to 02:59 (past midnight) (Asia/Dhaka clock hour of the period start)" in lines
    )
    assert not any(line.startswith("Hours:") for line in ex.header_lines(report([], "DAILY"), NOW))
    ws = sheet(ex.render_xlsx(windowed, NOW))
    assert "Highest in selected hours" in [c.value for c in ws[header_row(ws)]]
    single = report([], "DAILY", filters=filters(hour_from=7))
    assert "Hours: 07:00 to 07:59 (Asia/Dhaka clock hour of the period start)" in ex.header_lines(
        single, NOW
    )


def test_a_whole_period_export_has_one_row_per_entity_without_a_month_column() -> None:
    """REP-2: PERIOD = the monthly columns minus the month; the title says whole-period."""
    headers = [c.header for c in ex.columns_for("PERIOD")]
    assert "Month" not in headers and headers[:3] == ["Code", "Name", "Days reporting"]
    assert "Peak demand (official)" in headers and "Peak date" in headers
    assert [c.header for c in ex.columns_for("PERIOD", hour_window=True)].count(
        "Date of highest"
    ) == 1
    assert ex.title_for(report([], "PERIOD", entity="feeder")) == "FEEDER whole-period report"


def test_csv_guards_formulas_keeps_gaps_empty_and_streams_line_by_line() -> None:
    """REP-2 R-4: the server CSV uses the screen's guard; caveats are '#' lines; a missing value is empty, never 0."""
    assert ex.csv_safe("=SUM(A1)", False) == "'=SUM(A1)"
    for lead in ("+", "-", "@", "\t", "\r"):
        assert ex.csv_safe(f"{lead}x", False) == f"'{lead}x"
    assert ex.csv_safe(Decimal("-1.500"), True) == "-1.500"  # a number is never quoted away
    assert ex.csv_safe(None, True) == "" and ex.csv_safe(None, False) == ""
    assert ex.csv_safe("06:00-08:00", False) == "06:00-08:00"
    table = ex.ExportTable(
        "T",
        ["Period: x", "=caveat"],
        ex.MISSING[:2],
        [NS(entry_date=date(2026, 1, 1), pbs_code="=P")],
    )
    lines = list(ex.iter_csv(table))
    assert lines[0] == "﻿"
    assert lines[1:] == [
        "# T\r\n",
        "# Period: x\r\n",
        "# =caveat\r\n",
        "Date,PBS\r\n",
        "2026-01-01,'=P\r\n",
    ]


def test_the_other_report_kinds_have_their_own_columns_and_an_about_sheet() -> None:
    assert [c.header for c in ex.tou_columns("HOUR_OF_DAY")][:5] == [
        "Code",
        "Name",
        "Hour",
        "Day type",
        "TOU category",
    ]
    assert "Peak date" in [c.header for c in ex.tou_columns("MONTHLY")]
    assert "Peak date" not in [c.header for c in ex.tou_columns("DAILY")]
    assert "Highest in selected hours" in [c.header for c in ex.tou_columns("SUMMARY", True)]
    row = NS(status_counts={"DRAFT": 3}, eligible_null_counts={"loss": 2})
    by = {c.header: c for c in ex.QUALITY}
    assert ex._value(row, by["Draft"]) == 3 and ex._value(row, by["Locked"]) == 0
    assert ex._value(row, by["Missing loss"]) == 2
    t = ex.ExportTable("Completeness by PBS", ["Filters: none"], ex.COMPLETENESS, [])
    wb = openpyxl.load_workbook(BytesIO(ex.render_xlsx(t)))
    assert wb.sheetnames == ["Report", "About"] and wb["About"]["A2"].value == "Filters: none"
    assert ex.render_pdf(t).startswith(b"%PDF")


def test_the_late_entries_file_joins_the_reasons_into_one_cell() -> None:
    row = NS(late_reasons=["b, newest", "=a"])
    by = {c.header: c for c in ex.LATE}
    assert ex._value(row, by["Latest late reasons"]) == "b, newest | =a"
    assert (
        ex.csv_safe(ex._value(NS(late_reasons=["=x"]), by["Latest late reasons"]), False) == "'=x"
    )
    assert [c.header for c in ex.LATE][:3] == ["Date", "PBS", "PBS name"]
