"""REP-2 step R-1b: the hour filter (hour_from / hour_to) on every report, against a real PostgreSQL (SAVEPOINT-isolated).

An hour is the Asia/Dhaka clock hour of the period START (the same rule as Entry review). Averages, maxima, the highest official
demand and completeness cover the selected hours only; completeness expects only the periods that start inside the window.
"""

from decimal import Decimal
from io import BytesIO
from typing import Any

import openpyxl
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed
from tests.integration.test_gate_reports_api import _admin, _period, _world
from tests.integration.test_reports_api import admin, put, world

API = "/api/v1/reports"
D1 = "2026-01-10"
DAY = f"date_from={D1}&date_to={D1}"
WINDOW_WARNING = "An hour filter is applied"


def ok(client: TestClient, h: dict[str, str], url: str) -> dict[str, Any]:
    r = client.get(url, headers=h)
    assert r.status_code == 200, (url, r.status_code, r.text)
    return r.json()


def standard_day(seed: Seed) -> dict[str, Any]:
    """FA (PBS PA) has every hour of D1 with all four components, official demand = hour + 1 MW; FB (PB) has only hour 8."""
    w = world(seed)
    for hour in range(24):
        put(
            seed,
            w,
            w["fa"],
            w["pa"],
            w["aa"],
            hour,
            received_from_grid_mw=hour + 1,
            local_generation_mw=0,
            loadshed_mw=0,
            loss_mw=0,
        )
    put(seed, w, w["fb"], w["pb"], w["ab"], 8, received_from_grid_mw=100)
    return w


