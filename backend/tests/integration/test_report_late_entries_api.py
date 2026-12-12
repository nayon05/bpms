"""REP-2 step R-7 against a real PostgreSQL (SAVEPOINT-isolated): the Late entries report.

The entries are written through the real API with the service clock controlled (as in test_entry_operational_time), so the
server, not the test, decides which writes are late. NOW = 2026-11-01 11:10 Asia/Dhaka: the 10:00 hour is still inside its grace
(on time), the 09:00 and 08:00 hours are late. Later, at 12:00, editing the 10:00 entry is a late edit.

PA on 2026-11-01: FA 10:00 on time, FA 09:00 late (R1), FA2 08:00 late (R2), the 10:00 entry edited late (R3), and one legacy
(backfilled) row that was never judged. PB: FB 09:00 late (RB).
"""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for

API = "/api/v1"
R = f"{API}/reports/late-entries"
X = f"{API}/reports/export"
DAY = "2026-11-01"
Q = f"date_from={DAY}&date_to={DAY}"
NOW = datetime(2026, 11, 1, 5, 10, tzinfo=UTC)  # 11:10 Asia/Dhaka
LATER = datetime(2026, 11, 1, 6, 0, tzinfo=UTC)  # 12:00 Asia/Dhaka
R1, R2, R3, RB = (
    "meter link was down at the grid",
    "operator shift change delayed the readings",
    "corrected after the substation called back",
    "PB substation radio was out of order",
)


@pytest.fixture
def clock(monkeypatch):  # type: ignore[no-untyped-def]
    state = {"now": NOW}
    monkeypatch.setattr("app.features.data_entry.service.server_now", lambda db: state["now"])
    return state


