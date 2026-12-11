"""Task 10 stage 10f end to end against a real PostgreSQL: a PBS on a 06:00 / 30-minute / hour-ENDING schedule, set up only
through the API, beside a PBS on the standard grid in the same Zone.

Schedule administration -> effective schedule -> bulk writes by period start (what the CSV import sends) -> workflow ->
reports (GATE-2 hourly means) -> forecasting dataset. NOW = 2026-11-02 12:10 Asia/Dhaka (06:10Z).
"""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection
from sqlalchemy.orm import Session

from app.ml.dataset import DatasetConfig
from app.ml.extract import build_dataset
from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for

API = "/api/v1"
NOW = datetime(2026, 11, 2, 6, 10, tzinfo=UTC)
REASON = "meter link was down for hours"
PROFILE = {
    "timezone": "Asia/Dhaka",
    "day_start": "06:00",
    "period_minutes": 30,
    "period_convention": "ENDING",
    "grace_minutes": 15,
    "late_entry_policy": "ALLOW_REASON",
}


@pytest.fixture
def clock(monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr("app.features.data_entry.service.server_now", lambda db: NOW)


def _vals(r: int) -> dict[str, str]:
    return {
        "received_from_grid_mw": str(r),
        "local_generation_mw": "100",
        "loadshed_mw": "10",
        "loss_mw": "5",
    }


def _approve(client: TestClient, op: dict[str, str], adm: dict[str, str], entry_id: int) -> None:
    e = client.get(f"{API}/entries/{entry_id}", headers=op).json()
    s = client.post(
        f"{API}/entries/{entry_id}/transitions",
        headers=op,
        json={"action": "SUBMIT", "version": e["version"]},
    )
    assert s.status_code == 200, s.text
    a = client.post(
        f"{API}/entries/{entry_id}/transitions",
        headers=adm,
        json={"action": "APPROVE", "version": s.json()["version"]},
    )
    assert a.status_code == 200, a.text


def test_a_06_00_30_minute_ending_pbs_end_to_end_beside_a_standard_pbs(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    z = seed.zone("ZE")
    pg, ps = seed.pbs(z, "PGATE"), seed.pbs(z, "PSTD")
    grid = seed.grid("GE")
    fg, fs = seed.feeder(grid, "FGATE"), seed.feeder(grid, "FSTD")
    seed.assignment(fg, pg, "2020-01-01")
    seed.assignment(fs, ps, "2020-01-01")
    seed.schedule(ps)  # the standard grid, as before Task 10

    # ---- schedule administration (Super Admin): the GATE-1 profile is accepted and assigned ----------------------------------
    sup = headers_for(client, conn, seed, "SUPER_ADMIN", "e2e-sup@example.test")
    sched = client.post(
        f"{API}/operational-schedules", headers=sup, json={"schedule_key": "HALF-0600-ENDING"}
    )
    assert sched.status_code == 201, sched.text
    ver = client.post(
        f"{API}/operational-schedules/{sched.json()['id']}/versions", headers=sup, json=PROFILE
    )
    assert ver.status_code == 201, ver.text
    first = client.post(
        f"{API}/pbs-operational-assignments",
        headers=sup,
        json={
            "pbs_id": pg,
            "schedule_version_id": ver.json()["id"],
            "effective_from": "2020-01-01",
        },
    )
    assert first.status_code == 201, first.text  # first assignment of a PBS without entries

    # ---- the entry screen: 48 periods from 06:00, labelled by their end -------------------------------------------------------
    op_g = headers_for(client, conn, seed, "PBS_OPERATOR", "e2e-opg@example.test", pg)
    eff = client.get(f"{API}/operational-time/effective?on=2026-11-01", headers=op_g).json()
    assert len(eff["periods"]) == 48 and eff["schedule"]["period_convention"] == "ENDING"
    assert (eff["periods"][0]["label"], eff["periods"][-1]["label"]) == ("06:30", "06:00")
    assert datetime.fromisoformat(eff["periods"][-1]["end_at"]) == datetime(
        2026, 11, 2, 0, 0, tzinfo=UTC
    )

    # ---- bulk writes by period start (what the CSV import sends for this PBS) -------------------------------------------------
    items = [
        {
            "feeder_id": fg,
            "entry_date": "2026-11-01",
            "period_start_at": "2026-11-01T07:00:00+06:00",
            **_vals(10),
        },
        {
            "feeder_id": fg,
            "entry_date": "2026-11-01",
            "period_start_at": "2026-11-01T01:30:00Z",
            **_vals(20),
        },  # 07:30 Dhaka
        {
            "feeder_id": fg,
            "entry_date": "2026-11-01",
            "period_start_at": "2026-11-01T08:00:00+06:00",
            **_vals(9),
        },  # 08:30 missing
        {
            "feeder_id": fg,
            "entry_date": "2026-11-01",
            "entry_hour": 9,
            **_vals(1),
        },  # no hour labels here
        {
            "feeder_id": fg,
            "entry_date": "2026-11-02",
            "period_start_at": "2026-11-01T07:00:00+06:00",
            **_vals(1),
        },  # wrong date
    ]
    bulk = client.put(
        f"{API}/entries/bulk", headers=op_g, json={"late_reason": REASON, "items": items}
    )
    assert bulk.status_code == 200, bulk.text
    res = bulk.json()["results"]
    assert [r["outcome"] for r in res] == [
        "created",
        "created",
        "created",
        "rejected",
        "rejected",
    ], res
    assert (
        res[3]["error"]["code"] == "period_invalid" and res[4]["error"]["code"] == "period_invalid"
    )
    rows = client.get(
        f"{API}/entries?pbs_id={pg}&date_from=2026-11-01&date_to=2026-11-01", headers=op_g
    ).json()["items"]
    assert [(r["entry_hour"], r["period_number"], r["is_late"]) for r in rows] == [
        (None, 3, True),
        (None, 4, True),
        (None, 5, True),
    ]

    op_s = headers_for(client, conn, seed, "PBS_OPERATOR", "e2e-ops@example.test", ps)
    std = client.put(
        f"{API}/entries/bulk",
        headers=op_s,
        json={
            "late_reason": REASON,
            "items": [{"feeder_id": fs, "entry_date": "2026-11-01", "entry_hour": 7, **_vals(6)}],
        },
    )
    assert std.json()["results"][0]["outcome"] == "created", std.text
    std_id = std.json()["results"][0]["entry_id"]

    # ---- workflow: only approved values count (the eligibility policy in force) -----------------------------------------------
    adm_g = headers_for(client, conn, seed, "PBS_ADMIN", "e2e-adg@example.test", pg)
    adm_s = headers_for(client, conn, seed, "PBS_ADMIN", "e2e-ads@example.test", ps)
    for r in rows:
        _approve(client, op_g, adm_g, r["id"])
    _approve(client, op_s, adm_s, std_id)

    # ---- reports: the 07:00 clock hour of PGATE is the mean of its two halves; 08:00 has only one half ------------------------
    pbs = client.get(
        f"{API}/reports/pbs?date_from=2026-11-01&date_to=2026-11-01&grain=HOURLY", headers=sup
    ).json()["items"]
    by = {(r["entity_code"], r["entry_hour"]): r for r in pbs}
    g7 = by[("PGATE", 7)]
    assert (
        Decimal(g7["received_from_grid_mw"]) == Decimal("15.000") and g7["feeders_reporting"] == 1
    )
    assert Decimal(g7["official_demand_mw"]) == Decimal("130.000")  # 15 + 100 + 10 + 5
    assert (by[("PGATE", 8)]["feeders_reporting"], by[("PGATE", 8)]["partial_feeder_hours"]) == (
        0,
        1,
    )
    assert Decimal(by[("PSTD", 7)]["received_from_grid_mw"]) == Decimal("6.000")
    zone = client.get(
        f"{API}/reports/zones?date_from=2026-11-01&date_to=2026-11-01&grain=HOURLY", headers=sup
    ).json()["items"]
    z7 = next(r for r in zone if r["entry_hour"] == 7)
    assert Decimal(z7["received_from_grid_mw"]) == Decimal(
        "21.000"
    )  # same clock hour: 15 + 6, never 10 + 20 + 6

    # ---- forecasting dataset: hourly, the PBS's own day, the same mean --------------------------------------------------------
    cfg = DatasetConfig(
        target_spec={"type": "COLUMN", "column": "received_from_grid_mw"},
        feeder_aggregation="SUM",
        eligible_statuses=("APPROVED",),
        hour_convention="HOUR_BEGINNING",
    )
    data = build_dataset(
        Session(bind=conn),
        cfg,
        [pg, ps],
        date(2026, 11, 1),
        date(2026, 11, 1),
        datetime(2030, 1, 1, tzinfo=UTC),
    ).frame
    gate = data[data.pbs_id == pg]
    assert len(gate) == 24 and str(gate.ts.iloc[0]) == "2026-11-01 06:00:00+06:00"
    seven = gate[gate.ts.astype(str) == "2026-11-01 07:00:00+06:00"].iloc[0]
    assert (seven.value, seven.status) == (15.0, "COMPLETE")
    eight = gate[gate.ts.astype(str) == "2026-11-01 08:00:00+06:00"].iloc[0]
    assert eight.status == "MISSING"
    stdf = data[data.pbs_id == ps]
    assert len(stdf) == 24 and str(stdf.ts.iloc[0]) == "2026-11-01 00:00:00+06:00"
