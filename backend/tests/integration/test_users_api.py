"""User administration against a real database: scope, escalation, sessions, secrets in audit."""

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed
from tests.integration.helpers import PW, login, make_user, refresh, refresh_cookie


def _h(client: TestClient, email: str, password: str = PW) -> dict[str, str]:
    return {"Authorization": f"Bearer {login(client, email, password).json()['access_token']}"}


def _status(
    client: TestClient,
    method: str,
    url: str,
    headers: dict[str, str],
    **kw: object,
) -> int:
    return getattr(client, method)(url, headers=headers, **kw).status_code


def _world(conn: Connection, seed: Seed) -> dict[str, int]:
    z = seed.zone()
    p1, p2 = seed.pbs(z, "P1"), seed.pbs(z, "P2")
    ids = {"p1": p1, "p2": p2}
    ids["super"] = make_user(conn, seed, "super@example.test", "SUPER_ADMIN")
    ids["admin1"] = make_user(conn, seed, "admin1@example.test", "PBS_ADMIN", p1)
    ids["op1"] = make_user(conn, seed, "op1@example.test", "PBS_OPERATOR", p1)
    ids["viewer1"] = make_user(conn, seed, "viewer1@example.test", "PBS_REPORT_VIEWER", p1)
    ids["admin2"] = make_user(conn, seed, "admin2@example.test", "PBS_ADMIN", p2)
    ids["op2"] = make_user(conn, seed, "op2@example.test", "PBS_OPERATOR", p2)
    return ids


def _audit(conn: Connection, action: str, entity_id: int) -> list[dict]:
    rows = (
        conn.execute(
            text(
                "SELECT action, old_values, new_values FROM audit_logs "
                "WHERE action = :a AND entity_id = :e ORDER BY id"
            ),
            {"a": action, "e": str(entity_id)},
        )
        .mappings()
        .all()
    )
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- who can see whom


