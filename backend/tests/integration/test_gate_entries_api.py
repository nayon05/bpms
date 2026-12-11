"""Task 10 stage 10c against a real PostgreSQL: entries on a non-standard grid (GATE-1) and the U-5 takeover at a profile switch.

These tests create the versions and assignments in SQL (they predate stage 10f; the API path is in test_gate_end_to_end_api.py). NOW = 2026-11-02 12:10 Asia/Dhaka (06:10Z).
"""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for

API = "/api/v1"
NOW = datetime(2026, 11, 2, 6, 10, tzinfo=UTC)
REASON = "meter link was down for hours"


@pytest.fixture
def clock(monkeypatch):  # type: ignore[no-untyped-def]
    state = {"now": NOW}
    monkeypatch.setattr("app.features.data_entry.service.server_now", lambda db: state["now"])
    return state


def _version(
    conn: Connection, no: int, day_start: int, minutes: int, convention: str = "BEGINNING"
) -> int:
    return int(
        conn.execute(
            text(
                "INSERT INTO operational_schedule_versions (schedule_id, version_no, timezone, day_start_minute, period_minutes, "
                "period_convention, grace_minutes, late_entry_policy) SELECT id, :n, 'Asia/Dhaka', :ds, :pm, :c, 15, 'ALLOW_REASON' "
                "FROM operational_schedules WHERE schedule_key = 'STANDARD-60-BEGINNING' RETURNING id"
            ),
            {"n": no, "ds": day_start, "pm": minutes, "c": convention},
        ).scalar_one()
    )


def _world(
    seed: Seed, conn: Connection, version_id: int, start: str = "2020-01-01", end: str | None = None
):  # type: ignore[no-untyped-def]
    pa = seed.pbs(seed.zone("ZG"), "PG")
    f = seed.feeder(seed.grid("GG"), "FG")
    seed.assignment(f, pa, "2020-01-01")
    seed.schedule(pa, start=start, end=end, version_id=version_id)
    return pa, f


def _post(client: TestClient, h, f: int, day: str, **period):  # type: ignore[no-untyped-def]
    return client.post(
        f"{API}/entries",
        headers=h,
        json={"feeder_id": f, "entry_date": day, "received_from_grid_mw": "5", **period},
    )


