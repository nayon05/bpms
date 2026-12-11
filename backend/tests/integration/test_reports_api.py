"""Reports and data quality against a real PostgreSQL (SAVEPOINT-isolated)."""

from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for

API = "/api/v1/reports"
D1, D2 = "2026-01-10", "2026-01-11"
RANGE = f"date_from={D1}&date_to={D2}"


def world(seed: Seed):  # type: ignore[no-untyped-def]
    """One grid whose feeders serve two PBS in two zones."""
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    pa, pb = seed.pbs(za, "PA"), seed.pbs(zb, "PB")
    g = seed.grid("G1")
    fa, fb = seed.feeder(g, "FA"), seed.feeder(g, "FB")
    aa = seed.assignment(fa, pa, "2025-12-01")
    ab = seed.assignment(fb, pb, "2025-12-01")
    return dict(za=za, zb=zb, pa=pa, pb=pb, g=g, fa=fa, fb=fb, aa=aa, ab=ab, u=seed.user())


def put(seed: Seed, w, feeder, pbs, assignment, hour, day=D1, status="APPROVED", **vals):  # type: ignore[no-untyped-def]
    vals.setdefault("received_from_grid_mw", 10)
    vals.setdefault("demand_mw", 12)
    return seed.entry(assignment, feeder, pbs, w["u"], date=day, hour=hour, status=status, **vals)


def admin(client, conn, seed):  # type: ignore[no-untyped-def]
    return headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")


