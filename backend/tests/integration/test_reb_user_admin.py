"""R2 against REAL PostgreSQL: REB account administration and REB_ADMIN's fixed user-management authority.

Owner rules (R2 approval, 2026-12-10): the server assigns BREB to every REB account; a REB_ADMIN manages PBS_ADMIN, PBS_OPERATOR,
PBS_REPORT_VIEWER, REB_OPERATOR and REB_REPORT_VIEWER accounts, never a SUPER_ADMIN or REB_ADMIN account and never itself; the
role changes stay with the super admin and (D-05) the PBS admin, a REB admin never changes a role, no role change crosses BREB and
a PBS, only a super admin moves an account to another PBS; PBS admins never see REB accounts."""
import threading
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.exceptions import Forbidden
from app.features.users import repository as users_repo
from app.features.users import service as users_service
from app.features.users.schemas import UserUpdate
from tests.integration.conftest import URL, Seed
from tests.integration.helpers import headers_for, make_user

API = "/api/v1/users"
MANAGEABLE = ("PBS_ADMIN", "PBS_OPERATOR", "PBS_REPORT_VIEWER", "REB_OPERATOR", "REB_REPORT_VIEWER")
REB = ("REB_ADMIN", "REB_OPERATOR", "REB_REPORT_VIEWER")


def breb(conn: Connection) -> int:
    return conn.execute(text("SELECT id FROM organizations WHERE code = 'BREB'")).scalar_one()


def role_of(conn: Connection, uid: int) -> str:
    return conn.execute(text("SELECT r.name FROM user_roles ur JOIN roles r ON r.id = ur.role_id WHERE ur.user_id = :u"),
                        {"u": uid}).scalar_one()


def row(conn: Connection, uid: int) -> dict[str, Any]:
    return dict(conn.execute(text("SELECT full_name, is_active, pbs_id, organization_id, password_hash, locked_until "
                                  "FROM users WHERE id = :u"), {"u": uid}).mappings().one())


