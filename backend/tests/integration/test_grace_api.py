"""B1 (U-5, U-10): the global grace period against REAL PostgreSQL (needs TEST_DATABASE_URL; skipped otherwise).

STATUS WHEN WRITTEN: NOT RUN (no PostgreSQL, FastAPI or SQLAlchemy in the authoring sandbox). The pure rules and the static
wiring that DID run: tests/unit/test_grace.py, test_grace_wiring.py, test_entry_periods.py, test_operational_time.py.
These tests use the real database clock: versions are scheduled days ahead, never at fixed calendar dates.
"""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed, expect_db_error
from tests.integration.helpers import PW, login, make_user

URL = "/api/v1/operational-grace"


def hdr(client: TestClient, email: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {login(client, email, PW).json()['access_token']}"}


def user(
    client: TestClient, conn: Connection, seed: Seed, role: str, email: str, pbs: int | None = None
) -> dict[str, str]:
    make_user(conn, seed, email, role, pbs)
    return hdr(client, email)


def in_days(n: float) -> str:
    return (datetime.now(UTC) + timedelta(days=n)).isoformat()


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
        json={"grace_minutes": minutes, "effective_from": when, "reason": reason},
    )


def audit_actions(conn: Connection, entity_id: int) -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            text(
                "SELECT action FROM audit_logs WHERE entity_type = 'operational_grace_version' "
                "AND entity_id = :i ORDER BY id"
            ),
            {"i": str(entity_id)},
        )
    ]


def test_the_baseline_is_15_minutes_with_the_approved_bounds(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = user(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    r = client.get(URL, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["minimum"], body["default"], body["maximum"]) == (5, 15, 60)
    assert (
        body["current"]["version_no"],
        body["current"]["grace_minutes"],
        body["current"]["state"],
    ) == (1, 15, "CURRENT")
    assert body["current"]["cancellable"] is False
    assert [v["version_no"] for v in body["versions"]] == [1]


def test_a_future_version_is_scheduled_audited_and_can_be_cancelled_before_it_starts(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = user(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    r = create(client, h, 30, in_days(2))
    assert r.status_code == 201, r.text
    v = r.json()
    assert (v["version_no"], v["grace_minutes"], v["state"], v["cancellable"]) == (
        2,
        30,
        "SCHEDULED",
        True,
    )
    assert audit_actions(conn, v["id"]) == ["grace_version.create"]
    assert client.get(URL, headers=h).json()["current"]["grace_minutes"] == 15  # not in force yet
    assert client.delete(f"{URL}/versions/{v['id']}", headers=h).status_code == 204
    assert audit_actions(conn, v["id"]) == ["grace_version.create", "grace_version.cancel"]
    assert [x["version_no"] for x in client.get(URL, headers=h).json()["versions"]] == [1]
    assert (
        create(client, h, 30, in_days(3)).json()["version_no"] == 2
    )  # a cancelled number is reusable (nothing refers to it)


def test_5_and_60_are_accepted_and_4_61_and_non_integers_are_rejected(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = user(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    for bad in (4, 61, 0, -5):
        r = create(client, h, bad, in_days(2))
        assert r.status_code == 422 and r.json()["error"]["code"] == "grace_out_of_range", (
            bad,
            r.text,
        )
    for bad in (20.5, "20", None, True):
        assert create(client, h, bad, in_days(2)).status_code == 422, bad
    assert create(client, h, 5, in_days(2)).status_code == 201
    assert create(client, h, 60, in_days(3)).status_code == 201


def test_a_version_must_start_in_the_future_with_a_timezone_after_every_existing_one_and_change_something(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = user(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    past = create(client, h, 30, in_days(-1))
    assert past.status_code == 422 and past.json()["error"]["code"] == "effective_in_past"
    assert create(client, h, 30, "2099-01-01T00:00:00").status_code == 422  # no UTC offset
    assert (
        client.post(
            f"{URL}/versions",
            headers=h,
            json={
                "grace_minutes": 30,
                "effective_from": in_days(2),
                "reason": "agreed with operations",
                "pbs_id": 1,
            },
        ).status_code
        == 422
    )  # no PBS-specific grace, ever
    assert (
        client.post(
            f"{URL}/versions",
            headers=h,
            json={"grace_minutes": 30, "effective_from": in_days(2), "reason": "ab"},
        ).status_code
        == 422
    )
    same = create(client, h, 15, in_days(2))
    assert same.status_code == 409 and same.json()["error"]["code"] == "nothing_to_change"
    assert create(client, h, 30, in_days(5)).status_code == 201
    earlier = create(client, h, 40, in_days(4))
    assert earlier.status_code == 409 and earlier.json()["error"]["code"] == "effective_conflict"
    assert create(client, h, 40, in_days(6)).status_code == 201


def test_the_baseline_and_unknown_versions_cannot_be_cancelled(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = user(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    base_id = client.get(URL, headers=h).json()["versions"][0]["id"]
    r = client.delete(f"{URL}/versions/{base_id}", headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "grace_version_in_force"
    assert client.delete(f"{URL}/versions/999999999", headers=h).status_code == 404


def test_only_a_super_admin_changes_the_grace_and_reading_needs_schedules_read(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa = seed.pbs(seed.zone("ZA"), "PA")
    pbs_admin = user(client, conn, seed, "PBS_ADMIN", "ad@example.test", pa)
    viewer = user(client, conn, seed, "PBS_REPORT_VIEWER", "v@example.test", pa)
    assert create(client, pbs_admin, 30, in_days(2)).status_code == 403
    assert client.delete(f"{URL}/versions/1", headers=pbs_admin).status_code == 403
    assert (
        client.get(URL, headers=pbs_admin).status_code == 403
    )  # schedules:read is SUPER_ADMIN only (migration 0024)
    assert client.get(URL, headers=viewer).status_code == 403
    assert (
        client.get(URL).status_code == 401
        and client.post(f"{URL}/versions", json={}).status_code == 401
    )


# ---- the database is the backstop --------------------------------------------------------------------------------------------------
def test_the_database_refuses_edits_deletes_of_history_past_dates_and_out_of_range_values(
    conn: Connection,
) -> None:
    assert "immutable" in expect_db_error(
        conn, "UPDATE operational_grace_versions SET grace_minutes = 20 WHERE version_no = 1"
    )
    assert "has not taken effect" in expect_db_error(
        conn, "DELETE FROM operational_grace_versions WHERE version_no = 1"
    )
    ins = (
        "INSERT INTO operational_grace_versions (version_no, grace_minutes, effective_from, reason) "
        "VALUES (:n, :m, now() + make_interval(days => :d), 'test reason')"
    )
    assert "ck_grace_minutes" in expect_db_error(conn, ins, {"n": 2, "m": 4, "d": 2})
    assert "ck_grace_minutes" in expect_db_error(conn, ins, {"n": 2, "m": 61, "d": 2})
    assert "future" in expect_db_error(conn, ins, {"n": 2, "m": 30, "d": -1})
    conn.execute(text(ins), {"n": 2, "m": 30, "d": 5})
    assert "after every existing version" in expect_db_error(conn, ins, {"n": 3, "m": 40, "d": 3})


def test_the_baseline_row_is_seeded_by_the_migration(conn: Connection) -> None:
    row = conn.execute(
        text(
            "SELECT version_no, grace_minutes, effective_from <= now() FROM operational_grace_versions ORDER BY version_no"
        )
    ).all()
    assert [tuple(r) for r in row][0] == (1, 15, True)
