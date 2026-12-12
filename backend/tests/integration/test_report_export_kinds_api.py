"""REP-2 step R-4 against a real PostgreSQL (SAVEPOINT-isolated): a full download of every report kind as Excel, PDF or CSV.

Each file holds exactly the rows of the JSON report for the same filters and scope, says which filters and which reach it was made
with, keeps the caveats, refuses more rows than the format's limit (REP-2-Q4) and is audited without any measured value.
"""

import csv
from io import BytesIO, StringIO

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from app.features.reports import service
from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for
from tests.integration.test_reports_api import RANGE, admin, put, world

X = "/api/v1/reports/export"
API = "/api/v1/reports"
D1 = "2026-01-10"
DAY = f"date_from={D1}&date_to={D1}"


def last_audit(conn: Connection) -> dict:  # type: ignore[type-arg]
    return conn.execute(
        text(
            "SELECT new_values FROM audit_logs WHERE action = 'reports.export' ORDER BY id DESC LIMIT 1"
        )
    ).scalar_one()


def csv_rows(body: bytes) -> list[list[str]]:
    assert body.startswith("﻿".encode())  # Excel reads the encoding from the BOM
    return list(csv.reader(StringIO(body.decode("utf-8-sig"))))


def data_rows(rows: list[list[str]]) -> list[list[str]]:
    """The rows after the header row (the caveat lines all start with '#')."""
    body = [r for r in rows if r and not r[0].startswith("#")]
    return body[1:]


def standard(seed: Seed):  # type: ignore[no-untyped-def]
    w = world(seed)
    for hour in (0, 1, 8, 9):
        put(seed, w, w["fa"], w["pa"], w["aa"], hour)
    put(seed, w, w["fb"], w["pb"], w["ab"], 8)
    return w


