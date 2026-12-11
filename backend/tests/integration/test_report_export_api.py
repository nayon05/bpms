"""G1: .xlsx / .pdf export of the entity report on a real PostgreSQL."""

from decimal import Decimal
from io import BytesIO

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from app.features.reports import service
from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for
from tests.integration.test_reports_api import RANGE, admin, put, world

X = "/api/v1/reports/export"


def sheet_rows(content: bytes) -> list[dict[str, object]]:
    ws = openpyxl.load_workbook(BytesIO(content)).active
    head = next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == "Code")
    names = [ws.cell(head, c).value for c in range(1, ws.max_column + 1)]
    return [
        dict(zip(names, [ws.cell(r, c).value for c in range(1, ws.max_column + 1)], strict=True))
        for r in range(head + 1, ws.max_row + 1)
    ]


def test_xlsx_rows_equal_the_json_report_and_the_response_is_a_download(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    put(seed, w, w["fa"], w["pa"], w["aa"], 0, received_from_grid_mw=10, loss_mw=1.5)
    put(seed, w, w["fb"], w["pb"], w["ab"], 3, received_from_grid_mw=5)
    h = admin(client, conn, seed)
    r = client.get(f"{X}?entity=pbs&grain=HOURLY&{RANGE}&format=xlsx", headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith(
        "application/vnd.openxmlformats"
    )
    assert (
        "attachment" in r.headers["content-disposition"]
        and r.headers["cache-control"] == "no-store"
    )
    rows = sheet_rows(r.content)
    js = client.get(f"/api/v1/reports/pbs?{RANGE}&grain=HOURLY", headers=h).json()["items"]
    assert len(rows) == len(js) == 2
    by_code = {x["Code"]: x for x in rows}
    for item in js:
        got = by_code[item["entity_code"]]
        assert Decimal(str(got["Received (MW)"])) == Decimal(item["received_from_grid_mw"])
        assert got["Hour"] == item["entry_hour"]
    assert by_code["PA"]["System loss (MW)"] == 1.5 and by_code["PB"]["System loss (MW)"] in (
        0,
        None,
    )


def test_pdf_download_and_daily_grain(client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(seed)
    put(seed, w, w["fa"], w["pa"], w["aa"], 0)
    h = admin(client, conn, seed)
    r = client.get(f"{X}?entity=grid&{RANGE}&format=pdf", headers=h)  # default grain DAILY
    assert (
        r.status_code == 200
        and r.headers["content-type"] == "application/pdf"
        and r.content.startswith(b"%PDF-")
    )
    assert r.headers["content-disposition"].endswith('.pdf"')


def test_export_is_scoped_exactly_like_the_report(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    put(seed, w, w["fa"], w["pa"], w["aa"], 0)
    put(seed, w, w["fb"], w["pb"], w["ab"], 0)
    op_a = headers_for(client, conn, seed, "PBS_OPERATOR", "ea@example.test", w["pa"])
    rows = sheet_rows(
        client.get(f"{X}?entity=pbs&grain=HOURLY&{RANGE}&format=xlsx", headers=op_a).content
    )
    assert {r["Code"] for r in rows} == {"PA"}  # never PBS B's data
    assert (
        client.get(
            f"{X}?entity=pbs&grain=HOURLY&{RANGE}&format=xlsx&entity_id={w['pb']}", headers=op_a
        ).status_code
        == 404
    )
    assert client.get(f"{X}?{RANGE}").status_code == 401


def test_export_validates_input_and_refuses_oversized_requests(
    client: TestClient, conn: Connection, seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = world(seed)
    put(seed, w, w["fa"], w["pa"], w["aa"], 0)
    put(seed, w, w["fa"], w["pa"], w["aa"], 1)
    h = admin(client, conn, seed)
    assert client.get(f"{X}?{RANGE}&format=docx", headers=h).status_code == 422
    assert client.get(f"{X}?date_from=2026-01-12&date_to=2026-01-10", headers=h).status_code == 422
    assert (
        client.get(
            f"{X}?date_from=2026-01-01&date_to=2026-06-01&grain=HOURLY", headers=h
        ).status_code
        == 422
    )  # hourly > 31 days
    monkeypatch.setattr(service, "MAX_EXPORT_ROWS", 1)
    r = client.get(f"{X}?entity=pbs&grain=HOURLY&{RANGE}&format=xlsx", headers=h)
    assert r.status_code == 422 and "Narrow" in r.json()["error"]["message"]


def test_export_is_audited_without_data(client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(seed)
    put(seed, w, w["fa"], w["pa"], w["aa"], 0)
    h = admin(client, conn, seed)
    client.get(f"{X}?entity=zone&grain=HOURLY&{RANGE}&format=pdf", headers=h)
    new = conn.execute(
        text(
            "SELECT new_values FROM audit_logs WHERE action='reports.export' ORDER BY id DESC LIMIT 1"
        )
    ).scalar_one()
    assert new["format"] == "pdf" and new["grain"] == "HOURLY" and new["rows"] >= 1
    assert "received" not in str(new).lower()