def world(client: TestClient, conn: Connection, seed: Seed) -> dict[str, Any]:
    p1, p2 = seed.pbs(seed.zone("Z1"), "P1"), seed.pbs(seed.zone("Z2"), "P2")
    w: dict[str, Any] = {"p1": p1, "p2": p2,
                         "ra": headers_for(client, conn, seed, "REB_ADMIN", "ra@example.test"),
                         "su": headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")}
    w["ra_id"] = conn.execute(text("SELECT id FROM users WHERE email = 'ra@example.test'")).scalar_one()
    w["su_id"] = conn.execute(text("SELECT id FROM users WHERE email = 'su@example.test'")).scalar_one()
    for role in MANAGEABLE:
        w[role] = make_user(conn, seed, f"t-{role.lower()}@example.test", role, None if role in REB else p1)
    w["other_reb_admin"] = make_user(conn, seed, "ra2@example.test", "REB_ADMIN")
    w["super2"] = make_user(conn, seed, "su2@example.test", "SUPER_ADMIN")
    return w


def last_audit(conn: Connection, uid: int) -> dict[str, Any]:
    return dict(conn.execute(text("SELECT action, old_values, new_values FROM audit_logs WHERE entity_type = 'user' "
                                  "AND entity_id = :u ORDER BY id DESC LIMIT 1"), {"u": str(uid)}).mappings().one())


def audit_count(conn: Connection, uid: int) -> int:
    return conn.execute(text("SELECT count(*) FROM audit_logs WHERE entity_type = 'user' AND entity_id = :u"),
                        {"u": str(uid)}).scalar_one()


# ---- creation ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("role", MANAGEABLE)
def test_a_reb_admin_creates_each_role_it_manages_with_the_server_assigning_the_organization(
        client: TestClient, conn: Connection, seed: Seed, role: str) -> None:
    w = world(client, conn, seed)
    body: dict[str, Any] = {"email": f"new-{role.lower()}@example.test", "full_name": "New Person", "role": role}
    if role not in REB:
        body["pbs_id"] = w["p2"]                                      # any PBS: a REB admin is not tied to one
    r = client.post(API, headers=w["ra"], json=body)
    assert r.status_code == 201, r.text
    out = r.json()
    expected_org = breb(conn) if role in REB else None
    assert (out["roles"], out["organization_id"], out["pbs_id"]) == ([role], expected_org, None if role in REB else w["p2"])
    assert out["temporary_password"] and out["must_change_password"] is True
    assert row(conn, out["id"])["organization_id"] == expected_org and role_of(conn, out["id"]) == role
    a = last_audit(conn, out["id"])
    assert a["action"] == "user.create" and a["new_values"]["organization_id"] == expected_org
    assert a["new_values"]["roles"] == [role] and "password_hash" not in a["new_values"]


def test_the_organization_is_never_taken_from_the_client_and_affiliation_is_checked(
        client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(client, conn, seed)
    for h in (w["ra"], w["su"]):
        for role in ("REB_OPERATOR", "PBS_OPERATOR"):
            r = client.post(API, headers=h, json={"email": "x@example.test", "full_name": "X", "role": role, "organization_id": 1})
            assert r.status_code == 422, r.text                       # extra="forbid": never accepted, never ignored
        r = client.post(API, headers=h, json={"email": "x@example.test", "full_name": "X", "role": "REB_REPORT_VIEWER",
                                              "pbs_id": w["p1"]})
        assert r.status_code == 422 and r.json()["error"]["code"] == "affiliation_invalid", r.text
        r = client.post(API, headers=h, json={"email": "x@example.test", "full_name": "X", "role": "PBS_OPERATOR"})
        assert r.status_code == 422 and r.json()["error"]["code"] == "affiliation_invalid", r.text
        r = client.patch(f"{API}/{w['REB_OPERATOR']}", headers=h, json={"organization_id": None})
        assert r.status_code == 422, r.text
    assert conn.execute(text("SELECT count(*) FROM users WHERE email = 'x@example.test'")).scalar_one() == 0


@pytest.mark.parametrize("role", ["SUPER_ADMIN", "REB_ADMIN"])
def test_a_reb_admin_cannot_create_a_super_admin_or_a_reb_admin(client: TestClient, conn: Connection, seed: Seed, role: str) -> None:
    w = world(client, conn, seed)
    r = client.post(API, headers=w["ra"], json={"email": "esc@example.test", "full_name": "E", "role": role})
    assert r.status_code == 403 and r.json()["error"]["code"] == "role_not_manageable", r.text
    assert client.post(API, headers=w["su"], json={"email": "ok@example.test", "full_name": "E", "role": role}).status_code == 201


# ---- management of existing accounts ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("role", MANAGEABLE)
def test_a_reb_admin_edits_deactivates_resets_and_unlocks_what_it_manages_and_roles_never_change(
        client: TestClient, conn: Connection, seed: Seed, role: str) -> None:
    w = world(client, conn, seed)
    uid, h = w[role], w["ra"]
    conn.execute(text("INSERT INTO refresh_tokens (user_id, token_hash, family_id, expires_at) VALUES (:u, 'h1', gen_random_uuid(), now() + interval '1 day')"),
                 {"u": uid})
    conn.execute(text("UPDATE users SET locked_until = now() + interval '1 hour', failed_login_count = 9 WHERE id = :u"), {"u": uid})
    before = row(conn, uid)
    r = client.patch(f"{API}/{uid}", headers=h, json={"full_name": "Renamed By REB"})
    assert r.status_code == 200 and r.json()["full_name"] == "Renamed By REB" and r.json()["roles"] == [role], r.text
    a = last_audit(conn, uid)
    assert a["old_values"]["organization_id"] == a["new_values"]["organization_id"] == before["organization_id"]
    assert client.post(f"{API}/{uid}/unlock", headers=h).status_code == 200
    assert row(conn, uid)["locked_until"] is None
    reset = client.post(f"{API}/{uid}/reset-password", headers=h)
    assert reset.status_code == 200 and row(conn, uid)["password_hash"] != before["password_hash"]
    assert conn.execute(text("SELECT count(*) FROM refresh_tokens WHERE user_id = :u AND revoked_at IS NULL"),
                        {"u": uid}).scalar_one() == 0
    off = client.patch(f"{API}/{uid}", headers=h, json={"is_active": False})
    assert off.status_code == 200 and last_audit(conn, uid)["action"] == "user.deactivate"
    assert client.patch(f"{API}/{uid}", headers=h, json={"is_active": True}).status_code == 200
    after = row(conn, uid)
    assert role_of(conn, uid) == role and (after["pbs_id"], after["organization_id"]) == (before["pbs_id"], before["organization_id"])


def test_a_reb_admin_cannot_touch_super_admins_reb_admins_or_itself(client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(client, conn, seed)
    for uid in (w["su_id"], w["super2"], w["other_reb_admin"], w["ra_id"]):
        before, audits = row(conn, uid), audit_count(conn, uid)
        for method, url, body in (("patch", f"{API}/{uid}", {"full_name": "Hijacked"}), ("patch", f"{API}/{uid}", {"is_active": False}),
                                  ("patch", f"{API}/{uid}", {"role": "REB_OPERATOR"}), ("post", f"{API}/{uid}/reset-password", None),
                                  ("post", f"{API}/{uid}/unlock", None)):
            r = client.request(method.upper(), url, headers=w["ra"], json=body)
            assert r.status_code == 403, (uid, url, body, r.text)
        assert row(conn, uid) == before and audit_count(conn, uid) == audits, uid


def test_a_reb_admin_never_changes_a_role_and_the_refused_request_changes_nothing(
        client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(client, conn, seed)
    attempts = {"PBS_OPERATOR": [{"role": "PBS_ADMIN"}, {"role": "REB_OPERATOR", "pbs_id": None}, {"role": "PBS_REPORT_VIEWER"}],
                "PBS_ADMIN": [{"role": "REB_ADMIN", "pbs_id": None}, {"role": "PBS_OPERATOR"}, {"role": "SUPER_ADMIN", "pbs_id": None}],
                "PBS_REPORT_VIEWER": [{"role": "PBS_OPERATOR"}],
                "REB_OPERATOR": [{"role": "PBS_OPERATOR", "pbs_id": w["p1"]}, {"role": "REB_ADMIN"}, {"role": "REB_REPORT_VIEWER"}],
                "REB_REPORT_VIEWER": [{"role": "PBS_REPORT_VIEWER", "pbs_id": w["p1"]}, {"role": "REB_OPERATOR"}]}
    for role, bodies in attempts.items():
        uid = w[role]
        before, audits = row(conn, uid), audit_count(conn, uid)
        for body in bodies:
            r = client.patch(f"{API}/{uid}", headers=w["ra"], json={"full_name": "Changed", **body})
            assert r.status_code == 403 and r.json()["error"]["code"] == "role_change_not_allowed", (role, body, r.text)
        assert role_of(conn, uid) == role and row(conn, uid) == before and audit_count(conn, uid) == audits, role
        # restating the current role is not a change
        assert client.patch(f"{API}/{uid}", headers=w["ra"], json={"role": role}).status_code == 200


def test_a_super_admin_keeps_its_role_changes_but_never_across_breb_and_pbs(
        client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(client, conn, seed)
    org = breb(conn)
    for role, new, pbs, expected_org in (("PBS_OPERATOR", "PBS_ADMIN", w["p1"], None),
                                         ("REB_OPERATOR", "REB_REPORT_VIEWER", None, org)):
        r = client.patch(f"{API}/{w[role]}", headers=w["su"], json={"role": new})
        assert r.status_code == 200, r.text
        assert (r.json()["roles"], r.json()["pbs_id"], r.json()["organization_id"]) == ([new], pbs, expected_org)
        assert role_of(conn, w[role]) == new
        a = last_audit(conn, w[role])
        assert a["old_values"]["roles"] == [role] and a["new_values"]["roles"] == [new]
    r = client.patch(f"{API}/{w['super2']}", headers=w["su"], json={"role": "PBS_ADMIN", "pbs_id": w["p2"]})   # demotion
    assert r.status_code == 200 and r.json()["roles"] == ["PBS_ADMIN"], r.text
    for uid, body in ((w["PBS_REPORT_VIEWER"], {"role": "REB_REPORT_VIEWER", "pbs_id": None}),
                      (w["REB_OPERATOR"], {"role": "PBS_OPERATOR", "pbs_id": w["p1"]}),
                      (w["other_reb_admin"], {"role": "SUPER_ADMIN"})):
        before, audits = row(conn, uid), audit_count(conn, uid)
        r = client.patch(f"{API}/{uid}", headers=w["su"], json=body)
        assert r.status_code == 422 and r.json()["error"]["code"] == "role_change_not_allowed", (body, r.text)
        assert row(conn, uid) == before and audit_count(conn, uid) == audits


def test_a_pbs_admin_keeps_its_d05_role_changes(client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(client, conn, seed)
    pa = headers_for(client, conn, seed, "PBS_ADMIN", "pa@example.test", w["p1"])
    r = client.patch(f"{API}/{w['PBS_OPERATOR']}", headers=pa, json={"role": "PBS_REPORT_VIEWER"})
    assert r.status_code == 200 and r.json()["roles"] == ["PBS_REPORT_VIEWER"], r.text
    r = client.patch(f"{API}/{w['PBS_OPERATOR']}", headers=pa, json={"role": "PBS_OPERATOR"})
    assert r.status_code == 200 and r.json()["roles"] == ["PBS_OPERATOR"], r.text
    assert client.patch(f"{API}/{w['PBS_OPERATOR']}", headers=pa, json={"role": "PBS_ADMIN"}).status_code == 403
    assert client.patch(f"{API}/{w['PBS_ADMIN']}", headers=pa, json={"role": "PBS_OPERATOR"}).status_code == 403


def test_pbs_moves_stay_with_the_super_admin_and_end_the_moved_accounts_sessions(
        client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(client, conn, seed)
    op = w["PBS_OPERATOR"]
    conn.execute(text("INSERT INTO refresh_tokens (user_id, token_hash, family_id, expires_at) VALUES (:u, 'h2', gen_random_uuid(), now() + interval '1 day')"),
                 {"u": op})
    assert client.patch(f"{API}/{op}", headers=w["ra"], json={"pbs_id": w["p2"]}).status_code == 403   # existing rule: super only
    r = client.patch(f"{API}/{op}", headers=w["su"], json={"pbs_id": w["p2"]})
    assert r.status_code == 200 and r.json()["pbs_id"] == w["p2"] and r.json()["roles"] == ["PBS_OPERATOR"], r.text
    assert conn.execute(text("SELECT count(*) FROM refresh_tokens WHERE user_id = :u AND revoked_at IS NULL"),
                        {"u": op}).scalar_one() == 0
    assert last_audit(conn, op)["new_values"]["sessions_revoked"] is True
    for role in REB[1:]:                                             # a REB account never gets a PBS
        r = client.patch(f"{API}/{w[role]}", headers=w["su"], json={"pbs_id": w["p1"]})
        assert r.status_code == 422 and r.json()["error"]["code"] == "affiliation_invalid", r.text
    r = client.patch(f"{API}/{op}", headers=w["su"], json={"pbs_id": None})
    assert r.status_code == 422 and r.json()["error"]["code"] == "affiliation_invalid"


# ---- who cannot ---------------------------------------------------------------------------------------------------------------
def test_a_pbs_admin_never_sees_or_manages_reb_accounts(client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(client, conn, seed)
    pa = headers_for(client, conn, seed, "PBS_ADMIN", "pa@example.test", w["p1"])
    listed = {u["email"] for u in client.get(f"{API}?limit=200", headers=pa).json()["items"]}
    assert not {e for e in listed if e.startswith(("t-reb", "ra", "su"))}
    for role in ("REB_OPERATOR", "REB_REPORT_VIEWER"):
        uid = w[role]
        assert client.get(f"{API}/{uid}", headers=pa).status_code == 404
        assert client.patch(f"{API}/{uid}", headers=pa, json={"full_name": "X"}).status_code == 404
        assert client.post(f"{API}/{uid}/reset-password", headers=pa).status_code == 404
        assert client.post(f"{API}/{uid}/unlock", headers=pa).status_code == 404
        r = client.post(API, headers=pa, json={"email": "n@example.test", "full_name": "N", "role": role})
        assert r.status_code == 403 and r.json()["error"]["code"] == "role_not_manageable"
    assert client.get(f"{API}/{w['ra_id']}", headers=pa).status_code == 404


@pytest.mark.parametrize("role", ["REB_OPERATOR", "REB_REPORT_VIEWER", "PBS_OPERATOR", "PBS_REPORT_VIEWER"])
def test_other_roles_cannot_administer_accounts(client: TestClient, conn: Connection, seed: Seed, role: str) -> None:
    w = world(client, conn, seed)
    h = headers_for(client, conn, seed, role, f"actor-{role.lower()}@example.test", None if role in REB else w["p1"])
    target = w["PBS_REPORT_VIEWER"]
    assert client.get(API, headers=h).status_code == 403
    assert client.post(API, headers=h, json={"email": "n@example.test", "full_name": "N", "role": "PBS_OPERATOR",
                                             "pbs_id": w["p1"]}).status_code == 403
    assert client.patch(f"{API}/{target}", headers=h, json={"full_name": "X"}).status_code == 403
    assert client.post(f"{API}/{target}/reset-password", headers=h).status_code == 403
    assert client.post(f"{API}/{target}/unlock", headers=h).status_code == 403


# ---- grants, audit, the database backstop ---------------------------------------------------------------------------------------
def test_grants_follow_the_existing_revocation_rules(client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(client, conn, seed)
    vid = w["REB_REPORT_VIEWER"]
    for pbs in (w["p1"], w["p2"]):
        assert client.post("/api/v1/report-viewer-access", headers=w["ra"],
                           json={"user_id": vid, "pbs_id": pbs, "reason": "regional audit"}).status_code == 201
    assert client.patch(f"{API}/{vid}", headers=w["ra"], json={"full_name": "Still A Viewer"}).status_code == 200
    assert conn.execute(text("SELECT count(*) FROM report_viewer_pbs_grants WHERE user_id = :u AND revoked_at IS NULL"),
                        {"u": vid}).scalar_one() == 2                 # an edit keeps them
    assert client.patch(f"{API}/{vid}", headers=w["ra"], json={"is_active": False}).status_code == 200
    reasons = conn.execute(text("SELECT DISTINCT revoke_reason FROM report_viewer_pbs_grants WHERE user_id = :u"), {"u": vid}).scalars().all()
    assert reasons == ["automatic: account deactivated"]
    assert last_audit(conn, vid)["new_values"]["report_access_revoked"] == 2


def test_the_commit_time_affiliation_check_is_a_generic_422_and_nothing_is_created(
        client: TestClient, conn: Connection, seed: Seed, monkeypatch: pytest.MonkeyPatch) -> None:
    """If the application ever derived a wrong organization, the 0039 trigger (run before COMMIT) refuses the account."""
    w = world(client, conn, seed)
    monkeypatch.setattr(users_service.rules, "organization_for", lambda role, breb_id: None)
    r = client.post(API, headers=w["ra"], json={"email": "broken@example.test", "full_name": "B", "role": "REB_OPERATOR"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "affiliation_invalid", r.text
    assert not any(ch.isdigit() for ch in r.json()["error"]["message"])       # no account id in the message
    assert conn.execute(text("SELECT count(*) FROM users WHERE email = 'broken@example.test'")).scalar_one() == 0


def test_an_actor_changed_after_authentication_is_refused(client: TestClient, conn: Connection, seed: Seed) -> None:
    """The principal is re-read under the actor lock: a deactivation or role change since authentication refuses the write."""
    w = world(client, conn, seed)
    p = users_repo.load_principal(Session(bind=conn, join_transaction_mode="create_savepoint"), w["ra_id"])
    assert p is not None
    ctx = RequestContext(ip="127.0.0.1", user_agent="test", request_id="r2-revalidate")
    target = w["PBS_OPERATOR"]
    for change in ("UPDATE users SET is_active = false WHERE id = :u",
                   "UPDATE role_permissions SET role_id = role_id WHERE false",                 # no-op control: still allowed
                   "DELETE FROM user_roles WHERE user_id = :u; "
                   "INSERT INTO user_roles (user_id, role_id) SELECT :u, id FROM roles WHERE name = 'REB_OPERATOR'"):
        sp = conn.begin_nested()
        for stmt in change.split("; "):
            conn.execute(text(stmt), {"u": w["ra_id"]})
        db = Session(bind=conn, join_transaction_mode="create_savepoint")
        if "WHERE false" in change:
            out = users_service.update_user(db, ctx, p, target, UserUpdate(full_name="Allowed"))
            assert out.full_name == "Allowed"
        else:
            with pytest.raises(Forbidden, match="changed"):
                users_service.update_user(db, ctx, p, target, UserUpdate(full_name="Too Late"))
        db.close()
        sp.rollback()
    assert row(conn, target)["full_name"] != "Too Late"


# ---- real concurrency (committed rows on the throwaway database, removed afterwards) ---------------------------------------------
@pytest.fixture
def committed_pair(migrated: None) -> Any:
    engine = create_engine(URL)  # type: ignore[arg-type]
    with engine.begin() as c:
        org = c.execute(text("SELECT id FROM organizations WHERE code = 'BREB'")).scalar_one()
        ids = {}
        for email, role in (("r2conc-admin@example.test", "REB_ADMIN"), ("r2conc-target@example.test", "REB_OPERATOR")):
            ids[role] = c.execute(text("INSERT INTO users (email, full_name, password_hash, organization_id) "
                                       "VALUES (:e, 'C', 'x', :o) RETURNING id"), {"e": email, "o": org}).scalar_one()
            c.execute(text("INSERT INTO user_roles (user_id, role_id) SELECT :u, id FROM roles WHERE name = :r"),
                      {"u": ids[role], "r": role})
    try:
        yield engine, ids
    finally:
        with engine.begin() as c:
            c.execute(text("DELETE FROM users WHERE email LIKE 'r2conc-%'"))       # user_roles cascade; no audit row was written
        engine.dispose()


def test_a_concurrent_change_of_the_actor_blocks_the_request_and_then_refuses_it(committed_pair: Any) -> None:
    engine, ids = committed_pair
    actor, target = ids["REB_ADMIN"], ids["REB_OPERATOR"]
    with Session(engine) as s0:
        p = users_repo.load_principal(s0, actor)                  # authenticated BEFORE the concurrent change
    assert p is not None
    other = engine.connect()
    tx = other.begin()
    other.execute(text("SELECT id FROM users WHERE id = :u FOR UPDATE"), {"u": actor})   # a super admin is deactivating the actor
    try:
        with Session(engine) as s:
            s.execute(text("SET LOCAL lock_timeout = '300ms'"))
            with pytest.raises(OperationalError, match="lock"):
                users_repo.lock_for_management(s, actor, target)                        # the request waits for that change
        other.execute(text("UPDATE users SET is_active = false WHERE id = :u"), {"u": actor})
        tx.commit()
        with Session(engine) as s:
            ctx = RequestContext(request_id="r2-concurrent")
            with pytest.raises(Forbidden, match="changed"):
                users_service.update_user(s, ctx, p, target, UserUpdate(full_name="After Deactivation"))
        with engine.connect() as c:
            assert c.execute(text("SELECT full_name FROM users WHERE id = :u"), {"u": target}).scalar_one() == "C"
    finally:
        if tx.is_active:
            tx.rollback()
        other.close()


def test_two_management_requests_on_the_same_account_serialise(committed_pair: Any) -> None:
    engine, ids = committed_pair
    actor, target = ids["REB_ADMIN"], ids["REB_OPERATOR"]
    first = Session(engine)
    try:
        users_repo.lock_for_management(first, actor, target)       # holds the target FOR UPDATE, the actor FOR SHARE
        result: dict[str, BaseException | None] = {"error": None}

        def second() -> None:
            with Session(engine) as s:
                s.execute(text("SET LOCAL lock_timeout = '300ms'"))
                try:
                    users_repo.lock_for_management(s, actor, target)
                except BaseException as exc:  # noqa: BLE001 - reported to the main thread
                    result["error"] = exc
        t = threading.Thread(target=second)
        t.start()
        t.join(5)
        assert isinstance(result["error"], OperationalError)       # the second request waited for the first
        with Session(engine) as s:                                  # the actor's SHARE lock alone does not block another reader
            s.execute(text("SET LOCAL lock_timeout = '300ms'"))
            s.execute(text("SELECT id FROM users WHERE id = :u FOR SHARE"), {"u": actor})
    finally:
        first.rollback()
        first.close()
