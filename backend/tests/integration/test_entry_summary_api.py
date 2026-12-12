"""HE-1 step 1 against a real PostgreSQL: GET /entries/summary and the grid_id / zone_id filters of GET /entries.

NOW = 2026-11-01 11:10 Asia/Dhaka. Zone ZA: PA (60-minute schedule; Grid G1 feeders F1, F2; Grid G2 feeder F4),
PB (30-minute schedule; G1 feeder F3), PE (no schedule; G2 feeder F6). Zone ZB: PC (60-minute; G1 feeder F5).
G1 feeds PBS in both Zones (rule 7)."""

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for

API = "/api/v1"
DAY = "2026-11-01"
NOW = datetime(2026, 11, 1, 5, 10, tzinfo=UTC)
REASON = "meter link was down for hours"


@pytest.fixture
def clock(monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr("app.features.data_entry.service.server_now", lambda db: NOW)


def _thirty_minute_version(conn: Connection) -> int:
    return int(
        conn.execute(
            text(
                "INSERT INTO operational_schedule_versions (schedule_id, version_no, timezone, day_start_minute, period_minutes, "
                "period_convention, grace_minutes, late_entry_policy) SELECT id, 70, 'Asia/Dhaka', 0, 30, 'BEGINNING', 15, "
                "'ALLOW_REASON' FROM operational_schedules WHERE schedule_key = 'STANDARD-60-BEGINNING' RETURNING id"
            )
        ).scalar_one()
    )


@pytest.fixture
def world(seed: Seed, conn: Connection) -> dict[str, int]:
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    pa, pb, pe, pc = seed.pbs(za, "PA"), seed.pbs(za, "PB"), seed.pbs(za, "PE"), seed.pbs(zb, "PC")
    g1, g2 = seed.grid("G1"), seed.grid("G2")
    f = {
        "F1": seed.feeder(g1, "F1"),
        "F2": seed.feeder(g1, "F2"),
        "F3": seed.feeder(g1, "F3"),
        "F4": seed.feeder(g2, "F4"),
        "F5": seed.feeder(g1, "F5"),
        "F6": seed.feeder(g2, "F6"),
    }
    for code, pbs in (("F1", pa), ("F2", pa), ("F4", pa), ("F3", pb), ("F5", pc), ("F6", pe)):
        seed.assignment(f[code], pbs, "2020-01-01")
    seed.schedule(pa)
    seed.schedule(pc)
    seed.schedule(pb, version_id=_thirty_minute_version(conn))
    return {"ZA": za, "ZB": zb, "PA": pa, "PB": pb, "PE": pe, "PC": pc, "G1": g1, "G2": g2, **f}


def _summary(client: TestClient, h: dict[str, str], **params: Any) -> Any:
    return client.get(f"{API}/entries/summary", headers=h, params=params)


def _by_code(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {p["pbs_code"]: p for p in body["pbs"]}


def _enter(
    client: TestClient, h: dict[str, str], feeder: int, hour: int, **extra: Any
) -> dict[str, Any]:
    r = client.post(
        f"{API}/entries",
        headers=h,
        json={
            "feeder_id": feeder,
            "entry_date": DAY,
            "entry_hour": hour,
            "received_from_grid_mw": "5",
            **extra,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


def _submit(client: TestClient, h: dict[str, str], e: dict[str, Any]) -> None:
    r = client.post(
        f"{API}/entries/{e['id']}/transitions",
        headers=h,
        json={"action": "SUBMIT", "version": e["version"]},
    )
    assert r.status_code == 200, r.text


def test_reb_operator_must_choose_a_zone_and_sees_only_its_pbs(
    client: TestClient, conn: Connection, seed: Seed, world: dict[str, int], clock: None
) -> None:
    h = headers_for(client, conn, seed, "REB_OPERATOR", "reb@example.test")
    r = _summary(client, h, on=DAY)
    assert r.status_code == 422, r.text
    body = _summary(client, h, zone_id=world["ZA"], on=DAY).json()
    assert [p["pbs_code"] for p in body["pbs"]] == ["PA", "PB", "PE"]  # PC is in Zone ZB
    assert body["on"] == DAY and body["hour_from"] is None and body["hour_to"] is None
    assert datetime.fromisoformat(body["server_time"]) == NOW


def test_whole_day_and_one_hour_counts_follow_each_pbs_schedule(
    client: TestClient, conn: Connection, seed: Seed, world: dict[str, int], clock: None
) -> None:
    h = headers_for(client, conn, seed, "REB_OPERATOR", "reb@example.test")
    _enter(client, h, world["F1"], 10)  # on time, stays DRAFT
    _submit(client, h, _enter(client, h, world["F2"], 9, late_reason=REASON))  # late, SUBMITTED

    pa = _by_code(_summary(client, h, zone_id=world["ZA"], on=DAY).json())["PA"]
    assert (
        pa["schedule_missing"] is False and pa["period_minutes"] == 60 and len(pa["periods"]) == 24
    )
    c = pa["counts"]
    assert (c["feeders"], c["cells"], c["draft"], c["submitted"]) == (3, 72, 1, 1)
    assert c["not_open"] == 3 * 13  # 11:00..23:00 have not ended
    assert (c["not_entered"], c["late"]) == (
        31,
        29,
    )  # 00:00..09:00 late (30 cells, one submitted) + 10:00 on time (2)
    assert [g["grid_code"] for g in pa["grids"]] == ["G1", "G2"]
    g1 = pa["grids"][0]
    assert [x["feeder_code"] for x in g1["feeders"]] == [
        "F1",
        "F2",
    ]  # F3 and F5 are other PBS's feeders of G1
    assert g1["counts"]["feeders"] == 2 and g1["counts"]["cells"] == 48

    one = _by_code(_summary(client, h, zone_id=world["ZA"], on=DAY, hour_from=10).json())
    assert [p["label"] for p in one["PA"]["periods"]] == ["10:00"]
    assert (
        one["PA"]["counts"]["cells"],
        one["PA"]["counts"]["draft"],
        one["PA"]["counts"]["not_entered"],
    ) == (3, 1, 2)
    assert one["PA"]["counts"]["late"] == 0  # 10:00 ended at 11:00; grace runs to 11:15
    pb = one["PB"]  # 30-minute grid: one clock hour = two periods
    assert [p["label"] for p in pb["periods"]] == ["10:00", "10:30"]
    assert (pb["counts"]["cells"], pb["counts"]["not_entered"], pb["counts"]["late"]) == (2, 2, 1)
    pe = one["PE"]  # no schedule: listed, never counted as zero
    assert pe["schedule_missing"] is True and pe["counts"] is None and pe["periods"] == []
    assert pe["grids"][0]["feeders"][0]["feeder_code"] == "F6" and pe["grids"][0]["counts"] is None


def test_pbs_grid_and_feeder_filters_narrow_the_zone(
    client: TestClient, conn: Connection, seed: Seed, world: dict[str, int], clock: None
) -> None:
    h = headers_for(client, conn, seed, "REB_OPERATOR", "reb@example.test")
    only_pa = _summary(
        client, h, zone_id=world["ZA"], pbs_id=world["PA"], on=DAY, hour_from=10
    ).json()
    assert [p["pbs_code"] for p in only_pa["pbs"]] == ["PA"]
    g2 = _summary(client, h, zone_id=world["ZA"], grid_id=world["G2"], on=DAY).json()
    assert {p["pbs_code"]: [g["grid_code"] for g in p["grids"]] for p in g2["pbs"]} == {
        "PA": ["G2"],
        "PE": ["G2"],
    }
    f3 = _summary(client, h, zone_id=world["ZA"], feeder_id=world["F3"], on=DAY).json()
    assert [p["pbs_code"] for p in f3["pbs"]] == ["PB"]
    r = _summary(client, h, zone_id=world["ZA"], pbs_id=world["PC"], on=DAY)
    assert r.status_code == 422, r.text  # PC is in another Zone
    assert _summary(client, h, zone_id=world["ZA"], pbs_id=10**9, on=DAY).status_code == 404
    for bad in ({"hour_from": 24}, {"hour_to": -1}):
        assert _summary(client, h, zone_id=world["ZA"], on=DAY, **bad).status_code == 422


def test_hour_window_wraps_past_midnight(
    client: TestClient, conn: Connection, seed: Seed, world: dict[str, int], clock: None
) -> None:
    h = headers_for(client, conn, seed, "REB_OPERATOR", "reb@example.test")
    body = _summary(
        client, h, zone_id=world["ZA"], pbs_id=world["PA"], on=DAY, hour_from=22, hour_to=1
    ).json()
    assert (body["hour_from"], body["hour_to"]) == (22, 1)
    assert [p["label"] for p in body["pbs"][0]["periods"]] == ["00:00", "01:00", "22:00", "23:00"]


def test_a_pbs_operator_sees_only_their_own_pbs(
    client: TestClient, conn: Connection, seed: Seed, world: dict[str, int], clock: None
) -> None:
    h = headers_for(client, conn, seed, "PBS_OPERATOR", "op@example.test", world["PA"])
    body = _summary(client, h, on=DAY, hour_from=10).json()  # no Zone needed: the account decides
    assert [p["pbs_code"] for p in body["pbs"]] == ["PA"]
    assert (
        _summary(client, h, pbs_id=world["PB"], on=DAY).status_code == 404
    )  # existence not leaked
    assert (
        _summary(client, h, zone_id=world["ZB"], on=DAY).json()["pbs"] == []
    )  # a filter never widens
    g1 = _summary(client, h, grid_id=world["G1"], on=DAY).json()
    assert [f["feeder_code"] for f in g1["pbs"][0]["grids"][0]["feeders"]] == ["F1", "F2"]


def test_the_summary_needs_entries_read(
    client: TestClient, conn: Connection, seed: Seed, world: dict[str, int], clock: None
) -> None:
    assert client.get(f"{API}/entries/summary", params={"zone_id": world["ZA"]}).status_code == 401


def test_entries_list_filters_by_grid_and_zone_within_the_scope(
    client: TestClient, conn: Connection, seed: Seed, world: dict[str, int], clock: None
) -> None:
    h = headers_for(client, conn, seed, "REB_OPERATOR", "reb@example.test")
    _enter(client, h, world["F1"], 10)  # PA, G1, ZA
    _enter(client, h, world["F4"], 10)  # PA, G2, ZA
    _enter(client, h, world["F5"], 10)  # PC, G1, ZB

    def feeders(hh: dict[str, str], **params: Any) -> list[int]:
        r = client.get(
            f"{API}/entries", headers=hh, params={"date_from": DAY, "date_to": DAY, **params}
        )
        assert r.status_code == 200, r.text
        return sorted(e["feeder_id"] for e in r.json()["items"])

    assert feeders(h, zone_id=world["ZA"]) == sorted([world["F1"], world["F4"]])
    assert feeders(h, grid_id=world["G1"]) == sorted([world["F1"], world["F5"]])
    assert feeders(h, zone_id=world["ZA"], grid_id=world["G1"]) == [world["F1"]]
    op = headers_for(client, conn, seed, "PBS_OPERATOR", "op@example.test", world["PA"])
    assert feeders(op, grid_id=world["G1"]) == [
        world["F1"]
    ]  # F5 (PC) stays out of a PA account's view
    assert feeders(op, zone_id=world["ZB"]) == []


def test_entries_list_filters_by_local_start_hour_within_the_scope(
    client: TestClient, conn: Connection, seed: Seed, world: dict[str, int], clock: None
) -> None:
    """Entry review's hour filter: the Asia/Dhaka clock hour of each period's start, one hour or a range, on any period length;
    it narrows only, so a PBS account still sees nothing of another PBS."""
    h = headers_for(client, conn, seed, "REB_OPERATOR", "reb@example.test")
    _enter(
        client, h, world["F1"], 8, late_reason=REASON
    )  # PA, 60-minute periods; 08 and 09 are late at 11:10
    _enter(client, h, world["F1"], 9, late_reason=REASON)
    _enter(client, h, world["F1"], 10)
    _enter(client, h, world["F5"], 10)  # PC (Zone ZB)
    r = client.post(  # PB has 30-minute periods: 10:30 Dhaka belongs to clock hour 10
        f"{API}/entries",
        headers=h,
        json={
            "feeder_id": world["F3"],
            "entry_date": DAY,
            "period_start_at": "2026-11-01T10:30:00+06:00",
            "received_from_grid_mw": "5",
        },
    )
    assert r.status_code == 201, r.text

    def found(hh: dict[str, str], **params: Any) -> list[tuple[int, str]]:
        r = client.get(
            f"{API}/entries", headers=hh, params={"date_from": DAY, "date_to": DAY, **params}
        )
        assert r.status_code == 200, r.text
        return sorted(
            (e["feeder_id"], e["period_start_at"][11:16]) for e in r.json()["items"]
        )  # +06:00

    f1, f3, f5 = world["F1"], world["F3"], world["F5"]
    assert found(h, hour_from=10) == sorted([(f1, "10:00"), (f3, "10:30"), (f5, "10:00")])
    assert found(h, hour_to=9) == [(f1, "09:00")]  # one bound alone = that hour
    assert found(h, hour_from=8, hour_to=9) == [(f1, "08:00"), (f1, "09:00")]
    assert found(h, hour_from=10, zone_id=world["ZA"]) == sorted([(f1, "10:00"), (f3, "10:30")])
    assert found(h, hour_from=23, hour_to=8) == [(f1, "08:00")]  # wraps past midnight: 23, 0..8
    op = headers_for(client, conn, seed, "PBS_OPERATOR", "op@example.test", world["PA"])
    assert found(op, hour_from=10) == [(f1, "10:00")]  # PB and PC stay out of a PA account's view
    assert found(op, hour_from=10, zone_id=world["ZB"]) == []
    for bad in ({"hour_from": 24}, {"hour_to": -1}):
        r = client.get(f"{API}/entries", headers=h, params={"date_from": DAY, **bad})
        assert r.status_code == 422, r.text
