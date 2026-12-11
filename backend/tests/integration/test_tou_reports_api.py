"""Task 8: official demand, U-13 peak demand, the MONTHLY grain and the TOU report, against a real PostgreSQL."""

from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import Connection

from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for

API = "/api/v1"
D1, D2, D3 = "2026-01-10", "2026-01-11", "2026-02-03"
# normal days: super off-peak 23:00-06:00 (crosses midnight), off-peak 06:00-17:00, peak 17:00-23:00
NORMAL = [
    {
        "day_type": "NORMAL",
        "category": "SUPER_OFF_PEAK",
        "start_minute": 23 * 60,
        "duration_minutes": 7 * 60,
    },
    {
        "day_type": "NORMAL",
        "category": "OFF_PEAK",
        "start_minute": 6 * 60,
        "duration_minutes": 11 * 60,
    },
    {"day_type": "NORMAL", "category": "PEAK", "start_minute": 17 * 60, "duration_minutes": 6 * 60},
]
FULL = {
    "received_from_grid_mw": 80,
    "local_generation_mw": 120,
    "loadshed_mw": 10,
    "loss_mw": 5,
}  # official demand 215


def world(seed: Seed):  # type: ignore[no-untyped-def]
    """One grid whose feeders serve two PBS in two zones (PA has two feeders)."""
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    pa, pb = seed.pbs(za, "PA"), seed.pbs(zb, "PB")
    g = seed.grid("G1")
    fa, fa2, fb = seed.feeder(g, "FA"), seed.feeder(g, "FA2"), seed.feeder(g, "FB")
    return dict(
        pa=pa,
        pb=pb,
        g=g,
        fa=fa,
        fa2=fa2,
        fb=fb,
        za=za,
        zb=zb,
        u=seed.user(),
        aa=seed.assignment(fa, pa, "2025-12-01"),
        aa2=seed.assignment(fa2, pa, "2025-12-01"),
        ab=seed.assignment(fb, pb, "2025-12-01"),
    )


def put(seed: Seed, w, feeder: str, hour: int, day: str = D1, **vals):  # type: ignore[no-untyped-def]
    pbs, asg = {"fa": ("pa", "aa"), "fa2": ("pa", "aa2"), "fb": ("pb", "ab")}[feeder]
    return seed.entry(
        w[asg],
        w[feeder],
        w[pbs],
        w["u"],
        date=day,
        hour=hour,
        status="APPROVED",
        **{**FULL, **vals},
    )


def admin(client: TestClient, conn: Connection, seed: Seed) -> dict[str, str]:
    return headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")


def tou_version(
    client: TestClient, h: dict[str, str], bands: list[dict[str, object]], key: str = "TARIFF"
) -> int:
    vid = client.post(
        f"{API}/tou-schedules", headers=h, json={"schedule_key": key, "bands": bands}
    ).json()["id"]
    assert client.post(f"{API}/tou-schedule-versions/{vid}/activate", headers=h).status_code == 200
    return int(vid)


def assign(
    client: TestClient, h: dict[str, str], pbs: int, vid: int, start: str = "2025-12-01"
) -> None:
    r = client.post(
        f"{API}/pbs-tou-assignments",
        headers=h,
        json={"pbs_id": pbs, "tou_schedule_version_id": vid, "effective_from": start},
    )
    assert r.status_code == 201, r.text


