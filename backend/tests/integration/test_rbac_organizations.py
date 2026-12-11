"""R1 (migration 0039) against REAL PostgreSQL: the BREB/PBS hierarchy, the commit-time role/organization/PBS rule, reserved
Super Admin permissions (database layer AND application layer), the role-name guard, the delegation rename and the seven scopes.

Deferred checks: the test transaction is never committed, so `SET CONSTRAINTS ... IMMEDIATE` makes PostgreSQL run the commit-time
triggers at that point (exactly what COMMIT would do)."""

import re
from typing import Any

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.core.permissions import SUPER_ADMIN_RESERVED, Perm
from scripts.db_grants import GRANTS
from tests.integration.conftest import Seed, expect_db_error
from tests.integration.helpers import headers_for, make_user

AFFILIATION = "SET CONSTRAINTS trg_users_affiliation, trg_user_roles_affiliation IMMEDIATE"


def breb(conn: Connection) -> int:
    return conn.execute(text("SELECT id FROM organizations WHERE code = 'BREB'")).scalar_one()


def commit_check(conn: Connection, *statements: tuple[str, dict[str, Any]]) -> str | None:
    """Run the statements and the commit-time checks inside a SAVEPOINT; return the error text, or None if all is valid."""
    try:
        with conn.begin_nested():
            for sql, params in statements:
                conn.execute(text(sql), params)
            conn.execute(text(AFFILIATION))
            conn.execute(
                text("SET CONSTRAINTS trg_users_affiliation, trg_user_roles_affiliation DEFERRED")
            )
            raise _Valid()
    except _Valid:
        return None
    except DBAPIError as exc:
        return str(exc.orig)
    finally:
        conn.execute(
            text("SET CONSTRAINTS trg_users_affiliation, trg_user_roles_affiliation DEFERRED")
        )


class _Valid(Exception):
    """Raised to roll the savepoint back after a successful check (nothing a test inserts here survives)."""


def new_user(
    role: str | None, pbs: int | None, org: int | None, email: str = "x@example.test"
) -> list[tuple[str, dict[str, Any]]]:
    out = [
        (
            "INSERT INTO users (email, full_name, password_hash, pbs_id, organization_id) VALUES (:e, 'T', 'h', :p, :o)",
            {"e": email, "p": pbs, "o": org},
        )
    ]
    if role is not None:
        out.append(
            (
                "INSERT INTO user_roles (user_id, role_id) SELECT u.id, r.id FROM users u, roles r "
                "WHERE u.email = :e AND r.name = :r",
                {"e": email, "r": role},
            )
        )
    return out


# ---------------------------------------------------------------------------------------------------- organizations
def test_breb_is_the_only_organization_and_cannot_change(conn: Connection) -> None:
    rows = conn.execute(text("SELECT code, name FROM organizations")).all()
    assert rows == [("BREB", "Bangladesh Rural Electrification Board")]
    assert expect_db_error(
        conn, "INSERT INTO organizations (code, name) VALUES ('BREB2', 'Another')"
    )
    assert "identity" in expect_db_error(conn, "UPDATE organizations SET code = 'X'")
    assert "cannot be deleted" in expect_db_error(conn, "DELETE FROM organizations")


def test_every_pbs_belongs_to_breb_set_by_the_database_and_immutable(
    conn: Connection, seed: Seed
) -> None:
    p = seed.pbs(seed.zone(), "P1")
    assert conn.execute(
        text("SELECT organization_id FROM pbs WHERE id = :p"), {"p": p}
    ).scalar_one() == breb(conn)
    q = seed.one(
        "INSERT INTO pbs (zone_id, code, name, organization_id) SELECT zone_id, 'P2', 'P2', NULL FROM pbs WHERE id = :p "
        "RETURNING id",
        p=p,
    )  # a client value is ignored: always BREB
    assert conn.execute(
        text("SELECT organization_id FROM pbs WHERE id = :p"), {"p": q}
    ).scalar_one() == breb(conn)
    assert "cannot change" in expect_db_error(
        conn, "UPDATE pbs SET organization_id = NULL WHERE id = :p", {"p": p}
    )


def test_the_runtime_role_can_only_read_the_hierarchy() -> None:
    assert GRANTS["organizations"] == frozenset({"SELECT"})


