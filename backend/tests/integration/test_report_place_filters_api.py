"""REP-2 step R-1a: Zone / PBS / Grid / Feeder filters on every report, against a real PostgreSQL (SAVEPOINT-isolated).

World (received_from_grid_mw values are powers of two, so every sum names exactly the feeders it contains):

    Zone ZA: PBS PA  <- FA1 (grid G1) = 1, FA2 (G2) = 2, FM (G2) = 16 on D1 (FM moves to PB on D2)
             PBS PA2 <- FC (G2) = 4
    Zone ZB: PBS PB  <- FB (G1) = 8, FD (G3) = 64, FM (G2) = 32 on D2

All entries are APPROVED, hour 0. The filters only narrow what the caller's scope allows; an id outside the scope is 404.
"""

import json
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for

API = "/api/v1/reports"
D1, D2 = "2026-01-10", "2026-01-11"
RANGE = f"date_from={D1}&date_to={D2}"
DAY1 = f"date_from={D1}&date_to={D1}"


def world(seed: Seed) -> dict[str, int]:
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    pa, pa2, pb = seed.pbs(za, "PA"), seed.pbs(za, "PA2"), seed.pbs(zb, "PB")
    g1, g2, g3 = seed.grid("G1"), seed.grid("G2"), seed.grid("G3")
    w = dict(za=za, zb=zb, pa=pa, pa2=pa2, pb=pb, g1=g1, g2=g2, g3=g3)
    u = seed.user()
    feeders = {  # code: (grid, pbs, value on D1)
        "fa1": (g1, pa, 1),
        "fa2": (g2, pa, 2),
        "fc": (g2, pa2, 4),
        "fb": (g1, pb, 8),
        "fd": (g3, pb, 64),
    }
    for code, (g, p, mw) in feeders.items():
        f = seed.feeder(g, code.upper())
        a = seed.assignment(f, p, "2025-12-01")
        seed.entry(a, f, p, u, date=D1, hour=0, status="APPROVED", received_from_grid_mw=mw)
        w[code] = f
    fm = seed.feeder(g2, "FM")
    old = seed.assignment(fm, pa, "2025-12-01", D1)
    new = seed.assignment(fm, pb, D2)
    seed.entry(old, fm, pa, u, date=D1, hour=0, status="APPROVED", received_from_grid_mw=16)
    seed.entry(new, fm, pb, u, date=D2, hour=0, status="APPROVED", received_from_grid_mw=32)
    w["fm"] = fm
    return w


def admin(client: TestClient, conn: Connection, seed: Seed) -> dict[str, str]:
    return headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")


def ok(client: TestClient, h: dict[str, str], url: str) -> dict[str, Any]:
    r = client.get(url, headers=h)
    assert r.status_code == 200, (url, r.status_code, r.text)
    return r.json()


def hourly(body: dict[str, Any]) -> dict[tuple[str, str], Decimal]:
    return {
        (r["entity_code"], r["entry_date"]): Decimal(r["received_from_grid_mw"])
        for r in body["items"]
    }


