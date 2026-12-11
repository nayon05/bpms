"""Target-definition lifecycle, gate and data-quality endpoint against a real PostgreSQL."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from app.config import Settings, get_settings
from app.core.exceptions import Conflict
from app.ml.gate import assert_trainable
from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for

API = "/api/v1/forecasting"
COLUMN = {"type": "COLUMN", "column": "received_from_grid_mw"}
LINEAR = {
    "type": "LINEAR",
    "terms": [
        {"column": "received_from_grid_mw", "coefficient": 1},
        {"column": "local_generation_mw", "coefficient": 1},
    ],
}


def body(**kw):  # type: ignore[no-untyped-def]
    base = {
        "name": "pbs_demand",
        "description": "Candidate definition for testing only",
        "source_semantics": "OPERATOR_ENTERED",
        "spec": COLUMN,
        "feeder_aggregation": "SUM",
        "eligible_statuses": ["APPROVED", "CORRECTED", "LOCKED"],
    }
    base.update(kw)
    return base


def su(client, conn, seed):  # type: ignore[no-untyped-def]
    return headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")


def test_permissions(client: TestClient, conn: Connection, seed: Seed) -> None:
    pbs = seed.pbs(seed.zone())
    op = headers_for(client, conn, seed, "PBS_OPERATOR", "op@example.test", pbs)
    ad = headers_for(client, conn, seed, "PBS_ADMIN", "ad@example.test", pbs)
    assert client.post(f"{API}/target-definitions", json=body(), headers=op).status_code == 403
    assert client.post(f"{API}/target-definitions", json=body(), headers=ad).status_code == 403
    assert client.get(f"{API}/target-definitions", headers=op).status_code == 200  # forecast:read
    assert client.get(f"{API}/target-definitions").status_code == 401
    h = su(client, conn, seed)
    t = client.post(f"{API}/target-definitions", json=body(), headers=h).json()
    ok = {"approval_note": "Approved by planning dept ref 12", "hour_convention": "HOUR_BEGINNING"}
    assert (
        client.post(f"{API}/target-definitions/{t['id']}/approve", json=ok, headers=ad).status_code
        == 403
    )


def test_create_validation_and_versioning(client: TestClient, conn: Connection, seed: Seed) -> None:
    h = su(client, conn, seed)
    v1 = client.post(f"{API}/target-definitions", json=body(), headers=h)
    assert v1.status_code == 201 and v1.json()["version"] == 1 and v1.json()["status"] == "DRAFT"
    assert v1.json()["hour_convention"] is None and v1.json()["approved_by"] is None
    assert client.post(f"{API}/target-definitions", json=body(), headers=h).json()["version"] == 2
    bad = [
        body(spec={"type": "EXPR", "expr": "received + local"}),
        body(spec={"type": "COLUMN", "column": "voltage"}),
        body(source_semantics="DERIVED"),  # DERIVED needs LINEAR
        body(spec=LINEAR),  # OPERATOR_ENTERED needs COLUMN
        body(eligible_statuses=[]),
        body(eligible_statuses=["APPROVED", "APPROVED"]),
        body(timezone="Mars/Olympus"),
        body(name="has space"),
        body(description="short"),
    ]
    for b in bad:
        assert client.post(f"{API}/target-definitions", json=b, headers=h).status_code == 422, b
    derived = body(name="derived", source_semantics="DERIVED", spec=LINEAR)
    assert client.post(f"{API}/target-definitions", json=derived, headers=h).status_code == 201


def test_approval_gate_and_immutability(client: TestClient, conn: Connection, seed: Seed) -> None:
    h = su(client, conn, seed)
    t = client.post(f"{API}/target-definitions", json=body(), headers=h).json()
    tid = t["id"]
    draft = SimpleNamespace(**t)
    with pytest.raises(Conflict):
        assert_trainable(draft)  # DRAFT is never trainable
    for incomplete in (
        {"approval_note": "short", "hour_convention": "HOUR_BEGINNING"},
        {"approval_note": "Approved by planning dept"},
        {"approval_note": "Approved by planning dept", "hour_convention": "MIDNIGHT"},
    ):
        assert (
            client.post(
                f"{API}/target-definitions/{tid}/approve", json=incomplete, headers=h
            ).status_code
            == 422
        )
    ending = client.post(
        f"{API}/target-definitions/{tid}/approve",
        headers=h,  # U-1/U-2: entry hours are hour-beginning
        json={
            "approval_note": "Approved by planning dept ref 12",
            "hour_convention": "HOUR_ENDING",
        },
    )
    assert ending.status_code == 422 and "U-1" in ending.text
    ok = client.post(
        f"{API}/target-definitions/{tid}/approve",
        headers=h,
        json={
            "approval_note": "Approved by planning dept ref 12",
            "hour_convention": "HOUR_BEGINNING",
        },
    )
    assert ok.status_code == 200 and ok.json()["status"] == "APPROVED" and ok.json()["approved_by"]
    assert ok.json()["hour_convention"] == "HOUR_BEGINNING"
    assert_trainable(SimpleNamespace(**ok.json()))  # approved + complete passes the gate
    assert (
        client.post(
            f"{API}/target-definitions/{tid}/approve",
            headers=h,
            json={"approval_note": "Approved again please", "hour_convention": "HOUR_BEGINNING"},
        ).status_code
        == 409
    )
    assert (
        client.patch(
            f"{API}/target-definitions/{tid}",
            json={"description": "rewriting history now"},
            headers=h,
        ).status_code
        == 409
    )
    assert client.delete(f"{API}/target-definitions/{tid}", headers=h).status_code == 409
    assert (
        client.post(
            f"{API}/target-definitions/{tid}/retire", json={"reason": "superseded"}, headers=h
        ).status_code
        == 200
    )
    retired = client.get(f"{API}/target-definitions/{tid}", headers=h).json()
    assert retired["status"] == "RETIRED" and retired["retired_at"]
    with pytest.raises(Conflict):
        assert_trainable(SimpleNamespace(**retired))
    d = client.post(f"{API}/target-definitions", json=body(name="other"), headers=h).json()
    assert (
        client.post(
            f"{API}/target-definitions/{d['id']}/retire",
            json={"reason": "never approved"},
            headers=h,
        ).status_code
        == 409
    )
    assert (
        client.delete(f"{API}/target-definitions/{d['id']}", headers=h).status_code == 204
    )  # drafts may be deleted
    actions = {
        r[0]
        for r in conn.execute(
            text("SELECT action FROM audit_logs WHERE entity_type='ml_target_definition'")
        )
    }
    assert {"target.create", "target.approve", "target.retire", "target.delete"} <= actions


def test_draft_edit_and_distinct_approver_policy(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = su(client, conn, seed)
    t = client.post(f"{API}/target-definitions", json=body(), headers=h).json()
    upd = client.patch(
        f"{API}/target-definitions/{t['id']}",
        headers=h,
        json={"feeder_aggregation": "MAX", "hour_convention": "HOUR_BEGINNING"},
    )
    assert upd.status_code == 200 and upd.json()["feeder_aggregation"] == "MAX"
    assert (
        client.patch(
            f"{API}/target-definitions/{t['id']}", headers=h, json={"source_semantics": "DERIVED"}
        ).status_code
        == 422
    )  # spec is COLUMN
    patched: Settings = get_settings().model_copy(
        update={"target_approval_require_distinct_user": True}
    )
    client.app.dependency_overrides[get_settings] = lambda: patched  # type: ignore[attr-defined]
    r = client.post(
        f"{API}/target-definitions/{t['id']}/approve",
        headers=h,
        json={"approval_note": "Approved by planning dept", "hour_convention": "HOUR_BEGINNING"},
    )
    assert r.status_code == 403  # creator cannot self-approve


# ---- data-quality endpoint -----------------------------------------------------------------------------------
def dq_world(seed: Seed):  # type: ignore[no-untyped-def]
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    pa, pb = seed.pbs(za, "PA"), seed.pbs(zb, "PB")
    g = seed.grid()
    fa, fb = seed.feeder(g, "FA"), seed.feeder(g, "FB")
    aa, ab = seed.assignment(fa, pa, "2025-12-01"), seed.assignment(fb, pb, "2025-12-01")
    u = seed.user()
    for hour in range(24):
        seed.entry(
            aa, fa, pa, u, date="2026-01-10", hour=hour, status="APPROVED", received_from_grid_mw=5
        )
    return pa, pb


def test_data_quality_labels_experimental_and_requires_hour_convention(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, pb = dq_world(seed)
    h = su(client, conn, seed)
    t = client.post(
        f"{API}/target-definitions", json=body(eligible_statuses=["APPROVED"]), headers=h
    ).json()
    q = {
        "target_definition_id": t["id"],
        "date_from": "2026-01-10",
        "date_to": "2026-01-10",
        "pbs_id": pa,
    }
    assert (
        client.get(f"{API}/data-quality", params=q, headers=h).status_code == 422
    )  # no hour convention yet
    ending = client.get(
        f"{API}/data-quality", params={**q, "hour_convention": "HOUR_ENDING"}, headers=h
    )
    assert ending.status_code == 422 and "U-1" in ending.text  # never reinterpreted (U-1/U-2)
    assert (
        client.post(
            f"{API}/target-definitions",
            json=body(name="ending", hour_convention="HOUR_ENDING"),
            headers=h,
        ).status_code
        == 422
    )
    r = client.get(
        f"{API}/data-quality", params={**q, "hour_convention": "HOUR_BEGINNING"}, headers=h
    )
    assert r.status_code == 200, r.text
    j = r.json()
    assert (
        j["experimental"] is True
        and j["official"] is False
        and j["hour_convention_source"] == "request_override"
    )
    assert j["warnings"][0].startswith("EXPERIMENTAL") and len(j["dataset_hash"]) == 64
    s = j["pbs"][0]
    assert (
        s["pbs_id"] == pa
        and s["slots"] == 24
        and s["usable_hours"] == 24
        and s["completeness_pct"] == 100.0
    )
    assert s["flat_runs_ge_24h"] == 1 and s["history"]["less_than_one_year"] is True
    # approving records the convention; afterwards it is authoritative and the result is official
    client.post(
        f"{API}/target-definitions/{t['id']}/approve",
        headers=h,
        json={
            "approval_note": "Approved by planning dept ref 12",
            "hour_convention": "HOUR_BEGINNING",
        },
    )
    j2 = client.get(f"{API}/data-quality", params=q, headers=h).json()
    assert (
        j2["official"] is True
        and j2["experimental"] is False
        and j2["hour_convention_source"] == "target"
    )
    assert j2["dataset_hash"] == j["dataset_hash"]  # same data + same convention
    assert (
        client.get(
            f"{API}/data-quality", params={**q, "hour_convention": "HOUR_ENDING"}, headers=h
        ).status_code
        == 422
    )


def test_data_quality_validation_and_scope(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, pb = dq_world(seed)
    h = su(client, conn, seed)
    t = client.post(
        f"{API}/target-definitions", json=body(hour_convention="HOUR_BEGINNING"), headers=h
    ).json()
    q = {"target_definition_id": t["id"], "date_from": "2026-01-10", "date_to": "2026-01-10"}
    assert (
        client.get(f"{API}/data-quality", params=q, headers=h).status_code == 422
    )  # pbs_id required for ALL scope
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    assert (
        client.get(
            f"{API}/data-quality", params={**q, "pbs_id": pa, "as_of": future}, headers=h
        ).status_code
        == 422
    )
    assert (
        client.get(
            f"{API}/data-quality", params={**q, "pbs_id": pa, "date_to": "2027-06-01"}, headers=h
        ).status_code
        == 422
    )
    assert (
        client.get(
            f"{API}/data-quality",
            params={**q, "pbs_id": pa, "target_definition_id": 999999},
            headers=h,
        ).status_code
        == 404
    )
    viewer = headers_for(client, conn, seed, "PBS_REPORT_VIEWER", "v@example.test", pa)
    own = client.get(f"{API}/data-quality", params=q, headers=viewer)  # defaults to own PBS
    assert own.status_code == 200 and own.json()["pbs"][0]["pbs_id"] == pa
    assert (
        client.get(f"{API}/data-quality", params={**q, "pbs_id": pb}, headers=viewer).status_code
        == 404
    )
    assert client.get(f"{API}/data-quality", params=q).status_code == 401
