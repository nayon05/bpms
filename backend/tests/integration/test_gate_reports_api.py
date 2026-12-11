"""Task 10 stage 10d against a real PostgreSQL: reports on non-standard period grids.

A report hour is the Asia/Dhaka clock hour of the period start; a feeder's hour is the mean of its periods, only when all are
present (GATE-2); completeness counts each feeder-day's own periods, minus those superseded at a U-5 switch.
Schedule administration still refuses non-standard profiles until stage 10f, so versions and entries are created in SQL.
"""

from datetime import UTC, datetime
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for
from tests.integration.test_tou_reports_api import NORMAL, assign, tou_version

API = "/api/v1"
FULL = {
    "received_from_grid_mw": 80,
    "local_generation_mw": 120,
    "loadshed_mw": 10,
    "loss_mw": 5,
}  # official demand 215


def _version(conn: Connection, no: int, day_start: int, minutes: int) -> int:
    return int(
        conn.execute(
            text(
                "INSERT INTO operational_schedule_versions (schedule_id, version_no, timezone, day_start_minute, period_minutes, "
                "period_convention, grace_minutes, late_entry_policy) SELECT id, :n, 'Asia/Dhaka', :ds, :pm, 'BEGINNING', 15, "
                "'ALLOW_REASON' FROM operational_schedules WHERE schedule_key = 'STANDARD-60-BEGINNING' RETURNING id"
            ),
            {"n": no, "ds": day_start, "pm": minutes},
        ).scalar_one()
    )


def _period(
    conn: Connection,
    w: dict,
    feeder: str,
    version: int,
    op_date: str,
    number: int,
    day_start: int,
    minutes: int,  # type: ignore[type-arg]
    **vals: object,
) -> None:
    """One APPROVED entry for period `number` of `op_date` on the (day_start, minutes) grid, written like the entry service."""
    asg, pbs = w[f"a_{feeder}"], w[f"p_{feeder}"]
    offset = day_start + (number - 1) * minutes
    conn.execute(
        text(
            "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, entered_by, status, "
            "period_start_at, period_end_at, operational_date, period_number, schedule_version_id, "
            "received_from_grid_mw, local_generation_mw, loadshed_mw, loss_mw) "
            "VALUES (:a, :f, :p, CAST(:d AS date), NULL, :u, 'APPROVED', "
            "(CAST(:d AS date) + make_interval(mins => :o)) AT TIME ZONE 'Asia/Dhaka', "
            "(CAST(:d AS date) + make_interval(mins => :o + :m)) AT TIME ZONE 'Asia/Dhaka', CAST(:d AS date), :n, :v, :r, :l, :s, :x)"
        ),
        {
            "a": asg,
            "f": w[feeder],
            "p": pbs,
            "d": op_date,
            "u": w["u"],
            "o": offset,
            "m": minutes,
            "n": number,
            "v": version,
            **{
                "r": FULL["received_from_grid_mw"],
                "l": FULL["local_generation_mw"],
                "s": FULL["loadshed_mw"],
                "x": FULL["loss_mw"],
            },
            **vals,
        },
    )


def _world(seed: Seed, conn: Connection):  # type: ignore[no-untyped-def]
    """Zone ZH: PH on a 30-minute grid from 06:00 (feeders F1, F2) and PS on the standard grid (feeder F3)."""
    z = seed.zone("ZH")
    ph, ps = seed.pbs(z, "PH"), seed.pbs(z, "PS")
    g = seed.grid("GH")
    f1, f2, f3 = seed.feeder(g, "F1"), seed.feeder(g, "F2"), seed.feeder(g, "F3")
    half = _version(conn, 70, 360, 30)
    seed.schedule(ph, version_id=half)
    seed.schedule(ps)
    return dict(
        z=z,
        ph=ph,
        ps=ps,
        f1=f1,
        f2=f2,
        f3=f3,
        half=half,
        std=seed.schedule_version(1),
        u=seed.user(),
        a_f1=seed.assignment(f1, ph, "2025-12-01"),
        a_f2=seed.assignment(f2, ph, "2025-12-01"),
        a_f3=seed.assignment(f3, ps, "2025-12-01"),
        p_f1=ph,
        p_f2=ph,
        p_f3=ps,
    )