def test_grid_spanning_zones_splits_without_double_counting(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    put(seed, w, w["fa"], w["pa"], w["aa"], 0, received_from_grid_mw=10)
    put(seed, w, w["fb"], w["pb"], w["ab"], 0, received_from_grid_mw=5)
    h = admin(client, conn, seed)
    grid = client.get(f"{API}/grids?{RANGE}&grain=HOURLY", headers=h).json()
    assert grid["total"] == 1 and Decimal(grid["items"][0]["received_from_grid_mw"]) == 15
    assert grid["items"][0]["feeders_reporting"] == 2 and grid["meta"]["warnings"]
    zones = client.get(f"{API}/zones?{RANGE}&grain=HOURLY", headers=h).json()["items"]
    by_zone = {z["entity_code"]: Decimal(z["received_from_grid_mw"]) for z in zones}
    assert by_zone == {"ZA": Decimal(10), "ZB": Decimal(5)}
    assert sum(by_zone.values()) == Decimal(15)  # zone totals add up to the grid total
    pbs = {
        r["entity_code"]: Decimal(r["received_from_grid_mw"])
        for r in client.get(f"{API}/pbs?{RANGE}&grain=HOURLY", headers=h).json()["items"]
    }
    assert pbs == {"PA": Decimal(10), "PB": Decimal(5)}


def test_status_eligibility_default_and_override(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    put(seed, w, w["fa"], w["pa"], w["aa"], 0, status="APPROVED", received_from_grid_mw=10)
    put(seed, w, w["fa"], w["pa"], w["aa"], 1, status="DRAFT", received_from_grid_mw=99)
    put(seed, w, w["fa"], w["pa"], w["aa"], 2, status="SUBMITTED", received_from_grid_mw=98)
    h = admin(client, conn, seed)
    base = client.get(f"{API}/pbs?{RANGE}&grain=HOURLY", headers=h).json()
    assert [i["entry_hour"] for i in base["items"]] == [0] and base["meta"]["statuses"] == [
        "APPROVED",
        "CORRECTED",
        "LOCKED",
    ]
    wide = client.get(
        f"{API}/pbs?{RANGE}&grain=HOURLY&status=APPROVED&status=DRAFT", headers=h
    ).json()
    assert [i["entry_hour"] for i in wide["items"]] == [0, 1]
    assert client.get(f"{API}/pbs?{RANGE}&status=BOGUS", headers=h).status_code == 422


def test_daily_rows_report_avg_and_peak_of_hourly_sums(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    put(seed, w, w["fa"], w["pa"], w["aa"], 0, received_from_grid_mw=10)
    put(seed, w, w["fb"], w["pb"], w["ab"], 0, received_from_grid_mw=2)  # grid hour 0 total = 12
    put(seed, w, w["fa"], w["pa"], w["aa"], 1, received_from_grid_mw=20)  # grid hour 1 total = 20
    h = admin(client, conn, seed)
    row = client.get(f"{API}/grids?{RANGE}&grain=DAILY", headers=h).json()["items"][0]
    assert row["hours_reporting"] == 2 and row["entries_count"] == 3
    assert Decimal(row["received_from_grid_avg_mw"]) == Decimal("16.000")  # (12 + 20) / 2
    assert Decimal(row["received_from_grid_peak_mw"]) == 20


def test_reassignment_attributes_history_to_the_right_zone(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    pa, pb = seed.pbs(za, "PA"), seed.pbs(zb, "PB")
    f = seed.feeder(seed.grid("G1"), "F1")
    old = seed.assignment(f, pa, "2025-12-01", "2026-01-10")
    new = seed.assignment(f, pb, "2026-01-11")
    u = seed.user()
    seed.entry(old, f, pa, u, date=D1, hour=0, status="APPROVED", received_from_grid_mw=7)
    seed.entry(new, f, pb, u, date=D2, hour=0, status="APPROVED", received_from_grid_mw=9)
    h = admin(client, conn, seed)
    rows = {
        (r["entity_code"], r["entry_date"]): Decimal(r["received_from_grid_avg_mw"])
        for r in client.get(f"{API}/zones?{RANGE}&grain=DAILY", headers=h).json()["items"]
    }
    assert rows == {("ZA", D1): Decimal(7), ("ZB", D2): Decimal(9)}
    assert (
        client.get(f"{API}/grids?{RANGE}&grain=DAILY", headers=h).json()["total"] == 2
    )  # same grid, 2 days


def test_pbs_scope_sees_only_own_contribution(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    put(seed, w, w["fa"], w["pa"], w["aa"], 0, received_from_grid_mw=10)
    put(seed, w, w["fb"], w["pb"], w["ab"], 0, received_from_grid_mw=5)
    ha = headers_for(client, conn, seed, "PBS_REPORT_VIEWER", "v@example.test", w["pa"])
    grid = client.get(f"{API}/grids?{RANGE}&grain=HOURLY", headers=ha).json()["items"][0]
    assert (
        Decimal(grid["received_from_grid_mw"]) == 10 and grid["feeders_reporting"] == 1
    )  # not 15: no leak
    zones = client.get(f"{API}/zones?{RANGE}&grain=HOURLY", headers=ha).json()["items"]
    assert {z["entity_code"] for z in zones} == {"ZA"}
    assert client.get(f"{API}/zones?{RANGE}&zone_id={w['zb']}", headers=ha).status_code == 404
    assert client.get(f"{API}/pbs?{RANGE}&pbs_id={w['pb']}", headers=ha).status_code == 404
    nobody = headers_for(client, conn, seed, "PBS_REPORT_VIEWER", "n@example.test", None)
    assert client.get(f"{API}/pbs?{RANGE}", headers=nobody).status_code == 403
    assert client.get(f"{API}/pbs?{RANGE}").status_code == 401


def test_range_validation(client: TestClient, conn: Connection, seed: Seed) -> None:
    h = admin(client, conn, seed)
    assert (
        client.get(
            f"{API}/pbs?date_from=2026-01-01&date_to=2026-03-01&grain=HOURLY", headers=h
        ).status_code
        == 422
    )
    assert (
        client.get(f"{API}/pbs?date_from=2026-02-01&date_to=2026-01-01", headers=h).status_code
        == 422
    )
    assert (
        client.get(f"{API}/pbs?date_from=2026-01-01", headers=h).status_code == 422
    )  # date_to required


def test_completeness_uses_assignment_coverage(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    for hour in range(24):
        put(seed, w, w["fa"], w["pa"], w["aa"], hour, day=D1)  # PA fully reported on day 1
    for hour in range(5):
        put(
            seed, w, w["fa"], w["pa"], w["aa"], hour, day=D2, status="DRAFT"
        )  # only drafts on day 2
    h = admin(client, conn, seed)
    rows = {
        r["entity_code"]: r
        for r in client.get(f"{API}/completeness?{RANGE}&group_by=pbs", headers=h).json()["items"]
    }
    assert rows["PA"]["expected_periods"] == 48 and rows["PA"]["present_periods"] == 24
    assert rows["PA"]["any_status_periods"] == 29 and Decimal(
        rows["PA"]["completeness_pct"]
    ) == Decimal("50.00")
    assert rows["PB"]["present_periods"] == 0 and Decimal(rows["PB"]["completeness_pct"]) == 0
    zones = client.get(f"{API}/completeness?{RANGE}&group_by=zone", headers=h).json()["items"]
    assert {z["entity_code"] for z in zones} == {"ZA", "ZB"}


def test_completeness_splits_expected_hours_at_reassignment(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    pa, pb = seed.pbs(za, "PA"), seed.pbs(zb, "PB")
    f = seed.feeder(seed.grid(), "F1")
    seed.assignment(f, pa, "2025-12-01", D1)
    seed.assignment(f, pb, D2)
    h = admin(client, conn, seed)
    rows = {
        r["entity_code"]: r["expected_periods"]
        for r in client.get(f"{API}/completeness?{RANGE}&group_by=pbs", headers=h).json()["items"]
    }
    assert rows == {"PA": 24, "PB": 24}  # 1 feeder-day each, not 48 for one PBS


def test_missing_data_lists_gaps_and_other_status_hours(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    for hour in list(range(0, 6)) + list(range(8, 24)):
        put(seed, w, w["fa"], w["pa"], w["aa"], hour, day=D1)  # hours 6-7 missing on day 1
    put(
        seed, w, w["fa"], w["pa"], w["aa"], 6, day=D1, status="DRAFT"
    )  # hour 6 exists only as a draft
    h = admin(client, conn, seed)
    body = client.get(
        f"{API}/missing-data?date_from={D1}&date_to={D1}&feeder_id={w['fa']}", headers=h
    ).json()
    assert body["total"] == 1
    row = body["items"][0]
    assert (
        row["missing_periods"] == [7, 8] and row["missing_periods_compact"] == "06:00-08:00"
    )  # hours 6 and 7
    assert row["periods_present"] == 22 and row["periods_in_other_statuses"] == 1
    assert (row["period_minutes"], row["periods_expected"], row["periods_missing"]) == (60, 24, 2)
    full = client.get(f"{API}/missing-data?date_from={D1}&date_to={D1}", headers=h).json()
    assert full["total"] == 2  # FB has nothing at all
    assert (
        client.get(f"{API}/missing-data?date_from={D1}&date_to={D1}&limit=1", headers=h).json()[
            "limit"
        ]
        == 1
    )


def test_today_is_excluded_from_completeness(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    from datetime import timedelta
    from app.shared.timezone import business_today

    today = business_today("Asia/Dhaka")
    w = world(seed)
    h = admin(client, conn, seed)  # one sign-in: the helper creates the user, so call it once
    body = client.get(
        f"{API}/completeness?date_from={today - timedelta(days=1)}&date_to={today}", headers=h
    ).json()
    assert (
        body["meta"]["range_capped_to"] == str(today - timedelta(days=1)) and body["meta"]["note"]
    )
    only_today = client.get(
        f"{API}/completeness?date_from={today}&date_to={today}", headers=h
    ).json()
    assert only_today["items"] == []


def test_data_quality_counts(client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(seed)
    e = put(seed, w, w["fa"], w["pa"], w["aa"], 0, status="APPROVED", local_generation_mw=None)
    put(seed, w, w["fa"], w["pa"], w["aa"], 1, status="DRAFT")
    conn.execute(
        text("UPDATE hourly_power_entries SET status='CORRECTED', loadshed_mw=50 WHERE id=:e"),
        {"e": e},
    )  # revision 2
    h = admin(client, conn, seed)
    row = next(
        r
        for r in client.get(f"{API}/data-quality?{RANGE}", headers=h).json()["items"]
        if r["entity_code"] == "PA"
    )
    assert row["total_entries"] == 2 and row["eligible_entries"] == 1
    assert row["status_counts"]["DRAFT"] == 1 and row["status_counts"]["CORRECTED"] == 1
    assert (
        row["eligible_null_counts"]["local"] == 1 and row["eligible_null_counts"]["received"] == 0
    )
    assert row["revised_entries"] == 1
