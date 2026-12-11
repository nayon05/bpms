"""D-04 as amended by R1 (0039): PBS grants for REB report viewers against REAL PostgreSQL (needs TEST_DATABASE_URL).

World: three zones / PBS / grids / feeders (A, B, C), one APPROVED entry each (10, 20, 40 MW). The viewer is a REB_REPORT_VIEWER
of BREB: it has NO home PBS and reads exactly the PBS granted to it now. Ungranted PBS are indistinguishable from PBS that do not
exist (404), and nothing about them appears in lists, totals or exports."""

from datetime import date, timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed, expect_db_error
from tests.integration.helpers import headers_for, make_user
from tests.integration.test_report_export_api import sheet_rows

URL = "/api/v1/report-viewer-access"
DAY = "date_from=2026-03-01&date_to=2026-03-01"
MW = {"A": 10, "B": 20, "C": 40}


def world(conn: Connection, seed: Seed) -> dict[str, int]:
    w: dict[str, int] = {}
    author = seed.user("author@example.test")
    for k, mw in MW.items():
        w[k] = seed.pbs(seed.zone("Z" + k), "P" + k)
        w["g" + k] = seed.grid("G" + k)
        f = seed.feeder(w["g" + k], "F" + k)
        a = seed.assignment(f, w[k], "2020-01-01")
        conn.execute(
            text(
                "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, entered_by, "
                "received_from_grid_mw, status) VALUES (:a, :f, :p, '2026-03-01', 5, :u, :v, 'APPROVED')"
            ),
            {"a": a, "f": f, "p": w[k], "u": author, "v": mw},
        )
        conn.execute(
            text(
                "INSERT INTO anomaly_detections (pbs_id, feeder_id, measure, rule, ts_start, ts_end, observed, expected, "
                "score, detector_version, parameters) VALUES (:p, :f, 'received_from_grid_mw', 'SPIKE', now(), now(), "
                "400, 50, 33.3, 'robust-mad-1', CAST('{}' AS jsonb))"
            ),
            {"p": w[k], "f": f},
        )
    return w


def viewer(
    client: TestClient, conn: Connection, seed: Seed, email: str = "v@example.test"
) -> tuple[int, dict[str, str]]:
    h = headers_for(client, conn, seed, "REB_REPORT_VIEWER", email)
    uid = conn.execute(text("SELECT id FROM users WHERE email = :e"), {"e": email}).scalar_one()
    return uid, h


def su(client: TestClient, conn: Connection, seed: Seed) -> dict[str, str]:
    return headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")


def grant(client: TestClient, h: dict[str, str], user_id: int, pbs_id: int, **kw: Any):  # type: ignore[no-untyped-def]
    return client.post(
        URL,
        headers=h,
        json={"user_id": user_id, "pbs_id": pbs_id, "reason": "regional audit", **kw},
    )


def codes(body: dict[str, Any], key: str = "entity_code") -> set[str]:
    return {row[key] for row in body["items"]}


def get(client: TestClient, h: dict[str, str], url: str) -> dict[str, Any]:
    r = client.get(url, headers=h)
    assert r.status_code == 200, (url, r.text)
    return r.json()


def hidden_ids_absent(body: Any, ids: set[int], codes_: set[str]) -> None:
    """No ungranted PBS id, code or name in any field of a response (lists, totals, nested rows)."""

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            for k, v in x.items():
                if k in ("pbs_id", "entity_id") and isinstance(v, int):
                    assert v not in ids, (k, v)
                if (k.endswith("code") or k.endswith("name")) and isinstance(v, str):
                    assert v not in codes_, (k, v)
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(body)


