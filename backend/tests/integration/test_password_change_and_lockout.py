"""Forced password change and per-account lockout against real PostgreSQL (TEST_DATABASE_URL; skipped otherwise).

The in-memory address limiter would answer 429 after five failures from one address, which hides the database
lock. Tests that need the DATABASE behaviour call rate_limits.reset_all() between steps.
"""

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from app.features.auth import rate_limits
from tests.integration.conftest import Seed
from tests.integration.helpers import (
    PW,
    headers_for,
    login,
    logout,
    make_user,
    refresh,
    refresh_cookie,
)

API = "/api/v1"
WRONG = "definitely-wrong-password-1"
NEW_PW = "a-fine-new-passphrase-42"


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def state(conn: Connection, email: str):  # type: ignore[no-untyped-def]
    return conn.execute(
        text(
            "SELECT failed_login_count, last_failed_login_at, locked_until, must_change_password "
            "FROM users WHERE lower(email) = :e"
        ),
        {"e": email},
    ).one()


def actions(conn: Connection, action: str) -> int:
    return int(
        conn.execute(
            text("SELECT count(*) FROM audit_logs WHERE action = :a"), {"a": action}
        ).scalar_one()
    )


def fail(client: TestClient, email: str, n: int) -> list[int]:
    return [login(client, email, WRONG).status_code for _ in range(n)]


def create_operator(
    client: TestClient, conn: Connection, seed: Seed, email: str = "new.op@example.test"
):  # type: ignore[no-untyped-def]
    pbs = seed.pbs(seed.zone())
    sup = headers_for(client, conn, seed, "SUPER_ADMIN", f"sup.{email}")
    r = client.post(
        f"{API}/users",
        headers=sup,
        json={"email": email, "full_name": "New Operator", "role": "PBS_OPERATOR", "pbs_id": pbs},
    )
    assert r.status_code in (200, 201), r.text
    return r.json(), pbs, sup


# ------------------------------------------------------------------ lockout


