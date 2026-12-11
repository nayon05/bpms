"""Task 6 against a real PostgreSQL: availability, lateness, reasons, revisions, schedule resolution, the effective endpoint.

Time is controlled by replacing data_entry.service.server_now (the one place the service reads the authoritative clock).
NOW = 2026-11-01 11:10 Asia/Dhaka: the 10:00 hour ended at 11:00 and its grace runs to 11:15 (on time); the 09:00 hour's grace
ended at 10:15 (late); the 11:00 hour has not ended.
"""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for

API = "/api/v1"
DAY = "2026-11-01"
NOW = datetime(2026, 11, 1, 5, 10, tzinfo=UTC)  # 11:10 Asia/Dhaka
REASON = "meter link was down"


@pytest.fixture
def clock(monkeypatch):  # type: ignore[no-untyped-def]
    state = {"now": NOW}
    monkeypatch.setattr("app.features.data_entry.service.server_now", lambda db: state["now"])
    return state


def dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def world(seed: Seed, *, schedule: bool = True):  # type: ignore[no-untyped-def]
    z = seed.zone("ZA")
    pa = seed.pbs(z, "PA")
    f = seed.feeder(seed.grid(), "FA")
    seed.assignment(f, pa, "2020-01-01")
    if schedule:
        seed.schedule(pa)
    return pa, f


def post(client, h, f, hour, day=DAY, **extra):  # type: ignore[no-untyped-def]
    return client.post(
        f"{API}/entries",
        headers=h,
        json={
            "feeder_id": f,
            "entry_date": day,
            "entry_hour": hour,
            "received_from_grid_mw": "5",
            **extra,
        },
    )


def revs(client, h, eid):  # type: ignore[no-untyped-def]
    return client.get(f"{API}/entries/{eid}/revisions", headers=h).json()


def op(client, conn, seed, pbs, email="op@example.test"):  # type: ignore[no-untyped-def]
    return headers_for(client, conn, seed, "PBS_OPERATOR", email, pbs)


def count(conn: Connection) -> int:
    return int(conn.execute(text("SELECT count(*) FROM hourly_power_entries")).scalar_one())