def test_place_filters_narrow_every_grouping(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    h = admin(client, conn, seed)
    q = f"{RANGE}&grain=HOURLY"

    body = ok(client, h, f"{API}/pbs?{q}&zone_id={w['za']}")
    assert hourly(body) == {("PA", D1): 19, ("PA2", D1): 4}  # FM's D2 value is PB's (ZB): out
    assert body["meta"]["filters"] == {
        "zone_id": w["za"],
        "pbs_id": None,
        "grid_id": None,
        "feeder_id": None,
        "hour_from": None,
        "hour_to": None,
    }
    # a Grid report narrowed to a Zone: only the feeders of that Zone's PBS on each date
    assert hourly(ok(client, h, f"{API}/grids?{q}&zone_id={w['za']}")) == {
        ("G1", D1): 1,
        ("G2", D1): 22,
    }
    assert hourly(ok(client, h, f"{API}/grids?{q}&zone_id={w['zb']}")) == {
        ("G1", D1): 8,
        ("G3", D1): 64,
        ("G2", D2): 32,
    }
    assert hourly(ok(client, h, f"{API}/zones?{q}&grid_id={w['g1']}")) == {
        ("ZA", D1): 1,
        ("ZB", D1): 8,
    }
    # a feeder that moved PBS stays attributed by date: never counted twice, never under the wrong PBS
    assert hourly(ok(client, h, f"{API}/pbs?{q}&feeder_id={w['fm']}")) == {
        ("PA", D1): 16,
        ("PB", D2): 32,
    }
    assert hourly(ok(client, h, f"{API}/zones?{q}&pbs_id={w['pa']}&grid_id={w['g2']}")) == {
        ("ZA", D1): 18
    }
    # filters combine as AND: PB is not in ZA
    assert ok(client, h, f"{API}/pbs?{q}&pbs_id={w['pb']}&zone_id={w['za']}")["total"] == 0
    # the older per-endpoint id keeps its meaning
    assert hourly(ok(client, h, f"{API}/grids?{q}&grid_id={w['g3']}")) == {("G3", D1): 64}
    daily = ok(client, h, f"{API}/zones?{RANGE}&grain=DAILY&grid_id={w['g2']}&zone_id={w['za']}")
    assert [
        (r["entity_code"], Decimal(r["received_from_grid_avg_mw"])) for r in daily["items"]
    ] == [("ZA", Decimal(22))]
    monthly = ok(client, h, f"{API}/pbs?{RANGE}&grain=MONTHLY&feeder_id={w['fd']}")
    assert [
        (r["entity_code"], Decimal(r["received_from_grid_max_mw"])) for r in monthly["items"]
    ] == [("PB", Decimal(64))]
    for missing in ("zone_id", "pbs_id", "grid_id", "feeder_id"):
        assert client.get(f"{API}/pbs?{q}&{missing}=987654321", headers=h).status_code == 404


def test_place_filters_on_tou_completeness_missing_and_quality(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    h = admin(client, conn, seed)

    tou = ok(client, h, f"{API}/tou?{DAY1}&entity=zone&grain=SUMMARY&grid_id={w['g1']}")
    assert {(r["entity_code"], Decimal(r["received_from_grid_avg_mw"])) for r in tou["items"]} == {
        ("ZA", Decimal(1)),
        ("ZB", Decimal(8)),
    }
    assert tou["meta"]["filters"]["grid_id"] == w["g1"]
    tou = ok(client, h, f"{API}/tou?{DAY1}&entity=grid&entity_id={w['g2']}&zone_id={w['za']}")
    assert [(r["entity_code"], Decimal(r["received_from_grid_avg_mw"])) for r in tou["items"]] == [
        ("G2", Decimal(22))
    ]
    conflict = f"{API}/tou?{DAY1}&entity=grid&entity_id={w['g1']}&grid_id={w['g2']}"
    assert client.get(conflict, headers=h).status_code == 422

    comp = ok(client, h, f"{API}/completeness?{DAY1}&group_by=pbs&zone_id={w['za']}")
    assert {
        (r["entity_code"], r["expected_periods"], r["present_periods"]) for r in comp["items"]
    } == {
        ("PA", 72, 3),  # FA1, FA2 and FM (assigned to PA through D1)
        ("PA2", 24, 1),
    }
    comp = ok(client, h, f"{API}/completeness?{DAY1}&group_by=grid&grid_id={w['g2']}")
    assert [(r["entity_code"], r["expected_periods"]) for r in comp["items"]] == [("G2", 72)]

    miss = ok(client, h, f"{API}/missing-data?{DAY1}&zone_id={w['zb']}")
    assert {r["feeder_code"] for r in miss["items"]} == {"FB", "FD"}
    miss = ok(client, h, f"{API}/missing-data?{DAY1}&grid_id={w['g2']}")
    assert {r["feeder_code"] for r in miss["items"]} == {"FA2", "FC", "FM"}
    assert miss["meta"]["filters"]["grid_id"] == w["g2"]

    dq = ok(client, h, f"{API}/data-quality?{DAY1}&zone_id={w['za']}")
    assert {(r["entity_code"], r["total_entries"]) for r in dq["items"]} == {("PA", 3), ("PA2", 1)}
    dq = ok(client, h, f"{API}/data-quality?{DAY1}&zone_id={w['za']}&grid_id={w['g1']}")
    assert [(r["entity_code"], r["total_entries"], r["expected_periods"]) for r in dq["items"]] == [
        ("PA", 1, 24)
    ]


def test_place_filters_never_widen_a_pbs_scope(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    v = headers_for(client, conn, seed, "PBS_REPORT_VIEWER", "v@example.test", w["pa"])
    q = f"{RANGE}&grain=HOURLY"

    assert hourly(ok(client, v, f"{API}/grids?{q}")) == {("G1", D1): 1, ("G2", D1): 18}
    assert hourly(ok(client, v, f"{API}/grids?{q}&zone_id={w['za']}")) == {
        ("G1", D1): 1,
        ("G2", D1): 18,  # not 22: PA2's FC is in the same Zone but not this viewer's PBS
    }
    # the moved feeder: only the dates it was this PBS's (D2 belongs to PB and stays hidden)
    assert hourly(ok(client, v, f"{API}/grids?{q}&feeder_id={w['fm']}")) == {("G2", D1): 16}
    for url in (
        f"{API}/pbs?{q}&zone_id={w['zb']}",  # another Zone
        f"{API}/pbs?{q}&pbs_id={w['pa2']}",  # another PBS of the same Zone
        f"{API}/grids?{q}&grid_id={w['g3']}",  # a Grid that never fed PA
        f"{API}/zones?{q}&feeder_id={w['fb']}",  # a feeder never assigned to PA
        f"{API}/zones?{q}&feeder_id={w['fc']}",
        f"{API}/tou?{DAY1}&zone_id={w['zb']}",
        f"{API}/completeness?{DAY1}&grid_id={w['g3']}",
        f"{API}/missing-data?{DAY1}&feeder_id={w['fb']}",
        f"{API}/data-quality?{DAY1}&pbs_id={w['pb']}",
        f"{API}/export?{DAY1}&entity=pbs&format=xlsx&zone_id={w['zb']}",
    ):
        assert client.get(url, headers=v).status_code == 404, url


def test_place_filters_never_widen_a_granted_scope(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    su = admin(client, conn, seed)
    v = headers_for(client, conn, seed, "REB_REPORT_VIEWER", "rv@example.test")
    vid = conn.execute(text("SELECT id FROM users WHERE email = 'rv@example.test'")).scalar_one()
    r = client.post(
        "/api/v1/report-viewer-access",
        headers=su,
        json={"user_id": vid, "pbs_id": w["pa2"], "reason": "regional audit"},
    )
    assert r.status_code == 201, r.text
    q = f"{RANGE}&grain=HOURLY"

    assert hourly(ok(client, v, f"{API}/pbs?{q}&zone_id={w['za']}")) == {("PA2", D1): 4}
    assert hourly(ok(client, v, f"{API}/grids?{q}&grid_id={w['g2']}")) == {("G2", D1): 4}
    for url in (
        f"{API}/pbs?{q}&zone_id={w['zb']}",
        f"{API}/pbs?{q}&pbs_id={w['pa']}",
        f"{API}/grids?{q}&grid_id={w['g1']}",
        f"{API}/grids?{q}&feeder_id={w['fa1']}",
        f"{API}/missing-data?{DAY1}&feeder_id={w['fm']}",
    ):
        assert client.get(url, headers=v).status_code == 404, url


def test_export_takes_the_filters_and_audits_them(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    h = admin(client, conn, seed)
    r = client.get(
        f"{API}/export?{DAY1}&entity=pbs&grain=HOURLY&format=xlsx&zone_id={w['za']}&grid_id={w['g2']}",
        headers=h,
    )
    assert r.status_code == 200, r.text
    raw = conn.execute(
        text(
            "SELECT new_values FROM audit_logs WHERE action = 'reports.export' ORDER BY id DESC LIMIT 1"
        )
    ).scalar_one()
    logged = raw if isinstance(raw, dict) else json.loads(raw)
    assert logged["filters"] == {
        "zone_id": w["za"],
        "pbs_id": None,
        "grid_id": w["g2"],
        "feeder_id": None,
        "hour_from": None,
        "hour_to": None,
    }
    assert logged["rows"] == 2  # PA (FA2 + FM) and PA2 (FC)
