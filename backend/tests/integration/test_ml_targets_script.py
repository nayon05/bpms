"""scripts.ml_targets against a real PostgreSQL: the official target is prepared as a DRAFT (never approved), the DEMO target is moved
onto the official formula only while it is a DRAFT, both idempotently and audited."""

import json

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from app.ml.target import OFFICIAL_DEMAND_SPEC
from scripts import ml_targets as mt
from tests.integration.conftest import Seed
from tests.integration.helpers import make_user


def S(conn: Connection) -> Session:
    return Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)


def _demo(seed: Seed, uid: int, status: str = "DRAFT") -> int:
    tid = seed.one(
        "INSERT INTO ml_target_definitions (name, version, description, source_semantics, spec, feeder_aggregation, "
        "eligible_statuses, created_by) VALUES (:n, 1, 'DEMO ONLY: synthetic operator-entered demand', 'OPERATOR_ENTERED', "
        "CAST(:s AS jsonb), 'SUM', CAST(:e AS text[]), :u) RETURNING id",
        n=mt.DEMO_NAME,
        s=json.dumps({"type": "COLUMN", "column": "demand_mw"}),
        e=["APPROVED"],
        u=uid,
    )
    if status == "APPROVED":
        seed.one(
            "UPDATE ml_target_definitions SET status = 'APPROVED', hour_convention = 'HOUR_BEGINNING', approved_by = :u, "
            "approved_at = now(), approval_note = 'Demo approval before DEM-1' WHERE id = :t RETURNING id",
            u=uid,
            t=tid,
        )
    return tid


def _row(conn: Connection, tid: int):  # type: ignore[no-untyped-def]
    return conn.execute(
        text(
            "SELECT status, source_semantics, spec, approved_by FROM ml_target_definitions WHERE id = :t"
        ),
        {"t": tid},
    ).one()


def test_official_target_is_created_as_a_draft_once(conn: Connection, seed: Seed) -> None:
    uid = make_user(conn, seed, "su@example.test", "SUPER_ADMIN")
    with S(conn) as db:
        p = mt._actor(db, "su@example.test", None)
        assert mt.official(db, p, apply=False).startswith("would create")
        assert (
            conn.execute(
                text("SELECT count(*) FROM ml_target_definitions WHERE name = :n"),
                {"n": mt.OFFICIAL_NAME},
            ).scalar_one()
            == 0
        )
        assert mt.official(db, p, apply=True).startswith("created")
        assert mt.official(db, p, apply=True).startswith("unchanged")  # idempotent
    ((tid, status, sem, spec, approved_by, created_by),) = conn.execute(
        text(
            "SELECT id, status, source_semantics, spec, approved_by, created_by FROM ml_target_definitions WHERE name = :n"
        ),
        {"n": mt.OFFICIAL_NAME},
    ).all()
    assert (status, sem, spec, approved_by, created_by) == (
        "DRAFT",
        "DERIVED",
        OFFICIAL_DEMAND_SPEC,
        None,
        uid,
    )
    assert (
        conn.execute(
            text(
                "SELECT count(*) FROM audit_logs WHERE action = 'target.create' AND entity_id = :t "
                "AND user_agent = 'cli:ml_targets'"
            ),
            {"t": str(tid)},
        ).scalar_one()
        == 1
    )


def test_demo_target_moves_to_the_official_formula_only_as_a_draft(
    conn: Connection, seed: Seed
) -> None:
    uid = make_user(conn, seed, "su@example.test", "SUPER_ADMIN")
    tid = _demo(seed, uid)
    with S(conn) as db:
        p = mt._actor(db, None, tid)  # the creator of the target acts
        assert p.user_id == uid
        assert mt.demo(db, p, apply=False).startswith("would edit")
        assert _row(conn, tid).spec == {
            "type": "COLUMN",
            "column": "demand_mw",
        }  # a dry run writes nothing
        assert mt.demo(db, p, apply=True).startswith("edited")
        assert mt.demo(db, p, apply=True).startswith("unchanged")  # idempotent
    status, sem, spec, approved_by = _row(conn, tid)
    assert (status, sem, spec, approved_by) == (
        "DRAFT",
        "DERIVED",
        OFFICIAL_DEMAND_SPEC,
        None,
    )  # never approved by the script
    assert (
        conn.execute(
            text(
                "SELECT count(*) FROM audit_logs WHERE action = 'target.update' AND entity_id = :t"
            ),
            {"t": str(tid)},
        ).scalar_one()
        == 1
    )


def test_an_approved_demo_target_is_never_edited(conn: Connection, seed: Seed) -> None:
    uid = make_user(conn, seed, "su@example.test", "SUPER_ADMIN")
    tid = _demo(seed, uid, status="APPROVED")
    with S(conn) as db:
        assert mt.demo(db, mt._actor(db, None, tid), apply=True).startswith("refused")
    assert _row(conn, tid).spec == {"type": "COLUMN", "column": "demand_mw"}


def test_the_actor_must_be_active_and_allowed_to_manage_targets(
    conn: Connection, seed: Seed
) -> None:
    pbs = seed.pbs(seed.zone())
    make_user(conn, seed, "op@example.test", "PBS_OPERATOR", pbs)
    make_user(conn, seed, "gone@example.test", "SUPER_ADMIN", active=False)
    with S(conn) as db:
        for email in ("op@example.test", "gone@example.test", "nobody@example.test"):
            with pytest.raises(SystemExit):
                mt._actor(db, email, None)