# ---- create ------------------------------------------------------------------------------------------------------------------
def test_on_time_create_stores_the_period_and_its_schedule_version(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    pa, f = world(seed)
    h = op(client, conn, seed, pa)
    r = post(client, h, f, 10, late_reason="not needed on time")
    assert r.status_code == 201, r.text
    e = r.json()
    assert (
        e["is_late"] is False and e["late_reason"] is None
    )  # a reason sent with an on-time write is ignored
    assert dt(e["period_start_at"]) == datetime(2026, 11, 1, 4, 0, tzinfo=UTC)  # 10:00 Dhaka
    assert dt(e["period_end_at"]) == datetime(2026, 11, 1, 5, 0, tzinfo=UTC)
    assert e["operational_date"] == DAY and e["period_number"] == 11 and e["entry_hour"] == 10
    assert e["schedule_version_id"] == seed.schedule_version() and dt(e["first_recorded_at"]) == NOW
    rv = revs(client, h, e["id"])
    assert len(rv) == 1 and rv[0]["is_late_write"] is False and rv[0]["change_reason"] is None
    assert rv[0]["server_received_at"] is not None


def test_late_create_needs_a_reason_and_records_it_on_the_entry_and_the_revision(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    pa, f = world(seed)
    h = op(client, conn, seed, pa)
    before = count(conn)
    for body in ({}, {"late_reason": ""}, {"late_reason": "   "}):
        r = post(client, h, f, 9, **body)
        assert r.status_code == 422 and r.json()["error"]["code"] == "late_reason_required", r.text
    assert count(conn) == before  # a refused write leaves nothing behind
    r = post(client, h, f, 9, late_reason=f"  {REASON}  ")
    assert r.status_code == 201
    e = r.json()
    assert e["is_late"] is True and e["late_reason"] == REASON  # stored trimmed
    rv = revs(client, h, e["id"])
    assert rv[0]["is_late_write"] is True and rv[0]["change_reason"] == REASON
    audit = (
        conn.execute(
            text("SELECT new_values FROM audit_logs WHERE action = 'entry.create' ORDER BY id DESC")
        )
        .scalars()
        .first()
    )
    assert audit["is_late"] is True and audit["late_reason"] == REASON  # a late write is audited


def test_the_grace_deadline_instant_is_on_time_and_one_second_later_is_late(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    pa, f = world(seed)
    h = op(client, conn, seed, pa)
    clock["now"] = datetime(
        2026, 11, 1, 5, 15, tzinfo=UTC
    )  # exactly 11:15: the deadline instant itself
    assert post(client, h, f, 10).json()["is_late"] is False
    clock["now"] = datetime(2026, 11, 1, 5, 15, 1, tzinfo=UTC)  # one second after the deadline
    r = post(client, h, f, 10)  # same period: now late (judged before the key conflict)
    assert r.status_code == 422 and r.json()["error"]["code"] == "late_reason_required"


def test_a_period_that_has_not_ended_cannot_be_entered_even_with_a_reason(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    pa, f = world(seed)
    h = op(client, conn, seed, pa)
    r = post(client, h, f, 11, late_reason=REASON)  # 11:00-12:00 ends after NOW
    assert r.status_code == 422 and r.json()["error"]["code"] == "entry_not_available"
    clock["now"] = datetime(
        2026, 11, 1, 6, 0, tzinfo=UTC
    )  # exactly 12:00 Dhaka: the period has ended
    assert post(client, h, f, 11).status_code == 201
    assert (
        post(client, h, f, 12, day="2026-11-02").json()["error"]["code"] == "entry_not_available"
    )  # tomorrow


def test_no_schedule_fails_closed_including_the_day_before_the_schedule_starts(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    z = seed.zone("ZB")
    pb = seed.pbs(z, "PB")
    f = seed.feeder(seed.grid("GB"), "FB")
    seed.assignment(f, pb, "2020-01-01")
    h = op(client, conn, seed, pb, "ob@example.test")
    r = post(client, h, f, 10)
    assert r.status_code == 409 and r.json()["error"]["code"] == "operational_schedule_missing"
    seed.schedule(pb, start="2026-11-01")
    assert (
        post(client, h, f, 10, day="2026-10-31", late_reason=REASON).json()["error"]["code"]
        == "operational_schedule_missing"
    )
    assert post(client, h, f, 10).status_code == 201
    assert count(conn) == 1


def test_the_schedule_version_is_resolved_by_the_operational_date_and_kept_on_the_entry(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    z = seed.zone("ZC")
    pc = seed.pbs(z, "PC")
    f = seed.feeder(seed.grid("GC"), "FC")
    seed.assignment(f, pc, "2020-01-01")
    v1, v2 = seed.schedule_version(1), seed.new_schedule_version(2)
    seed.schedule(pc, "2020-01-01", "2026-10-31", v1)
    seed.schedule(pc, "2026-11-01", None, v2)
    h = op(client, conn, seed, pc, "oc@example.test")
    old = post(client, h, f, 10, day="2026-10-31", late_reason=REASON).json()
    new = post(client, h, f, 10).json()
    assert (
        old["schedule_version_id"] == v1 and new["schedule_version_id"] == v2
    )  # inclusive boundaries, adjacent periods
    clock["now"] = NOW + timedelta(days=3)
    e = client.get(f"{API}/entries/{old['id']}", headers=h).json()
    assert e["schedule_version_id"] == v1  # history is never reinterpreted


def test_clients_cannot_set_lateness_or_the_period(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    pa, f = world(seed)
    h = op(client, conn, seed, pa)
    e = post(
        client,
        h,
        f,
        10,
        is_late=True,
        period_end_at="2020-01-01T00:00:00+06:00",
        schedule_version_id=999,
        first_recorded_at="2020-01-01T00:00:00+06:00",
    ).json()
    assert e["is_late"] is False and e["schedule_version_id"] == seed.schedule_version()
    assert (
        dt(e["period_start_at"]) == datetime(2026, 11, 1, 4, 0, tzinfo=UTC)
        and dt(e["first_recorded_at"]) == NOW
    )
    # Task 10 (GATE-1): period_start_at NAMES a period; naming it twice (hour AND start) is refused, never silently resolved
    both = post(client, h, f, 11, period_start_at="2026-11-01T11:00:00+06:00")
    assert both.status_code == 422


# ---- update ------------------------------------------------------------------------------------------------------------------
def test_a_late_edit_needs_a_reason_which_travels_on_the_revision_and_the_entry_keeps_its_first_write_lateness(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    pa, f = world(seed)
    h = op(client, conn, seed, pa)
    e = post(client, h, f, 10).json()  # on time
    clock["now"] = datetime(
        2026, 11, 1, 8, 0, tzinfo=UTC
    )  # three hours later: any further write is late
    url = f"{API}/entries/{e['id']}"
    noop = client.patch(
        url, headers=h, json={"version": e["version"], "received_from_grid_mw": "5"}
    )
    assert (
        noop.status_code == 200 and noop.json()["version"] == e["version"]
    )  # not a write: not gated, no revision
    assert len(revs(client, h, e["id"])) == 1
    r = client.patch(url, headers=h, json={"version": e["version"], "received_from_grid_mw": "6"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "late_reason_required"
    ok = client.patch(
        url,
        headers=h,
        json={"version": e["version"], "received_from_grid_mw": "6", "late_reason": REASON},
    )
    assert (
        ok.status_code == 200 and ok.json()["is_late"] is False and ok.json()["late_reason"] is None
    )
    rv = revs(client, h, e["id"])
    assert [(x["is_late_write"], x["change_reason"]) for x in rv] == [(False, None), (True, REASON)]
    last = (
        conn.execute(
            text("SELECT new_values FROM audit_logs WHERE action = 'entry.update' ORDER BY id DESC")
        )
        .scalars()
        .first()
    )
    assert last["late_write"] is True and last["late_write_reason"] == REASON


def test_legacy_rows_get_a_derived_period_but_writes_are_still_gated_by_the_schedule_in_force(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    pa, f = world(seed, schedule=False)
    uid = seed.user("legacy@example.test")
    a = int(
        conn.execute(
            text("SELECT id FROM feeder_pbs_assignments WHERE feeder_id = :f"), {"f": f}
        ).scalar_one()
    )
    eid = seed.entry(a, f, pa, uid, date="2026-10-20", hour=3, status="DRAFT")
    h = op(client, conn, seed, pa)
    cur = client.get(f"{API}/entries/{eid}", headers=h).json()
    # Task 9 (0035): a row inserted without a period gets it derived from (date, hour) under U-1; the PBS still has no schedule
    derived = "2026-10-19T21:00:00Z"  # 2026-10-20 03:00 Asia/Dhaka
    assert cur["period_start_at"].replace("+00:00", "Z").startswith(derived[:16]) or cur[
        "period_start_at"
    ].startswith("2026-10-20T03:00:00+06")
    assert cur["schedule_version_id"] is not None and cur["is_late"] is False
    url = f"{API}/entries/{eid}"
    r = client.patch(
        url, headers=h, json={"version": cur["version"], "loadshed_mw": "20", "late_reason": REASON}
    )
    assert (
        r.status_code == 409 and r.json()["error"]["code"] == "operational_schedule_missing"
    )  # fail closed
    seed.schedule(pa, start="2020-01-01")
    assert (
        client.patch(url, headers=h, json={"version": cur["version"], "loadshed_mw": "20"}).json()[
            "error"
        ]["code"]
        == "late_reason_required"
    )
    ok = client.patch(
        url, headers=h, json={"version": cur["version"], "loadshed_mw": "20", "late_reason": REASON}
    )
    assert (
        ok.status_code == 200 and ok.json()["period_start_at"] == cur["period_start_at"]
    )  # the period never changes


# ---- bulk ----------------------------------------------------------------------------------------------------------------------
def test_bulk_applies_the_request_reason_only_to_late_items_and_never_leaks_it_between_items(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    pa, f = world(seed)
    h = op(client, conn, seed, pa)

    def item(hour, **v):
        return {
            "feeder_id": f,
            "entry_date": DAY,
            "entry_hour": hour,
            "received_from_grid_mw": "1",
            **v,
        }

    r = client.put(
        f"{API}/entries/bulk",
        headers=h,
        json={"late_reason": REASON, "items": [item(9), item(10), item(11)]},
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert [x["outcome"] for x in out["results"]] == ["created", "created", "rejected"]
    assert [x["late"] for x in out["results"]] == [True, False, False]
    assert out["results"][2]["error"]["code"] == "entry_not_available"
    late_id, ontime_id = out["results"][0]["entry_id"], out["results"][1]["entry_id"]
    assert (
        revs(client, h, late_id)[0]["is_late_write"] is True
        and revs(client, h, late_id)[0]["change_reason"] == REASON
    )
    leak = revs(client, h, ontime_id)[0]
    assert (
        leak["is_late_write"] is False and leak["change_reason"] is None
    )  # the previous item's context was reset
    got = client.get(f"{API}/entries/{ontime_id}", headers=h).json()
    assert got["is_late"] is False and got["late_reason"] is None
    audit = (
        conn.execute(
            text(
                "SELECT new_values FROM audit_logs WHERE action = 'entry.bulk_upsert' ORDER BY id DESC"
            )
        )
        .scalars()
        .first()
    )
    assert audit["late_items"] == 1 and audit["late_reason"] == REASON


def test_bulk_without_a_reason_rejects_only_the_late_items(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    pa, f = world(seed)
    h = op(client, conn, seed, pa)

    def item(hour):
        return {
            "feeder_id": f,
            "entry_date": DAY,
            "entry_hour": hour,
            "received_from_grid_mw": "1",
        }

    out = client.put(
        f"{API}/entries/bulk", headers=h, json={"items": [item(8), item(10), item(7)]}
    ).json()
    assert [x["outcome"] for x in out["results"]] == ["rejected", "created", "rejected"]
    assert [x["error"]["code"] for x in (out["results"][0], out["results"][2])] == [
        "late_reason_required"
    ] * 2
    assert out["created"] == 1 and out["rejected"] == 2


def test_bulk_update_of_a_draft_follows_the_same_rule(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    pa, f = world(seed)
    h = op(client, conn, seed, pa)
    post(client, h, f, 10)
    clock["now"] = datetime(2026, 11, 1, 8, 0, tzinfo=UTC)
    changed = {"feeder_id": f, "entry_date": DAY, "entry_hour": 10, "received_from_grid_mw": "9"}
    same = {"feeder_id": f, "entry_date": DAY, "entry_hour": 10, "received_from_grid_mw": "5"}
    assert (
        client.put(f"{API}/entries/bulk", headers=h, json={"items": [same]}).json()["results"][0][
            "outcome"
        ]
        == "unchanged"
    )
    assert (
        client.put(f"{API}/entries/bulk", headers=h, json={"items": [changed]}).json()["results"][
            0
        ]["error"]["code"]
        == "late_reason_required"
    )
    ok = client.put(
        f"{API}/entries/bulk", headers=h, json={"late_reason": REASON, "items": [changed]}
    ).json()["results"][0]
    assert ok["outcome"] == "updated" and ok["late"] is True


# ---- workflow ------------------------------------------------------------------------------------------------------------------
def test_a_correction_keeps_its_own_reason_and_gets_no_lateness_gate(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    pa, f = world(seed)
    op_h = op(client, conn, seed, pa)
    ad = headers_for(client, conn, seed, "PBS_ADMIN", "ad@example.test", pa)
    ad2 = headers_for(
        client, conn, seed, "PBS_ADMIN", "ad2@example.test", pa
    )  # D-03: the approver must not be the submitter
    e = post(client, op_h, f, 10).json()
    clock["now"] = NOW + timedelta(days=30)  # far past any grace period

    def t(action, v, who=ad, **x):
        return client.post(
            f"{API}/entries/{e['id']}/transitions",
            headers=who,
            json={"action": action, "version": v, **x},
        )

    s = t("SUBMIT", e["version"]).json()
    a = t("APPROVE", s["version"], ad2).json()
    c = t("CORRECT", a["version"], reason="re-read the meter", values={"loadshed_mw": "13"})
    assert c.status_code == 200 and c.json()["status"] == "CORRECTED"
    rv = revs(client, ad, e["id"])
    assert rv[-1]["change_reason"] == "re-read the meter" and rv[-1]["is_late_write"] is False


# ---- the scoped read endpoint -----------------------------------------------------------------------------------------------------
def test_effective_schedule_for_the_entry_screen_is_scoped_and_server_timed(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    pa, f = world(seed)
    z = seed.zone("ZZ")
    pz = seed.pbs(z, "PZ")  # another PBS, no schedule
    h = op(client, conn, seed, pa)
    r = client.get(f"{API}/operational-time/effective?on={DAY}", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pbs_id"] == pa and body["operational_date"] == DAY and len(body["periods"]) == 24
    assert dt(body["server_time"]) == NOW
    s = body["schedule"]
    assert (
        s["schedule_key"],
        s["version_no"],
        s["timezone"],
        s["day_start"],
        s["period_minutes"],
        s["grace_minutes"],
    ) == ("STANDARD-60-BEGINNING", 1, "Asia/Dhaka", "00:00", 60, 15)
    states = {p["period_number"]: p["state"] for p in body["periods"]}
    assert (
        states[11] == "ENDED_ON_TIME_WINDOW"
        and states[10] == "ENDED_LATE"
        and states[12] == "NOT_ENDED"
    )
    assert body["periods"][10]["label"] == "10:00" and dt(
        body["periods"][10]["deadline_at"]
    ) == datetime(2026, 11, 1, 5, 15, tzinfo=UTC)
    assert (
        client.get(f"{API}/operational-time/effective?pbs_id={pz}", headers=h).status_code == 404
    )  # across PBS: not found
    assert (
        client.get(f"{API}/operational-time/effective?pbs_id={pa}", headers=h).status_code == 200
    )  # own PBS, explicit
    future = client.get(f"{API}/operational-time/effective?on=2026-11-05", headers=h).json()
    assert {p["state"] for p in future["periods"]} == {"NOT_ENDED"}
    assert (
        client.get(f"{API}/operational-time/effective?on=2019-12-31", headers=h).json()["error"][
            "code"
        ]
        == "operational_schedule_missing"
    )
    assert client.get(f"{API}/operational-time/effective").status_code == 401


def test_effective_schedule_for_a_super_admin_needs_a_pbs_and_reports_a_missing_schedule_as_404(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    pa, f = world(seed)
    z = seed.zone("ZY")
    py = seed.pbs(z, "PY")
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    assert client.get(f"{API}/operational-time/effective", headers=su).status_code == 422
    assert (
        client.get(f"{API}/operational-time/effective?pbs_id={pa}", headers=su).status_code == 200
    )
    r = client.get(f"{API}/operational-time/effective?pbs_id={py}", headers=su)
    assert r.status_code == 404 and r.json()["error"]["code"] == "operational_schedule_missing"


# ---- U-14: a late reason has 10 to 200 meaningful characters (new input only) -----------------------------------------------
def test_a_late_reason_outside_10_to_200_meaningful_characters_is_refused_and_nothing_is_stored(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    pa, f = world(seed)
    h = op(client, conn, seed, pa)
    before = count(conn)
    for reason in ("a" * 9, "   " + "a" * 9 + "   ", "a" * 201):
        r = post(client, h, f, 9, late_reason=reason)
        assert r.status_code == 422 and r.json()["error"]["code"] == "late_reason_invalid", r.text
    assert count(conn) == before  # a refused write leaves nothing behind
    assert post(client, h, f, 9, late_reason="a" * 10).status_code == 201  # exactly the minimum
    assert post(client, h, f, 8, late_reason="a" * 200).status_code == 201  # exactly the maximum


def test_bulk_reports_an_invalid_request_reason_per_late_item_but_not_for_on_time_items(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    pa, f = world(seed)
    h = op(client, conn, seed, pa)

    def item(hour):
        return {
            "feeder_id": f,
            "entry_date": DAY,
            "entry_hour": hour,
            "received_from_grid_mw": "1",
        }

    r = client.put(
        f"{API}/entries/bulk",
        headers=h,
        json={"late_reason": "too short", "items": [item(9), item(10)]},
    )
    assert r.status_code == 200, r.text
    res = r.json()["results"]
    assert (res[0]["outcome"], res[0]["error"]["code"]) == (
        "rejected",
        "late_reason_invalid",
    )  # hour 9 is late
    assert res[1]["outcome"] == "created"  # hour 10 is on time: unused