# ---------------------------------------------------------------------------------------------------- role / organization / PBS
@pytest.mark.parametrize(
    ("role", "has_pbs", "has_org", "ok"),
    [
        ("SUPER_ADMIN", False, False, True),
        ("SUPER_ADMIN", True, False, False),
        ("SUPER_ADMIN", False, True, False),
        ("REB_ADMIN", False, True, True),
        ("REB_ADMIN", False, False, False),
        ("REB_ADMIN", True, True, False),
        ("REB_OPERATOR", False, True, True),
        ("REB_OPERATOR", True, False, False),
        ("REB_REPORT_VIEWER", False, True, True),
        ("REB_REPORT_VIEWER", True, True, False),
        ("REB_REPORT_VIEWER", False, False, False),
        ("PBS_ADMIN", True, False, True),
        ("PBS_ADMIN", False, False, False),
        ("PBS_ADMIN", True, True, False),
        ("PBS_OPERATOR", True, False, True),
        ("PBS_OPERATOR", False, True, False),
        ("PBS_REPORT_VIEWER", True, False, True),
        ("PBS_REPORT_VIEWER", True, True, False),
    ],
)
def test_the_database_enforces_the_role_organization_pbs_table_at_commit(
    conn: Connection, seed: Seed, role: str, has_pbs: bool, has_org: bool, ok: bool
) -> None:
    pbs = seed.pbs(seed.zone(), "P1")
    error = commit_check(
        conn, *new_user(role, pbs if has_pbs else None, breb(conn) if has_org else None)
    )
    assert (error is None) is ok, error


def test_an_account_has_exactly_one_role(conn: Connection, seed: Seed) -> None:
    pbs = seed.pbs(seed.zone(), "P1")
    assert "exactly one role" in commit_check(conn, *new_user(None, pbs, None))
    two = new_user("PBS_ADMIN", pbs, None) + [
        (
            "INSERT INTO user_roles (user_id, role_id) SELECT u.id, r.id FROM users u, roles r "
            "WHERE u.email = 'x@example.test' AND r.name = 'PBS_OPERATOR'",
            {},
        )
    ]
    assert "exactly one role" in commit_check(conn, *two)


def test_a_role_change_is_checked_once_at_commit_not_between_its_steps(
    conn: Connection, seed: Seed
) -> None:
    pbs = seed.pbs(seed.zone(), "P1")
    org = breb(conn)
    change = new_user("PBS_ADMIN", pbs, None) + [
        (
            "DELETE FROM user_roles WHERE user_id = (SELECT id FROM users WHERE email = 'x@example.test')",
            {},
        ),
        (
            "UPDATE users SET pbs_id = NULL, organization_id = :o WHERE email = 'x@example.test'",
            {"o": org},
        ),
        (
            "INSERT INTO user_roles (user_id, role_id) SELECT u.id, r.id FROM users u, roles r "
            "WHERE u.email = 'x@example.test' AND r.name = 'REB_ADMIN'",
            {},
        ),
    ]
    assert commit_check(conn, *change) is None  # PBS_ADMIN -> REB_ADMIN, consistent at the end
    half = new_user("PBS_ADMIN", pbs, None) + [
        (
            "DELETE FROM user_roles WHERE user_id = (SELECT id FROM users WHERE email = 'x@example.test')",
            {},
        ),
        (
            "INSERT INTO user_roles (user_id, role_id) SELECT u.id, r.id FROM users u, roles r "
            "WHERE u.email = 'x@example.test' AND r.name = 'REB_ADMIN'",
            {},
        ),
    ]
    assert "belongs to BREB" in commit_check(conn, *half)  # the PBS and organization were not moved


# ---------------------------------------------------------------------------------------------------- reserved permissions
def test_the_database_reserved_set_is_the_code_reserved_set(conn: Connection) -> None:
    db = set(conn.execute(text("SELECT code FROM permissions WHERE reserved")).scalars())
    assert db == {p.value for p in SUPER_ADMIN_RESERVED}
    holders = (
        conn.execute(
            text(
                "SELECT DISTINCT r.name FROM role_permissions rp JOIN roles r ON r.id = rp.role_id "
                "JOIN permissions p ON p.id = rp.permission_id WHERE p.reserved"
            )
        )
        .scalars()
        .all()
    )
    assert holders == ["SUPER_ADMIN"]


