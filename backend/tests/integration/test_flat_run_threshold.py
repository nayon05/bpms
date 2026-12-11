"""U-8: the versioned flat-run threshold against REAL PostgreSQL (needs TEST_DATABASE_URL; skipped otherwise).
Versions use the real database clock: they are scheduled hours or days ahead, never at fixed calendar dates."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.features.anomalies.scan import run_anomaly_scan_job
from app.jobs.queue import ClaimedJob
from tests.integration.conftest import Seed, expect_db_error
from tests.integration.helpers import force_reserved, headers_for
from tests.integration.test_anomaly_scan import load

URL = "/api/v1/anomaly-settings/flat-run"


def in_hours(n: float) -> str:
    return (datetime.now(UTC) + timedelta(hours=n)).isoformat()


def create(
    client: TestClient,
    h: dict[str, str],
    minutes: object,
    when: str,
    reason: str = "agreed with operations",
):  # type: ignore[no-untyped-def]
    return client.post(
        f"{URL}/versions",
        headers=h,
        json={"threshold_minutes": minutes, "effective_from": when, "reason": reason},
    )


def audit_actions(conn: Connection, entity_id: int) -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            text(
                "SELECT action FROM audit_logs WHERE entity_type = 'anomaly_flat_run_version' "
                "AND entity_id = :i ORDER BY id"
            ),
            {"i": str(entity_id)},
        )
    ]


def test_the_baseline_is_24_hours_with_the_approved_bounds(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    r = client.get(URL, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["minimum"], body["default"], body["maximum"]) == (60, 1440, 10080)
    assert (
        body["current"]["version_no"],
        body["current"]["threshold_minutes"],
        body["current"]["state"],
    ) == (1, 1440, "CURRENT")
    assert body["current"]["cancellable"] is False and [
        v["version_no"] for v in body["versions"]
    ] == [1]


def test_only_a_super_admin_can_read_or_change_it(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    p = seed.pbs(seed.zone())
    for role, email in (
        ("PBS_ADMIN", "pa@example.test"),
        ("PBS_OPERATOR", "po@example.test"),
        ("PBS_REPORT_VIEWER", "rv@example.test"),
    ):
        h = headers_for(client, conn, seed, role, email, p)
        assert client.get(URL, headers=h).status_code == 403, role
        assert create(client, h, 720, in_hours(2)).status_code == 403, role
    # a custom role holding the permission is still refused: the SUPER_ADMIN role is required as well
    rid = seed.one(
        "INSERT INTO roles (name, description) VALUES ('T_CFG', 'test role') RETURNING id"
    )
    force_reserved(conn, rid, "anomalies:configure")
    h = headers_for(client, conn, seed, "T_CFG", "cfg@example.test", p)
    assert client.get(URL, headers=h).status_code == 403
    assert create(client, h, 720, in_hours(2)).status_code == 403
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    scheduled = create(client, su, 720, in_hours(2)).json()["id"]
    assert client.delete(f"{URL}/versions/{scheduled}", headers=h).status_code == 403
    assert audit_actions(conn, scheduled) == [
        "flat_run_version.create"
    ]  # the refused cancel changed nothing
    assert client.get(URL).status_code == 401


def test_a_future_version_is_scheduled_audited_and_can_be_cancelled_before_it_starts(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    r = create(client, h, 720, in_hours(48))
    assert r.status_code == 201, r.text
    v = r.json()
    assert (v["version_no"], v["threshold_minutes"], v["state"], v["cancellable"]) == (
        2,
        720,
        "SCHEDULED",
        True,
    )
    assert audit_actions(conn, v["id"]) == ["flat_run_version.create"]
    assert (
        client.get(URL, headers=h).json()["current"]["threshold_minutes"] == 1440
    )  # not in force yet
    assert client.delete(f"{URL}/versions/{v['id']}", headers=h).status_code == 204
    assert audit_actions(conn, v["id"]) == ["flat_run_version.create", "flat_run_version.cancel"]
    assert [x["version_no"] for x in client.get(URL, headers=h).json()["versions"]] == [1]
    baseline = client.get(URL, headers=h).json()["current"]["id"]
    r = client.delete(f"{URL}/versions/{baseline}", headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "flat_run_version_in_force"
    assert client.delete(f"{URL}/versions/999999", headers=h).status_code == 404


def test_bounds_past_dates_conflicts_and_no_op_changes_are_refused(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    for bad in (59, 10081, 0):
        r = create(client, h, bad, in_hours(2))
        assert r.status_code == 422 and r.json()["error"]["code"] == "threshold_out_of_range", bad
    for bad in (720.5, "720", None, True):
        assert create(client, h, bad, in_hours(2)).status_code == 422, bad
    assert create(client, h, 720, "2026-01-01T00:00:00").status_code == 422  # no UTC offset
    r = create(client, h, 720, in_hours(-1))
    assert r.status_code == 422 and r.json()["error"]["code"] == "effective_in_past"
    r = create(client, h, 1440, in_hours(2))
    assert r.status_code == 409 and r.json()["error"]["code"] == "nothing_to_change"
    assert create(client, h, 60, in_hours(3)).status_code == 201
    r = create(client, h, 10080, in_hours(2))
    assert r.status_code == 409 and r.json()["error"]["code"] == "effective_conflict"
    assert create(client, h, 10080, in_hours(4)).status_code == 201
    r = client.post(
        f"{URL}/versions",
        headers=h,
        json={
            "threshold_minutes": 720,
            "effective_from": in_hours(5),
            "reason": "x y z",
            "pbs_id": 1,
        },
    )
    assert r.status_code == 422  # it is global: no PBS field


def test_the_database_guards_the_table_without_the_api(conn: Connection) -> None:
    assert "immutable" in expect_db_error(
        conn, "UPDATE anomaly_flat_run_versions SET threshold_minutes = 60"
    )
    assert "not taken effect" in expect_db_error(
        conn, "DELETE FROM anomaly_flat_run_versions WHERE version_no = 1"
    )
    ins = (
        "INSERT INTO anomaly_flat_run_versions (version_no, threshold_minutes, effective_from, reason) "
        "VALUES (:n, :m, :e, 'test row')"
    )
    future = datetime.now(UTC) + timedelta(days=2)
    assert "ck_flat_run_threshold" in expect_db_error(conn, ins, {"n": 2, "m": 59, "e": future})
    assert "ck_flat_run_threshold" in expect_db_error(conn, ins, {"n": 2, "m": 10081, "e": future})
    assert "in the future" in expect_db_error(
        conn, ins, {"n": 2, "m": 720, "e": datetime.now(UTC) - timedelta(hours=1)}
    )
    conn.execute(text(ins), {"n": 2, "m": 720, "e": future})
    assert "after every existing version" in expect_db_error(
        conn, ins, {"n": 3, "m": 600, "e": future - timedelta(hours=1)}
    )


def test_the_scan_uses_the_version_in_force_and_records_it_on_flags_and_audit(
    seed: Seed, conn: Connection
) -> None:
    """A 8-hour stuck value: not a flat run under the 24-hour baseline, a flat run once a 6-hour version is in force."""
    real_now = datetime.now(UTC)
    conn.execute(
        text(
            "INSERT INTO anomaly_flat_run_versions (version_no, threshold_minutes, effective_from, reason) "
            "VALUES (2, 360, :e, 'test: six hours')"
        ),
        {"e": real_now + timedelta(days=1)},
    )
    scan_at = (real_now + timedelta(days=3)).replace(minute=0, second=0, microsecond=0)
    today = (scan_at + timedelta(hours=6)).date()  # the Asia/Dhaka business date
    p = seed.pbs(seed.zone("ZS"), "PS")
    f = seed.feeder(seed.grid("GS"), "FS")
    a, u = seed.assignment(f, p, "2020-01-01"), seed.user("scan@example.test")
    stuck_day = today - timedelta(days=1)
    load(conn, a, f, p, u, end=today, overrides={(stuck_day, h): 42.0 for h in range(2, 10)})

    def scan(at: datetime) -> dict:  # type: ignore[type-arg]
        with Session(
            bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False
        ) as db:
            return run_anomaly_scan_job(
                db, ClaimedJob(1, "ANOMALY_SCAN", {}, 1, 3), get_settings(), now=at
            )

    before = scan(real_now)  # baseline in force; this data window is far from the stuck day
    assert (before["flat_run_minutes"], before["flat_run_config_version"]) == (1440, 1)
    summary = scan(scan_at)
    assert (summary["flat_run_minutes"], summary["flat_run_config_version"]) == (360, 2)
    rows = conn.execute(
        text(
            "SELECT ts_start, score, parameters, detail FROM anomaly_detections WHERE rule = 'FLAT_RUN'"
        )
    ).all()
    assert len(rows) == 1
    ts_start, score, params, detail = rows[0]
    assert ts_start == datetime(
        stuck_day.year, stuck_day.month, stuck_day.day, 2, tzinfo=UTC
    ) - timedelta(hours=6)
    assert float(score) == 8.0 and detail == {
        "hours": 8,
        "elapsed_minutes": 480,
        "threshold_minutes": 360,
    }
    assert params["flat_run_minutes"] == 360 and params["flat_run_config_version"] == 2
    audit = conn.execute(
        text(
            "SELECT new_values FROM audit_logs WHERE action = 'anomaly.scan_completed' ORDER BY id DESC "
            "LIMIT 1"
        )
    ).scalar_one()
    assert audit["flat_run_minutes"] == 360 and audit["flat_run_config_version"] == 2
