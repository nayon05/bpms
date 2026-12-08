"""B7: own-session listing and revocation (real PostgreSQL)."""
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed
from tests.integration.helpers import login, make_user

S = "/api/v1/auth/sessions"


def sign_in(client: TestClient, email: str) -> tuple[dict[str, str], str]:
    body = login(client, email).json()
    return {"Authorization": f"Bearer {body['access_token']}"}, body["refresh_token"]


def test_lists_only_own_live_sessions_and_marks_the_current_one(client: TestClient, conn: Connection, seed: Seed) -> None:
    make_user(conn, seed, "s1@example.test", "SUPER_ADMIN")
    make_user(conn, seed, "s2@example.test", "SUPER_ADMIN")
    h1, r1 = sign_in(client, "s1@example.test")
    _h1b, r1b = sign_in(client, "s1@example.test")           # a second device
    h2, _r2 = sign_in(client, "s2@example.test")
    mine = client.get(S, headers=h1).json()
    assert len(mine) == 2 and len({s["id"] for s in mine}) == 2
    assert not any("token" in k for s in mine for k in s)    # no token or hash is ever exposed
    assert len(client.get(S, headers=h2).json()) == 1
    cur = client.post(f"{S}/current", headers=h1, json={"refresh_token": r1}).json()["id"]
    assert cur in {s["id"] for s in mine} and cur != client.post(f"{S}/current", headers=h1, json={"refresh_token": r1b}).json()["id"]
    assert client.get(S).status_code == 401


def test_rotation_keeps_one_session_and_the_original_sign_in_time(client: TestClient, conn: Connection, seed: Seed) -> None:
    make_user(conn, seed, "s3@example.test", "SUPER_ADMIN")
    h, r = sign_in(client, "s3@example.test")
    before = client.get(S, headers=h).json()[0]
    new = client.post("/api/v1/auth/refresh", json={"refresh_token": r}).json()
    after = client.get(S, headers=h).json()
    assert len(after) == 1 and after[0]["id"] == before["id"] and after[0]["signed_in_at"] == before["signed_in_at"]
    assert after[0]["last_active_at"] >= before["last_active_at"]
    assert client.post(f"{S}/current", headers=h, json={"refresh_token": new["refresh_token"]}).json()["id"] == before["id"]
    assert client.post(f"{S}/current", headers=h, json={"refresh_token": r}).status_code == 401   # rotated token is dead


def test_revoking_a_session_ends_its_refresh_token_and_is_audited(client: TestClient, conn: Connection, seed: Seed) -> None:
    make_user(conn, seed, "s4@example.test", "SUPER_ADMIN")
    h, r = sign_in(client, "s4@example.test")
    _h2, r2 = sign_in(client, "s4@example.test")
    sid = client.post(f"{S}/current", headers=h, json={"refresh_token": r2}).json()["id"]
    assert client.delete(f"{S}/{sid}", headers=h).status_code == 204
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": r2}).status_code == 401
    assert len(client.get(S, headers=h).json()) == 1
    assert client.delete(f"{S}/{sid}", headers=h).status_code == 404            # already gone
    row = conn.execute(text("SELECT new_values FROM audit_logs WHERE action='auth.session_revoked' "
                            "ORDER BY id DESC LIMIT 1")).scalar_one()
    assert row == {"session_id": sid} and r not in str(row) and r2 not in str(row)


def test_nobody_can_revoke_or_probe_another_users_session(client: TestClient, conn: Connection, seed: Seed) -> None:
    make_user(conn, seed, "s5@example.test", "SUPER_ADMIN")
    make_user(conn, seed, "s6@example.test", "SUPER_ADMIN")
    ha, _ra = sign_in(client, "s5@example.test")
    hb, rb = sign_in(client, "s6@example.test")
    victim = client.get(S, headers=hb).json()[0]["id"]
    assert client.delete(f"{S}/{victim}", headers=ha).status_code == 404        # same answer as an unknown id
    assert client.delete(f"{S}/00000000-0000-0000-0000-000000000000", headers=ha).status_code == 404
    assert client.post(f"{S}/current", headers=ha, json={"refresh_token": rb}).status_code == 401
    assert client.post(f"{S}/revoke-others", headers=ha, json={"refresh_token": rb}).status_code == 401
    assert len(client.get(S, headers=hb).json()) == 1                           # untouched
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": rb}).status_code == 200


def test_revoke_others_keeps_only_the_current_session(client: TestClient, conn: Connection, seed: Seed) -> None:
    make_user(conn, seed, "s7@example.test", "SUPER_ADMIN")
    h, r = sign_in(client, "s7@example.test")
    _a, ra = sign_in(client, "s7@example.test")
    _b, rb = sign_in(client, "s7@example.test")
    out = client.post(f"{S}/revoke-others", headers=h, json={"refresh_token": r}).json()
    assert out == {"revoked": 2}
    assert len(client.get(S, headers=h).json()) == 1
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": ra}).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": rb}).status_code == 401
    rotated = client.post("/api/v1/auth/refresh", json={"refresh_token": r})
    assert rotated.status_code == 200
    r = rotated.json()["refresh_token"]                    # rotation revokes the presented token; the session continues under the new one
    assert client.post(f"{S}/revoke-others", headers=h, json={"refresh_token": r}).json() == {"revoked": 0}


def test_expired_sessions_are_not_listed(client: TestClient, conn: Connection, seed: Seed) -> None:
    make_user(conn, seed, "s8@example.test", "SUPER_ADMIN")
    h, _r = sign_in(client, "s8@example.test")
    _h2, _r2 = sign_in(client, "s8@example.test")
    conn.execute(text("UPDATE refresh_tokens SET expires_at = now() - interval '1 minute' "
                      "WHERE id = (SELECT min(id) FROM refresh_tokens WHERE user_id = "
                      "(SELECT id FROM users WHERE email='s8@example.test'))"))
    assert len(client.get(S, headers=h).json()) == 1