def post(client, h, f, hour, reason=None):  # type: ignore[no-untyped-def]
    body = {"feeder_id": f, "entry_date": DAY, "entry_hour": hour, "received_from_grid_mw": "5"}
    if reason:
        body["late_reason"] = reason
    r = client.post(f"{API}/entries", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def build(client: TestClient, conn: Connection, seed: Seed, clock):  # type: ignore[no-untyped-def]
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    pa, pb = seed.pbs(za, "PA"), seed.pbs(zb, "PB")
    g = seed.grid("G1")
    fa, fa2, fb = seed.feeder(g, "FA"), seed.feeder(g, "FA2"), seed.feeder(seed.grid("G2"), "FB")
    aa = seed.assignment(fa, pa, "2020-01-01")
    seed.assignment(fa2, pa, "2020-01-01")
    seed.assignment(fb, pb, "2020-01-01")
    seed.schedule(pa)
    seed.schedule(pb)
    seed.entry(
        aa, fa, pa, seed.user(), date=DAY, hour=3
    )  # legacy-only insert: backfilled, never judged
    opa = headers_for(client, conn, seed, "PBS_OPERATOR", "late.opa@example.test", pa)
    opb = headers_for(client, conn, seed, "PBS_OPERATOR", "late.opb@example.test", pb)
    on_time = post(client, opa, fa, 10)
    late = post(client, opa, fa, 9, R1)
    assert late["is_late"] and not on_time["is_late"]
    clock["now"] = NOW.replace(minute=12)
    post(client, opa, fa2, 8, R2)
    post(client, opb, fb, 9, RB)
    clock["now"] = LATER
    edit = client.patch(
        f"{API}/entries/{on_time['id']}",
        headers=opa,
        json={"version": on_time["version"], "received_from_grid_mw": "6", "late_reason": R3},
    )
    assert edit.status_code == 200, edit.text
    return dict(za=za, zb=zb, pa=pa, pb=pb, fa=fa, fb=fb, g=g)


def test_late_first_recordings_late_edits_and_unjudged_legacy_rows_per_pbs_and_day(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    w = build(client, conn, seed, clock)
    h = headers_for(client, conn, seed, "SUPER_ADMIN", "late.su@example.test")
    r = client.get(f"{R}?{Q}", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 2 and body["meta"]["grain"] == "LATE"
    assert body["meta"]["statuses"] == [
        "DRAFT",
        "SUBMITTED",
        "APPROVED",
        "CORRECTED",
        "LOCKED",
    ]  # every status by default
    assert any("not judged" in x for x in body["meta"]["warnings"])
    pa, pb = body["items"]
    assert (pa["pbs_code"], pb["pbs_code"]) == ("PA", "PB")
    assert (
        pa["entries"],
        pa["entries_not_judged"],
        pa["late_first_recordings"],
        pa["late_edits"],
    ) == (4, 1, 2, 1)
    assert Decimal(pa["late_pct"]) == Decimal(
        "66.67"
    )  # 2 of the 3 judged entries; the legacy row is not counted as on time
    assert pa["late_reasons"][0] == R3 and pa["late_reasons"][1:] == [R2, R1]  # newest first
    assert pa["latest_late_at"] is not None
    assert (pb["entries"], pb["late_first_recordings"], pb["late_edits"], pb["late_reasons"]) == (
        1,
        1,
        0,
        [RB],
    )
    assert Decimal(pb["late_pct"]) == 100

    narrowed = client.get(f"{R}?{Q}&hour_from=9&hour_to=9&zone_id={w['za']}", headers=h).json()
    assert [i["pbs_code"] for i in narrowed["items"]] == ["PA"]
    one = narrowed["items"][0]
    assert (
        one["entries"],
        one["late_first_recordings"],
        one["late_edits"],
        one["late_reasons"],
    ) == (1, 1, 0, [R1])
    assert (
        client.get(f"{R}?{Q}&status=APPROVED", headers=h).json()["total"] == 0
    )  # chosen statuses narrow
    assert client.get(f"{R}?{Q}&grid_id={w['g']}", headers=h).json()["total"] == 1
    legacy_only = client.get(f"{R}?{Q}&hour_from=3&hour_to=3", headers=h).json()["items"][0]
    assert (legacy_only["entries_not_judged"], legacy_only["late_pct"]) == (
        1,
        None,
    )  # nothing judged: no share, never 0
    assert client.get(f"{R}?date_from=2025-01-01&date_to=2026-11-01", headers=h).status_code == 422

    # A legacy row's first recording was never judged, but a later late edit of it is (the server judged that write).
    eid, version = conn.execute(
        text(
            "SELECT id, version FROM hourly_power_entries WHERE period_backfilled AND pbs_id = :p"
        ),
        {"p": w["pa"]},
    ).one()
    opa = headers_for(client, conn, seed, "PBS_OPERATOR", "late.opa2@example.test", w["pa"])
    fixed = client.patch(
        f"{API}/entries/{eid}",
        headers=opa,
        json={
            "version": version,
            "received_from_grid_mw": "7",
            "late_reason": "legacy reading fixed after audit",
        },
    )
    assert fixed.status_code == 200, fixed.text
    legacy = client.get(f"{R}?{Q}&hour_from=3&hour_to=3", headers=h).json()["items"][0]
    assert (
        legacy["entries_not_judged"],
        legacy["late_first_recordings"],
        legacy["late_edits"],
    ) == (1, 0, 1)
    assert legacy["late_pct"] is None and legacy["late_reasons"] == [
        "legacy reading fixed after audit"
    ]


def test_only_accounts_with_entries_read_see_it_within_their_scope_and_the_download_follows(
    client: TestClient, conn: Connection, seed: Seed, clock
) -> None:
    w = build(client, conn, seed, clock)
    viewer = headers_for(client, conn, seed, "PBS_REPORT_VIEWER", "late.v@example.test", w["pa"])
    mine = client.get(f"{R}?{Q}", headers=viewer).json()
    assert [i["pbs_code"] for i in mine["items"]] == ["PA"]
    assert RB not in str(mine)
    for url in (
        f"{R}?{Q}&pbs_id={w['pb']}",
        f"{R}?{Q}&zone_id={w['zb']}",
        f"{R}?{Q}&feeder_id={w['fb']}",
    ):
        assert client.get(url, headers=viewer).status_code == 404, url

    reb = headers_for(client, conn, seed, "REB_REPORT_VIEWER", "late.reb@example.test")
    assert (
        client.get(f"{API}/reports/missing-data?{Q}", headers=reb).status_code == 200
    )  # reports:read alone
    assert client.get(f"{R}?{Q}", headers=reb).status_code == 403  # REP-2-Q2: no entries:read
    before = conn.execute(
        text("SELECT count(*) FROM audit_logs WHERE action = 'reports.export'")
    ).scalar_one()
    assert client.get(f"{X}?{Q}&kind=late&format=csv", headers=reb).status_code == 403
    after = conn.execute(
        text("SELECT count(*) FROM audit_logs WHERE action = 'reports.export'")
    ).scalar_one()
    assert after == before

    f = client.get(f"{X}?{Q}&kind=late&format=csv", headers=viewer)
    assert f.status_code == 200, f.text
    assert (
        'filename="bpms-late-entries-2026-11-01-2026-11-01.csv"' in f.headers["content-disposition"]
    )
    text_body = f.content.decode("utf-8-sig")
    assert "Late entries by PBS and day" in text_body and "Latest late reasons" in text_body
    assert R3 in text_body and RB not in text_body
    logged = conn.execute(
        text(
            "SELECT new_values FROM audit_logs WHERE action = 'reports.export' ORDER BY id DESC LIMIT 1"
        )
    ).scalar_one()
    assert (logged["kind"], logged["grain"], logged["rows"]) == ("late", "LATE", 1)
    assert R3 not in str(logged)  # the audit never holds the reasons
    x = client.get(f"{X}?{Q}&kind=late&format=xlsx", headers=viewer)
    assert x.status_code == 200 and x.content[:2] == b"PK"
