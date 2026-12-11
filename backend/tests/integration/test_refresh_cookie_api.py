"""B4: the refresh token lives only in an HttpOnly cookie, cookie endpoints are CSRF-protected, pre-B4 tokens are refused
(force re-login), and concurrent refreshes cannot leave two live successors. Real PostgreSQL."""

import secrets
import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.context import RequestContext
from app.core.exceptions import Unauthorized
from app.core.security import hash_refresh_token, new_refresh_token
from app.features.auth import service as auth_service
from tests.integration.conftest import URL, Seed
from tests.integration.helpers import (
    CSRF_HEADERS,
    ORIGIN,
    PW,
    REFRESH_COOKIE,
    cookie_call,
    login,
    logout,
    make_user,
    refresh,
    refresh_cookie,
    set_cookie_headers,
)

API = "/api/v1/auth"


def _cookie_attrs(response: Any) -> dict[str, str]:
    (header,) = [h for h in set_cookie_headers(response) if h.startswith(f"{REFRESH_COOKIE}=")]
    attrs: dict[str, str] = {}
    for part in header.split(";")[1:]:
        k, _, v = part.strip().partition("=")
        attrs[k.lower()] = v
    return attrs


def _live_tokens(conn: Connection, email: str) -> int:
    return int(
        conn.execute(
            text(
                "SELECT count(*) FROM refresh_tokens t JOIN users u ON u.id = t.user_id "
                "WHERE u.email = :e AND t.revoked_at IS NULL"
            ),
            {"e": email},
        ).scalar_one()
    )


# ---------------------------------------------------------------- the cookie itself


def test_login_sets_the_httponly_cookie_and_never_returns_the_token_in_json(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    make_user(conn, seed, "c1@example.test", "SUPER_ADMIN")
    r = login(client, "c1@example.test")
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"access_token", "token_type", "expires_in"}
    raw = refresh_cookie(r)
    assert raw.startswith("rt2.") and raw not in r.text
    attrs = _cookie_attrs(r)
    assert "httponly" in attrs and "secure" in attrs
    assert attrs["samesite"].lower() == "strict" and attrs["path"] == "/api/v1/auth"
    assert "domain" not in attrs  # host-only cookie
    assert int(attrs["max-age"]) == get_settings().refresh_token_expire_days * 86400


