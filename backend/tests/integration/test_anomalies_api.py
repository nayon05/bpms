"""Anomaly flag API against real PostgreSQL (needs TEST_DATABASE_URL; skipped otherwise)."""

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for

API = "/api/v1/anomalies"


def flag(
    conn: Connection,
    pbs: int,
    feeder: int | None,
    ts: str = "2026-03-14T05:00+06",
    rule: str = "SPIKE",
    measure: str = "received_from_grid_mw",
) -> int:
    return int(
        conn.execute(
            text(
                "INSERT INTO anomaly_detections (pbs_id, feeder_id, measure, rule, ts_start, ts_end, observed, expected, "
                "score, detector_version, parameters) VALUES (:p, :f, :m, :r, :ts, :ts, 400, 50, 33.3, 'robust-mad-1', "
                "CAST('{}' AS jsonb)) RETURNING id"
            ),
            {"p": pbs, "f": feeder, "m": measure, "r": rule, "ts": ts},
        ).scalar_one()
    )


def world(seed: Seed):  # type: ignore[no-untyped-def]
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    pa, pb = seed.pbs(za, "PA"), seed.pbs(zb, "PB")
    g = seed.grid()
    return pa, pb, seed.feeder(g, "FA"), seed.feeder(g, "FB")


def test_requires_authentication(client: TestClient) -> None:
    assert client.get(API).status_code == 401
    assert client.get(f"{API}/1").status_code == 401
    assert (
        client.post(f"{API}/1/review", json={"status": "DISMISSED", "note": "ok ok"}).status_code
        == 401
    )