def test_every_kind_downloads_the_rows_of_its_report_in_each_format(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    standard(seed)
    h = admin(client, conn, seed)
    cases = [
        (
            "kind=tou&entity=zone&tou_grain=HOUR_OF_DAY",
            f"{API}/tou?{DAY}&entity=zone&grain=HOUR_OF_DAY",
        ),
        ("kind=completeness&group_by=grid", f"{API}/completeness?{DAY}&group_by=grid"),
        ("kind=missing", f"{API}/missing-data?{DAY}"),
        ("kind=quality", f"{API}/data-quality?{DAY}"),
        ("kind=entity&entity=feeder&grain=HOURLY", f"{API}/feeders?{DAY}&grain=HOURLY"),
    ]
    for query, json_url in cases:
        expected = client.get(f"{json_url}&limit=200", headers=h).json()["total"]
        assert expected >= 1, query
        r = client.get(f"{X}?{DAY}&{query}&format=csv", headers=h)
        assert r.status_code == 200, (query, r.text)
        assert r.headers["content-type"].startswith("text/csv")
        assert r.headers["cache-control"] == "no-store"
        assert len(data_rows(csv_rows(r.content))) == expected, query
        assert last_audit(conn)["rows"] == expected
        x = client.get(f"{X}?{DAY}&{query}&format=xlsx", headers=h)
        assert x.status_code == 200, (query, x.text)
        wb = openpyxl.load_workbook(BytesIO(x.content))
        assert wb.sheetnames == ["Report", "About"]
        assert any("Filters: none" in str(c.value) for c in wb["About"]["A"])
        pdf = client.get(f"{X}?{DAY}&{query}&format=pdf", headers=h)
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF"), query

    tou = csv_rows(
        client.get(
            f"{X}?{DAY}&kind=tou&entity=zone&tou_grain=HOUR_OF_DAY&format=csv", headers=h
        ).content
    )
    assert any(r and r[0].startswith("# Holiday calendar revision") for r in tou)
    header = next(r for r in tou if r and not r[0].startswith("#"))
    assert header[:5] == ["Code", "Name", "Hour", "Day type", "TOU category"]
    miss = csv_rows(client.get(f"{X}?{DAY}&kind=missing&format=csv", headers=h).content)
    assert next(r for r in miss if r and not r[0].startswith("#"))[0] == "Date"


def test_the_file_names_its_filters_and_reach_and_the_name_carries_them(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = standard(seed)
    h = admin(client, conn, seed)
    r = client.get(
        f"{X}?{DAY}&kind=entity&entity=pbs&grain=DAILY&format=csv&zone_id={w['za']}&hour_from=8&hour_to=9",
        headers=h,
    )
    assert r.status_code == 200, r.text
    lines = [row[0] for row in csv_rows(r.content) if row and row[0].startswith("#")]
    assert "# Filters: Zone ZA, 08:00 to 09:59" in lines
    assert "# Data you may read: all PBS" in lines
    assert any(line.startswith("# Hours: 08:00 to 09:59") for line in lines)
    assert any(line.startswith("# Warning: An hour filter is applied") for line in lines)
    assert (
        'filename="bpms-pbs-daily-zone-ZA-h8-9-2026-01-10-2026-01-10.csv"'
        in r.headers["content-disposition"]
    )
    head = next(row for row in csv_rows(r.content) if row and not row[0].startswith("#"))
    assert "Highest in selected hours" in head and "Peak demand (official)" not in head  # Q1

    v = headers_for(client, conn, seed, "PBS_REPORT_VIEWER", "xv@example.test", w["pa"])
    mine = csv_rows(client.get(f"{X}?{DAY}&kind=quality&format=csv", headers=v).content)
    assert "# Data you may read: PBS PA only (Grid and Zone figures include only its feeders)" in [
        row[0] for row in mine if row
    ]
    assert [row[0] for row in data_rows(mine)] == ["PA"]  # never PB
    for url in (
        f"{X}?{DAY}&kind=missing&format=csv&feeder_id={w['fb']}",
        f"{X}?{DAY}&kind=completeness&format=xlsx&zone_id={w['zb']}",
        f"{X}?{DAY}&kind=tou&format=pdf&entity=pbs&entity_id={w['pb']}",
    ):
        assert client.get(url, headers=v).status_code == 404, url


def test_text_that_looks_like_a_formula_stays_text_in_the_csv(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    z = seed.zone("=ZX")
    p = seed.pbs(z, "+PX")
    f = seed.feeder(seed.grid("@GX"), "-FX")
    a = seed.assignment(f, p, "2025-12-01")
    seed.entry(a, f, p, seed.user(), date=D1, hour=0, status="APPROVED", received_from_grid_mw=5)
    h = admin(client, conn, seed)
    rows = data_rows(
        csv_rows(
            client.get(
                f"{X}?{DAY}&kind=entity&entity=zone&grain=DAILY&format=csv", headers=h
            ).content
        )
    )
    assert rows[0][:2] == ["'=ZX", "'=ZX"]
    miss = data_rows(csv_rows(client.get(f"{X}?{DAY}&kind=missing&format=csv", headers=h).content))
    assert miss[0][1:4] == ["'+PX", "'@GX", "'-FX"]


def test_each_format_has_its_row_limit_and_every_download_is_audited_without_values(
    client: TestClient, conn: Connection, seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    standard(seed)
    h = admin(client, conn, seed)
    assert (service.MAX_CSV_ROWS, service.MAX_EXPORT_ROWS, service.MAX_PDF_ROWS) == (
        200_000,
        20_000,
        5_000,
    )
    monkeypatch.setattr(service, "MAX_CSV_ROWS", 1)
    monkeypatch.setattr(service, "MAX_PDF_ROWS", 1)
    r = client.get(f"{X}?{DAY}&kind=missing&format=csv", headers=h)
    assert r.status_code == 422 and "CSV limit is 1" in r.json()["error"]["message"]
    r = client.get(f"{X}?{DAY}&kind=quality&format=pdf", headers=h)
    assert r.status_code == 422 and "use Excel or CSV" in r.json()["error"]["message"]
    assert client.get(f"{X}?{DAY}&kind=quality&format=xlsx", headers=h).status_code == 200
    before = conn.execute(
        text("SELECT count(*) FROM audit_logs WHERE action = 'reports.export'")
    ).scalar_one()
    assert client.get(f"{X}?{DAY}&kind=missing&format=csv", headers=h).status_code == 422
    after = conn.execute(
        text("SELECT count(*) FROM audit_logs WHERE action = 'reports.export'")
    ).scalar_one()
    assert after == before  # a refused download wrote no file and no audit row

    monkeypatch.setattr(service, "MAX_CSV_ROWS", 200_000)
    r = client.get(
        f"{X}?{RANGE}&kind=tou&entity=grid&tou_grain=DAILY&format=csv&hour_from=8", headers=h
    )
    assert r.status_code == 200, r.text
    logged = last_audit(conn)
    assert (logged["kind"], logged["format"], logged["grain"], logged["entity"]) == (
        "tou",
        "csv",
        "DAILY",
        "grid",
    )
    assert logged["filters"]["hour_from"] == 8 and logged["rows"] >= 1
    assert "received" not in str(logged).lower() and "10.000" not in str(logged)
    for bad in (
        "kind=everything",
        "format=docx",
        "tou_grain=YEARLY&kind=tou",
        "group_by=feeder&kind=completeness",
    ):
        assert client.get(f"{X}?{DAY}&{bad}", headers=h).status_code == 422, bad