def test_the_fifth_wrong_password_locks_the_account_and_the_correct_one_is_then_refused_identically(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    make_user(conn, seed, "lock@example.test", "PBS_OPERATOR", seed.pbs(seed.zone()))
    assert fail(client, "lock@example.test", 5) == [401] * 5
    count, last, until, _ = state(conn, "lock@example.test")
    assert count == 5 and last is not None and until is not None
    assert actions(conn, "auth.account_locked") == 1  # audited once, when the lock began

    rate_limits.reset_all()  # take the address limiter out of the picture
    wrong = login(client, "lock@example.test", WRONG)
    right = login(client, "lock@example.test", PW)
    assert wrong.status_code == right.status_code == 401
    assert (
        wrong.json()["error"]["message"]
        == right.json()["error"]["message"]
        == "Invalid credentials"
    )
    reasons = [
        r[0]
        for r in conn.execute(
            text(
                "SELECT new_values ->> 'reason' FROM audit_logs WHERE action = 'auth.login_failed' ORDER BY id"
            )
        ).all()
    ]
    assert reasons[-2:] == ["locked", "locked"]


def test_attempts_while_locked_do_not_extend_the_lock_or_the_counter(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    make_user(conn, seed, "steady@example.test", "PBS_OPERATOR", seed.pbs(seed.zone()))
    fail(client, "steady@example.test", 5)
    before = state(conn, "steady@example.test")
    rate_limits.reset_all()
    assert fail(client, "steady@example.test", 3) == [401] * 3
    assert state(conn, "steady@example.test")[:3] == before[:3]


def test_when_the_lock_ends_the_next_failure_locks_for_longer_and_a_success_clears_everything(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    make_user(conn, seed, "backoff@example.test", "PBS_OPERATOR", seed.pbs(seed.zone()))
    fail(client, "backoff@example.test", 5)
    first = conn.execute(
        text(
            "SELECT locked_until - last_failed_login_at FROM users WHERE lower(email)='backoff@example.test'"
        )
    ).scalar_one()
    assert 55 <= first.total_seconds() <= 65  # base: 60 s
    conn.execute(
        text(
            "UPDATE users SET locked_until = now() - interval '1 second' WHERE lower(email)='backoff@example.test'"
        )
    )
    rate_limits.reset_all()
    assert login(client, "backoff@example.test", WRONG).status_code == 401
    count = state(conn, "backoff@example.test")[0]
    second = conn.execute(
        text(
            "SELECT locked_until - last_failed_login_at FROM users WHERE lower(email)='backoff@example.test'"
        )
    ).scalar_one()
    assert count == 6 and 115 <= second.total_seconds() <= 125  # doubled: 120 s

    conn.execute(
        text(
            "UPDATE users SET locked_until = now() - interval '1 second' WHERE lower(email)='backoff@example.test'"
        )
    )
    rate_limits.reset_all()
    assert login(client, "backoff@example.test", PW).status_code == 200
    assert state(conn, "backoff@example.test")[:3] == (0, None, None)


def test_a_success_before_the_threshold_resets_the_count(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    make_user(conn, seed, "typo@example.test", "PBS_OPERATOR", seed.pbs(seed.zone()))
    fail(client, "typo@example.test", 3)
    assert state(conn, "typo@example.test")[0] == 3
    assert login(client, "typo@example.test", PW).status_code == 200
    assert state(conn, "typo@example.test")[:3] == (0, None, None)
    assert actions(conn, "auth.account_locked") == 0


def test_lockout_is_per_account_and_inactive_or_unknown_accounts_collect_no_state(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    pbs = seed.pbs(seed.zone())
    make_user(conn, seed, "victim@example.test", "PBS_OPERATOR", pbs)
    make_user(conn, seed, "bystander@example.test", "PBS_OPERATOR", pbs)
    make_user(conn, seed, "off@example.test", "PBS_OPERATOR", pbs, active=False)
    fail(client, "victim@example.test", 5)
    rate_limits.reset_all()
    assert login(client, "bystander@example.test", PW).status_code == 200
    assert fail(client, "off@example.test", 3) == [401] * 3
    assert state(conn, "off@example.test")[:3] == (0, None, None)
    assert fail(client, "nobody@example.test", 2) == [401] * 2  # no row, no crash, same answer


def test_an_administrator_can_unlock_without_changing_the_password(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    pbs = seed.pbs(seed.zone())
    op = make_user(conn, seed, "locked.op@example.test", "PBS_OPERATOR", pbs)
    admin = headers_for(client, conn, seed, "PBS_ADMIN", "pbs.admin@example.test", pbs)
    fail(client, "locked.op@example.test", 5)
    rate_limits.reset_all()
    listed = client.get(f"{API}/users/{op}", headers=admin).json()
    assert listed["locked_until"] is not None
    r = client.post(f"{API}/users/{op}/unlock", headers=admin)
    assert r.status_code == 200 and r.json()["locked_until"] is None
    assert state(conn, "locked.op@example.test")[:3] == (0, None, None)
    assert actions(conn, "user.unlock") == 1
    assert (
        login(client, "locked.op@example.test", PW).status_code == 200
    )  # the old password still works


def test_unlock_respects_scope_and_roles(client: TestClient, conn: Connection, seed: Seed) -> None:
    zone = seed.zone()
    pbs_a, pbs_b = seed.pbs(zone, "PA"), seed.pbs(zone, "PB")
    other = make_user(conn, seed, "other.pbs@example.test", "PBS_OPERATOR", pbs_b)
    mine = make_user(conn, seed, "mine@example.test", "PBS_OPERATOR", pbs_a)
    admin = headers_for(client, conn, seed, "PBS_ADMIN", "admin.a@example.test", pbs_a)
    op = headers_for(client, conn, seed, "PBS_OPERATOR", "op.a@example.test", pbs_a)
    assert (
        client.post(f"{API}/users/{other}/unlock", headers=admin).status_code == 404
    )  # another PBS: not visible
    assert (
        client.post(f"{API}/users/{mine}/unlock", headers=op).status_code == 403
    )  # no users:manage
    assert client.post(f"{API}/users/{mine}/unlock").status_code == 401


# ------------------------------------------------------------------ forced password change


def test_an_account_created_by_an_administrator_must_change_its_temporary_password(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    created, _, sup = create_operator(client, conn, seed)
    assert created["must_change_password"] is True and state(conn, "new.op@example.test")[3] is True
    token = login(client, "new.op@example.test", created["temporary_password"]).json()[
        "access_token"
    ]
    me = client.get(f"{API}/auth/me", headers=auth(token))
    assert me.status_code == 200 and me.json()["must_change_password"] is True
    for method, url in (
        ("get", f"{API}/zones"),
        ("get", f"{API}/entries"),
        ("get", f"{API}/reports/completeness"),
        ("get", f"{API}/users"),
        ("get", f"{API}/meta"),
    ):
        r = getattr(client, method)(url, headers=auth(token))
        assert r.status_code == 403, (url, r.status_code)
        assert r.json()["error"]["code"] == "password_change_required", url
    assert (
        client.get(f"{API}/zones", headers=sup).status_code == 200
    )  # the administrator is unaffected


def test_changing_the_temporary_password_clears_the_flag_and_ends_the_sessions(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    created, _, _ = create_operator(client, conn, seed)
    temp = created["temporary_password"]
    signed_in = login(client, "new.op@example.test", temp)
    tokens, rt = signed_in.json(), refresh_cookie(signed_in)
    h = auth(tokens["access_token"])
    same = client.post(
        f"{API}/auth/change-password",
        headers=h,
        json={"current_password": temp, "new_password": temp},
    )
    assert (
        same.status_code == 422 and "differ" in same.json()["error"]["message"]
    )  # the temporary one cannot be kept
    ok = client.post(
        f"{API}/auth/change-password",
        headers=h,
        json={"current_password": temp, "new_password": NEW_PW},
    )
    assert ok.status_code == 204
    assert state(conn, "new.op@example.test")[3] is False
    assert ok.headers.get("set-cookie", "").startswith(
        "bpms_refresh="
    )  # this browser's cookie is cleared
    assert refresh(client, rt).status_code == 401
    assert login(client, "new.op@example.test", temp).status_code == 401
    fresh = login(client, "new.op@example.test", NEW_PW).json()["access_token"]
    assert client.get(f"{API}/auth/me", headers=auth(fresh)).json()["must_change_password"] is False
    assert client.get(f"{API}/zones", headers=auth(fresh)).status_code == 200
    row = conn.execute(
        text(
            "SELECT new_values::text FROM audit_logs WHERE action='auth.change_password' ORDER BY id DESC"
        )
    ).first()
    assert row is not None and '"was_temporary": true' in row[0] and NEW_PW not in row[0]


def test_a_pending_account_can_still_refresh_and_sign_out(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    created, _, _ = create_operator(client, conn, seed)
    rt = refresh_cookie(login(client, "new.op@example.test", created["temporary_password"]))
    refreshed = refresh(client, rt)
    assert refreshed.status_code == 200
    out = logout(client, refresh_cookie(refreshed))
    assert out.status_code == 204


def test_an_administrator_reset_forces_a_change_on_the_very_next_request_and_clears_a_lock(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    pbs = seed.pbs(seed.zone())
    op = make_user(conn, seed, "reset.me@example.test", "PBS_OPERATOR", pbs)
    admin = headers_for(client, conn, seed, "PBS_ADMIN", "reset.admin@example.test", pbs)
    token = login(client, "reset.me@example.test").json()["access_token"]
    assert client.get(f"{API}/zones", headers=auth(token)).status_code == 200
    fail(client, "reset.me@example.test", 5)
    rate_limits.reset_all()
    r = client.post(f"{API}/users/{op}/reset-password", headers=admin)
    assert r.status_code == 200
    assert state(conn, "reset.me@example.test")[:4] == (0, None, None, True)
    # the old access token is still cryptographically valid, but the flag is read from the database every time
    assert client.get(f"{API}/zones", headers=auth(token)).status_code == 403
    assert login(client, "reset.me@example.test", r.json()["temporary_password"]).status_code == 200


def test_ordinary_accounts_are_not_forced_and_self_service_change_keeps_it_that_way(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    make_user(conn, seed, "plain@example.test", "PBS_OPERATOR", seed.pbs(seed.zone()))
    h = auth(login(client, "plain@example.test").json()["access_token"])
    assert client.get(f"{API}/auth/me", headers=h).json()["must_change_password"] is False
    assert client.get(f"{API}/zones", headers=h).status_code == 200
    assert (
        client.post(
            f"{API}/auth/change-password",
            headers=h,
            json={"current_password": PW, "new_password": NEW_PW},
        ).status_code
        == 204
    )
    assert state(conn, "plain@example.test")[3] is False


def test_the_new_columns_exist_with_safe_defaults_in_the_database(conn: Connection) -> None:
    cols = {
        r[0]: (r[1], r[2])
        for r in conn.execute(
            text(
                "SELECT column_name, is_nullable, column_default FROM information_schema.columns "
                "WHERE table_name = 'users' AND column_name IN "
                "('must_change_password', 'failed_login_count', 'last_failed_login_at', 'locked_until')"
            )
        ).all()
    }
    assert set(cols) == {
        "must_change_password",
        "failed_login_count",
        "last_failed_login_at",
        "locked_until",
    }
    assert cols["must_change_password"] == ("NO", "false") and cols["failed_login_count"][0] == "NO"
    assert cols["last_failed_login_at"][0] == cols["locked_until"][0] == "YES"