@pytest.mark.parametrize(
    "role",
    [
        "REB_ADMIN",
        "REB_OPERATOR",
        "REB_REPORT_VIEWER",
        "PBS_ADMIN",
        "PBS_OPERATOR",
        "PBS_REPORT_VIEWER",
    ],
)
def test_no_reserved_permission_can_be_given_to_another_role(conn: Connection, role: str) -> None:
    for perm in sorted(p.value for p in SUPER_ADMIN_RESERVED):
        err = expect_db_error(
            conn,
            "INSERT INTO role_permissions (role_id, permission_id) SELECT r.id, p.id FROM roles r, permissions p "
            "WHERE r.name = :r AND p.code = :p",
            {"r": role, "p": perm},
        )
        assert "reserved" in err, (role, perm)


def test_a_permission_held_by_another_role_cannot_become_reserved(conn: Connection) -> None:
    assert "cannot become reserved" in expect_db_error(
        conn, "UPDATE permissions SET reserved = true WHERE code = 'users:read'"
    )


def test_no_role_can_be_renamed_to_or_from_super_admin(conn: Connection) -> None:
    assert "SUPER_ADMIN" in expect_db_error(
        conn, "UPDATE roles SET name = 'SUPER_ADMIN' WHERE name = 'REB_ADMIN'"
    )
    assert "SUPER_ADMIN" in expect_db_error(
        conn, "UPDATE roles SET name = 'X_ADMIN' WHERE name = 'SUPER_ADMIN'"
    )
    assert "cannot be deleted" in expect_db_error(
        conn, "DELETE FROM roles WHERE name = 'SUPER_ADMIN'"
    )


def _reserved_routes(client: TestClient) -> list[tuple[str, str, str]]:
    """(method, path, permission) of every route whose permission dependency names a reserved permission."""
    reserved = {p.value for p in SUPER_ADMIN_RESERVED}
    out = []

    def perms_of(dependant: Any) -> set[str]:
        found: set[str] = set()
        for d in dependant.dependencies:
            call = d.call
            if (
                getattr(call, "__qualname__", "").startswith("require_permission")
                and call.__closure__
            ):
                found |= {
                    c.cell_contents.value
                    for c in call.__closure__
                    if isinstance(c.cell_contents, Perm)
                }
            found |= perms_of(d)
        return found

    for included in client.app.routes:  # type: ignore[attr-defined]
        router = getattr(
            included, "original_router", None
        )  # this FastAPI wraps each include_router()
        if router is None:
            continue
        prefix = included.include_context.prefix
        for route in router.routes:
            if not isinstance(route, APIRoute):
                continue
            for perm in perms_of(route.dependant) & reserved:
                for method in route.methods - {"HEAD", "OPTIONS"}:
                    out.append((method, prefix + re.sub(r"\{[^}]+\}", "1", route.path), perm))
    return out