def _admin(client: TestClient, conn: Connection, seed: Seed) -> dict[str, str]:
    return headers_for(client, conn, seed, "SUPER_ADMIN", "gr@example.test")


def test_an_hour_is_the_mean_of_complete_sub_hour_periods_on_the_clock_and_partial_feeders_are_missing(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = _world(seed, conn)
    # operational date 2026-01-10 of PH: periods 41 and 42 are 02:00 and 02:30 on 2026-01-11 (Asia/Dhaka)
    _period(conn, w, "f1", w["half"], "2026-01-10", 41, 360, 30, r=10)
    _period(conn, w, "f1", w["half"], "2026-01-10", 42, 360, 30, r=20)
    _period(conn, w, "f2", w["half"], "2026-01-10", 41, 360, 30, r=99)  # F2 lacks 02:30: partial
    seed.entry(
        w["a_f3"],
        w["f3"],
        w["ps"],
        w["u"],
        date="2026-01-11",
        hour=2,
        status="APPROVED",
        **{**FULL, "received_from_grid_mw": 5},
    )
    h = _admin(client, conn, seed)
    pbs = client.get(
        f"{API}/reports/pbs?date_from=2026-01-11&date_to=2026-01-11&grain=HOURLY", headers=h
    ).json()["items"]
    row = next(r for r in pbs if r["entity_code"] == "PH")
    assert (row["entry_date"], row["entry_hour"]) == ("2026-01-11", 2)
    assert datetime.fromisoformat(row["hour_start_at"]) == datetime(2026, 1, 10, 20, 0, tzinfo=UTC)
    assert Decimal(row["received_from_grid_mw"]) == Decimal(
        "15.000"
    )  # mean of 10 and 20; F2 excluded
    assert (row["feeders_reporting"], row["entries_count"], row["partial_feeder_hours"]) == (
        1,
        2,
        1,
    )
    assert Decimal(row["official_demand_mw"]) == Decimal("150.000")  # 15 + 120 + 10 + 5
    zone = client.get(
        f"{API}/reports/zones?date_from=2026-01-11&date_to=2026-01-11&grain=HOURLY", headers=h
    ).json()["items"]
    assert len(zone) == 1 and Decimal(zone[0]["received_from_grid_mw"]) == Decimal(
        "20.000"
    )  # same instant: 15 + 5
    # the range is the clock date of the hour: the operational date 2026-01-10 alone does not contain 02:00 on 01-11
    day10 = client.get(
        f"{API}/reports/pbs?date_from=2026-01-10&date_to=2026-01-10&grain=HOURLY", headers=h
    ).json()
    assert day10["total"] == 0
    daily = client.get(
        f"{API}/reports/pbs?date_from=2026-01-11&date_to=2026-01-11&grain=DAILY", headers=h
    ).json()["items"]
    assert {r["entity_code"]: r["hours_reporting"] for r in daily} == {"PH": 1, "PS": 1}


def test_a_hour_with_only_partial_feeders_is_not_reporting_and_not_classified(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = _world(seed, conn)
    h = _admin(client, conn, seed)
    assign(
        client, h, w["ph"], tou_version(client, h, NORMAL)
    )  # before any entry: a first assignment may be backdated
    _period(conn, w, "f1", w["half"], "2026-01-10", 41, 360, 30)
    row = client.get(
        f"{API}/reports/pbs?date_from=2026-01-11&date_to=2026-01-11&grain=HOURLY", headers=h
    ).json()["items"][0]
    assert row["received_from_grid_mw"] is None and row["official_demand_mw"] is None
    assert (row["feeders_reporting"], row["partial_feeder_hours"]) == (0, 1)
    daily = client.get(
        f"{API}/reports/pbs?date_from=2026-01-11&date_to=2026-01-11&grain=DAILY", headers=h
    ).json()["items"][0]
    assert daily["hours_reporting"] == 0
    body = client.get(
        f"{API}/reports/tou?date_from=2026-01-11&date_to=2026-01-11&entity=pbs&grain=SUMMARY",
        headers=h,
    ).json()
    assert body["items"] == []


def test_tou_classifies_the_clock_hours_of_a_sub_hour_grid(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = _world(seed, conn)
    h = _admin(client, conn, seed)
    assign(client, h, w["ph"], tou_version(client, h, NORMAL))
    for n in (41, 42):  # 02:00-03:00 on 2026-01-11: super off-peak (23:00-06:00)
        _period(conn, w, "f1", w["half"], "2026-01-10", n, 360, 30)
    for n in (25, 26):  # 18:00-19:00 on 2026-01-10: peak
        _period(conn, w, "f1", w["half"], "2026-01-10", n, 360, 30, r=100)
    body = client.get(
        f"{API}/reports/tou?date_from=2026-01-10&date_to=2026-01-11&entity=pbs&grain=SUMMARY",
        headers=h,
    ).json()
    rows = {r["bucket"]: r for r in body["items"]}
    assert set(rows) == {"PEAK", "SUPER_OFF_PEAK"}
    assert (rows["PEAK"]["hours_count"], rows["PEAK"]["entries_count"]) == (1, 2)
    assert (
        Decimal(rows["PEAK"]["peak_demand_mw"]) == Decimal("235.000")
        and rows["PEAK"]["peak_demand_hour"] == 18
    )
    assert rows["SUPER_OFF_PEAK"]["peak_demand_date"] == "2026-01-11"


def test_completeness_counts_each_day_s_own_periods_and_the_u5_cut(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = _world(seed, conn)
    _period(conn, w, "f1", w["half"], "2026-01-10", 1, 360, 30)
    # PS2: a 06:00 / 60-minute day until 2026-01-10, then the standard 00:00 day from 2026-01-11 -> on 01-10 the periods
    # 00:00-06:00 of 01-11 (numbers 19-24) are superseded: 18 expected
    ps2 = seed.pbs(w["z"], "PS2")
    f4 = seed.feeder(seed.grid("G4"), "F4")
    seed.assignment(f4, ps2, "2025-12-01")
    six = _version(conn, 71, 360, 60)
    seed.schedule(ps2, end="2026-01-10", version_id=six)
    seed.schedule(ps2, start="2026-01-11")
    h = _admin(client, conn, seed)
    comp = {
        r["entity_code"]: r
        for r in client.get(
            f"{API}/reports/completeness?date_from=2026-01-10&date_to=2026-01-11&group_by=pbs",
            headers=h,
        ).json()["items"]
    }
    assert (comp["PH"]["expected_periods"], comp["PH"]["present_periods"]) == (
        2 * 2 * 48,
        1,
    )  # two feeders, two days
    assert comp["PS"]["expected_periods"] == 2 * 24
    assert comp["PS2"]["expected_periods"] == 18 + 24
    missing = client.get(
        f"{API}/reports/missing-data?date_from=2026-01-10&date_to=2026-01-10&pbs_id={ps2}",
        headers=h,
    ).json()
    row = missing["items"][0]
    assert (row["period_minutes"], row["periods_expected"], row["periods_missing"]) == (60, 18, 18)
    assert (
        row["missing_periods"] == list(range(1, 19))
        and row["missing_periods_compact"] == "06:00-24:00"
    )
    ph = client.get(
        f"{API}/reports/missing-data?date_from=2026-01-10&date_to=2026-01-10&pbs_id={w['ph']}&feeder_id={w['f1']}",
        headers=h,
    ).json()["items"][0]
    assert (ph["period_minutes"], ph["periods_expected"], ph["periods_present"]) == (30, 48, 1)
    assert (
        ph["missing_periods_compact"] == "06:30-06:00"
    )  # 06:30 on 01-10 to 06:00 on 01-11: one run across midnight