def test_a_30_minute_06_00_grid_is_written_by_period_start(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    pa, f = _world(seed, conn, _version(conn, 60, 360, 30))
    h = headers_for(client, conn, seed, "PBS_OPERATOR", "g1@example.test", pa)
    eff = client.get(f"{API}/operational-time/effective?on=2026-11-01", headers=h).json()
    assert (
        len(eff["periods"]) == 48
        and eff["schedule"]["day_start"] == "06:00"
        and eff["periods"][0]["label"] == "06:00"
    )
    # 2026-11-02 02:30 Dhaka belongs to operational date 2026-11-01 (period 42); written on 2026-11-02 12:10 -> late
    late = _post(client, h, f, "2026-11-01", period_start_at="2026-11-02T02:30:00+06:00")
    assert late.status_code == 422 and late.json()["error"]["code"] == "late_reason_required"
    ok = _post(
        client, h, f, "2026-11-01", period_start_at="2026-11-02T02:30:00+06:00", late_reason=REASON
    )
    assert ok.status_code == 201, ok.text
    e = ok.json()
    assert (e["entry_hour"], e["period_number"], e["is_late"]) == (None, 42, True)
    assert datetime.fromisoformat(e["period_end_at"]) == datetime(2026, 11, 1, 21, 0, tzinfo=UTC)
    # on time: the 11:30-12:00 period of operational date 2026-11-02 ended at 12:00, grace to 12:15
    assert (
        _post(client, h, f, "2026-11-02", period_start_at="2026-11-02T11:30:00+06:00").json()[
            "is_late"
        ]
        is False
    )
    # an hour label cannot name a period here; an off-grid start is refused; a period that has not ended is refused
    assert (
        _post(client, h, f, "2026-11-02", entry_hour=5).json()["error"]["code"] == "period_invalid"
    )
    assert (
        _post(client, h, f, "2026-11-02", period_start_at="2026-11-02T11:15:00+06:00").json()[
            "error"
        ]["code"]
        == "period_invalid"
    )
    assert (
        _post(client, h, f, "2026-11-02", period_start_at="2026-11-02T12:00:00+06:00").json()[
            "error"
        ]["code"]
        == "entry_not_available"
    )
    # the same instant twice: the bulk path finds the existing entry by its period start and updates it
    bulk = client.put(
        f"{API}/entries/bulk",
        headers=h,
        json={
            "late_reason": REASON,
            "items": [
                {
                    "feeder_id": f,
                    "entry_date": "2026-11-01",
                    "period_start_at": "2026-11-02T02:30:00+06:00",
                    "received_from_grid_mw": "7",
                }
            ],
        },
    )
    assert bulk.status_code == 200 and bulk.json()["results"][0]["outcome"] == "updated", bulk.text
    # the draft is editable by id (its stored period; no hour label exists)
    cur = client.get(f"{API}/entries/{e['id']}", headers=h).json()
    upd = client.patch(
        f"{API}/entries/{e['id']}",
        headers=h,
        json={"version": cur["version"], "received_from_grid_mw": "8", "late_reason": REASON},
    )
    assert upd.status_code == 200 and upd.json()["received_from_grid_mw"] == "8.000"


def test_an_ending_profile_labels_by_end_and_keeps_the_hour_on_the_standard_grid(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    pa, f = _world(seed, conn, _version(conn, 61, 0, 60, "ENDING"))
    h = headers_for(client, conn, seed, "PBS_OPERATOR", "g2@example.test", pa)
    eff = client.get(f"{API}/operational-time/effective?on=2026-11-02", headers=h).json()
    assert (eff["periods"][0]["label"], eff["periods"][23]["label"]) == ("01:00", "24:00")
    e = _post(client, h, f, "2026-11-02", entry_hour=11).json()  # [11:00, 12:00), labelled 12:00
    assert (e["entry_hour"], e["period_number"]) == (11, 12)


def test_u5_a_new_profile_takes_over_at_its_first_day_start_and_supersedes_old_periods(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    """06:00-day schedule until 2026-11-02, then the 00:00 standard grid from 2026-11-03: the old day 2026-11-02 would run to
    06:00 on 11-03, but the new grid starts at 00:00 on 11-03, so the old periods from 00:00 to 06:00 are SUPERSEDED."""
    six = _version(conn, 62, 360, 60)
    pa, f = _world(seed, conn, six, start="2020-01-01", end="2026-11-02")
    seed.schedule(pa, start="2026-11-03")  # the standard v1, open-ended
    clock["now"] = datetime(2026, 11, 3, 6, 0, tzinfo=UTC)  # 2026-11-03 12:00 Dhaka
    h = headers_for(client, conn, seed, "PBS_OPERATOR", "g3@example.test", pa)
    states = {
        p["label"]: p["state"]
        for p in client.get(f"{API}/operational-time/effective?on=2026-11-02", headers=h).json()[
            "periods"
        ]
    }
    assert (
        states["23:00"] != "SUPERSEDED"
        and states["00:00"] == "SUPERSEDED"
        and states["05:00"] == "SUPERSEDED"
    )
    cut = _post(
        client, h, f, "2026-11-02", period_start_at="2026-11-03T01:00:00+06:00", late_reason=REASON
    )
    assert cut.status_code == 422 and cut.json()["error"]["code"] == "period_superseded"
    new = _post(
        client, h, f, "2026-11-03", entry_hour=1, late_reason=REASON
    )  # the same instant under the new grid is writable
    assert new.status_code == 201, new.text
    kept = _post(
        client, h, f, "2026-11-02", period_start_at="2026-11-02T23:00:00+06:00", late_reason=REASON
    )
    assert kept.status_code == 201, kept.text