def test_a_pbs_user_sees_only_their_own_flags_and_cannot_widen_the_scope(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, pb, fa, fb = world(seed)
    mine, theirs = flag(conn, pa, fa), flag(conn, pb, fb)
    h = headers_for(client, conn, seed, "PBS_REPORT_VIEWER", "v@example.test", pa)
    body = client.get(API, headers=h).json()
    assert [i["id"] for i in body["items"]] == [mine] and body["total"] == 1
    assert client.get(f"{API}?pbs_id={pb}", headers=h).status_code in (
        403,
        404,
    )  # a foreign filter never widens it
    assert (
        client.get(f"{API}/{theirs}", headers=h).status_code == 404
    )  # and existence is not revealed
    got = client.get(f"{API}/{mine}", headers=h).json()
    assert got["observed"] == "400.000" and got["status"] == "OPEN" and got["rule"] == "SPIKE"


def test_a_super_admin_sees_everything_and_filters_work(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, pb, fa, fb = world(seed)
    a = flag(conn, pa, fa, "2026-03-14T05:00+06")
    b = flag(conn, pb, fb, "2026-03-10T05:00+06", rule="FLAT_RUN", measure="loadshed_mw")
    h = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    ids = lambda q: [i["id"] for i in client.get(f"{API}{q}", headers=h).json()["items"]]  # noqa: E731
    assert ids("") == [a, b]  # newest first
    assert ids(f"?pbs_id={pb}") == [b] and ids(f"?feeder_id={fa}") == [a]
    assert ids("?rule=FLAT_RUN") == [b] and ids("?measure=loadshed_mw") == [b]
    assert ids("?date_from=2026-03-12") == [a] and ids("?date_to=2026-03-12") == [b]
    assert ids("?status=OPEN") == [a, b] and ids("?status=CONFIRMED") == []
    assert client.get(f"{API}?status=BOGUS", headers=h).status_code == 422


def test_review_needs_approve_permission_a_note_and_an_open_flag(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, pb, fa, fb = world(seed)
    mine, theirs = flag(conn, pa, fa), flag(conn, pb, fb)
    op = headers_for(client, conn, seed, "PBS_OPERATOR", "op@example.test", pa)
    viewer = headers_for(client, conn, seed, "PBS_REPORT_VIEWER", "v@example.test", pa)
    admin = headers_for(client, conn, seed, "PBS_ADMIN", "ad@example.test", pa)
    ok = {"status": "DISMISSED", "note": "meter was re-read"}
    assert client.post(f"{API}/{mine}/review", headers=op, json=ok).status_code == 403
    assert client.post(f"{API}/{mine}/review", headers=viewer, json=ok).status_code == 403
    assert (
        client.post(f"{API}/{theirs}/review", headers=admin, json=ok).status_code == 404
    )  # another PBS
    assert (
        client.post(
            f"{API}/{mine}/review", headers=admin, json={"status": "DISMISSED", "note": " "}
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"{API}/{mine}/review", headers=admin, json={"status": "OPEN", "note": "xxxx"}
        ).status_code
        == 422
    )
    r = client.post(f"{API}/{mine}/review", headers=admin, json=ok)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "DISMISSED" and body["review_note"] == "meter was re-read"
    assert body["reviewed_by"] and body["reviewed_at"]
    again = client.post(
        f"{API}/{mine}/review", headers=admin, json={"status": "CONFIRMED", "note": "changed mind"}
    )
    assert again.status_code == 409  # decisions are final
    assert client.get(f"{API}/{mine}", headers=admin).json()["status"] == "DISMISSED"


def test_review_is_audited_and_leaves_the_evidence_untouched(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, pb, fa, fb = world(seed)
    a = flag(conn, pa, fa)
    admin = headers_for(client, conn, seed, "PBS_ADMIN", "ad@example.test", pa)
    assert (
        client.post(
            f"{API}/{a}/review", headers=admin, json={"status": "CONFIRMED", "note": "real fault"}
        ).status_code
        == 200
    )
    row = conn.execute(
        text(
            "SELECT action, entity_type, entity_id, old_values, new_values FROM audit_logs "
            "WHERE action = 'anomaly.review'"
        )
    ).one()
    assert row[1] == "anomaly_detection" and row[2] == str(a)
    assert row[3] == {"status": "OPEN"} and row[4] == {"status": "CONFIRMED", "note": "real fault"}
    observed, score = conn.execute(
        text("SELECT observed, score FROM anomaly_detections WHERE id = :i"), {"i": a}
    ).one()
    assert (float(observed), float(score)) == (400.0, 33.3)


def test_pagination(client: TestClient, conn: Connection, seed: Seed) -> None:
    pa, _, fa, _ = world(seed)
    for h in range(5):
        flag(conn, pa, fa, f"2026-03-14T0{h}:00+06")
    h = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    page = client.get(f"{API}?limit=2&offset=2", headers=h).json()
    assert (
        page["total"] == 5
        and len(page["items"]) == 2
        and page["limit"] == 2
        and page["offset"] == 2
    )


def _custom_role_user(
    client: TestClient,
    conn: Connection,
    seed: Seed,
    role: str,
    perms: list[str],
    email: str,
    pbs: int,
) -> dict[str, str]:
    """A user whose role holds exactly `perms` (roles are data; B9 will allow several per user)."""
    rid = seed.one(
        "INSERT INTO roles (name, description) VALUES (:n, 'test role') RETURNING id", n=role
    )
    conn.execute(
        text(
            "INSERT INTO role_permissions (role_id, permission_id) "
            "SELECT :r, id FROM permissions WHERE code = ANY(:c)"
        ),
        {"r": rid, "c": perms},
    )
    return headers_for(client, conn, seed, role, email, pbs)


def test_anomaly_review_permission_is_independent_of_entry_approval(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, _pb, fa, _fb = world(seed)
    ok = {"status": "DISMISSED", "note": "meter was re-read"}
    reads = ["reports:read", "entries:read"]
    reviewer = _custom_role_user(
        client, conn, seed, "T_REVIEWER", [*reads, "anomalies:review"], "rv@example.test", pa
    )
    approver = _custom_role_user(
        client, conn, seed, "T_APPROVER", [*reads, "entries:approve"], "ap@example.test", pa
    )
    # approving entries no longer lets someone review flags
    f1 = flag(conn, pa, fa, ts="2026-03-15T05:00+06")
    assert client.post(f"{API}/{f1}/review", headers=approver, json=ok).status_code == 403
    # reviewing flags does not need (or grant) entries:approve
    assert client.post(f"{API}/{f1}/review", headers=reviewer, json=ok).status_code == 200
    me = client.get("/api/v1/auth/me", headers=reviewer).json()
    assert "anomalies:review" in me["permissions"] and "entries:approve" not in me["permissions"]


def test_default_roles_keep_their_review_ability_after_d4(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, _pb, fa, _fb = world(seed)
    ok = {"status": "CONFIRMED", "note": "real fault"}
    admin = headers_for(client, conn, seed, "PBS_ADMIN", "ad2@example.test", pa)
    op = headers_for(client, conn, seed, "PBS_OPERATOR", "op2@example.test", pa)
    f1 = flag(conn, pa, fa, ts="2026-03-16T05:00+06")
    assert client.post(f"{API}/{f1}/review", headers=op, json=ok).status_code == 403
    assert client.post(f"{API}/{f1}/review", headers=admin, json=ok).status_code == 200