def test_refresh_reads_the_cookie_the_browser_stored_and_rotates_it(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    make_user(conn, seed, "c2@example.test", "SUPER_ADMIN")
    first = refresh_cookie(login(client, "c2@example.test"))
    # No explicit cookie: the client's jar sends what login set (https, Path=/api/v1/auth), as a browser would.
    r = client.post(f"{API}/refresh", headers=CSRF_HEADERS)
    assert r.status_code == 200 and set(r.json()) == {"access_token", "token_type", "expires_in"}
    second = refresh_cookie(r)
    assert second != first and second not in r.text
    assert (
        client.get(
            f"{API}/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}
        ).status_code
        == 200
    )
    assert (
        refresh(client, first).status_code == 401
    )  # the rotated token is dead (reuse: family revoked)


def test_a_body_token_is_ignored_only_the_cookie_counts(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    make_user(conn, seed, "c3@example.test", "SUPER_ADMIN")
    raw = refresh_cookie(login(client, "c3@example.test"))
    r = cookie_call(client, "POST", f"{API}/refresh", None, json={"refresh_token": raw})
    assert r.status_code == 401
    assert refresh(client, raw).status_code == 200  # untouched by the ignored body


@pytest.mark.parametrize("token", [None, "", "rt2." + "A" * 64, "rt2.short", "not-a-token"])
def test_missing_or_invalid_cookies_are_refused_and_cleared(
    client: TestClient, token: str | None
) -> None:
    r = refresh(client, token)
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"
    cleared = _cookie_attrs(r)
    assert cleared["max-age"] == "0" and cleared["path"] == "/api/v1/auth" and "httponly" in cleared


def test_expired_and_revoked_tokens_are_refused(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    make_user(conn, seed, "c4@example.test", "SUPER_ADMIN")
    expired = refresh_cookie(login(client, "c4@example.test"))
    conn.execute(
        text(
            "UPDATE refresh_tokens SET expires_at = now() - interval '1 second' WHERE token_hash = :h"
        ),
        {"h": hash_refresh_token(expired)},
    )
    assert refresh(client, expired).status_code == 401
    revoked = refresh_cookie(login(client, "c4@example.test"))
    assert logout(client, revoked).status_code == 204
    assert refresh(client, revoked).status_code == 401


def test_a_pre_b4_token_is_refused_even_while_its_row_is_live(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    """Force re-login: a token from the body-era (no prefix) never works again, with or without a cookie."""
    uid = make_user(conn, seed, "c5@example.test", "SUPER_ADMIN")
    legacy = secrets.token_urlsafe(48)
    conn.execute(
        text(
            "INSERT INTO refresh_tokens (user_id, token_hash, family_id, expires_at) "
            "VALUES (:u, :h, :f, :x)"
        ),
        {
            "u": uid,
            "h": hash_refresh_token(legacy),
            "f": uuid.uuid4(),
            "x": datetime.now(UTC) + timedelta(days=3),
        },
    )
    assert refresh(client, legacy).status_code == 401
    assert (
        cookie_call(
            client, "POST", f"{API}/refresh", None, json={"refresh_token": legacy}
        ).status_code
        == 401
    )
    assert (
        _live_tokens(conn, "c5@example.test") == 1
    )  # refused before lookup: no family kill, no audit
    assert (
        conn.execute(
            text("SELECT count(*) FROM audit_logs WHERE action = 'auth.refresh'")
        ).scalar_one()
        == 0
    )


def test_logout_revokes_and_clears_the_cookie_even_without_one(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    make_user(conn, seed, "c6@example.test", "SUPER_ADMIN")
    raw = refresh_cookie(login(client, "c6@example.test"))
    r = logout(client, raw)
    assert r.status_code == 204 and _cookie_attrs(r)["max-age"] == "0"
    assert _live_tokens(conn, "c6@example.test") == 0
    again = logout(client, None)
    assert again.status_code == 204 and _cookie_attrs(again)["max-age"] == "0"


# ---------------------------------------------------------------- CSRF: custom header + Origin allow-list

COOKIE_ROUTES = [
    ("POST", f"{API}/login"),
    ("POST", f"{API}/refresh"),
    ("POST", f"{API}/logout"),
    ("POST", f"{API}/sessions/current"),
    ("POST", f"{API}/sessions/revoke-others"),
]
BAD_HEADERS = {
    "missing header": {"Origin": ORIGIN},
    "wrong header value": {"Origin": ORIGIN, "X-BPMS-CSRF": "yes"},
    "missing origin": {"X-BPMS-CSRF": "1"},
    "null origin": {"Origin": "null", "X-BPMS-CSRF": "1"},
    "untrusted origin": {"Origin": "https://evil.example", "X-BPMS-CSRF": "1"},
    "http variant of the trusted origin": {"Origin": "http://testserver", "X-BPMS-CSRF": "1"},
    "malformed origin": {"Origin": "https://testserver/path", "X-BPMS-CSRF": "1"},
}


@pytest.mark.parametrize("method,path", COOKIE_ROUTES)
@pytest.mark.parametrize("case", list(BAD_HEADERS))
def test_every_cookie_route_refuses_cross_site_requests(
    client: TestClient,
    conn: Connection,
    seed: Seed,
    method: str,
    path: str,
    case: str,
) -> None:
    make_user(conn, seed, "x1@example.test", "SUPER_ADMIN")
    good = login(client, "x1@example.test")
    token, bearer = refresh_cookie(good), {"Authorization": f"Bearer {good.json()['access_token']}"}
    client.cookies.clear()
    h = {**BAD_HEADERS[case], **bearer, "Cookie": f"{REFRESH_COOKIE}={token}"}
    body = {"email": "x1@example.test", "password": PW} if path.endswith("/login") else None
    r = client.request(method, path, headers=h, json=body)
    assert r.status_code == 403, (case, path, r.text)
    assert r.json()["error"]["code"] == "csrf_rejected"
    assert refresh(client, token).status_code == 200  # nothing happened to the session


def test_a_refused_cross_site_login_neither_signs_in_nor_counts(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    make_user(conn, seed, "x2@example.test", "SUPER_ADMIN")
    r = client.post(
        f"{API}/login",
        json={"email": "x2@example.test", "password": PW},
        headers={"Origin": "https://evil.example", "X-BPMS-CSRF": "1"},
    )
    assert r.status_code == 403 and not set_cookie_headers(r)
    assert _live_tokens(conn, "x2@example.test") == 0
    assert (
        conn.execute(
            text("SELECT count(*) FROM audit_logs WHERE action LIKE 'auth.login%'")
        ).scalar_one()
        == 0
    )


def test_bearer_only_endpoints_need_no_csrf_header_or_cookie(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    make_user(conn, seed, "x3@example.test", "SUPER_ADMIN")
    token = login(client, "x3@example.test").json()["access_token"]
    client.cookies.clear()
    h = {"Authorization": f"Bearer {token}"}
    assert client.get(f"{API}/me", headers=h).status_code == 200
    assert client.get("/api/v1/zones", headers=h).status_code == 200
    assert client.get(f"{API}/sessions", headers=h).status_code == 200
    r = client.post(
        f"{API}/change-password",
        headers=h,
        json={"current_password": PW, "new_password": "a-fine-new-passphrase-9"},
    )
    assert r.status_code == 204


def test_session_lookups_use_the_cookie(client: TestClient, conn: Connection, seed: Seed) -> None:
    make_user(conn, seed, "x4@example.test", "SUPER_ADMIN")
    r = login(client, "x4@example.test")
    token, h = refresh_cookie(r), {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (
        cookie_call(client, "POST", f"{API}/sessions/current", token, headers=h).status_code == 200
    )
    assert (
        cookie_call(client, "POST", f"{API}/sessions/current", None, headers=h).status_code == 401
    )
    assert (
        cookie_call(client, "POST", f"{API}/sessions/revoke-others", None, headers=h).status_code
        == 401
    )


# ---------------------------------------------------------------- concurrency (committed rows, removed afterwards)


@pytest.fixture
def committed_token(migrated: None, monkeypatch: pytest.MonkeyPatch) -> Any:
    # Audit rows are append-only and reference the user, so this test disables audit writes to be able to clean up.
    monkeypatch.setattr(auth_service.audit, "record", lambda *a, **k: None)
    engine = create_engine(URL)  # type: ignore[arg-type]
    raw = new_refresh_token()
    with engine.begin() as c:
        uid = c.execute(
            text(
                "INSERT INTO users (email, full_name, password_hash) VALUES ('b4conc@example.test', 'C', 'x') "
                "RETURNING id"
            )
        ).scalar_one()
        c.execute(
            text(
                "INSERT INTO user_roles (user_id, role_id) SELECT :u, id FROM roles WHERE name = 'SUPER_ADMIN'"
            ),
            {"u": uid},
        )
        c.execute(
            text(
                "INSERT INTO refresh_tokens (user_id, token_hash, family_id, expires_at) VALUES (:u, :h, :f, :x)"
            ),
            {
                "u": uid,
                "h": hash_refresh_token(raw),
                "f": uuid.uuid4(),
                "x": datetime.now(UTC) + timedelta(days=1),
            },
        )
    try:
        yield engine, uid, raw
    finally:
        with engine.begin() as c:
            c.execute(text("DELETE FROM refresh_tokens WHERE user_id = :u"), {"u": uid})
            c.execute(text("DELETE FROM users WHERE id = :u"), {"u": uid})
        engine.dispose()


def test_concurrent_refreshes_of_one_token_never_leave_two_live_successors(
    committed_token: Any,
) -> None:
    engine, uid, raw = committed_token
    settings = get_settings()
    barrier = threading.Barrier(2)
    outcomes: list[str] = []
    lock = threading.Lock()

    def attempt() -> None:
        with Session(engine) as db:
            barrier.wait()
            try:
                auth_service.refresh(db, RequestContext(), settings, raw)
                result = "ok"
            except Unauthorized:
                result = "denied"
        with lock:
            outcomes.append(result)

    threads = [threading.Thread(target=attempt) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert sorted(outcomes) == ["denied", "ok"]  # serialised by FOR UPDATE: one rotation wins
    with engine.connect() as c:
        live = c.execute(
            text("SELECT count(*) FROM refresh_tokens WHERE user_id = :u AND revoked_at IS NULL"),
            {"u": uid},
        ).scalar_one()
    assert live == 0  # the loser looked like reuse: the family is revoked


# ---------------------------------------------------------------- deployment step: scripts.revoke_all_sessions


def test_the_release_script_ends_every_session_once_and_audits_it(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    from scripts import revoke_all_sessions as script

    make_user(conn, seed, "d1@example.test", "SUPER_ADMIN")
    make_user(conn, seed, "d2@example.test", "SUPER_ADMIN")
    a, b = (
        refresh_cookie(login(client, "d1@example.test")),
        refresh_cookie(login(client, "d2@example.test")),
    )
    with Session(bind=conn, join_transaction_mode="create_savepoint") as db:
        tokens, sessions, accounts = script.live_counts(db)
        assert sessions >= 2 and accounts >= 2 and tokens >= 2
        assert script.revoke_all(db) >= 2
        script.audit.record(
            db,
            script.CTX,
            actor_user_id=None,
            action="auth.all_sessions_revoked",
            entity_type="system",
            new={"tokens_revoked": tokens},
        )
        db.commit()
        assert script.live_counts(db) == (0, 0, 0)
        assert script.revoke_all(db) == 0  # repeatable: nothing left
    assert refresh(client, a).status_code == 401 and refresh(client, b).status_code == 401
    row = conn.execute(
        text("SELECT new_values::text FROM audit_logs WHERE action = 'auth.all_sessions_revoked'")
    ).scalar_one()
    assert a not in row and b not in row
