"""D-05: configurable delegated user administration against REAL PostgreSQL (needs TEST_DATABASE_URL; skipped otherwise)."""

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed, expect_db_error
from tests.integration.helpers import force_reserved, headers_for, make_user

BASE = 2  # the latest version after 0039 (version 1 = D-05 baseline, version 2 = the PBS_REPORT_VIEWER rename)
URL = "/api/v1/admin-delegation"
ALL = [
    {"role": r, "action": a}
    for r in ("PBS_OPERATOR", "PBS_REPORT_VIEWER")
    for a in ("CREATE", "EDIT", "DEACTIVATE", "RESET_PASSWORD", "UNLOCK")
]


def without(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    return [g for g in ALL if (g["role"], g["action"]) not in pairs]


def setup(client: TestClient, conn: Connection, seed: Seed) -> dict[str, Any]:
    p = seed.pbs(seed.zone())
    return {
        "pbs": p,
        "su": headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test"),
        "pa": headers_for(client, conn, seed, "PBS_ADMIN", "pa@example.test", p),
        "op": make_user(conn, seed, "op@example.test", "PBS_OPERATOR", p),
        "vw": make_user(conn, seed, "vw@example.test", "PBS_REPORT_VIEWER", p),
    }


def change(
    client: TestClient,
    h: dict[str, str],
    grants: list[dict[str, str]],
    reason: str = "board decision",
):  # type: ignore[no-untyped-def]
    return client.post(f"{URL}/versions", headers=h, json={"grants": grants, "reason": reason})


def create(client: TestClient, h: dict[str, str], role: str, pbs: int, email: str):  # type: ignore[no-untyped-def]
    return client.post(
        "/api/v1/users",
        headers=h,
        json={"email": email, "full_name": "New Person", "role": role, "pbs_id": pbs},
    )


def test_the_baseline_is_todays_behaviour_and_a_pbs_admin_can_read_it(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = setup(client, conn, seed)
    o = client.get(URL, headers=w["su"]).json()
    # version 1 = the D-05 baseline; 0039 appended version 2 = the same matrix under the name PBS_REPORT_VIEWER
    assert [x["version_no"] for x in o["versions"]] == [BASE, 1] and o["versions"][0][
        "reason"
    ].startswith("0039:")
    assert o["versions"][1]["grants"] == ALL  # the old version is shown under the current name
    assert (
        o["current"]["version_no"] == BASE
        and o["current"]["grants"] == ALL
        and o["current"]["current"] is True
    )
    assert o["roles"] == ["PBS_OPERATOR", "PBS_REPORT_VIEWER"]
    cur = client.get(f"{URL}/current", headers=w["pa"]).json()
    assert cur["version_no"] == BASE and cur["grants"] == ALL
    assert (
        create(client, w["pa"], "PBS_REPORT_VIEWER", w["pbs"], "new@example.test").status_code
        == 201
    )
    op_h = headers_for(client, conn, seed, "PBS_OPERATOR", "op2@example.test", w["pbs"])
    assert client.get(f"{URL}/current", headers=op_h).status_code == 403


def test_only_a_super_admin_changes_it(client: TestClient, conn: Connection, seed: Seed) -> None:
    w = setup(client, conn, seed)
    rid = seed.one(
        "INSERT INTO roles (name, description) VALUES ('T_DELEG', 'test role') RETURNING id"
    )
    force_reserved(conn, rid, "admin_delegation:manage", "users:manage")
    custom = headers_for(client, conn, seed, "T_DELEG", "custom@example.test", w["pbs"])
    for h in (w["pa"], custom):
        assert client.get(URL, headers=h).status_code == 403
        assert change(client, h, without(("PBS_OPERATOR", "CREATE"))).status_code == 403
    assert client.get(URL).status_code == 401


def test_a_change_applies_immediately_and_is_audited(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = setup(client, conn, seed)
    r = change(
        client,
        w["su"],
        without(("PBS_REPORT_VIEWER", "CREATE"), ("PBS_OPERATOR", "RESET_PASSWORD")),
    )
    assert r.status_code == 201, r.text
    v = r.json()
    assert v["version_no"] == BASE + 1 and v["current"] is True and len(v["grants"]) == 8
    assert (
        client.get(f"{URL}/current", headers=w["pa"]).json()["version_no"] == BASE + 1
    )  # the same token, next request
    r = create(client, w["pa"], "PBS_REPORT_VIEWER", w["pbs"], "v2@example.test")
    assert r.status_code == 403 and "create" in r.json()["error"]["message"]
    assert create(client, w["pa"], "PBS_OPERATOR", w["pbs"], "o2@example.test").status_code == 201
    assert (
        client.post(f"/api/v1/users/{w['op']}/reset-password", headers=w["pa"]).status_code == 403
    )
    assert (
        client.post(f"/api/v1/users/{w['vw']}/reset-password", headers=w["pa"]).status_code == 200
    )
    assert (
        client.post(f"/api/v1/users/{w['op']}/reset-password", headers=w["su"]).status_code == 200
    )  # never limits a super admin
    new = conn.execute(
        text(
            "SELECT new_values FROM audit_logs WHERE action = 'admin_delegation.change' AND entity_id = :i"
        ),
        {"i": str(v["id"])},
    ).scalar_one()
    assert (
        new["removed"] == ["PBS_OPERATOR:RESET_PASSWORD", "PBS_REPORT_VIEWER:CREATE"]
        and new["added"] == []
    )
    assert new["version_no"] == BASE + 1 and new["reason"] == "board decision"
    o = client.get(URL, headers=w["su"]).json()
    assert [x["version_no"] for x in o["versions"]] == [BASE + 1, BASE, 1] and [
        x["current"] for x in o["versions"]
    ] == [True, False, False]


def test_each_action_is_controlled_separately(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = setup(client, conn, seed)
    pa, op, vw = w["pa"], w["op"], w["vw"]
    assert (
        change(
            client,
            w["su"],
            without(
                ("PBS_OPERATOR", "DEACTIVATE"),
                ("PBS_REPORT_VIEWER", "UNLOCK"),
                ("PBS_OPERATOR", "EDIT"),
            ),
        ).status_code
        == 201
    )
    assert (
        client.patch(f"/api/v1/users/{op}", headers=pa, json={"is_active": False}).status_code
        == 403
    )
    assert (
        client.patch(f"/api/v1/users/{op}", headers=pa, json={"full_name": "Renamed"}).status_code
        == 403
    )
    assert (
        client.patch(f"/api/v1/users/{vw}", headers=pa, json={"is_active": False}).status_code
        == 200
    )
    assert (
        client.patch(f"/api/v1/users/{vw}", headers=pa, json={"is_active": True}).status_code == 200
    )
    assert client.post(f"/api/v1/users/{vw}/unlock", headers=pa).status_code == 403
    assert client.post(f"/api/v1/users/{op}/unlock", headers=pa).status_code == 200
    # R2: roles never change; without EDIT the refusal is the authority one, with it the role rule
    assert (
        client.patch(
            f"/api/v1/users/{op}", headers=pa, json={"role": "PBS_REPORT_VIEWER"}
        ).status_code
        == 403
    )  # no EDIT on operator
    r = client.patch(f"/api/v1/users/{vw}", headers=pa, json={"role": "PBS_OPERATOR"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "role_change_not_allowed"


def test_a_rename_sent_with_a_deactivation_still_needs_edit(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = setup(client, conn, seed)
    assert change(client, w["su"], without(("PBS_REPORT_VIEWER", "EDIT"))).status_code == 201
    pa, vw = w["pa"], w["vw"]
    r = client.patch(
        f"/api/v1/users/{vw}", headers=pa, json={"full_name": "Another Name", "is_active": False}
    )
    assert r.status_code == 403
    same = conn.execute(text("SELECT full_name FROM users WHERE id = :u"), {"u": vw}).scalar_one()
    assert (
        client.patch(
            f"/api/v1/users/{vw}", headers=pa, json={"full_name": same, "is_active": False}
        ).status_code
        == 200
    )  # name unchanged


def test_an_empty_matrix_leaves_pbs_admins_only_their_own_name(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = setup(client, conn, seed)
    assert change(client, w["su"], []).status_code == 201
    assert client.get(f"{URL}/current", headers=w["pa"]).json()["grants"] == []
    assert create(client, w["pa"], "PBS_OPERATOR", w["pbs"], "x@example.test").status_code == 403
    assert (
        client.patch(
            f"/api/v1/users/{w['op']}", headers=w["pa"], json={"full_name": "X Y"}
        ).status_code
        == 403
    )
    me = conn.execute(text("SELECT id FROM users WHERE email = 'pa@example.test'")).scalar_one()
    assert (
        client.patch(
            f"/api/v1/users/{me}", headers=w["pa"], json={"full_name": "My New Name"}
        ).status_code
        == 200
    )
    assert (
        client.get("/api/v1/users", headers=w["pa"]).status_code == 200
    )  # seeing is not configurable


def test_bad_changes_are_refused(client: TestClient, conn: Connection, seed: Seed) -> None:
    w = setup(client, conn, seed)
    r = change(client, w["su"], ALL)
    assert r.status_code == 409 and r.json()["error"]["code"] == "nothing_to_change"
    r = change(
        client,
        w["su"],
        without(("PBS_OPERATOR", "CREATE")) + [{"role": "PBS_OPERATOR", "action": "EDIT"}],
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "grants_duplicate"
    for bad in (
        [{"role": "PBS_ADMIN", "action": "CREATE"}],
        [{"role": "SUPER_ADMIN", "action": "EDIT"}],
        [{"role": "PBS_OPERATOR", "action": "DELETE"}],
    ):
        assert change(client, w["su"], bad).status_code == 422, bad
    assert change(client, w["su"], [], reason="  ").status_code == 422


def test_the_database_keeps_an_immutable_chronological_history(conn: Connection) -> None:
    ins = "INSERT INTO admin_delegation_versions (version_no, grants, effective_from, reason) VALUES (:n, CAST(:g AS text[]), :e, 'db test')"
    assert "immutable" in expect_db_error(
        conn, "UPDATE admin_delegation_versions SET reason = 'changed'"
    )
    assert "cannot be deleted" in expect_db_error(conn, "DELETE FROM admin_delegation_versions")
    for bad in (
        ["PBS_ADMIN:CREATE"],
        ["SUPER_ADMIN:EDIT"],
        ["PBS_OPERATOR:DELETE"],
        ["PBS_OPERATOR:CREATE", None],
    ):
        assert "ck_admin_delegation_grants" in expect_db_error(
            conn, ins, {"n": BASE + 1, "g": bad, "e": "2000-01-02"}
        ), bad
    assert "unique" in expect_db_error(
        conn,
        ins,
        {"n": BASE + 1, "g": ["PBS_OPERATOR:CREATE", "PBS_OPERATOR:CREATE"], "e": "2000-01-02"},
    )
    assert "follow the latest" in expect_db_error(
        conn, ins, {"n": BASE + 4, "g": [], "e": "2000-01-02"}
    )
    conn.execute(
        text(ins), {"n": BASE + 1, "g": ["PBS_REPORT_VIEWER:EDIT"], "e": "1999-01-01"}
    )  # a backdated time is ignored
    stamped = conn.execute(
        text(
            "SELECT effective_from > now() - interval '1 minute' FROM admin_delegation_versions "
            "WHERE version_no = :n"
        ),
        {"n": BASE + 1},
    ).scalar_one()
    assert stamped is True