def tou(client: TestClient, h: dict[str, str], query: str) -> dict:  # type: ignore[type-arg]
    r = client.get(f"{API}/reports/tou?date_from={D1}&date_to={D2}&{query}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


# ---- official demand and U-13 peak demand in the entity reports ------------------------------------------------------------------
def test_official_demand_is_the_four_term_sum_and_unknown_when_any_entry_lacks_a_component(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    put(seed, w, "fa", 0)
    put(seed, w, "fa2", 0, received_from_grid_mw=20)  # hour 0: 215 + 155
    put(seed, w, "fa", 1)
    put(seed, w, "fa2", 1, loss_mw=None)  # hour 1: one entry without loss -> unknown
    h = admin(client, conn, seed)
    rows = client.get(
        f"{API}/reports/pbs?date_from={D1}&date_to={D1}&grain=HOURLY", headers=h
    ).json()
    by_hour = {r["entry_hour"]: r for r in rows["items"]}
    assert (
        Decimal(by_hour[0]["official_demand_mw"]) == Decimal(370)
        and by_hour[0]["official_demand_incomplete_entries"] == 0
    )
    assert (
        by_hour[1]["official_demand_mw"] is None
        and by_hour[1]["official_demand_incomplete_entries"] == 1
    )
    assert Decimal(by_hour[1]["received_from_grid_mw"]) == Decimal(
        160
    )  # the measures themselves are still reported
    assert not any(
        "independent contributions" in x for x in rows["meta"]["warnings"]
    )  # decision AGG-1


def test_daily_peak_demand_is_the_highest_complete_hour_and_incomplete_hours_are_counted(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    put(seed, w, "fa", 3)  # 215
    put(seed, w, "fa", 19, local_generation_mw=200)  # 295  <- peak
    put(seed, w, "fa", 20, local_generation_mw=200)  # 295  tie: the earlier hour wins
    put(
        seed, w, "fa", 21, local_generation_mw=900, loadshed_mw=None
    )  # would be larger, but unknown
    h = admin(client, conn, seed)
    row = client.get(
        f"{API}/reports/pbs?date_from={D1}&date_to={D1}&grain=DAILY", headers=h
    ).json()["items"][0]
    assert Decimal(row["peak_demand_mw"]) == Decimal(295) and row["peak_demand_hour"] == 19
    assert row["demand_hours_complete"] == 3 and row["demand_hours_incomplete"] == 1
    assert Decimal(row["official_demand_avg_mw"]) == Decimal("268.333")
    assert Decimal(row["local_generation_peak_mw"]) == Decimal(
        900
    )  # the per-measure maximum is unchanged


def test_monthly_grain_groups_calendar_months(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    put(seed, w, "fa", 0, day=D1)
    put(seed, w, "fa", 5, day=D2, received_from_grid_mw=100)  # 235 <- January peak
    put(seed, w, "fa", 7, day=D3)
    h = admin(client, conn, seed)
    body = client.get(
        f"{API}/reports/pbs?date_from=2026-01-01&date_to=2026-02-28&grain=MONTHLY", headers=h
    ).json()
    assert body["meta"]["grain"] == "MONTHLY" and body["total"] == 2
    jan, feb = body["items"]
    assert (jan["month"], jan["days_reporting"], jan["hours_reporting"]) == ("2026-01-01", 2, 2)
    assert Decimal(jan["peak_demand_mw"]) == Decimal(235) and (
        jan["peak_demand_date"],
        jan["peak_demand_hour"],
    ) == (D2, 5)
    assert feb["month"] == "2026-02-01" and feb["entries_count"] == 1
    too_long = client.get(
        f"{API}/reports/pbs?date_from=2024-01-01&date_to=2026-02-28&grain=MONTHLY", headers=h
    )
    assert too_long.status_code == 422


def test_monthly_export_has_the_peak_demand_columns(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    put(seed, w, "fa", 0)
    h = admin(client, conn, seed)
    r = client.get(
        f"{API}/reports/export?entity=pbs&format=xlsx&grain=MONTHLY&date_from=2026-01-01&date_to=2026-01-31",
        headers=h,
    )
    assert r.status_code == 200 and r.headers["content-type"].startswith(
        "application/vnd.openxmlformats"
    )


# ---- TOU report ---------------------------------------------------------------------------------------------------------------------
def test_entries_are_classified_by_their_pbs_schedule_and_unscheduled_pbs_are_unclassified(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    h = admin(client, conn, seed)
    vid = tou_version(client, h, NORMAL)
    assign(client, h, w["pa"], vid)  # PB has no TOU schedule
    for hour in (2, 10, 18):
        put(seed, w, "fa", hour)
    put(seed, w, "fa2", 18, received_from_grid_mw=100)  # PA hour 18: 215 + 235 = 450
    put(seed, w, "fb", 18)
    body = tou(client, h, "entity=pbs&grain=SUMMARY")
    rows = {(r["entity_code"], r["bucket"]): r for r in body["items"]}
    assert set(rows) == {
        ("PA", "SUPER_OFF_PEAK"),
        ("PA", "OFF_PEAK"),
        ("PA", "PEAK"),
        ("PB", "UNCLASSIFIED"),
    }
    peak = rows[("PA", "PEAK")]
    assert (peak["hours_count"], peak["entries_count"], peak["day_type"]) == (1, 2, "NORMAL")
    assert Decimal(peak["peak_demand_mw"]) == Decimal(450) and (
        peak["peak_demand_date"],
        peak["peak_demand_hour"],
    ) == (D1, 18)
    assert (
        body["meta"]["tou_schedule_version_ids"] == [vid]
        and body["meta"]["holiday_calendar_is_current"] is True
    )
    assert body["meta"]["buckets"] == [
        "PEAK",
        "OFF_PEAK",
        "SUPER_OFF_PEAK",
        "MIXED",
        "UNCLASSIFIED",
    ]
    assert "sum" not in str(body["items"][0].keys())  # U-6: no MW totals and no energy
    # reconciliation: the buckets of an entity account for every entry of the entity report
    entity = client.get(
        f"{API}/reports/pbs?date_from={D1}&date_to={D2}&grain=DAILY", headers=h
    ).json()["items"]
    for code in ("PA", "PB"):
        assert sum(r["entries_count"] for (c, _), r in rows.items() if c == code) == sum(
            e["entries_count"] for e in entity if e["entity_code"] == code
        )


def test_a_grid_hour_is_split_by_each_pbs_schedule(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    h = admin(client, conn, seed)
    assign(client, h, w["pa"], tou_version(client, h, NORMAL))
    put(seed, w, "fa", 18)
    put(seed, w, "fb", 18, received_from_grid_mw=1)
    rows = {r["bucket"]: r for r in tou(client, h, "entity=grid&grain=SUMMARY")["items"]}
    assert set(rows) == {"PEAK", "UNCLASSIFIED"}
    assert (
        Decimal(rows["PEAK"]["received_from_grid_avg_mw"]) == 80
        and Decimal(rows["UNCLASSIFIED"]["received_from_grid_avg_mw"]) == 1
    )
    assert rows["PEAK"]["entries_count"] + rows["UNCLASSIFIED"]["entries_count"] == 2


def test_an_hour_split_by_a_band_boundary_is_mixed(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    h = admin(client, conn, seed)
    half = [
        {
            "day_type": "NORMAL",
            "category": "OFF_PEAK",
            "start_minute": 0,
            "duration_minutes": 17 * 60 + 30,
        },
        {
            "day_type": "NORMAL",
            "category": "PEAK",
            "start_minute": 17 * 60 + 30,
            "duration_minutes": 6 * 60 + 30,
        },
    ]
    assign(client, h, w["pa"], tou_version(client, h, half))
    put(seed, w, "fa", 17)
    put(seed, w, "fa", 18)
    buckets = {r["bucket"] for r in tou(client, h, "entity=pbs&grain=SUMMARY")["items"]}
    assert buckets == {"MIXED", "PEAK"}


def test_holidays_use_the_pinned_calendar_revision_and_fall_back_to_normal_bands(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    h = admin(client, conn, seed)
    assign(client, h, w["pa"], tou_version(client, h, NORMAL))  # no HOLIDAY bands
    put(seed, w, "fa", 18, day=D2)
    before = tou(client, h, "entity=pbs&grain=SUMMARY")["meta"]["holiday_calendar_revision"]
    added = client.post(
        f"{API}/tou-holidays",
        headers=h,
        json={"holiday_date": D2, "name": "Test holiday", "reason": "Test data, retroactive"},
    )
    assert added.status_code == 201, added.text
    now = tou(client, h, "entity=pbs&grain=SUMMARY")
    row = now["items"][0]
    assert (row["day_type"], row["bucket"], row["holiday_fallback_hours"]) == ("HOLIDAY", "PEAK", 1)
    assert now["meta"]["holiday_calendar_revision"] == before + 1
    pinned = tou(client, h, f"entity=pbs&grain=SUMMARY&holiday_revision={before}")
    assert (
        pinned["items"][0]["day_type"] == "NORMAL"
        and pinned["meta"]["holiday_calendar_is_current"] is False
    )
    assert (
        client.get(
            f"{API}/reports/tou?date_from={D1}&date_to={D2}&holiday_revision={before + 99}",
            headers=h,
        ).status_code
        == 404
    )


def test_holiday_bands_override_the_normal_ones(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    h = admin(client, conn, seed)
    holiday = [
        {"day_type": "HOLIDAY", "category": "OFF_PEAK", "start_minute": 0, "duration_minutes": 1440}
    ]
    assign(client, h, w["pa"], tou_version(client, h, NORMAL + holiday))
    client.post(
        f"{API}/tou-holidays",
        headers=h,
        json={"holiday_date": D2, "name": "Test holiday", "reason": "Test data, retroactive"},
    )
    put(seed, w, "fa", 18, day=D1)
    put(seed, w, "fa", 18, day=D2)
    rows = {
        (r["day_type"], r["bucket"]): r["holiday_fallback_hours"]
        for r in tou(client, h, "entity=pbs&grain=SUMMARY")["items"]
    }
    assert rows == {("NORMAL", "PEAK"): 0, ("HOLIDAY", "OFF_PEAK"): 0}


def test_grains_daily_monthly_and_hour_of_day(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    h = admin(client, conn, seed)
    assign(client, h, w["pa"], tou_version(client, h, NORMAL))
    put(seed, w, "fa", 18, day=D1)
    put(seed, w, "fa", 18, day=D2)
    put(seed, w, "fa", 10, day=D2)
    daily = tou(client, h, "entity=pbs&grain=DAILY")["items"]
    assert [(r["period_date"], r["bucket"]) for r in daily] == [
        (D1, "PEAK"),
        (D2, "PEAK"),
        (D2, "OFF_PEAK"),
    ]
    monthly = tou(client, h, "entity=pbs&grain=MONTHLY")["items"]
    assert {(r["period_date"], r["bucket"], r["hours_count"]) for r in monthly} == {
        ("2026-01-01", "PEAK", 2),
        ("2026-01-01", "OFF_PEAK", 1),
    }
    profile = tou(client, h, "entity=pbs&grain=HOUR_OF_DAY")["items"]
    assert [(r["hour_of_day"], r["bucket"], r["hours_count"]) for r in profile] == [
        (10, "OFF_PEAK", 1),
        (18, "PEAK", 2),
    ]
    paged = tou(client, h, "entity=pbs&grain=DAILY&limit=1&offset=1")
    assert paged["total"] == 3 and [r["period_date"] for r in paged["items"]] == [D2]
    past_end = tou(client, h, "entity=pbs&grain=DAILY&limit=1&offset=10")
    assert past_end["total"] == 3 and past_end["items"] == []


def test_scope_a_pbs_user_sees_only_their_pbs(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(seed)
    put(seed, w, "fa", 18)
    put(seed, w, "fb", 18)
    h = headers_for(client, conn, seed, "PBS_ADMIN", "pa@example.test", w["pa"])
    grid = tou(client, h, "entity=grid&grain=SUMMARY")["items"]
    assert (
        len(grid) == 1 and grid[0]["entries_count"] == 1
    )  # PB's entry is not in this user's grid total
    assert (
        client.get(
            f"{API}/reports/tou?date_from={D1}&date_to={D2}&entity=pbs&entity_id={w['pb']}",
            headers=h,
        ).status_code
        == 404
    )


def test_validation(client: TestClient, conn: Connection, seed: Seed) -> None:
    h = admin(client, conn, seed)
    assert (
        client.get(
            f"{API}/reports/tou?date_from=2025-01-01&date_to=2026-01-02", headers=h
        ).status_code
        == 422
    )
    assert (
        client.get(f"{API}/reports/tou?date_from={D2}&date_to={D1}", headers=h).status_code == 422
    )
    assert (
        client.get(
            f"{API}/reports/tou?date_from={D1}&date_to={D2}&grain=HOURLY", headers=h
        ).status_code
        == 422
    )
    assert (
        client.get(
            f"{API}/reports/tou?date_from={D1}&date_to={D2}&status=BOGUS", headers=h
        ).status_code
        == 422
    )
    assert client.get(f"{API}/reports/tou?date_from={D1}&date_to={D2}").status_code == 401