def test_entity_and_tou_reports_cover_only_the_selected_hours(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = standard_day(seed)
    h = admin(client, conn, seed)

    body = ok(client, h, f"{API}/pbs?{DAY}&grain=HOURLY&hour_from=8&hour_to=9")
    assert [(r["entity_code"], r["entry_hour"]) for r in body["items"]] == [
        ("PA", 8),
        ("PA", 9),
        ("PB", 8),
    ]
    assert body["meta"]["filters"]["hour_from"] == 8 and body["meta"]["filters"]["hour_to"] == 9
    assert any(x.startswith(WINDOW_WARNING) for x in body["meta"]["warnings"])
    whole = ok(client, h, f"{API}/pbs?{DAY}&grain=HOURLY")
    assert whole["total"] == 25 and not any(
        x.startswith(WINDOW_WARNING) for x in whole["meta"]["warnings"]
    )
    # one bound alone = that hour; from > to wraps past midnight
    one = ok(client, h, f"{API}/pbs?{DAY}&grain=HOURLY&pbs_id={w['pa']}&hour_to=5")
    assert [r["entry_hour"] for r in one["items"]] == [5]
    wrap = ok(client, h, f"{API}/pbs?{DAY}&grain=HOURLY&pbs_id={w['pa']}&hour_from=23&hour_to=1")
    assert [r["entry_hour"] for r in wrap["items"]] == [0, 1, 23]

    grid = ok(client, h, f"{API}/grids?{DAY}&grain=DAILY&hour_from=8&hour_to=9")["items"][0]
    assert grid["hours_reporting"] == 2  # hour 8 = 9 + 100, hour 9 = 10
    assert Decimal(grid["received_from_grid_avg_mw"]) == Decimal("59.500")
    assert Decimal(grid["received_from_grid_peak_mw"]) == 109
    # REP-2-Q1: inside a window the highest official demand is the highest hour of the window, not the day's peak
    pa = ok(client, h, f"{API}/pbs?{DAY}&grain=DAILY&pbs_id={w['pa']}&hour_from=8&hour_to=9")
    row = pa["items"][0]
    assert (Decimal(row["peak_demand_mw"]), row["peak_demand_hour"]) == (Decimal(10), 9)
    day = ok(client, h, f"{API}/pbs?{DAY}&grain=DAILY&pbs_id={w['pa']}")["items"][0]
    assert (Decimal(day["peak_demand_mw"]), day["peak_demand_hour"]) == (Decimal(24), 23)
    month = ok(client, h, f"{API}/pbs?{DAY}&grain=MONTHLY&pbs_id={w['pa']}&hour_from=8&hour_to=9")
    assert month["items"][0]["hours_reporting"] == 2

    tou = ok(client, h, f"{API}/tou?{DAY}&grain=HOUR_OF_DAY&entity=pbs&hour_from=8&hour_to=9")
    assert {(r["entity_code"], r["hour_of_day"]) for r in tou["items"]} == {
        ("PA", 8),
        ("PA", 9),
        ("PB", 8),
    }
    assert tou["meta"]["filters"]["hour_to"] == 9
    assert any(x.startswith(WINDOW_WARNING) for x in tou["meta"]["warnings"])


def test_completeness_missing_and_quality_expect_only_the_periods_of_the_window(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    standard_day(seed)
    h = admin(client, conn, seed)
    hours = "hour_from=8&hour_to=9"

    comp = ok(client, h, f"{API}/completeness?{DAY}&group_by=pbs&{hours}")
    assert {
        (r["entity_code"], r["expected_periods"], r["present_periods"]) for r in comp["items"]
    } == {
        ("PA", 2, 2),
        ("PB", 2, 1),
    }
    miss = ok(client, h, f"{API}/missing-data?{DAY}&{hours}")
    assert miss["total"] == 1
    row = miss["items"][0]
    assert row["feeder_code"] == "FB"
    assert (row["periods_expected"], row["periods_present"], row["periods_missing"]) == (2, 1, 1)
    assert row["missing_periods"] == [10] and row["missing_periods_compact"] == "09:00-10:00"
    assert ok(client, h, f"{API}/missing-data?{DAY}")["total"] == 1  # FB's 23 other hours too
    assert ok(client, h, f"{API}/missing-data?{DAY}")["items"][0]["periods_missing"] == 23

    dq = ok(client, h, f"{API}/data-quality?{DAY}&{hours}")
    assert {(r["entity_code"], r["total_entries"], r["expected_periods"]) for r in dq["items"]} == {
        ("PA", 2, 2),
        ("PB", 1, 2),
    }


def test_a_sub_hour_grid_starting_at_six_counts_its_own_periods_in_the_window(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = _world(seed, conn)  # PH: 30-minute periods from 06:00 (F1, F2); PS: the standard grid (F3)
    # operational date D1 of PH: periods 9 and 10 start at 10:00 and 10:30
    _period(conn, w, "f1", w["half"], D1, 9, 360, 30)
    _period(conn, w, "f1", w["half"], D1, 10, 360, 30)
    _period(conn, w, "f2", w["half"], D1, 9, 360, 30)
    h = _admin(client, conn, seed)

    comp = ok(client, h, f"{API}/completeness?{DAY}&group_by=pbs&hour_from=10")
    assert {
        (r["entity_code"], r["expected_periods"], r["present_periods"]) for r in comp["items"]
    } == {
        ("PH", 4, 3),  # two feeders x two half-hours
        ("PS", 1, 0),
    }
    miss = ok(client, h, f"{API}/missing-data?{DAY}&pbs_id={w['ph']}&hour_from=10")
    assert [
        (r["feeder_code"], r["missing_periods"], r["periods_expected"]) for r in miss["items"]
    ] == [("F2", [10], 2)]
    hourly = ok(client, h, f"{API}/pbs?{DAY}&grain=HOURLY&pbs_id={w['ph']}&hour_from=10")["items"]
    assert [
        (r["entry_hour"], r["feeders_reporting"], r["partial_feeder_hours"]) for r in hourly
    ] == [
        (10, 1, 1)  # F2's hour is partial: excluded, never half-filled (GATE-2)
    ]
    assert (
        ok(client, h, f"{API}/pbs?{DAY}&grain=HOURLY&pbs_id={w['ph']}&hour_from=11")["total"] == 0
    )
    # hours 5 and 6 of operational date D1: 06:00-06:59 on D1 (periods 1, 2) and 05:00-05:59 the next morning (47, 48)
    both = ok(client, h, f"{API}/missing-data?{DAY}&feeder_id={w['f1']}&hour_from=5&hour_to=6")
    assert both["items"][0]["missing_periods"] == [1, 2, 47, 48]
    assert both["items"][0]["periods_expected"] == 4


def test_hour_bounds_are_validated_and_the_export_labels_and_audits_the_window(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    standard_day(seed)
    h = admin(client, conn, seed)
    for path in (
        "pbs?",
        "grids?",
        "zones?",
        "tou?",
        "completeness?",
        "missing-data?",
        "data-quality?",
        "export?format=xlsx&",
    ):
        for bad in ("hour_from=24", "hour_to=-1", "hour_from=x"):
            assert client.get(f"{API}/{path}{DAY}&{bad}", headers=h).status_code == 422, (path, bad)

    r = client.get(
        f"{API}/export?{DAY}&entity=pbs&grain=DAILY&format=xlsx&hour_from=8&hour_to=9", headers=h
    )
    assert r.status_code == 200, r.text
    ws = openpyxl.load_workbook(BytesIO(r.content)).active
    values = [c.value for row in ws.iter_rows() for c in row if c.value is not None]
    assert "Highest in selected hours" in values and "Peak demand (official)" not in values
    assert any(isinstance(v, str) and v.startswith("Hours: 08:00 to 09:59") for v in values)
    raw = conn.execute(
        text(
            "SELECT new_values FROM audit_logs WHERE action = 'reports.export' ORDER BY id DESC LIMIT 1"
        )
    ).scalar_one()
    assert (raw["filters"]["hour_from"], raw["filters"]["hour_to"]) == (8, 9)
