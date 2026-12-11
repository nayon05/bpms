from fastapi.testclient import TestClient
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.core.security import hash_password
from tests.integration.conftest import Seed

PW = "correct horse battery staple"


REB_ROLES = ("REB_ADMIN", "REB_OPERATOR", "REB_REPORT_VIEWER")


def make_user(
    conn: Connection,
    seed: Seed,
    email: str,
    role: str,
    pbs_id: int | None = None,
    active: bool = True,
) -> int:
    """A REB role gets BREB as its organization (0039); every other account has none (a PBS user's organization is its PBS)."""
    org = (
        conn.execute(text("SELECT id FROM organizations WHERE code = 'BREB'")).scalar_one()
        if role in REB_ROLES
        else None
    )
    uid = seed.one(
        "INSERT INTO users (email, full_name, password_hash, pbs_id, is_active, organization_id) "
        "VALUES (:e,'T',:h,:p,:a,:o) RETURNING id",
        e=email,
        h=hash_password(PW),
        p=pbs_id,
        a=active,
        o=org,
    )
    conn.execute(
        text("INSERT INTO user_roles (user_id, role_id) SELECT :u, id FROM roles WHERE name=:r"),
        {"u": uid, "r": role},
    )
    return uid


# B4: what the SPA sends on the cookie endpoints (login, refresh, logout, sessions/current, sessions/revoke-others).
ORIGIN = "https://testserver"
CSRF_HEADERS = {"Origin": ORIGIN, "X-BPMS-CSRF": "1"}
REFRESH_COOKIE = "bpms_refresh"


def login(client: TestClient, email: str, password: str = PW):  # type: ignore[no-untyped-def]
    return client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}, headers=CSRF_HEADERS
    )


def set_cookie_headers(response) -> list[str]:  # type: ignore[no-untyped-def]
    return [v for k, v in response.headers.multi_items() if k.lower() == "set-cookie"]


def refresh_cookie(response) -> str:  # type: ignore[no-untyped-def]
    """The raw refresh token the response set as the HttpOnly cookie (tests only: a browser never shows it to scripts)."""
    for header in set_cookie_headers(response):
        name, _, rest = header.partition("=")
        if name.strip() == REFRESH_COOKIE:
            value = rest.split(";", 1)[0].strip().strip('"')
            if value:
                return value
    raise AssertionError(f"no {REFRESH_COOKIE} cookie was set: {set_cookie_headers(response)}")


def cookie_call(
    client: TestClient,
    method: str,
    path: str,
    token: str | None,
    headers: dict[str, str] | None = None,
    **kwargs,
):  # type: ignore[no-untyped-def]
    """One request carrying exactly `token` as the refresh cookie (or none), with the CSRF headers unless overridden.
    The client's own cookie jar is emptied before and after, so tests that juggle several sessions stay explicit."""
    client.cookies.clear()
    h = {**CSRF_HEADERS, **(headers or {})}
    if token is not None:
        h["Cookie"] = f"{REFRESH_COOKIE}={token}"
    try:
        return client.request(method, path, headers=h, **kwargs)
    finally:
        client.cookies.clear()


def refresh(client: TestClient, token: str | None, **kwargs):  # type: ignore[no-untyped-def]
    return cookie_call(client, "POST", "/api/v1/auth/refresh", token, **kwargs)


def logout(client: TestClient, token: str | None, **kwargs):  # type: ignore[no-untyped-def]
    return cookie_call(client, "POST", "/api/v1/auth/logout", token, **kwargs)


def headers_for(
    client: TestClient,
    conn: Connection,
    seed: Seed,
    role: str,
    email: str,
    pbs_id: int | None = None,
) -> dict[str, str]:
    make_user(conn, seed, email, role, pbs_id)
    token = login(client, email).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def force_reserved(conn: Connection, role_id: int, *codes: str) -> None:
    """Give a non-super role Super Admin reserved permissions the only way possible: past the database guard (0039, layer 2).
    First proves the guard refuses it; then inserts with the trigger off, so a test can prove the application (layer 1) ignores
    a mis-seeded reserved permission as well."""
    sql = text(
        "INSERT INTO role_permissions (role_id, permission_id) SELECT :r, id FROM permissions WHERE code = ANY(:c)"
    )
    try:
        with conn.begin_nested():
            conn.execute(sql, {"r": role_id, "c": list(codes)})
    except DBAPIError as exc:
        assert "reserved permission can only be held by SUPER_ADMIN" in str(exc.orig), exc
    else:
        raise AssertionError(
            f"the database accepted reserved permissions {codes} on role {role_id}"
        )
    conn.execute(text("ALTER TABLE role_permissions DISABLE TRIGGER trg_role_permissions_reserved"))
    conn.execute(sql, {"r": role_id, "c": list(codes)})
    conn.execute(text("ALTER TABLE role_permissions ENABLE TRIGGER trg_role_permissions_reserved"))
