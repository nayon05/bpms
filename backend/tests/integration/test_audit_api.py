"""Reading the audit log: super admin only, filtered, newest first, read-only, no secrets."""

from fastapi.testclient import TestClient
from sqlalchemy import Connection

from tests.integration.conftest import Seed
from tests.integration.helpers import PW, login, make_user


def _h(client: TestClient, email: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {login(client, email, PW).json()['access_token']}"}


def _setup(conn: Connection, seed: Seed) -> int:
    z = seed.zone()
    p1 = seed.pbs(z, "P1")
    make_user(conn, seed, "super@example.test", "SUPER_ADMIN")
    make_user(conn, seed, "admin@example.test", "PBS_ADMIN", p1)
    return p1


def test_only_a_super_admin_can_read_the_audit_log(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    _setup(conn, seed)
    assert client.get("/api/v1/audit-logs").status_code == 401
    admin, sup = _h(client, "admin@example.test"), _h(client, "super@example.test")
    assert client.get("/api/v1/audit-logs", headers=admin).status_code == 403
    assert client.get("/api/v1/audit-logs", headers=sup).status_code == 200


def test_entries_are_newest_first_filterable_and_carry_the_actor(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    p1 = _setup(conn, seed)
    sup = _h(client, "super@example.test")
    created = client.post(
        "/api/v1/users",
        headers=sup,
        json={"email": "n@example.test", "full_name": "N", "role": "PBS_OPERATOR", "pbs_id": p1},
    ).json()
    client.patch(f"/api/v1/users/{created['id']}", headers=sup, json={"full_name": "N2"})
    url = f"/api/v1/audit-logs?entity_type=user&entity_id={created['id']}"
    rows = client.get(url, headers=sup).json()
    assert [r["action"] for r in rows["items"]] == ["user.update", "user.create"]
    assert rows["total"] == 2 and rows["items"][0]["actor_email"] == "super@example.test"
    assert rows["items"][0]["old_values"]["full_name"] == "N"
    assert rows["items"][0]["new_values"]["full_name"] == "N2"
    only = client.get("/api/v1/audit-logs?action_prefix=user.cre", headers=sup).json()
    assert {r["action"] for r in only["items"]} == {"user.create"}
    page = client.get(f"/api/v1/audit-logs?entity_id={created['id']}&limit=1", headers=sup).json()
    assert len(page["items"]) == 1 and page["total"] == 2
    future = client.get("/api/v1/audit-logs?occurred_from=2099-01-01T00:00:00Z", headers=sup).json()
    assert future["total"] == 0


def test_nothing_secret_is_ever_returned(client: TestClient, conn: Connection, seed: Seed) -> None:
    p1 = _setup(conn, seed)
    sup = _h(client, "super@example.test")
    made = client.post(
        "/api/v1/users",
        headers=sup,
        json={"email": "s@example.test", "full_name": "S", "role": "PBS_OPERATOR", "pbs_id": p1},
    ).json()
    client.post(f"/api/v1/users/{made['id']}/reset-password", headers=sup)
    text = client.get("/api/v1/audit-logs?limit=200", headers=sup).text
    assert made["temporary_password"] not in text
    for forbidden in ("$argon2", "password_hash", "refresh_token"):
        assert forbidden not in text


def test_bad_filters_are_422_and_the_log_is_read_only(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    _setup(conn, seed)
    sup = _h(client, "super@example.test")
    for query in (
        "entity_type=a%20b",
        "action_prefix=x%3Bdrop",
        "occurred_from=2026-01-01T00:00:00",
        "occurred_from=2026-02-01T00:00:00Z&occurred_to=2026-01-01T00:00:00Z",
        "actor_user_id=0",
    ):
        assert client.get(f"/api/v1/audit-logs?{query}", headers=sup).status_code == 422, query
    for method in (client.post, client.put, client.patch, client.delete):
        assert method("/api/v1/audit-logs", headers=sup).status_code == 405