def test_reb_admin_is_refused_on_every_super_admin_reserved_route(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    routes = _reserved_routes(client)
    assert len(routes) >= 30 and {p for _, _, p in routes} == {
        p.value for p in SUPER_ADMIN_RESERVED
    } - {"entries:unlock"} | (
        {"entries:unlock"} & {p for _, _, p in routes}
    )  # every reserved permission that guards a route is covered
    assert {"audit:read", "schedules:read", "admin_delegation:manage", "forecast:promote"} <= {
        p for _, _, p in routes
    }
    ra = headers_for(client, conn, seed, "REB_ADMIN", "ra@example.test")
    for method, path, perm in routes:
        r = client.request(method, path, headers=ra, json={})
        assert r.status_code == 403, (method, path, perm, r.status_code, r.text[:200])


def test_a_mis_seeded_reserved_permission_still_does_not_work_for_reb_admin(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    conn.execute(text("ALTER TABLE role_permissions DISABLE TRIGGER trg_role_permissions_reserved"))
    conn.execute(
        text(
            "INSERT INTO role_permissions (role_id, permission_id) SELECT r.id, p.id FROM roles r, permissions p "
            "WHERE r.name = 'REB_ADMIN' AND p.code IN ('audit:read', 'entries:unlock', 'schedules:read')"
        )
    )
    conn.execute(text("ALTER TABLE role_permissions ENABLE TRIGGER trg_role_permissions_reserved"))
    ra = headers_for(client, conn, seed, "REB_ADMIN", "ra@example.test")
    me = client.get("/api/v1/auth/me", headers=ra).json()
    assert not {"audit:read", "entries:unlock", "schedules:read"} & set(me["permissions"])
    assert client.get("/api/v1/audit-logs", headers=ra).status_code == 403
    assert client.get("/api/v1/operational-schedules", headers=ra).status_code == 403
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    assert (
        client.get("/api/v1/audit-logs", headers=su).status_code == 200
    )  # the super admin is unaffected


# ---------------------------------------------------------------------------------------------------- the seven scopes over HTTP
def test_each_role_sees_the_pbs_its_scope_allows(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    a = seed.pbs(seed.zone("ZA"), "PA")
    b = seed.pbs(seed.zone("ZB"), "PB")
    expected = {
        "SUPER_ADMIN": ({"PA", "PB"}, None),
        "REB_ADMIN": ({"PA", "PB"}, None),
        "REB_OPERATOR": ({"PA", "PB"}, None),
        "REB_REPORT_VIEWER": (set(), None),
        "PBS_ADMIN": ({"PA"}, a),
        "PBS_OPERATOR": ({"PA"}, a),
        "PBS_REPORT_VIEWER": ({"PA"}, a),
    }
    headers: dict[str, dict[str, str]] = {}
    for role, (codes, pbs) in expected.items():
        h = headers[role] = headers_for(
            client, conn, seed, role, f"{role.lower()}@example.test", pbs
        )
        me = client.get("/api/v1/auth/me", headers=h).json()
        assert me["organization_id"] == (breb(conn) if role.startswith("REB_") else None), role
        assert me["scope"] == {
            "SUPER_ADMIN": "ALL",
            "REB_ADMIN": "ALL",
            "REB_OPERATOR": "ALL",
            "REB_REPORT_VIEWER": "GRANTED",
        }.get(role, "PBS"), role
        assert ("SUPER_ADMIN" in me["roles"]) is (role == "SUPER_ADMIN")
        r = client.get("/api/v1/pbs", headers=h)
        assert r.status_code == 200 and {x["code"] for x in r.json()["items"]} == codes, (
            role,
            r.text,
        )
        if pbs is not None:
            assert client.get(f"/api/v1/pbs/{b}", headers=h).status_code == 404, role
    # ALL scope is not super admin status: REB roles are refused Super Admin screens. A REB admin never enters data; a REB
    # operator may (0042), so its empty request passes the permission check and fails validation instead
    for role in ("REB_ADMIN", "REB_OPERATOR"):
        h = headers[role]
        assert client.get("/api/v1/audit-logs", headers=h).status_code == 403
    assert client.post("/api/v1/entries", headers=headers["REB_ADMIN"], json={}).status_code == 403
    assert (
        client.post("/api/v1/entries", headers=headers["REB_OPERATOR"], json={}).status_code == 422
    )
    assert (
        client.get("/api/v1/users", headers=headers["REB_ADMIN"]).status_code == 200
    )  # users:read (approved)
    assert client.get("/api/v1/users", headers=headers["REB_OPERATOR"]).status_code == 403


# ---------------------------------------------------------------------------------------------------- the approved REB matrix
APPROVED = {
    "REB_ADMIN": {
        "users:read",
        "users:manage",
        "master_data:read",
        "master_data:manage",
        "entries:read",
        "entries:approve",
        "entries:correct",
        "entries:lock",
        "reports:read",
        "forecast:read",
        "forecast:zone_read",
        "forecast:grid_read",  # GF-7
        "forecast:train",
        "forecast:target_manage",
        "anomalies:review",
        "report_access:manage",
    },
    "REB_OPERATOR": {
        "master_data:read",
        "entries:read",
        "entries:write",  # R1 amendment 0042 (owner, 2026-12-11)
        "entries:submit",  # R1 amendment 0042 (owner, 2026-12-11)
        "reports:read",
        "forecast:read",
        "forecast:zone_read",
        "forecast:grid_read",  # GF-7
        "anomalies:review",
    },
    "REB_REPORT_VIEWER": {
        "master_data:read",
        "reports:read",
        "forecast:read",
        "forecast:zone_read",
        "forecast:grid_read",  # GF-7
    },
}


def test_each_reb_role_holds_exactly_the_approved_permissions_in_the_database_and_at_login(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    for role, perms in APPROVED.items():
        db = set(
            conn.execute(
                text(
                    "SELECT p.code FROM role_permissions rp JOIN roles r ON r.id = rp.role_id JOIN permissions p "
                    "ON p.id = rp.permission_id WHERE r.name = :r"
                ),
                {"r": role},
            ).scalars()
        )
        assert db == perms, role
        me = client.get(
            "/api/v1/auth/me",
            headers=headers_for(client, conn, seed, role, f"m-{role.lower()}@example.test"),
        ).json()
        assert set(me["permissions"]) == perms, role
    zone_readers = set(
        conn.execute(
            text(
                "SELECT r.name FROM role_permissions rp JOIN roles r ON r.id = rp.role_id JOIN permissions p "
                "ON p.id = rp.permission_id WHERE p.code = 'forecast:zone_read'"
            )
        ).scalars()
    )
    assert zone_readers == {"SUPER_ADMIN", "REB_ADMIN", "REB_OPERATOR", "REB_REPORT_VIEWER"}
    grid_readers = set(
        conn.execute(
            text(
                "SELECT r.name FROM role_permissions rp JOIN roles r ON r.id = rp.role_id JOIN permissions p "
                "ON p.id = rp.permission_id WHERE p.code = 'forecast:grid_read'"
            )
        ).scalars()
    )
    assert grid_readers == {"SUPER_ADMIN", "REB_ADMIN", "REB_OPERATOR", "REB_REPORT_VIEWER"}  # GF-7


def test_reb_admin_manages_master_data_but_cannot_move_a_pbs_out_of_breb(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    ra = headers_for(client, conn, seed, "REB_ADMIN", "ra@example.test")
    z = client.post("/api/v1/zones", headers=ra, json={"code": "ZR", "name": "Zone R"})
    assert z.status_code == 201, z.text
    r = client.post(
        "/api/v1/pbs",
        headers=ra,
        json={"zone_id": z.json()["id"], "code": "PR", "name": "PBS R", "organization_id": 999},
    )
    assert r.status_code == 201, r.text
    assert conn.execute(
        text("SELECT organization_id FROM pbs WHERE id = :p"), {"p": r.json()["id"]}
    ).scalar_one() == breb(conn)
    u = client.patch(
        f"/api/v1/pbs/{r.json()['id']}", headers=ra, json={"organization_id": 999, "name": "PBS R2"}
    )
    assert u.status_code == 200, u.text
    assert conn.execute(
        text("SELECT organization_id FROM pbs WHERE id = :p"), {"p": r.json()["id"]}
    ).scalar_one() == breb(conn)
    ro = headers_for(client, conn, seed, "REB_OPERATOR", "ro@example.test")
    assert (
        client.post("/api/v1/zones", headers=ro, json={"code": "ZO", "name": "Zone O"}).status_code
        == 403
    )


def test_reb_admin_reviews_entries_across_pbs_but_never_enters_or_unlocks(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    from tests.integration.test_entries_api import act, post_entry
    from tests.integration.test_entries_api import world as entry_world

    pa, pb, fa, fb = entry_world(seed)
    op_b = headers_for(client, conn, seed, "PBS_OPERATOR", "opb@example.test", pb)
    ra = headers_for(client, conn, seed, "REB_ADMIN", "ra@example.test")
    ra2 = headers_for(client, conn, seed, "REB_ADMIN", "ra2@example.test")
    ro = headers_for(client, conn, seed, "REB_OPERATOR", "ro@example.test")
    assert (
        post_entry(client, ra, fa, received_from_grid_mw="5").status_code == 403
    )  # no entries:write
    e = post_entry(client, op_b, fb, received_from_grid_mw="10").json()
    s = act(client, op_b, e["id"], "SUBMIT", e["version"]).json()
    assert act(client, op_b, e["id"], "APPROVE", s["version"]).status_code == 403
    assert (
        act(client, ro, e["id"], "APPROVE", s["version"]).status_code == 403
    )  # REB_OPERATOR enters and submits (0042) but never approves
    a = act(client, ra, e["id"], "APPROVE", s["version"])  # any PBS (ALL scope)
    assert a.status_code == 200 and a.json()["status"] == "APPROVED", a.text
    c = act(
        client,
        ra,
        e["id"],
        "CORRECT",
        a.json()["version"],
        reason="meter re-read",
        values={"received_from_grid_mw": "11"},
    )
    assert c.status_code == 200 and c.json()["status"] == "CORRECTED", c.text
    assert (
        act(client, ra, e["id"], "APPROVE", c.json()["version"]).status_code == 403
    )  # D-03 still applies to REB_ADMIN
    a2 = act(client, ra2, e["id"], "APPROVE", c.json()["version"])
    assert a2.status_code == 200, a2.text
    lk = act(client, ra, e["id"], "LOCK", a2.json()["version"])
    assert lk.status_code == 200 and lk.json()["status"] == "LOCKED", lk.text
    assert (
        act(
            client, ra, e["id"], "UNLOCK", lk.json()["version"], reason="period reopened"
        ).status_code
        == 403
    )  # reserved
    assert (
        client.get(f"/api/v1/entries/{e['id']}", headers=ro).status_code == 200
    )  # REB_OPERATOR reads every PBS


def test_reb_operator_enters_and_submits_in_every_pbs_but_never_approves_corrects_or_locks(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    """R1 amendment (owner, 2026-12-11, migration 0042): REB_OPERATOR holds entries:write + entries:submit with ALL scope."""
    from tests.integration.test_entries_api import LATE, act, post_entry
    from tests.integration.test_entries_api import world as entry_world

    pa, pb, fa, fb = entry_world(seed)
    ro = headers_for(client, conn, seed, "REB_OPERATOR", "ro@example.test")
    ro_id = conn.execute(text("SELECT id FROM users WHERE email = 'ro@example.test'")).scalar_one()
    ra = headers_for(client, conn, seed, "REB_ADMIN", "ra@example.test")
    op_a = headers_for(client, conn, seed, "PBS_OPERATOR", "opa@example.test", pa)

    # enters in two different PBS; the PBS comes from the feeder's assignment, never from the client
    ea = post_entry(client, ro, fa, received_from_grid_mw="5")
    eb = post_entry(client, ro, fb, received_from_grid_mw="7")
    assert ea.status_code == 201 and eb.status_code == 201, (ea.text, eb.text)
    assert (ea.json()["pbs_id"], eb.json()["pbs_id"]) == (pa, pb)
    a, b = ea.json(), eb.json()

    # edits its draft (optimistic version check still applies)
    ok = client.patch(
        f"/api/v1/entries/{a['id']}",
        headers=ro,
        json={"version": a["version"], "received_from_grid_mw": "6", "late_reason": LATE},
    )
    assert ok.status_code == 200, ok.text
    stale = client.patch(
        f"/api/v1/entries/{a['id']}",
        headers=ro,
        json={"version": a["version"], "received_from_grid_mw": "8", "late_reason": LATE},
    )
    assert stale.status_code == 409

    # the PBS's own operator sees the same draft, at its current version
    seen = client.get(f"/api/v1/entries/{a['id']}", headers=op_a)
    assert seen.status_code == 200 and seen.json()["version"] == ok.json()["version"]

    # submits; the actors are recorded as the REB operator
    sa = act(client, ro, a["id"], "SUBMIT", ok.json()["version"])
    assert sa.status_code == 200 and sa.json()["status"] == "SUBMITTED", sa.text
    row = conn.execute(
        text("SELECT entered_by, updated_by, submitted_by FROM hourly_power_entries WHERE id = :i"),
        {"i": a["id"]},
    ).one()
    assert tuple(row) == (ro_id, ro_id, ro_id)

    # never approves, corrects or locks (not even its own entry); a REB admin approves it (D-03: a different user)
    assert act(client, ro, a["id"], "APPROVE", sa.json()["version"]).status_code == 403
    ap = act(client, ra, a["id"], "APPROVE", sa.json()["version"])
    assert ap.status_code == 200 and ap.json()["status"] == "APPROVED", ap.text
    assert (
        act(
            client,
            ro,
            a["id"],
            "CORRECT",
            ap.json()["version"],
            reason="meter re-read",
            values={"received_from_grid_mw": "9"},
        ).status_code
        == 403
    )
    assert act(client, ro, a["id"], "LOCK", ap.json()["version"]).status_code == 403
    # an approved entry is no longer a draft: write permission does not reopen it
    assert (
        client.patch(
            f"/api/v1/entries/{a['id']}",
            headers=ro,
            json={
                "version": ap.json()["version"],
                "received_from_grid_mw": "1",
                "late_reason": LATE,
            },
        ).status_code
        == 409
    )
    sb = act(client, ro, b["id"], "SUBMIT", b["version"])
    assert sb.status_code == 200 and sb.json()["status"] == "SUBMITTED", sb.text


def test_reb_admin_manages_grants_for_reb_viewers(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    p = seed.pbs(seed.zone(), "P1")
    ra = headers_for(client, conn, seed, "REB_ADMIN", "ra@example.test")
    viewer = make_user(conn, seed, "v@example.test", "REB_REPORT_VIEWER")
    r = client.post(
        "/api/v1/report-viewer-access",
        headers=ra,
        json={"user_id": viewer, "pbs_id": p, "reason": "regional audit"},
    )
    assert r.status_code == 201, r.text
    assert client.get("/api/v1/report-viewer-access", headers=ra).json()["total"] == 1
    assert (
        client.post(
            f"/api/v1/report-viewer-access/{r.json()['id']}/revoke",
            headers=ra,
            json={"reason": "done now"},
        ).status_code
        == 200
    )
    ro = headers_for(client, conn, seed, "REB_OPERATOR", "ro@example.test")
    assert client.get("/api/v1/report-viewer-access", headers=ro).status_code == 403


def test_a_granted_scope_without_a_pbs_choice_is_422_and_an_ungranted_pbs_404(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    a = seed.pbs(seed.zone("ZA"), "PA")
    b = seed.pbs(seed.zone("ZB"), "PB")
    v = headers_for(client, conn, seed, "REB_REPORT_VIEWER", "v@example.test")
    vid = conn.execute(text("SELECT id FROM users WHERE email = 'v@example.test'")).scalar_one()
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    assert (
        client.post(
            "/api/v1/report-viewer-access",
            headers=su,
            json={"user_id": vid, "pbs_id": a, "reason": "audit"},
        ).status_code
        == 201
    )
    q = "/api/v1/forecasting/data-quality?target_definition_id=1&date_from=2026-03-01&date_to=2026-03-01"
    r = client.get(q, headers=v)  # no PBS chosen: never a default PBS
    assert (
        r.status_code == 422
        and r.json()["error"]["message"] == "Choose a PBS you have been granted"
    ), r.text
    ungranted, nonexistent = (
        client.get(f"{q}&pbs_id={b}", headers=v),
        client.get(f"{q}&pbs_id=987654", headers=v),
    )
    assert ungranted.status_code == 404 == nonexistent.status_code
    assert ungranted.json()["error"]["message"] == nonexistent.json()["error"]["message"]


# ---------------------------------------------------------------------------------------------------- D-05 rename
def test_the_delegation_matrix_names_pbs_report_viewer_and_history_is_kept(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    rows = conn.execute(
        text("SELECT version_no, grants, reason FROM admin_delegation_versions ORDER BY version_no")
    ).all()
    assert rows[0].version_no == 1 and any(
        g.startswith("REPORT_VIEWER:") for g in rows[0].grants
    )  # history untouched
    assert rows[-1].reason.startswith("0039:") and all(
        not g.startswith("REPORT_VIEWER:") for g in rows[-1].grants
    )
    assert sorted(
        g.replace("REPORT_VIEWER:", "PBS_REPORT_VIEWER:") if g.startswith("REPORT_VIEWER:") else g
        for g in rows[0].grants
    ) == sorted(rows[-1].grants)
    nxt = rows[-1].version_no + 1
    assert "renamed" in expect_db_error(
        conn,
        "INSERT INTO admin_delegation_versions (version_no, grants, reason) "
        "VALUES (:n, ARRAY['REPORT_VIEWER:CREATE'], 'old name')",
        {"n": nxt},
    )
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    body = client.get("/api/v1/admin-delegation", headers=su).json()
    for v in body["versions"]:  # history is shown under the current name
        assert {g["role"] for g in v["grants"]} <= {"PBS_OPERATOR", "PBS_REPORT_VIEWER"}
    assert {g["role"] for g in body["current"]["grants"]} == {"PBS_OPERATOR", "PBS_REPORT_VIEWER"}