# ---- a grant is the ONLY access: lists, reports, totals, exports -------------------------------------------------------
def test_a_reb_viewer_reads_only_granted_pbs_and_a_revocation_applies_on_the_next_request(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(conn, seed)
    vid, v = viewer(client, conn, seed)
    s = su(client, conn, seed)
    me = get(client, v, "/api/v1/auth/me")
    assert (me["scope"], me["scope_pbs_id"], me["pbs_id"], me["extra_pbs_ids"]) == (
        "GRANTED",
        None,
        None,
        [],
    )
    assert me["organization_id"] is not None
    # before any grant: nothing at all, and no PBS is assumed for per-PBS views
    assert get(client, v, f"/api/v1/reports/pbs?{DAY}&grain=HOURLY")["items"] == []
    assert (
        get(client, v, "/api/v1/pbs")["items"] == []
        and get(client, v, "/api/v1/zones")["items"] == []
    )
    for k in ("A", "B", "C"):
        assert client.get(f"/api/v1/pbs/{w[k]}", headers=v).status_code == 404
    assert (
        client.get(f"/api/v1/reports/pbs?{DAY}&grain=HOURLY&pbs_id={w['B']}", headers=v).status_code
        == 404
    )

    r = grant(client, s, vid, w["B"])
    assert r.status_code == 201, r.text
    g = r.json()
    assert (g["state"], g["user_email"], g["pbs_code"], g["valid_to"]) == (
        "ACTIVE",
        "v@example.test",
        "PB",
        None,
    )

    # the SAME token sees B immediately (the principal is rebuilt from the database on every request) -- and ONLY B
    assert get(client, v, "/api/v1/auth/me")["extra_pbs_ids"] == [w["B"]]
    hidden, hidden_codes = {w["A"], w["C"]}, {"PA", "PC", "ZA", "ZC", "GA", "GC", "FA", "FC"}
    checks = {
        "/api/v1/pbs": ("code", {"PB"}),
        "/api/v1/zones": ("code", {"ZB"}),
        "/api/v1/grids": ("code", {"GB"}),
        "/api/v1/feeders": ("code", {"FB"}),
        f"/api/v1/reports/pbs?{DAY}&grain=HOURLY": ("entity_code", {"PB"}),
        f"/api/v1/reports/pbs?{DAY}&grain=DAILY&pbs_id={w['B']}": ("entity_code", {"PB"}),
        f"/api/v1/reports/zones?{DAY}&grain=HOURLY": ("entity_code", {"ZB"}),
        f"/api/v1/reports/grids?{DAY}&grain=HOURLY": ("entity_code", {"GB"}),
        f"/api/v1/reports/completeness?{DAY}&group_by=pbs": ("entity_code", {"PB"}),
        f"/api/v1/reports/data-quality?{DAY}": ("entity_code", {"PB"}),
    }
    for url, (key, expected) in checks.items():
        body = get(client, v, url)
        assert codes(body, key) == expected, url
        hidden_ids_absent(body, hidden, hidden_codes)
    for url in (
        "/api/v1/network-assignments",
        "/api/v1/anomalies",
        f"/api/v1/reports/missing-data?{DAY}",
    ):
        body = get(client, v, url)
        assert {x["pbs_id"] for x in body["items"]} <= {w["B"]}, url
        hidden_ids_absent(body, hidden, hidden_codes)
    x = client.get(f"/api/v1/reports/export?entity=pbs&grain=HOURLY&{DAY}&format=xlsx", headers=v)
    assert x.status_code == 200 and {row["Code"] for row in sheet_rows(x.content)} == {"PB"}
    for k in ("A", "C"):  # ungranted: exactly like a PBS that does not exist
        for url in (
            f"/api/v1/reports/pbs?{DAY}&grain=HOURLY&pbs_id={w[k]}",
            f"/api/v1/pbs/{w[k]}",
            f"/api/v1/reports/completeness?{DAY}&group_by=pbs&pbs_id={w[k]}",
            f"/api/v1/anomalies?pbs_id={w[k]}",
            f"/api/v1/reports/data-quality?{DAY}&pbs_id={w[k]}",
        ):
            r = client.get(url, headers=v)
            missing = client.get(url.replace(str(w[k]), "987654"), headers=v)
            assert r.status_code == 404 == missing.status_code, url
            assert r.json()["error"]["code"] == missing.json()["error"]["code"], url
    assert (
        client.get("/api/v1/entries", headers=v).status_code == 403
    )  # entries:read is not a REB viewer cell (undecided)

    r = client.post(f"{URL}/{g['id']}/revoke", headers=s, json={"reason": "audit finished"})
    assert (
        r.status_code == 200
        and r.json()["state"] == "REVOKED"
        and r.json()["revoke_reason"] == "audit finished"
    )
    assert get(client, v, "/api/v1/auth/me")["extra_pbs_ids"] == []  # same token, next request
    assert get(client, v, f"/api/v1/reports/zones?{DAY}&grain=HOURLY")["items"] == []
    assert client.get(f"/api/v1/pbs/{w['B']}", headers=v).status_code == 404
    actions = [
        a
        for (a,) in conn.execute(
            text(
                "SELECT action FROM audit_logs WHERE entity_type = 'report_viewer_pbs_grant' "
                "AND entity_id = :i ORDER BY id"
            ),
            {"i": str(g["id"])},
        )
    ]
    assert actions == ["report_access.grant", "report_access.revoke"]
    r = client.post(f"{URL}/{g['id']}/revoke", headers=s, json={"reason": "again please"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_revoked"


def test_tampered_ids_and_filters_never_widen_a_grant(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(conn, seed)
    vid, v = viewer(client, conn, seed)
    assert grant(client, su(client, conn, seed), vid, w["B"]).status_code == 201
    zone_a = conn.execute(text("SELECT zone_id FROM pbs WHERE id = :p"), {"p": w["A"]}).scalar_one()
    for url in (
        f"/api/v1/zones/{zone_a}",
        f"/api/v1/grids/{w['gA']}",
        f"/api/v1/pbs?zone_id={zone_a}",
        f"/api/v1/reports/zones?{DAY}&grain=HOURLY&zone_id={zone_a}",
        f"/api/v1/reports/grids?{DAY}&grain=HOURLY&grid_id={w['gC']}",
        f"/api/v1/reports/export?entity=zone&grain=HOURLY&{DAY}&format=xlsx&entity_id={zone_a}",
        f"/api/v1/network-assignments?pbs_id={w['C']}",
        f"/api/v1/feeders?grid_id={w['gA']}",
    ):
        r = client.get(url, headers=v)
        assert r.status_code == 404 or (r.status_code == 200 and r.json()["items"] == []), (
            url,
            r.status_code,
            r.text,
        )


def test_writes_and_raw_entries_never_reach_a_granted_pbs(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(conn, seed)
    vid, v = viewer(client, conn, seed)
    assert grant(client, su(client, conn, seed), vid, w["B"]).status_code == 201
    entry = conn.execute(
        text("SELECT id FROM hourly_power_entries WHERE pbs_id = :p"), {"p": w["B"]}
    ).scalar_one()
    assert client.get(f"/api/v1/entries/{entry}", headers=v).status_code == 403
    assert (
        client.patch(
            f"/api/v1/entries/{entry}", headers=v, json={"received_from_grid_mw": "1"}
        ).status_code
        == 403
    )


# ---- end date, re-grant -------------------------------------------------------------------------------------------------
def test_a_grant_stops_after_its_end_date_and_can_be_granted_again(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(conn, seed)
    vid, v = viewer(client, conn, seed)
    s = su(client, conn, seed)
    today = conn.execute(
        text("SELECT (clock_timestamp() AT TIME ZONE 'Asia/Dhaka')::date")
    ).scalar_one()
    assert (
        grant(client, s, vid, w["B"], valid_to=today.isoformat()).json()["state"] == "ACTIVE"
    )  # the end date is inclusive
    assert get(client, v, "/api/v1/auth/me")["extra_pbs_ids"] == [w["B"]]
    r = grant(client, s, vid, w["B"], valid_to=(today + timedelta(days=5)).isoformat())
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_granted"
    # an ended grant (written past the guard, as if days had gone by) no longer applies and is listed as ENDED
    conn.execute(text("ALTER TABLE report_viewer_pbs_grants DISABLE TRIGGER trg_rvg_guard"))
    conn.execute(
        text(
            "INSERT INTO report_viewer_pbs_grants (user_id, pbs_id, valid_to, reason) VALUES (:u, :p, :d, 'old audit')"
        ),
        {"u": vid, "p": w["C"], "d": today - timedelta(days=3)},
    )
    conn.execute(text("ALTER TABLE report_viewer_pbs_grants ENABLE TRIGGER trg_rvg_guard"))
    assert get(client, v, "/api/v1/auth/me")["extra_pbs_ids"] == [w["B"]]
    assert client.get(f"/api/v1/pbs/{w['C']}", headers=v).status_code == 404  # ended = no access
    assert {x["pbs_code"] for x in get(client, s, f"{URL}?user_id={vid}")["items"]} == {
        "PB"
    }  # active only by default
    states = {
        x["pbs_code"]: x["state"]
        for x in get(client, s, f"{URL}?user_id={vid}&include_ended=true")["items"]
    }
    assert states == {"PB": "ACTIVE", "PC": "ENDED"}
    r = grant(client, s, vid, w["C"])  # re-grant closes the ended one
    assert r.status_code == 201
    assert get(client, v, "/api/v1/auth/me")["extra_pbs_ids"] == sorted([w["B"], w["C"]])
    old = conn.execute(
        text("SELECT revoke_reason FROM report_viewer_pbs_grants WHERE pbs_id = :p AND id <> :i"),
        {"p": w["C"], "i": r.json()["id"]},
    ).scalar_one()
    assert old == "superseded by a new grant"


# ---- who may receive, who may grant -------------------------------------------------------------------------------------
def test_only_an_active_reb_report_viewer_of_breb_may_receive_a_pbs(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(conn, seed)
    s = su(client, conn, seed)
    vid, _ = viewer(client, conn, seed)
    op = make_user(conn, seed, "op@example.test", "PBS_OPERATOR", w["A"])
    pbs_viewer = make_user(conn, seed, "pv@example.test", "PBS_REPORT_VIEWER", w["A"])
    reb_admin = make_user(conn, seed, "ra@example.test", "REB_ADMIN")
    gone = make_user(conn, seed, "gone@example.test", "REB_REPORT_VIEWER", active=False)
    # inconsistent accounts (the database refuses them at COMMIT; inside this transaction they exist long enough to be refused)
    with_pbs = make_user(conn, seed, "withpbs@example.test", "REB_REPORT_VIEWER", w["A"])
    no_org = make_user(conn, seed, "noorg@example.test", "REB_REPORT_VIEWER")
    conn.execute(text("UPDATE users SET organization_id = NULL WHERE id = :u"), {"u": no_org})
    today = conn.execute(
        text("SELECT (clock_timestamp() AT TIME ZONE 'Asia/Dhaka')::date")
    ).scalar_one()
    for uid, pbs, extra, code in (
        (op, w["B"], {}, "not_reb_report_viewer"),
        (pbs_viewer, w["B"], {}, "not_reb_report_viewer"),
        (reb_admin, w["B"], {}, "not_reb_report_viewer"),
        (gone, w["B"], {}, "user_inactive"),
        (with_pbs, w["B"], {}, "not_breb_account"),
        (no_org, w["B"], {}, "not_breb_account"),
        (vid, w["B"], {"valid_to": (today - timedelta(days=1)).isoformat()}, "valid_to_in_past"),
    ):
        r = grant(client, s, uid, pbs, **extra)
        assert r.status_code == 422 and r.json()["error"]["code"] == code, (code, r.text)
    assert grant(client, s, 999999, w["B"]).status_code == 404
    assert grant(client, s, vid, 999999).status_code == 404
    assert (
        grant(client, s, vid, w["A"]).status_code == 201
    )  # any PBS may be granted; there is no home PBS
    assert grant(client, s, vid, w["B"]).status_code == 201
    r = grant(client, s, vid, w["B"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_granted"


def test_only_a_super_admin_or_a_reb_admin_manages_grants(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(conn, seed)
    vid, v = viewer(client, conn, seed)
    pa = headers_for(client, conn, seed, "PBS_ADMIN", "pa@example.test", w["A"])
    ro = headers_for(client, conn, seed, "REB_OPERATOR", "ro@example.test")
    ra = headers_for(client, conn, seed, "REB_ADMIN", "ra@example.test")
    # report_access:manage is not reserved (owner approval of R1: REB_ADMIN holds it), so a custom role CAN be given it; the
    # service still refuses every role but SUPER_ADMIN and REB_ADMIN, so the permission alone never widens anyone's scope
    rid = seed.one(
        "INSERT INTO roles (name, description) VALUES ('T_ACCESS', 'test role') RETURNING id"
    )
    conn.execute(
        text(
            "INSERT INTO role_permissions (role_id, permission_id) SELECT :r, id FROM permissions "
            "WHERE code = 'report_access:manage'"
        ),
        {"r": rid},
    )
    custom = headers_for(client, conn, seed, "T_ACCESS", "custom@example.test", w["A"])
    assert "report_access:manage" in get(client, custom, "/api/v1/auth/me")["permissions"]
    for h in (v, pa, ro, custom):
        assert client.get(URL, headers=h).status_code == 403
        assert grant(client, h, vid, w["B"]).status_code == 403
    r = grant(client, ra, vid, w["B"])  # REB_ADMIN grants ...
    assert r.status_code == 201, r.text
    assert (
        conn.execute(
            text("SELECT granted_by FROM report_viewer_pbs_grants WHERE id = :i"),
            {"i": r.json()["id"]},
        ).scalar_one()
        == conn.execute(text("SELECT id FROM users WHERE email = 'ra@example.test'")).scalar_one()
    )
    gid = grant(client, su(client, conn, seed), vid, w["C"]).json()["id"]
    for h in (v, pa, ro, custom):
        assert (
            client.post(f"{URL}/{gid}/revoke", headers=h, json={"reason": "not mine"}).status_code
            == 403
        )
    assert (
        client.post(f"{URL}/{gid}/revoke", headers=ra, json={"reason": "audit over"}).status_code
        == 200
    )  # ... and revokes
    assert client.get(URL).status_code == 401


# ---- automatic revocation and the fail-closed rule -------------------------------------------------------------------
def test_a_role_organization_pbs_or_active_change_revokes_every_grant(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(conn, seed)
    s = su(client, conn, seed)

    def fresh(email: str) -> tuple[int, dict[str, str]]:
        uid, h = viewer(client, conn, seed, email)
        assert (
            grant(client, s, uid, w["B"]).status_code == 201
            and grant(client, s, uid, w["C"]).status_code == 201
        )
        assert get(client, h, "/api/v1/auth/me")["extra_pbs_ids"] == sorted([w["B"], w["C"]])
        return uid, h

    # R1: the user API does not administer REB accounts yet (R2), so the changes are made in SQL; the triggers act the same way
    role_op = (
        "DELETE FROM user_roles WHERE user_id = :u; "
        "INSERT INTO user_roles (user_id, role_id) SELECT :u, id FROM roles WHERE name = 'REB_OPERATOR'"
    )
    cases = {
        "role@example.test": (role_op, "automatic: role changed"),
        "org@example.test": (
            "UPDATE users SET organization_id = NULL WHERE id = :u",
            "automatic: organization or PBS changed",
        ),
        "pbs@example.test": (
            f"UPDATE users SET pbs_id = {w['A']} WHERE id = :u",  # noqa: S608 - test-owned constant SQL fragments, no outside input
            "automatic: organization or PBS changed",
        ),
        "off@example.test": (
            "UPDATE users SET is_active = false WHERE id = :u",
            "automatic: account deactivated",
        ),
    }
    for email, (sql, reason) in cases.items():
        uid, h = fresh(email)
        for stmt in sql.split("; "):
            conn.execute(text(stmt), {"u": uid})
        rows = conn.execute(
            text(
                "SELECT revoked_at IS NOT NULL, revoked_by, revoke_reason FROM report_viewer_pbs_grants "
                "WHERE user_id = :u"
            ),
            {"u": uid},
        ).all()
        assert rows and all(row == (True, None, reason) for row in rows), (email, rows)
        me = client.get(
            "/api/v1/auth/me", headers=h
        )  # the same token, next request: no grant survives
        assert me.status_code == 401 or me.json()["extra_pbs_ids"] == [], (email, me.text)
    # nothing comes back when the account becomes a REB report viewer again
    uid = conn.execute(text("SELECT id FROM users WHERE email = 'role@example.test'")).scalar_one()
    conn.execute(text("DELETE FROM user_roles WHERE user_id = :u"), {"u": uid})
    conn.execute(
        text(
            "INSERT INTO user_roles (user_id, role_id) SELECT :u, id FROM roles WHERE name = 'REB_REPORT_VIEWER'"
        ),
        {"u": uid},
    )
    assert (
        conn.execute(
            text(
                "SELECT count(*) FROM report_viewer_pbs_grants WHERE user_id = :u AND revoked_at IS NULL"
            ),
            {"u": uid},
        ).scalar_one()
        == 0
    )


def test_a_report_viewers_role_cannot_be_changed_through_the_api_and_its_grants_survive_the_attempt(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(conn, seed)
    s = su(client, conn, seed)
    vid, v = viewer(client, conn, seed)
    assert grant(client, s, vid, w["B"]).status_code == 201
    pv = make_user(conn, seed, "pv@example.test", "PBS_REPORT_VIEWER", w["A"])
    for uid, body in (
        (vid, {"role": "PBS_REPORT_VIEWER", "pbs_id": w["A"]}),
        (vid, {"role": "REB_OPERATOR"}),
        (pv, {"role": "REB_REPORT_VIEWER", "pbs_id": None}),
        (pv, {"role": "PBS_OPERATOR"}),
    ):
        r = client.patch(f"/api/v1/users/{uid}", headers=s, json=body)
        assert r.status_code == 422 and r.json()["error"]["code"] == "role_change_not_allowed", (
            body,
            r.text,
        )
    roles = dict(
        conn.execute(
            text(
                "SELECT u.email, r.name FROM users u JOIN user_roles ur ON ur.user_id = u.id "
                "JOIN roles r ON r.id = ur.role_id WHERE u.id IN (:a, :b)"
            ),
            {"a": vid, "b": pv},
        ).all()
    )
    assert roles == {"v@example.test": "REB_REPORT_VIEWER", "pv@example.test": "PBS_REPORT_VIEWER"}
    assert get(client, v, "/api/v1/auth/me")["extra_pbs_ids"] == [
        w["B"]
    ]  # nothing was revoked by a refused request


def test_a_viewer_role_given_a_non_read_permission_loses_every_grant(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(conn, seed)
    vid, v = viewer(client, conn, seed)
    s = su(client, conn, seed)
    assert grant(client, s, vid, w["B"]).status_code == 201
    # 1) even if the trigger did not run, the application ignores the grant (fail-closed read rule: no data scope at all)
    conn.execute(
        text("ALTER TABLE role_permissions DISABLE TRIGGER trg_rvg_revoke_on_role_widened")
    )
    conn.execute(
        text(
            "INSERT INTO role_permissions (role_id, permission_id) SELECT r.id, p.id FROM roles r, permissions p "
            "WHERE r.name = 'REB_REPORT_VIEWER' AND p.code = 'users:read'"
        )
    )
    me = get(client, v, "/api/v1/auth/me")
    assert (me["scope"], me["extra_pbs_ids"]) == ("NONE", [])
    assert client.get(f"/api/v1/pbs/{w['B']}", headers=v).status_code == 403
    r = grant(client, s, vid, w["C"])
    assert r.status_code == 422 and r.json()["error"]["code"] == "viewer_role_not_read_only"
    conn.execute(
        text(
            "DELETE FROM role_permissions WHERE permission_id = (SELECT id FROM permissions WHERE code = 'users:read') "
            "AND role_id = (SELECT id FROM roles WHERE name = 'REB_REPORT_VIEWER')"
        )
    )
    conn.execute(text("ALTER TABLE role_permissions ENABLE TRIGGER trg_rvg_revoke_on_role_widened"))
    assert get(client, v, "/api/v1/auth/me")["extra_pbs_ids"] == [w["B"]]
    # 2) with the trigger, widening the role revokes every REB viewer's grants for good
    conn.execute(
        text(
            "INSERT INTO role_permissions (role_id, permission_id) SELECT r.id, p.id FROM roles r, permissions p "
            "WHERE r.name = 'REB_REPORT_VIEWER' AND p.code = 'entries:write'"
        )
    )
    assert (
        conn.execute(
            text("SELECT revoke_reason FROM report_viewer_pbs_grants WHERE user_id = :u"),
            {"u": vid},
        ).scalar_one()
        == "automatic: REB_REPORT_VIEWER role given a non-read permission"
    )


# ---- database guards ----------------------------------------------------------------------------------------------------
def test_the_database_keeps_the_history_and_refuses_bad_grants(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = world(conn, seed)
    vid, _ = viewer(client, conn, seed)
    op = make_user(conn, seed, "op@example.test", "PBS_OPERATOR", w["A"])
    pv = make_user(conn, seed, "pv@example.test", "PBS_REPORT_VIEWER", w["A"])
    ins = "INSERT INTO report_viewer_pbs_grants (user_id, pbs_id, valid_to, reason) VALUES (:u, :p, :d, 'db test')"
    assert "REB_REPORT_VIEWER" in expect_db_error(conn, ins, {"u": op, "p": w["B"], "d": None})
    assert "REB_REPORT_VIEWER" in expect_db_error(conn, ins, {"u": pv, "p": w["B"], "d": None})
    assert "past" in expect_db_error(conn, ins, {"u": vid, "p": w["B"], "d": date(2000, 1, 1)})
    gid = conn.execute(text(ins + " RETURNING id"), {"u": vid, "p": w["B"], "d": None}).scalar_one()
    assert "uq_rvg_active" in expect_db_error(conn, ins, {"u": vid, "p": w["B"], "d": None})
    assert "cannot be deleted" in expect_db_error(
        conn, "DELETE FROM report_viewer_pbs_grants WHERE id = :i", {"i": gid}
    )
    assert "immutable" in expect_db_error(
        conn,
        "UPDATE report_viewer_pbs_grants SET pbs_id = :p WHERE id = :i",
        {"p": w["C"], "i": gid},
    )
    assert "immutable" in expect_db_error(
        conn, "UPDATE report_viewer_pbs_grants SET reason = 'changed' WHERE id = :i", {"i": gid}
    )
    # a revocation cannot carry any other change with it
    rev = "UPDATE report_viewer_pbs_grants SET revoked_at = now(), revoke_reason = 'done', {} WHERE id = :i"
    for change, params in (
        ("pbs_id = :p", {"p": w["C"]}),
        ("user_id = :p", {"p": vid + 1000}),
        ("reason = 'other one'", {}),
        ("valid_to = DATE '2099-01-01'", {}),
        ("granted_by = :p", {"p": vid}),
        ("granted_at = now() - interval '1 day'", {}),
    ):
        assert "immutable" in expect_db_error(conn, rev.format(change), {"i": gid, **params}), (
            change
        )
    assert "ck_rvg_revocation" in expect_db_error(
        conn, "UPDATE report_viewer_pbs_grants SET revoked_at = now() WHERE id = :i", {"i": gid}
    )
    conn.execute(
        text(
            "UPDATE report_viewer_pbs_grants SET revoked_at = now(), revoke_reason = 'done' WHERE id = :i"
        ),
        {"i": gid},
    )
    assert "immutable" in expect_db_error(
        conn,
        "UPDATE report_viewer_pbs_grants SET revoke_reason = 'other' WHERE id = :i",
        {"i": gid},
    )
    assert "already revoked" in expect_db_error(
        conn,
        "INSERT INTO report_viewer_pbs_grants (user_id, pbs_id, reason, revoked_at, revoke_reason) "
        "VALUES (:u, :p, 'x y z', now(), 'pre')",
        {"u": vid, "p": w["C"]},
    )
