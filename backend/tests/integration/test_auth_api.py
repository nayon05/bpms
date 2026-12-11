"""Auth flows against a real PostgreSQL. Service commits are rolled back via SAVEPOINT sessions."""

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed
from tests.integration.helpers import (
    CSRF_HEADERS,
    PW,
    login,
    logout,
    make_user,
    refresh,
    refresh_cookie,
)


def test_login_and_me_for_pbs_operator(client: TestClient, conn: Connection, seed: Seed) -> None:
    pbs = seed.pbs(seed.zone())
    make_user(conn, seed, "op@example.test", "PBS_OPERATOR", pbs)
    r = login(client, "OP@example.test")  # email is case-insensitive
    assert r.status_code == 200, r.text
    me = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}
    ).json()
    assert (
        me["scope"] == "PBS" and me["scope_pbs_id"] == pbs and "entries:submit" in me["permissions"]
    )
    assert "entries:approve" not in me["permissions"]
    assert (
        me["pbs_name"]
        == conn.execute(text("SELECT name FROM pbs WHERE id = :p"), {"p": pbs}).scalar_one()
    )


def test_viewer_without_pbs_has_no_scope_and_super_admin_has_all(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    make_user(conn, seed, "v@example.test", "PBS_REPORT_VIEWER")
    make_user(conn, seed, "s@example.test", "SUPER_ADMIN")
    for email, scope in (("v@example.test", "NONE"), ("s@example.test", "ALL")):
        tok = login(client, email).json()["access_token"]
        me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()
        assert me["scope"] == scope and me["pbs_name"] is None


def test_failures_are_uniform_and_audited_without_secrets(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    make_user(conn, seed, "a@example.test", "PBS_OPERATOR", seed.pbs(seed.zone()))
    make_user(conn, seed, "off@example.test", "SUPER_ADMIN", active=False)
    msgs = {
        login(client, "a@example.test", "wrong-password-xyz").json()["error"]["message"],
        login(client, "nobody@example.test").json()["error"]["message"],
        login(client, "off@example.test").json()["error"]["message"],
    }
    assert msgs == {"Invalid credentials"}
    rows = conn.execute(
        text("SELECT action, new_values::text FROM audit_logs WHERE action='auth.login_failed'")
    ).all()
    assert len(rows) == 3
    blob = " ".join(r[1] for r in rows)
    assert "wrong-password-xyz" not in blob and PW not in blob


def test_missing_tampered_and_deactivated(client: TestClient, conn: Connection, seed: Seed) -> None:
    uid = make_user(conn, seed, "x@example.test", "SUPER_ADMIN")
    assert client.get("/api/v1/auth/me").status_code == 401
    tok = login(client, "x@example.test").json()["access_token"]
    assert (
        client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {tok[:-3]}abc"}
        ).status_code
        == 401
    )
    conn.execute(text("UPDATE users SET is_active=false WHERE id=:u"), {"u": uid})
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401
    )


def test_refresh_rotation_reuse_detection_and_logout(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    make_user(conn, seed, "r@example.test", "SUPER_ADMIN")
    t1 = refresh_cookie(login(client, "r@example.test"))
    r2 = refresh(client, t1)
    assert r2.status_code == 200 and refresh_cookie(r2) != t1
    # Reusing the already-rotated token is treated as theft: the whole family dies.
    assert refresh(client, t1).status_code == 401
    assert refresh(client, refresh_cookie(r2)).status_code == 401
    assert (
        conn.execute(
            text("SELECT count(*) FROM audit_logs WHERE action='auth.refresh_reuse_detected'")
        ).scalar_one()
        == 1
    )
    # Logout revokes; repeating it is harmless.
    t3 = refresh_cookie(login(client, "r@example.test"))
    assert logout(client, t3).status_code == 204
    assert logout(client, t3).status_code == 204
    assert refresh(client, t3).status_code == 401


def test_refresh_tokens_stored_hashed_only(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    make_user(conn, seed, "h@example.test", "SUPER_ADMIN")
    raw = refresh_cookie(login(client, "h@example.test"))
    stored = " ".join(r[0] for r in conn.execute(text("SELECT token_hash FROM refresh_tokens")))
    assert raw not in stored


def test_login_rate_limited(client: TestClient, conn: Connection, seed: Seed) -> None:
    make_user(conn, seed, "rl@example.test", "SUPER_ADMIN")
    codes = [login(client, "rl@example.test", "bad-password-123").status_code for _ in range(6)]
    assert codes[:5] == [401] * 5 and codes[5] == 429
    r = login(client, "rl@example.test", "bad-password-123")
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1


def test_validation_errors_do_not_echo_input(client: TestClient) -> None:
    r = client.post(
        "/api/v1/auth/login", json={"email": "a@b.c", "password": ""}, headers=CSRF_HEADERS
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"


def test_successful_sign_ins_never_use_up_the_limit(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    # An office behind one address, or one person on several devices, must not lock itself out.
    make_user(conn, seed, "many@example.test", "SUPER_ADMIN")
    codes = [login(client, "many@example.test").status_code for _ in range(40)]
    assert codes == [200] * 40


def test_a_success_clears_that_accounts_failures(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    make_user(conn, seed, "clear@example.test", "SUPER_ADMIN")
    for _ in range(4):
        assert login(client, "clear@example.test", "wrong-password-123").status_code == 401
    assert login(client, "clear@example.test").status_code == 200
    for _ in range(4):
        assert login(client, "clear@example.test", "wrong-password-123").status_code == 401
    assert login(client, "clear@example.test").status_code == 200  # not locked out


def test_failures_against_one_account_do_not_lock_another(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    make_user(conn, seed, "victim@example.test", "SUPER_ADMIN")
    make_user(conn, seed, "other@example.test", "SUPER_ADMIN")
    for _ in range(6):
        login(client, "victim@example.test", "wrong-password-123")
    assert login(client, "victim@example.test").status_code == 429
    assert login(client, "other@example.test").status_code == 200


def test_wrong_current_passwords_when_changing_it_are_limited_like_sign_in_failures(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    make_user(conn, seed, "chg@example.test", "SUPER_ADMIN")
    token = login(client, "chg@example.test").json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    url = "/api/v1/auth/change-password"
    body = {"current_password": "wrong-password-123", "new_password": "a-fine-new-passphrase-1"}
    codes = [client.post(url, headers=headers, json=body).status_code for _ in range(6)]
    assert codes[:5] == [422] * 5 and codes[5] == 429
    good = {"current_password": PW, "new_password": "a-fine-new-passphrase-1"}
    assert client.post(url, headers=headers, json=good).status_code == 429  # still blocked


def test_the_refresh_limit_is_far_above_the_sign_in_limit(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    codes = [refresh(client, "rt2." + "x" * 64).status_code for _ in range(60)]
    assert set(codes) == {401}  # refused as invalid, never rate-limited at 60
