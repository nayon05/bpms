"""D-04: extra PBS for report viewers against REAL PostgreSQL (needs TEST_DATABASE_URL; skipped otherwise).

World: three zones / PBS / grids / feeders (A, B, C), one APPROVED entry each (10, 20, 40 MW). The viewer's home PBS is A."""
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
        conn.execute(text("INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, entered_by, "
                          "received_from_grid_mw, status) VALUES (:a, :f, :p, '2026-03-01', 5, :u, :v, 'APPROVED')"),
                     {"a": a, "f": f, "p": w[k], "u": author, "v": mw})
        conn.execute(text("INSERT INTO anomaly_detections (pbs_id, feeder_id, measure, rule, ts_start, ts_end, observed, expected, "
                          "score, detector_version, parameters) VALUES (:p, :f, 'received_from_grid_mw', 'SPIKE', now(), now(), "
                          "400, 50, 33.3, 'robust-mad-1', CAST('{}' AS jsonb))"), {"p": w[k], "f": f})
    return w


def viewer(client: TestClient, conn: Connection, seed: Seed, home: int, email: str = "v@example.test") -> tuple[int, dict[str, str]]:
    h = headers_for(client, conn, seed, "REPORT_VIEWER", email, home)
    uid = conn.execute(text("SELECT id FROM users WHERE email = :e"), {"e": email}).scalar_one()
    return uid, h


def su(client: TestClient, conn: Connection, seed: Seed) -> dict[str, str]:
    return headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")


def grant(client: TestClient, h: dict[str, str], user_id: int, pbs_id: int, **kw: Any):  # type: ignore[no-untyped-def]
    return client.post(URL, headers=h, json={"user_id": user_id, "pbs_id": pbs_id, "reason": "regional audit", **kw})


def codes(body: dict[str, Any], key: str = "entity_code") -> set[str]:
    return {row[key] for row in body["items"]}


def get(client: TestClient, h: dict[str, str], url: str) -> dict[str, Any]:
    r = client.get(url, headers=h)
    assert r.status_code == 200, (url, r.text)
    return r.json()


