"""Hourly entry API and workflow against a real PostgreSQL (SAVEPOINT-isolated)."""

from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from app.config import Settings, get_settings
from app.shared.timezone import business_today
from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for

API = "/api/v1"
DAY = (business_today("Asia/Dhaka") - timedelta(days=3)).isoformat()


def override_settings(client: TestClient, **changes: object) -> None:
    """Copy the REAL settings (same secret/issuer, so tokens stay valid) with policy changes applied."""
    patched: Settings = get_settings().model_copy(update=changes)
    client.app.dependency_overrides[get_settings] = lambda: patched  # type: ignore[attr-defined]


def world(seed: Seed):  # type: ignore[no-untyped-def]
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    pa, pb = seed.pbs(za, "PA"), seed.pbs(zb, "PB")
    g = seed.grid()
    fa, fb = seed.feeder(g, "FA"), seed.feeder(g, "FB")
    seed.assignment(fa, pa, "2020-01-01")
    seed.assignment(fb, pb, "2020-01-01")
    seed.schedule(pa)  # entries are never written without an operational schedule (fail closed)
    seed.schedule(pb)
    return pa, pb, fa, fb


LATE = "backfill for test"  # DAY is three days back, so every write here is late and must carry a reason


def post_entry(client, h, feeder, hour=0, day=DAY, **vals):  # type: ignore[no-untyped-def]
    vals.setdefault("late_reason", LATE)
    return client.post(
        f"{API}/entries",
        headers=h,
        json={"feeder_id": feeder, "entry_date": day, "entry_hour": hour, **vals},
    )


def act(client, h, entry_id, action, version, **extra):  # type: ignore[no-untyped-def]
    return client.post(
        f"{API}/entries/{entry_id}/transitions",
        headers=h,
        json={"action": action, "version": version, **extra},
    )