def test_requires_authentication_and_the_users_read_permission(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    _world(conn, seed)
    assert client.get("/api/v1/users").status_code == 401
    for email in ("op1@example.test", "viewer1@example.test"):
        assert client.get("/api/v1/users", headers=_h(client, email)).status_code == 403


def test_a_pbs_admin_sees_only_their_own_pbs_and_never_super_admins(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    ids = _world(conn, seed)
    r = client.get("/api/v1/users", headers=_h(client, "admin1@example.test"))
    assert r.status_code == 200
    emails = {u["email"] for u in r.json()["items"]}
    assert emails == {"admin1@example.test", "op1@example.test", "viewer1@example.test"}
    assert (
        client.get(
            f"/api/v1/users/{ids['op2']}", headers=_h(client, "admin1@example.test")
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/users/{ids['super']}", headers=_h(client, "admin1@example.test")
        ).status_code
        == 404
    )
    # cannot even filter by someone else's PBS
    url = f"/api/v1/users?pbs_id={ids['p2']}"
    assert _status(client, "get", url, _h(client, "admin1@example.test")) == 404


def test_a_super_admin_sees_everyone_and_can_filter(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    ids = _world(conn, seed)
    h = _h(client, "super@example.test")
    assert (
        client.get("/api/v1/users?limit=200", headers=h).json()["total"] == 6
    )  # the six from _world
    by_role = client.get("/api/v1/users?role=PBS_OPERATOR", headers=h).json()["items"]
    assert {u["email"] for u in by_role} == {"op1@example.test", "op2@example.test"}
    by_pbs = client.get(f"/api/v1/users?pbs_id={ids['p2']}", headers=h).json()["items"]
    assert {u["email"] for u in by_pbs} == {"admin2@example.test", "op2@example.test"}
    assert client.get("/api/v1/users?q=ADMIN1", headers=h).json()["total"] == 1
    assert not {"password", "password_hash", "temporary_password"} & set(
        by_role[0]
    )  # a must_change_password FLAG is fine; no secret is


def test_search_text_cannot_act_as_a_wildcard(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    _world(conn, seed)
    make_user(conn, seed, "a_b@example.test", "SUPER_ADMIN")
    h = _h(client, "super@example.test")
    assert {u["email"] for u in client.get("/api/v1/users?q=_", headers=h).json()["items"]} == {
        "a_b@example.test"
    }
    assert client.get("/api/v1/users?q=%25", headers=h).json()["total"] == 0


# ---------------------------------------------------------------- create


def test_a_pbs_admin_creates_an_operator_in_their_own_pbs_and_the_secret_stays_out_of_the_audit(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    ids = _world(conn, seed)
    h = _h(client, "admin1@example.test")
    r = client.post(
        "/api/v1/users",
        headers=h,
        json={"email": "New.Op@Example.test", "full_name": "New Op", "role": "PBS_OPERATOR"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["pbs_id"] == ids["p1"] and body["roles"] == ["PBS_OPERATOR"]
    assert body["is_active"] is True and len(body["temporary_password"]) >= 12
    assert "password_hash" not in body
    assert login(client, "new.op@example.test", body["temporary_password"]).status_code == 200
    (row,) = _audit(conn, "user.create", body["id"])
    blob = str(row)
    assert body["temporary_password"] not in blob
    assert "password_hash" not in blob and "$argon2" not in blob


def test_escalation_and_cross_pbs_creation_are_refused(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    ids = _world(conn, seed)
    h = _h(client, "admin1@example.test")
    base = {"email": "x@example.test", "full_name": "X"}
    for role in ("PBS_ADMIN", "SUPER_ADMIN"):
        r = client.post("/api/v1/users", headers=h, json={**base, "role": role})
        assert r.status_code == 403, role
    r = client.post(
        "/api/v1/users", headers=h, json={**base, "role": "PBS_OPERATOR", "pbs_id": ids["p2"]}
    )
    assert r.status_code == 403
    op = _h(client, "op1@example.test")
    viewer = {**base, "role": "PBS_REPORT_VIEWER"}
    assert _status(client, "post", "/api/v1/users", op, json=viewer) == 403


def test_creation_validation(client: TestClient, conn: Connection, seed: Seed) -> None:
    ids = _world(conn, seed)
    h = _h(client, "super@example.test")
    ok = {
        "email": "ok@example.test",
        "full_name": "Ok",
        "role": "PBS_OPERATOR",
        "pbs_id": ids["p1"],
    }
    assert client.post("/api/v1/users", headers=h, json={**ok, "pbs_id": None}).status_code == 422
    # a super admin must not keep a PBS
    assert _status(client, "post", "/api/v1/users", h, json={**ok, "role": "SUPER_ADMIN"}) == 422
    assert client.post("/api/v1/users", headers=h, json={**ok, "email": "nope"}).status_code == 422
    assert client.post("/api/v1/users", headers=h, json={**ok, "role": "ROOT"}).status_code == 422
    # unknown fields are refused, not ignored
    assert _status(client, "post", "/api/v1/users", h, json={**ok, "password_hash": "x"}) == 422
    assert client.post("/api/v1/users", headers=h, json={**ok, "pbs_id": 999999}).status_code == 404
    assert client.post("/api/v1/users", headers=h, json=ok).status_code == 201
    dup = client.post("/api/v1/users", headers=h, json={**ok, "email": "OK@example.test"})
    assert dup.status_code == 409 and "already exists" in dup.text
    sa = client.post(
        "/api/v1/users",
        headers=h,
        json={"email": "boss2@example.test", "full_name": "Boss", "role": "SUPER_ADMIN"},
    )
    assert sa.status_code == 201 and sa.json()["pbs_id"] is None


# ---------------------------------------------------------------- update, deactivate, sessions


def test_deactivating_ends_every_session_and_reactivating_restores_access(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    ids = _world(conn, seed)
    signed_in = login(client, "op1@example.test")
    tokens, rt = signed_in.json(), refresh_cookie(signed_in)
    h = _h(client, "admin1@example.test")
    r = client.patch(f"/api/v1/users/{ids['op1']}", headers=h, json={"is_active": False})
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert login(client, "op1@example.test").status_code == 401
    assert (
        client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}
        ).status_code
        == 401
    )
    assert refresh(client, rt).status_code == 401
    assert [a["action"] for a in _audit(conn, "user.deactivate", ids["op1"])] == ["user.deactivate"]
    again = client.patch(f"/api/v1/users/{ids['op1']}", headers=h, json={"is_active": True})
    assert again.status_code == 200
    assert login(client, "op1@example.test").status_code == 200


def test_update_rules(client: TestClient, conn: Connection, seed: Seed) -> None:
    ids = _world(conn, seed)
    h = _h(client, "admin1@example.test")
    # R2: an existing role never changes (refused, never ignored: the rename sent with it is not applied either)
    r = client.patch(
        f"/api/v1/users/{ids['op1']}",
        headers=h,
        json={"full_name": "Renamed", "role": "PBS_REPORT_VIEWER"},
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "role_change_not_allowed"
    # allowed: rename (restating the current role is a no-op)
    r = client.patch(
        f"/api/v1/users/{ids['op1']}",
        headers=h,
        json={"full_name": "Renamed", "role": "PBS_OPERATOR"},
    )
    assert (
        r.status_code == 200
        and r.json()["roles"] == ["PBS_OPERATOR"]
        and r.json()["full_name"] == "Renamed"
    )
    assert [a["action"] for a in _audit(conn, "user.update", ids["op1"])] == ["user.update"]
    # refused: promote, manage an admin, move to another PBS, null fields, unknown field, other PBS
    r = client.patch(f"/api/v1/users/{ids['op1']}", headers=h, json={"role": "PBS_ADMIN"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "role_change_not_allowed"
    assert (
        client.patch(
            f"/api/v1/users/{ids['viewer1']}", headers=h, json={"pbs_id": ids["p2"]}
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/users/{ids['admin1']}", headers=h, json={"full_name": "Me"}
        ).status_code
        == 200
    )  # own name is fine
    assert (
        client.patch(f"/api/v1/users/{ids['op1']}", headers=h, json={"role": None}).status_code
        == 422
    )
    assert (
        client.patch(f"/api/v1/users/{ids['op1']}", headers=h, json={"email": "x@y.co"}).status_code
        == 422
    )  # email is immutable
    assert (
        client.patch(
            f"/api/v1/users/{ids['op2']}", headers=h, json={"is_active": False}
        ).status_code
        == 404
    )
    sup = _h(client, "super@example.test")
    # cannot deactivate oneself
    assert (
        _status(client, "patch", f"/api/v1/users/{ids['admin1']}", h, json={"is_active": False})
        == 403
    )
    moved = client.patch(f"/api/v1/users/{ids['viewer1']}", headers=sup, json={"pbs_id": ids["p2"]})
    assert moved.status_code == 200 and moved.json()["pbs_id"] == ids["p2"]


def test_nobody_can_lock_themselves_out(client: TestClient, conn: Connection, seed: Seed) -> None:
    ids = _world(conn, seed)
    sup = _h(client, "super@example.test")
    assert (
        client.patch(
            f"/api/v1/users/{ids['super']}", headers=sup, json={"is_active": False}
        ).status_code
        == 403
    )
    r = client.patch(
        f"/api/v1/users/{ids['super']}",
        headers=sup,
        json={"role": "PBS_ADMIN", "pbs_id": ids["p1"]},
    )
    assert (
        r.status_code == 422 and r.json()["error"]["code"] == "role_change_not_allowed"
    )  # R2: no role change at all


# ---------------------------------------------------------------- reset password


def test_reset_password_replaces_the_password_and_ends_sessions(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    ids = _world(conn, seed)
    old_rt = refresh_cookie(login(client, "op1@example.test"))
    h = _h(client, "admin1@example.test")
    r = client.post(f"/api/v1/users/{ids['op1']}/reset-password", headers=h)
    assert r.status_code == 200, r.text
    new_pw = r.json()["temporary_password"]
    assert login(client, "op1@example.test", PW).status_code == 401
    assert login(client, "op1@example.test", new_pw).status_code == 200
    assert refresh(client, old_rt).status_code == 401
    (row,) = _audit(conn, "user.reset_password", ids["op1"])
    assert new_pw not in str(row) and "hash" not in str(row)


def test_reset_password_scope_and_escalation(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    ids = _world(conn, seed)
    h = _h(client, "admin1@example.test")
    assert client.post(f"/api/v1/users/{ids['op2']}/reset-password", headers=h).status_code == 404
    assert client.post(f"/api/v1/users/{ids['super']}/reset-password", headers=h).status_code == 404
    reset = "/api/v1/users/{}/reset-password"
    assert _status(client, "post", reset.format(ids["admin1"]), h) == 403
    sup = _h(client, "super@example.test")
    assert _status(client, "post", reset.format(ids["super"]), sup) == 403
    assert _status(client, "post", reset.format(ids["admin1"]), sup) == 200
    assert (
        client.post(
            f"/api/v1/users/{ids['op1']}/reset-password", headers=_h(client, "op1@example.test")
        ).status_code
        == 403
    )


# ---------------------------------------------------------------- change own password


def test_change_own_password(client: TestClient, conn: Connection, seed: Seed) -> None:
    ids = _world(conn, seed)
    signed_in = login(client, "op1@example.test")
    tokens, rt = signed_in.json(), refresh_cookie(signed_in)
    h = {"Authorization": f"Bearer {tokens['access_token']}"}
    url = "/api/v1/auth/change-password"
    assert (
        client.post(
            url, json={"current_password": PW, "new_password": "a-fine-new-passphrase-1"}
        ).status_code
        == 401
    )
    good = "a-fine-new-passphrase-1"
    wrong = client.post(url, headers=h, json={"current_password": "nope", "new_password": good})
    assert wrong.status_code == 422 and "current password" in wrong.text
    assert [a["action"] for a in _audit(conn, "auth.change_password_failed", ids["op1"])] == [
        "auth.change_password_failed"
    ]
    weak = client.post(url, headers=h, json={"current_password": PW, "new_password": "short"})
    assert weak.status_code == 422
    same = client.post(url, headers=h, json={"current_password": PW, "new_password": PW})
    assert same.status_code == 422 and "differ" in same.text
    ok = client.post(url, headers=h, json={"current_password": PW, "new_password": good})
    assert ok.status_code == 204
    assert login(client, "op1@example.test", PW).status_code == 401
    assert login(client, "op1@example.test", "a-fine-new-passphrase-1").status_code == 200
    assert refresh(client, rt).status_code == 401
    (row,) = _audit(conn, "auth.change_password", ids["op1"])
    assert "a-fine-new-passphrase-1" not in str(row)
