"""DEM-1 follow-up: no target may read demand_mw (it mixes entered history with server-derived values), against a real PostgreSQL.
Create, update, approval, training and data-quality exploration are all refused with the same clear reason; the official
4-component LINEAR DERIVED target and other COLUMN targets are unaffected."""

import json

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from app.ml.target import OFFICIAL_DEMAND_SPEC
from tests.integration.conftest import Seed
from tests.integration.test_target_definitions_api import API, body, dq_world, su

COLUMN_DEMAND = {"type": "COLUMN", "column": "demand_mw"}
LINEAR_WITH_DEMAND = {
    "type": "LINEAR",
    "terms": [
        {"column": "received_from_grid_mw", "coefficient": 1},
        {"column": "demand_mw", "coefficient": 1},
    ],
}
REASON = "mixes historical operator-entered demand with server-derived demand"
APPROVE = {"approval_note": "Approved by planning dept ref 12", "hour_convention": "HOUR_BEGINNING"}


def _legacy_target(
    seed: Seed, user_id: int, spec: dict[str, object], status: str = "DRAFT", name: str = "legacy"
) -> int:
    """A definition written before the rule (raw insert, as an old row would be): the API must still refuse to use it."""
    tid = seed.one(
        "INSERT INTO ml_target_definitions (name, version, description, source_semantics, spec, feeder_aggregation, "
        "eligible_statuses, created_by) VALUES (:n, 1, 'a long enough description', :sem, CAST(:s AS jsonb), 'SUM', "
        "CAST(:e AS text[]), :u) RETURNING id",
        n=name,
        sem="OPERATOR_ENTERED" if spec["type"] == "COLUMN" else "DERIVED",
        s=json.dumps(spec),
        e=["APPROVED"],
        u=user_id,
    )
    if status == "APPROVED":
        seed.one(
            "UPDATE ml_target_definitions SET status = 'APPROVED', hour_convention = 'HOUR_BEGINNING', approved_by = :u, "
            "approved_at = now(), approval_note = 'Signed before DEM-1' WHERE id = :t RETURNING id",
            u=user_id,
            t=tid,
        )
    return tid


def _any_user(conn: Connection) -> int:
    return int(conn.execute(text("SELECT min(id) FROM users")).scalar_one())


def test_new_demand_mw_targets_are_refused(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = su(client, conn, seed)
    for b in (
        body(spec=COLUMN_DEMAND),
        body(source_semantics="MEASURED", spec=COLUMN_DEMAND),
        body(name="lin", source_semantics="DERIVED", spec=LINEAR_WITH_DEMAND),
    ):
        r = client.post(f"{API}/target-definitions", json=b, headers=h)
        assert r.status_code == 422 and REASON in r.text, r.text


def test_a_draft_cannot_be_edited_into_a_demand_mw_target(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = su(client, conn, seed)
    t = client.post(f"{API}/target-definitions", json=body(), headers=h).json()
    r = client.patch(f"{API}/target-definitions/{t['id']}", json={"spec": COLUMN_DEMAND}, headers=h)
    assert r.status_code == 422 and REASON in r.text
    assert (
        client.get(f"{API}/target-definitions/{t['id']}", headers=h).json()["spec"]["column"]
        == "received_from_grid_mw"
    )


def test_an_existing_demand_mw_draft_cannot_be_approved_but_stays_readable(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = su(client, conn, seed)
    for i, spec in enumerate((COLUMN_DEMAND, LINEAR_WITH_DEMAND)):
        tid = _legacy_target(seed, _any_user(conn), spec, name=f"legacy{i}")
        got = client.get(f"{API}/target-definitions/{tid}", headers=h)
        assert (
            got.status_code == 200 and got.json()["spec"] == spec
        )  # an old row is still listed and shown
        r = client.post(f"{API}/target-definitions/{tid}/approve", json=APPROVE, headers=h)
        assert r.status_code == 422 and REASON in r.text
        assert client.get(f"{API}/target-definitions/{tid}", headers=h).json()["status"] == "DRAFT"
    # the fix is an edit to the official formula, after which approval works as before
    tid = _legacy_target(seed, _any_user(conn), COLUMN_DEMAND, name="legacy_fixed")
    fixed = client.patch(
        f"{API}/target-definitions/{tid}",
        json={"source_semantics": "DERIVED", "spec": OFFICIAL_DEMAND_SPEC},
        headers=h,
    )
    assert fixed.status_code == 200, fixed.text
    assert (
        client.post(f"{API}/target-definitions/{tid}/approve", json=APPROVE, headers=h).json()[
            "status"
        ]
        == "APPROVED"
    )


def test_an_already_approved_demand_mw_target_is_never_trained(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = su(client, conn, seed)
    pbs = seed.pbs(seed.zone())
    tid = _legacy_target(seed, _any_user(conn), COLUMN_DEMAND, status="APPROVED")
    r = client.post(
        f"{API}/training-runs", json={"target_definition_id": tid, "pbs_id": pbs}, headers=h
    )
    assert r.status_code == 409 and REASON in r.text, r.text
    assert (
        conn.execute(
            text("SELECT count(*) FROM ml_training_runs WHERE target_definition_id = :t"),
            {"t": tid},
        ).scalar_one()
        == 0
    )


def test_data_quality_exploration_refuses_demand_mw(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, _ = dq_world(seed)
    h = su(client, conn, seed)
    tid = _legacy_target(seed, _any_user(conn), COLUMN_DEMAND)
    q = {
        "target_definition_id": tid,
        "date_from": "2026-01-10",
        "date_to": "2026-01-10",
        "pbs_id": pa,
        "hour_convention": "HOUR_BEGINNING",
    }
    r = client.get(f"{API}/data-quality", params=q, headers=h)
    assert r.status_code == 422 and REASON in r.text


def test_the_official_target_and_other_column_targets_still_work(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, _ = dq_world(seed)
    h = su(client, conn, seed)
    official = client.post(
        f"{API}/target-definitions",
        headers=h,
        json=body(
            name="OFFICIAL-demand",
            source_semantics="DERIVED",
            spec=OFFICIAL_DEMAND_SPEC,
            eligible_statuses=["APPROVED"],
        ),
    )
    assert official.status_code == 201, official.text
    assert (
        official.json()["status"] == "DRAFT" and official.json()["approved_by"] is None
    )  # never approved automatically
    for b in (
        body(name="grid", eligible_statuses=["APPROVED"]),
        body(
            name="loss",
            spec={"type": "COLUMN", "column": "loss_mw"},
            eligible_statuses=["APPROVED"],
        ),
    ):
        assert client.post(f"{API}/target-definitions", json=b, headers=h).status_code == 201
    q = {
        "target_definition_id": official.json()["id"],
        "date_from": "2026-01-10",
        "date_to": "2026-01-10",
        "pbs_id": pa,
        "hour_convention": "HOUR_BEGINNING",
    }
    assert client.get(f"{API}/data-quality", params=q, headers=h).status_code == 200