def test_pbs_is_resolved_server_side_and_scope_enforced(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, pb, fa, fb = world(seed)
    h = headers_for(client, conn, seed, "PBS_OPERATOR", "op@example.test", pa)
    r = client.post(
        f"{API}/entries",
        headers=h,
        json={
            "feeder_id": fa,
            "entry_date": DAY,
            "entry_hour": 1,
            "pbs_id": pb,
            "received_from_grid_mw": "12.500",
            "late_reason": LATE,
        },
    )
    assert (
        r.status_code == 201 and r.json()["pbs_id"] == pa and r.json()["status"] == "DRAFT"
    )  # extra pbs_id ignored
    assert post_entry(client, h, fb).status_code == 404  # feeder of another PBS: not visible
    future = (business_today("Asia/Dhaka") + timedelta(days=2)).isoformat()
    assert post_entry(client, h, fa, day=future).status_code == 422
    assert post_entry(client, h, fa, hour=24).status_code == 422
    assert post_entry(client, h, fa, loadshed_mw="-1").status_code == 422
    assert (
        post_entry(client, h, fa, hour=1).status_code == 409
    )  # duplicate (assignment, date, hour)
    assert post_entry(client, h, 999999).status_code == 404


def test_history_uses_assignment_effective_on_the_date(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    pa, pb = seed.pbs(za, "PA"), seed.pbs(zb, "PB")
    f = seed.feeder(seed.grid())
    seed.assignment(f, pa, "2020-01-01", "2026-01-31")
    seed.assignment(f, pb, "2026-02-01")
    seed.schedule(pa)
    seed.schedule(pb)
    ha = headers_for(client, conn, seed, "PBS_OPERATOR", "a@example.test", pa)
    hb = headers_for(client, conn, seed, "PBS_OPERATOR", "b@example.test", pb)
    assert post_entry(client, ha, f, day="2026-01-15").json()["pbs_id"] == pa
    assert post_entry(client, ha, f, day="2026-02-15").status_code == 404  # PA no longer owns it
    assert post_entry(client, hb, f, day="2026-02-15").json()["pbs_id"] == pb
    assert post_entry(client, hb, f, day="2026-01-15").status_code == 404


def test_optimistic_locking_and_draft_only_edits(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, _, fa, _ = world(seed)
    h = headers_for(client, conn, seed, "PBS_OPERATOR", "op@example.test", pa)
    e = post_entry(client, h, fa, loadshed_mw="10").json()
    ok = client.patch(
        f"{API}/entries/{e['id']}",
        headers=h,
        json={"version": e["version"], "loadshed_mw": "11", "late_reason": LATE},
    )
    assert ok.status_code == 200 and ok.json()["version"] == e["version"] + 1
    stale = client.patch(
        f"{API}/entries/{e['id']}", headers=h, json={"version": e["version"], "loadshed_mw": "12"}
    )
    assert stale.status_code == 409
    sub = act(client, h, e["id"], "SUBMIT", ok.json()["version"]).json()
    assert (
        client.patch(
            f"{API}/entries/{e['id']}",
            headers=h,
            json={"version": sub["version"], "loadshed_mw": "99"},
        ).status_code
        == 409
    )  # not DRAFT


def test_full_workflow_permissions_and_revisions(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, _, fa, _ = world(seed)
    op = headers_for(client, conn, seed, "PBS_OPERATOR", "op@example.test", pa)
    ad = headers_for(client, conn, seed, "PBS_ADMIN", "ad@example.test", pa)
    ad2 = headers_for(
        client, conn, seed, "PBS_ADMIN", "ad2@example.test", pa
    )  # D-03: a corrected entry needs a THIRD person
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    e = post_entry(client, op, fa, received_from_grid_mw="10", loadshed_mw="12").json()
    eid, v = e["id"], e["version"]
    assert e["received_from_grid_mw"] == "10.000" and e["loadshed_mw"] == "12.000"  # stored scale
    assert (
        e["demand_mw"] is None and e["demand_source"] == "DERIVED"
    )  # DEM-1: local generation missing -> no demand

    assert act(client, op, eid, "APPROVE", v).status_code == 403  # operator cannot approve
    s = act(client, op, eid, "SUBMIT", v)
    assert s.status_code == 200 and s.json()["status"] == "SUBMITTED" and s.json()["submitted_by"]
    assert (
        act(client, op, eid, "SUBMIT", s.json()["version"]).status_code == 409
    )  # illegal from SUBMITTED
    a = act(client, ad, eid, "APPROVE", s.json()["version"])
    assert a.json()["status"] == "APPROVED" and a.json()["approved_by"]

    noreason = act(client, ad, eid, "CORRECT", a.json()["version"], values={"loadshed_mw": "13"})
    assert noreason.status_code == 422  # reason required
    c = act(
        client,
        ad,
        eid,
        "CORRECT",
        a.json()["version"],
        reason="meter re-read",
        values={"loadshed_mw": "13"},
    )
    assert (
        c.json()["status"] == "CORRECTED"
        and c.json()["loadshed_mw"] == "13.000"
        and c.json()["approved_by"] is None
    )
    assert (
        act(client, ad, eid, "APPROVE", c.json()["version"]).status_code == 403
    )  # the corrector cannot approve their own correction
    a2 = act(client, ad2, eid, "APPROVE", c.json()["version"])
    assert a2.status_code == 200, a2.text
    locked = act(client, ad, eid, "LOCK", a2.json()["version"])
    assert locked.json()["status"] == "LOCKED"
    lv = locked.json()["version"]
    assert (
        client.patch(
            f"{API}/entries/{eid}", headers=op, json={"version": lv, "loadshed_mw": "1"}
        ).status_code
        == 409
    )
    assert (
        act(client, ad, eid, "CORRECT", lv, reason="x y z", values={"loadshed_mw": "1"}).status_code
        == 409
    )
    assert (
        act(client, ad, eid, "UNLOCK", lv, reason="period reopened").status_code == 403
    )  # super admin only
    un = act(client, su, eid, "UNLOCK", lv, reason="period reopened")
    assert un.status_code == 200 and un.json()["status"] == "CORRECTED"

    revs = client.get(f"{API}/entries/{eid}/revisions", headers=ad).json()
    assert [r["status"] for r in revs] == [
        "DRAFT",
        "SUBMITTED",
        "APPROVED",
        "CORRECTED",
        "APPROVED",
        "LOCKED",
        "CORRECTED",
    ]
    assert revs[3]["change_reason"] == "meter re-read" and revs[3]["loadshed_mw"] == "13.000"
    assert revs[-1]["change_reason"] == "period reopened"
    actions = {
        r[0]
        for r in conn.execute(
            text("SELECT action FROM audit_logs WHERE entity_type='hourly_power_entry'")
        )
    }
    assert {
        "entry.create",
        "entry.submit",
        "entry.approve",
        "entry.correct",
        "entry.lock",
        "entry.unlock",
    } <= actions


def test_submit_requires_a_value_and_return_requires_reason(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, _, fa, _ = world(seed)
    op = headers_for(client, conn, seed, "PBS_OPERATOR", "op@example.test", pa)
    ad = headers_for(client, conn, seed, "PBS_ADMIN", "ad@example.test", pa)
    empty = post_entry(client, op, fa).json()
    assert act(client, op, empty["id"], "SUBMIT", empty["version"]).status_code == 422
    e = post_entry(client, op, fa, hour=2, loadshed_mw="0").json()  # zero is a real value
    s = act(client, op, e["id"], "SUBMIT", e["version"]).json()
    assert act(client, ad, e["id"], "RETURN", s["version"]).status_code == 422
    r = act(client, ad, e["id"], "RETURN", s["version"], reason="check feeder meter")
    assert r.json()["status"] == "DRAFT" and r.json()["submitted_by"] is None


def denied_audit(conn: Connection, entry_id: int) -> list[dict]:  # type: ignore[type-arg]
    rows = conn.execute(
        text(
            "SELECT new_values, actor_user_id FROM audit_logs WHERE action='entry.approve_denied' "
            "AND entity_id=:i ORDER BY id"
        ),
        {"i": str(entry_id)},
    ).all()
    return [{**r[0], "actor": r[1]} for r in rows]


def test_separation_of_duties_is_unconditional_and_audited_for_every_role(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    """D-03: there is no setting; the submitter can never approve, whatever their role."""
    pa, _, fa, _ = world(seed)
    ad = headers_for(client, conn, seed, "PBS_ADMIN", "ad@example.test", pa)
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    for who, hdr, hour in (("PBS_ADMIN", ad, 5), ("SUPER_ADMIN", su, 6)):
        e = post_entry(client, hdr, fa, hour=hour, received_from_grid_mw="5").json()
        s = act(client, hdr, e["id"], "SUBMIT", e["version"]).json()
        r = act(client, hdr, e["id"], "APPROVE", s["version"])
        assert r.status_code == 403 and r.json()["error"]["code"] == "self_approval_denied", (
            who,
            r.text,
        )
        got = client.get(f"{API}/entries/{e['id']}", headers=hdr).json()
        assert got["status"] == "SUBMITTED" and got["approved_by"] is None  # it stays pending
        d = denied_audit(conn, e["id"])
        assert (
            len(d) == 1
            and d[0]["party"] == "submitter"
            and d[0]["status"] == "SUBMITTED"
            and d[0]["rule"] == "separation_of_duties"
        )
    # the other administrator (or the super admin) can approve the PBS admin's submission
    e = post_entry(client, ad, fa, hour=7, received_from_grid_mw="5").json()
    s = act(client, ad, e["id"], "SUBMIT", e["version"]).json()
    assert act(client, su, e["id"], "APPROVE", s["version"]).status_code == 200
    assert denied_audit(conn, e["id"]) == []  # a permitted approval writes no denial


def test_a_corrected_entry_cannot_be_approved_by_its_submitter_or_its_corrector(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, _, fa, _ = world(seed)
    op = headers_for(client, conn, seed, "PBS_OPERATOR", "op@example.test", pa)
    ad = headers_for(client, conn, seed, "PBS_ADMIN", "ad@example.test", pa)
    ad2 = headers_for(client, conn, seed, "PBS_ADMIN", "ad2@example.test", pa)
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    e = post_entry(client, op, fa, received_from_grid_mw="5").json()
    s = act(client, op, e["id"], "SUBMIT", e["version"]).json()
    a = act(client, ad, e["id"], "APPROVE", s["version"]).json()  # op submitted, ad approved
    c = act(
        client,
        ad2,
        e["id"],
        "CORRECT",
        a["version"],
        reason="meter re-read",
        values={"loadshed_mw": "6"},
    ).json()  # ad2 corrected
    assert c["status"] == "CORRECTED"
    for hdr, party in ((ad2, "corrector"),):
        r = act(client, hdr, e["id"], "APPROVE", c["version"])
        assert r.status_code == 403 and denied_audit(conn, e["id"])[-1]["party"] == party
    assert (
        act(client, ad, e["id"], "APPROVE", c["version"]).status_code == 200
    )  # the first approver was neither submitter nor corrector
    # the original submitter holds no approve permission as an operator; as a SUPER_ADMIN submitter they would be refused too
    e2 = post_entry(client, su, fa, hour=9, received_from_grid_mw="5").json()
    s2 = act(client, su, e2["id"], "SUBMIT", e2["version"]).json()
    a2 = act(client, ad, e2["id"], "APPROVE", s2["version"]).json()
    c2 = act(
        client,
        ad2,
        e2["id"],
        "CORRECT",
        a2["version"],
        reason="meter re-read",
        values={"loadshed_mw": "6"},
    ).json()
    r2 = act(client, su, e2["id"], "APPROVE", c2["version"])
    assert r2.status_code == 403 and denied_audit(conn, e2["id"])[-1]["party"] == "submitter"


def test_a_failing_audit_write_never_hides_the_denial(
    client: TestClient, conn: Connection, seed: Seed, monkeypatch
) -> None:
    pa, _, fa, _ = world(seed)
    ad = headers_for(client, conn, seed, "PBS_ADMIN", "ad@example.test", pa)
    e = post_entry(client, ad, fa, received_from_grid_mw="5").json()
    s = act(client, ad, e["id"], "SUBMIT", e["version"]).json()
    from app.features.data_entry import service as svc

    def boom(*a, **k):
        raise RuntimeError("audit store down")

    monkeypatch.setattr(svc.audit, "record", boom)
    r = act(client, ad, e["id"], "APPROVE", s["version"])
    assert r.status_code == 403 and r.json()["error"]["code"] == "self_approval_denied"


def test_bulk_upsert_never_overwrites_non_draft(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, pb, fa, fb = world(seed)
    op = headers_for(client, conn, seed, "PBS_OPERATOR", "op@example.test", pa)

    def item(feeder, hour, **v):
        return {
            "feeder_id": feeder,
            "entry_date": DAY,
            "entry_hour": hour,
            **v,
        }

    first = client.put(
        f"{API}/entries/bulk",
        headers=op,
        json={
            "late_reason": LATE,
            "items": [
                item(fa, 0, received_from_grid_mw="1"),
                item(fa, 1, received_from_grid_mw="2"),
            ],
        },
    )
    assert first.status_code == 200 and first.json()["created"] == 2
    ids = [r["entry_id"] for r in first.json()["results"]]
    e1 = client.get(f"{API}/entries/{ids[1]}", headers=op).json()
    act(client, op, ids[1], "SUBMIT", e1["version"])  # hour 1 is now SUBMITTED
    second = client.put(
        f"{API}/entries/bulk",
        headers=op,
        json={
            "late_reason": LATE,
            "items": [
                item(fa, 0, received_from_grid_mw="1"),  # unchanged
                item(fa, 1, received_from_grid_mw="999"),  # rejected: not DRAFT
                item(fa, 2, received_from_grid_mw="3"),  # created
                item(fb, 0, received_from_grid_mw="4"),  # rejected: other PBS
                item(fa, 3, received_from_grid_mw="9"),
            ],
        },
    )
    out = second.json()
    assert [r["outcome"] for r in out["results"]] == [
        "unchanged",
        "rejected",
        "created",
        "rejected",
        "created",
    ]
    assert (
        client.get(f"{API}/entries/{ids[1]}", headers=op).json()["received_from_grid_mw"] == "2.000"
    )
    dup = client.put(f"{API}/entries/bulk", headers=op, json={"items": [item(fa, 5), item(fa, 5)]})
    assert dup.status_code == 422


def test_list_is_scoped_and_filtered(client: TestClient, conn: Connection, seed: Seed) -> None:
    pa, pb, fa, fb = world(seed)
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    ob = headers_for(client, conn, seed, "PBS_OPERATOR", "ob@example.test", pb)
    oa = headers_for(client, conn, seed, "PBS_OPERATOR", "oa@example.test", pa)
    post_entry(client, oa, fa, received_from_grid_mw="1")
    post_entry(client, ob, fb, received_from_grid_mw="2")
    assert client.get(f"{API}/entries", headers=su).json()["total"] == 2
    mine = client.get(f"{API}/entries", headers=oa).json()
    assert mine["total"] == 1 and mine["items"][0]["pbs_id"] == pa
    assert (
        client.get(f"{API}/entries?pbs_id={pb}", headers=oa).status_code == 404
    )  # filter cannot widen scope
    assert client.get(f"{API}/entries?status=APPROVED", headers=su).json()["total"] == 0
    entry_b = client.get(f"{API}/entries?pbs_id={pb}", headers=su).json()["items"][0]["id"]
    assert client.get(f"{API}/entries/{entry_b}", headers=oa).status_code == 404
    assert client.get(f"{API}/entries/{entry_b}/revisions", headers=oa).status_code == 404
    assert act(client, oa, entry_b, "SUBMIT", 1).status_code == 404  # cannot act across PBS
