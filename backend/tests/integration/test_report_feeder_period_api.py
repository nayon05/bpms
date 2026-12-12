"""REP-2 step R-3 against a real PostgreSQL (SAVEPOINT-isolated): the Feeder report level and the Whole-period detail.

A feeder's rows cover only the hours attributed to a PBS the caller may read (a feeder that moved PBS shows each PBS's dates to
that PBS only, never counted twice). A whole-period row is built from the same hourly rows as Daily, so it agrees with Daily.
"""

from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for
from tests.integration.test_report_place_filters_api import D1, D2, RANGE, admin, ok, world
from tests.integration.test_reports_api import put
from tests.integration.test_reports_api import world as small_world

API = "/api/v1/reports"


def by_code_date(body: dict[str, Any]) -> dict[tuple[str, str], Decimal]:
    return {
        (r["entity_code"], r["entry_date"]): Decimal(r["received_from_grid_mw"])
        for r in body["items"]
    }


def test_feeder_level_reports_each_feeder_within_the_scope(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    su = admin(client, conn, seed)
    q = f"{RANGE}&grain=HOURLY"
    assert by_code_date(ok(client, su, f"{API}/feeders?{q}")) == {
        ("FA1", D1): 1,
        ("FA2", D1): 2,
        ("FB", D1): 8,
        ("FC", D1): 4,
        ("FD", D1): 64,
        ("FM", D1): 16,
        ("FM", D2): 32,
    }
    assert by_code_date(ok(client, su, f"{API}/feeders?{q}&zone_id={w['za']}")) == {
        ("FA1", D1): 1,
        ("FA2", D1): 2,
        ("FC", D1): 4,
        ("FM", D1): 16,  # D2 belongs to PB in Zone ZB
    }
    period = ok(client, su, f"{API}/feeders?{RANGE}&grain=PERIOD&feeder_id={w['fm']}")["items"]
    assert [
        (r["entity_code"], r["days_reporting"], Decimal(r["received_from_grid_max_mw"]))
        for r in period
    ] == [
        ("FM", 2, Decimal(32))  # one feeder, both PBS's dates, counted once
    ]

    # REP-2-Q5: a PBS report viewer gets its own PBS's feeders, and only the hours attributed to its PBS
    v = headers_for(client, conn, seed, "PBS_REPORT_VIEWER", "fv@example.test", w["pa"])
    assert by_code_date(ok(client, v, f"{API}/feeders?{q}")) == {
        ("FA1", D1): 1,
        ("FA2", D1): 2,
        ("FM", D1): 16,
    }
    for url in (
        f"{API}/feeders?{q}&feeder_id={w['fb']}",
        f"{API}/feeders?{q}&pbs_id={w['pb']}",
        f"{API}/tou?{RANGE}&entity=feeder&entity_id={w['fc']}",
        f"{API}/export?{RANGE}&entity=feeder&format=xlsx&entity_id={w['fd']}",
    ):
        assert client.get(url, headers=v).status_code == 404, url
    tou = ok(client, v, f"{API}/tou?{RANGE}&entity=feeder&grain=SUMMARY")
    assert {(r["entity_code"], Decimal(r["received_from_grid_avg_mw"])) for r in tou["items"]} == {
        ("FA1", Decimal(1)),
        ("FA2", Decimal(2)),
        ("FM", Decimal(16)),
    }
    r = client.get(f"{API}/export?{RANGE}&entity=feeder&grain=HOURLY&format=xlsx", headers=v)
    assert r.status_code == 200, r.text
    logged = conn.execute(
        text(
            "SELECT new_values FROM audit_logs WHERE action = 'reports.export' ORDER BY id DESC LIMIT 1"
        )
    ).scalar_one()
    assert logged["rows"] == 3  # FA1, FA2 and FM's D1 hour: never PB's FM hour


def test_whole_period_agrees_with_daily_and_respects_an_hour_filter(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = small_world(seed)
    zero = dict(local_generation_mw=0, loadshed_mw=0, loss_mw=0)  # official demand = received
    put(seed, w, w["fa"], w["pa"], w["aa"], 0, day="2026-01-10", received_from_grid_mw=10, **zero)
    put(seed, w, w["fa"], w["pa"], w["aa"], 0, day="2026-01-11", received_from_grid_mw=20, **zero)
    put(seed, w, w["fa"], w["pa"], w["aa"], 1, day="2026-01-11", received_from_grid_mw=30, **zero)
    put(seed, w, w["fb"], w["pb"], w["ab"], 5, day="2026-01-10", received_from_grid_mw=7, **zero)
    h = admin(client, conn, seed)
    rng = "date_from=2026-01-10&date_to=2026-01-11"

    body = ok(client, h, f"{API}/pbs?{rng}&grain=PERIOD")
    assert body["meta"]["grain"] == "PERIOD" and body["total"] == 2
    pa = next(r for r in body["items"] if r["entity_code"] == "PA")
    assert (pa["days_reporting"], pa["hours_reporting"], pa["entries_count"]) == (2, 3, 3)
    assert Decimal(pa["received_from_grid_avg_mw"]) == Decimal("20.000")  # (10 + 20 + 30) / 3 hours
    assert Decimal(pa["received_from_grid_max_mw"]) == 30
    assert (Decimal(pa["peak_demand_mw"]), pa["peak_demand_date"], pa["peak_demand_hour"]) == (
        Decimal(30),
        "2026-01-11",
        1,
    )
    daily = [
        r
        for r in ok(client, h, f"{API}/pbs?{rng}&grain=DAILY")["items"]
        if r["entity_code"] == "PA"
    ]
    assert pa["hours_reporting"] == sum(r["hours_reporting"] for r in daily)
    assert pa["entries_count"] == sum(r["entries_count"] for r in daily)
    assert Decimal(pa["peak_demand_mw"]) == max(Decimal(r["peak_demand_mw"]) for r in daily)

    windowed = ok(client, h, f"{API}/pbs?{rng}&grain=PERIOD&pbs_id={w['pa']}&hour_from=0")
    row = windowed["items"][0]
    assert (Decimal(row["peak_demand_mw"]), row["peak_demand_date"], row["peak_demand_hour"]) == (
        Decimal(20),
        "2026-01-11",
        0,
    )
    zones = ok(client, h, f"{API}/zones?{rng}&grain=PERIOD")["items"]
    assert {(r["entity_code"], r["hours_reporting"]) for r in zones} == {("ZA", 3), ("ZB", 1)}

    too_long = client.get(
        f"{API}/pbs?date_from=2025-01-01&date_to=2026-01-02&grain=PERIOD", headers=h
    )
    assert too_long.status_code == 422
    r = client.get(f"{API}/export?{rng}&entity=pbs&grain=PERIOD&format=pdf", headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