# ---- the extra PBS are read everywhere: lists, reports, totals, exports -----------------------------------------------
def test_a_granted_pbs_is_readable_everywhere_and_a_revocation_applies_on_the_next_request(
        client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(conn, seed)
    vid, v = viewer(client, conn, seed, w["A"])
    s = su(client, conn, seed)
    assert get(client, v, "/api/v1/auth/me")["extra_pbs_ids"] == []
    assert codes(get(client, v, f"/api/v1/reports/pbs?{DAY}&grain=HOURLY")) == {"PA"}            # before: own PBS only
    assert client.get(f"/api/v1/reports/pbs?{DAY}&grain=HOURLY&pbs_id={w['B']}", headers=v).status_code == 404

    r = grant(client, s, vid, w["B"])
    assert r.status_code == 201, r.text
    g = r.json()
    assert (g["state"], g["user_email"], g["pbs_code"], g["valid_to"]) == ("ACTIVE", "v@example.test", "PB", None)

    # the SAME token sees B immediately (the principal is rebuilt from the database on every request)
    assert get(client, v, "/api/v1/auth/me")["extra_pbs_ids"] == [w["B"]]
    assert codes(get(client, v, "/api/v1/pbs"), "code") == {"PA", "PB"}
    assert codes(get(client, v, "/api/v1/zones"), "code") == {"ZA", "ZB"}                      # master-data lists follow too
    assert codes(get(client, v, "/api/v1/grids"), "code") == {"GA", "GB"}
    assert codes(get(client, v, "/api/v1/feeders"), "code") == {"FA", "FB"}
    assert {x["pbs_id"] for x in get(client, v, "/api/v1/network-assignments")["items"]} == {w["A"], w["B"]}
    assert {x["pbs_id"] for x in get(client, v, "/api/v1/anomalies")["items"]} == {w["A"], w["B"]}
    assert codes(get(client, v, f"/api/v1/reports/pbs?{DAY}&grain=HOURLY")) == {"PA", "PB"}
    assert codes(get(client, v, f"/api/v1/reports/pbs?{DAY}&grain=DAILY&pbs_id={w['B']}")) == {"PB"}
    assert codes(get(client, v, f"/api/v1/reports/zones?{DAY}&grain=HOURLY")) == {"ZA", "ZB"}
    assert codes(get(client, v, f"/api/v1/reports/grids?{DAY}&grain=HOURLY")) == {"GA", "GB"}
    assert codes(get(client, v, f"/api/v1/reports/completeness?{DAY}&group_by=pbs")) == {"PA", "PB"}
    assert codes(get(client, v, f"/api/v1/reports/data-quality?{DAY}")) == {"PA", "PB"}
    assert {x["pbs_code"] for x in get(client, v, f"/api/v1/reports/missing-data?{DAY}")["items"]} <= {"PA", "PB"}
    assert {x["pbs_id"] for x in get(client, v, "/api/v1/entries")["items"]} == {w["A"], w["B"]}
    assert {x["pbs_id"] for x in get(client, v, f"/api/v1/entries?pbs_id={w['B']}")["items"]} == {w["B"]}
    x = client.get(f"/api/v1/reports/export?entity=pbs&grain=HOURLY&{DAY}&format=xlsx", headers=v)
    assert x.status_code == 200 and {row["Code"] for row in sheet_rows(x.content)} == {"PA", "PB"}
    for url in (f"/api/v1/reports/pbs?{DAY}&grain=HOURLY&pbs_id={w['C']}", f"/api/v1/entries?pbs_id={w['C']}",
                f"/api/v1/reports/completeness?{DAY}&group_by=pbs&pbs_id={w['C']}", f"/api/v1/anomalies?pbs_id={w['C']}",
                f"/api/v1/pbs/{w['C']}", f"/api/v1/reports/data-quality?{DAY}&pbs_id={w['C']}"):
        assert client.get(url, headers=v).status_code == 404, url                                 # C stays invisible

    r = client.post(f"{URL}/{g['id']}/revoke", headers=s, json={"reason": "audit finished"})
    assert r.status_code == 200 and r.json()["state"] == "REVOKED" and r.json()["revoke_reason"] == "audit finished"
    assert get(client, v, "/api/v1/auth/me")["extra_pbs_ids"] == []                                # same token, next request
    assert codes(get(client, v, f"/api/v1/reports/zones?{DAY}&grain=HOURLY")) == {"ZA"}
    assert client.get(f"/api/v1/pbs/{w['B']}", headers=v).status_code == 404
    actions = [a for (a,) in conn.execute(text("SELECT action FROM audit_logs WHERE entity_type = 'report_viewer_pbs_grant' "
                                               "AND entity_id = :i ORDER BY id"), {"i": str(g["id"])})]
    assert actions == ["report_access.grant", "report_access.revoke"]
    r = client.post(f"{URL}/{g['id']}/revoke", headers=s, json={"reason": "again please"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_revoked"


def test_writes_never_reach_a_granted_pbs(client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(conn, seed)
    vid, v = viewer(client, conn, seed, w["A"])
    assert grant(client, su(client, conn, seed), vid, w["B"]).status_code == 201
    entry = conn.execute(text("SELECT id FROM hourly_power_entries WHERE pbs_id = :p"), {"p": w["B"]}).scalar_one()
    assert client.get(f"/api/v1/entries/{entry}", headers=v).status_code == 200                    # readable...
    assert client.patch(f"/api/v1/entries/{entry}", headers=v, json={"received_from_grid_mw": "1"}).status_code == 403  # ...never writable


# ---- end date, re-grant -------------------------------------------------------------------------------------------------
def test_a_grant_stops_after_its_end_date_and_can_be_granted_again(client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(conn, seed)
    vid, v = viewer(client, conn, seed, w["A"])
    s = su(client, conn, seed)
    today = conn.execute(text("SELECT (clock_timestamp() AT TIME ZONE 'Asia/Dhaka')::date")).scalar_one()
    assert grant(client, s, vid, w["B"], valid_to=today.isoformat()).json()["state"] == "ACTIVE"    # the end date is inclusive
    assert get(client, v, "/api/v1/auth/me")["extra_pbs_ids"] == [w["B"]]
    r = grant(client, s, vid, w["B"], valid_to=(today + timedelta(days=5)).isoformat())
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_granted"
    # an ended grant (written past the guard, as if days had gone by) no longer applies and is listed as ENDED
    conn.execute(text("ALTER TABLE report_viewer_pbs_grants DISABLE TRIGGER trg_rvg_guard"))
    conn.execute(text("INSERT INTO report_viewer_pbs_grants (user_id, pbs_id, valid_to, reason) VALUES (:u, :p, :d, 'old audit')"),
                 {"u": vid, "p": w["C"], "d": today - timedelta(days=3)})
    conn.execute(text("ALTER TABLE report_viewer_pbs_grants ENABLE TRIGGER trg_rvg_guard"))
    assert get(client, v, "/api/v1/auth/me")["extra_pbs_ids"] == [w["B"]]
    assert {x["pbs_code"] for x in get(client, s, f"{URL}?user_id={vid}")["items"]} == {"PB"}          # active only by default
    states = {x["pbs_code"]: x["state"] for x in get(client, s, f"{URL}?user_id={vid}&include_ended=true")["items"]}
    assert states == {"PB": "ACTIVE", "PC": "ENDED"}
    r = grant(client, s, vid, w["C"])                                                                  # re-grant closes the ended one
    assert r.status_code == 201
    assert get(client, v, "/api/v1/auth/me")["extra_pbs_ids"] == sorted([w["B"], w["C"]])
    old = conn.execute(text("SELECT revoke_reason FROM report_viewer_pbs_grants WHERE pbs_id = :p AND id <> :i"),
                       {"p": w["C"], "i": r.json()["id"]}).scalar_one()
    assert old == "superseded by a new grant"


# ---- who may receive, who may grant -------------------------------------------------------------------------------------
def test_only_an_active_report_viewer_with_a_home_pbs_may_receive_another_pbs(client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(conn, seed)
    s = su(client, conn, seed)
    vid, _ = viewer(client, conn, seed, w["A"])
    op = make_user(conn, seed, "op@example.test", "PBS_OPERATOR", w["A"])
    homeless = make_user(conn, seed, "nohome@example.test", "REPORT_VIEWER", None)
    gone = make_user(conn, seed, "gone@example.test", "REPORT_VIEWER", w["A"], active=False)
    today = conn.execute(text("SELECT (clock_timestamp() AT TIME ZONE 'Asia/Dhaka')::date")).scalar_one()
    for uid, pbs, extra, code in ((op, w["B"], {}, "not_report_viewer"), (homeless, w["B"], {}, "no_home_pbs"),
                                  (gone, w["B"], {}, "user_inactive"), (vid, w["A"], {}, "home_pbs"),
                                  (vid, w["B"], {"valid_to": (today - timedelta(days=1)).isoformat()}, "valid_to_in_past")):
        r = grant(client, s, uid, pbs, **extra)
        assert r.status_code == 422 and r.json()["error"]["code"] == code, (code, r.text)
    assert grant(client, s, 999999, w["B"]).status_code == 404
    assert grant(client, s, vid, 999999).status_code == 404
    assert grant(client, s, vid, w["B"]).status_code == 201
    r = grant(client, s, vid, w["B"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_granted"


def test_only_a_super_admin_manages_grants(client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(conn, seed)
    vid, v = viewer(client, conn, seed, w["A"])
    pa = headers_for(client, conn, seed, "PBS_ADMIN", "pa@example.test", w["A"])
    rid = seed.one("INSERT INTO roles (name, description) VALUES ('T_ACCESS', 'test role') RETURNING id")
    conn.execute(text("INSERT INTO role_permissions (role_id, permission_id) SELECT :r, id FROM permissions "
                      "WHERE code = 'report_access:manage'"), {"r": rid})
    custom = headers_for(client, conn, seed, "T_ACCESS", "custom@example.test", w["A"])
    for h in (v, pa, custom):
        assert client.get(URL, headers=h).status_code == 403
        assert grant(client, h, vid, w["B"]).status_code == 403
    gid = grant(client, su(client, conn, seed), vid, w["B"]).json()["id"]
    for h in (v, pa, custom):
        assert client.post(f"{URL}/{gid}/revoke", headers=h, json={"reason": "not mine"}).status_code == 403
    assert client.get(URL).status_code == 401


# ---- automatic revocation and the fail-closed rule -------------------------------------------------------------------
def test_changing_the_home_pbs_role_or_active_flag_revokes_every_grant(client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(conn, seed)
    s = su(client, conn, seed)

    def fresh(email: str) -> int:
        uid, _ = viewer(client, conn, seed, w["A"], email)
        assert grant(client, s, uid, w["B"]).status_code == 201 and grant(client, s, uid, w["C"]).status_code == 201
        return uid

    cases = {"pbs@example.test": ({"pbs_id": w["C"]}, "automatic: home PBS changed"),
             "role@example.test": ({"role": "PBS_OPERATOR"}, "automatic: REPORT_VIEWER role removed"),
             "off@example.test": ({"is_active": False}, "automatic: account deactivated")}
    for email, (patch, reason) in cases.items():
        uid = fresh(email)
        r = client.patch(f"/api/v1/users/{uid}", headers=s, json=patch)
        assert r.status_code == 200, r.text
        rows = conn.execute(text("SELECT revoked_at IS NOT NULL, revoked_by, revoke_reason FROM report_viewer_pbs_grants "
                                 "WHERE user_id = :u"), {"u": uid}).all()
        assert rows and all(row == (True, None, reason) for row in rows), (email, rows)
        new = conn.execute(text("SELECT new_values FROM audit_logs WHERE entity_type = 'user' AND entity_id = :u "
                                "ORDER BY id DESC LIMIT 1"), {"u": str(uid)}).scalar_one()
        assert new["report_access_revoked"] == 2
    # nothing comes back when the account becomes a viewer again
    uid = conn.execute(text("SELECT id FROM users WHERE email = 'role@example.test'")).scalar_one()
    assert client.patch(f"/api/v1/users/{uid}", headers=s, json={"role": "REPORT_VIEWER"}).status_code == 200
    assert conn.execute(text("SELECT count(*) FROM report_viewer_pbs_grants WHERE user_id = :u AND revoked_at IS NULL"),
                        {"u": uid}).scalar_one() == 0


def test_a_viewer_role_given_a_non_read_permission_loses_every_grant(client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(conn, seed)
    vid, v = viewer(client, conn, seed, w["A"])
    s = su(client, conn, seed)
    assert grant(client, s, vid, w["B"]).status_code == 201
    # 1) even if the trigger did not run, the application ignores the grant (fail-closed read rule)
    conn.execute(text("ALTER TABLE role_permissions DISABLE TRIGGER trg_rvg_revoke_on_role_widened"))
    conn.execute(text("INSERT INTO role_permissions (role_id, permission_id) SELECT r.id, p.id FROM roles r, permissions p "
                      "WHERE r.name = 'REPORT_VIEWER' AND p.code = 'audit:read'"))
    assert get(client, v, "/api/v1/auth/me")["extra_pbs_ids"] == []
    assert client.get(f"/api/v1/pbs/{w['B']}", headers=v).status_code == 404
    r = grant(client, s, vid, w["C"])
    assert r.status_code == 422 and r.json()["error"]["code"] == "viewer_role_not_read_only"
    conn.execute(text("DELETE FROM role_permissions WHERE permission_id = (SELECT id FROM permissions WHERE code = 'audit:read') "
                      "AND role_id = (SELECT id FROM roles WHERE name = 'REPORT_VIEWER')"))
    conn.execute(text("ALTER TABLE role_permissions ENABLE TRIGGER trg_rvg_revoke_on_role_widened"))
    assert get(client, v, "/api/v1/auth/me")["extra_pbs_ids"] == [w["B"]]
    # 2) with the trigger, widening the role revokes every viewer's grants for good
    conn.execute(text("INSERT INTO role_permissions (role_id, permission_id) SELECT r.id, p.id FROM roles r, permissions p "
                      "WHERE r.name = 'REPORT_VIEWER' AND p.code = 'entries:write'"))
    assert conn.execute(text("SELECT revoke_reason FROM report_viewer_pbs_grants WHERE user_id = :u"), {"u": vid}).scalar_one() \
        == "automatic: REPORT_VIEWER role given a non-read permission"


# ---- database guards ----------------------------------------------------------------------------------------------------
def test_the_database_keeps_the_history_and_refuses_bad_grants(client: TestClient, conn: Connection, seed: Seed) -> None:
    w = world(conn, seed)
    vid, _ = viewer(client, conn, seed, w["A"])
    op = make_user(conn, seed, "op@example.test", "PBS_OPERATOR", w["A"])
    ins = "INSERT INTO report_viewer_pbs_grants (user_id, pbs_id, valid_to, reason) VALUES (:u, :p, :d, 'db test')"
    assert "REPORT_VIEWER" in expect_db_error(conn, ins, {"u": op, "p": w["B"], "d": None})
    assert "home PBS" in expect_db_error(conn, ins, {"u": vid, "p": w["A"], "d": None})
    assert "past" in expect_db_error(conn, ins, {"u": vid, "p": w["B"], "d": date(2000, 1, 1)})
    gid = conn.execute(text(ins + " RETURNING id"), {"u": vid, "p": w["B"], "d": None}).scalar_one()
    assert "uq_rvg_active" in expect_db_error(conn, ins, {"u": vid, "p": w["B"], "d": None})
    assert "cannot be deleted" in expect_db_error(conn, "DELETE FROM report_viewer_pbs_grants WHERE id = :i", {"i": gid})
    assert "immutable" in expect_db_error(conn, "UPDATE report_viewer_pbs_grants SET pbs_id = :p WHERE id = :i", {"p": w["C"], "i": gid})
    assert "immutable" in expect_db_error(conn, "UPDATE report_viewer_pbs_grants SET reason = 'changed' WHERE id = :i", {"i": gid})
    # a revocation cannot carry any other change with it
    rev = "UPDATE report_viewer_pbs_grants SET revoked_at = now(), revoke_reason = 'done', {} WHERE id = :i"
    for change, params in (("pbs_id = :p", {"p": w["C"]}), ("user_id = :p", {"p": vid + 1000}), ("reason = 'other one'", {}),
                           ("valid_to = DATE '2099-01-01'", {}), ("granted_by = :p", {"p": vid}),
                           ("granted_at = now() - interval '1 day'", {})):
        assert "immutable" in expect_db_error(conn, rev.format(change), {"i": gid, **params}), change
    assert "ck_rvg_revocation" in expect_db_error(conn, "UPDATE report_viewer_pbs_grants SET revoked_at = now() WHERE id = :i", {"i": gid})
    conn.execute(text("UPDATE report_viewer_pbs_grants SET revoked_at = now(), revoke_reason = 'done' WHERE id = :i"), {"i": gid})
    assert "immutable" in expect_db_error(conn, "UPDATE report_viewer_pbs_grants SET revoke_reason = 'other' WHERE id = :i", {"i": gid})
    assert "already revoked" in expect_db_error(
        conn, "INSERT INTO report_viewer_pbs_grants (user_id, pbs_id, reason, revoked_at, revoke_reason) "
              "VALUES (:u, :p, 'x y z', now(), 'pre')", {"u": vid, "p": w["C"]})

