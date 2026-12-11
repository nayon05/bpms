"""Forecast/model-version constraints and registry service flows against a real PostgreSQL."""

from datetime import date

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.exceptions import Conflict, Forbidden, Invalid, NotFound
from app.features.forecasting import registry_service as reg
from app.features.users.repository import load_principal
from app.ml.acceptance import AcceptanceCriteria
from tests.integration.conftest import Seed, expect_db_error
from tests.integration.helpers import make_user
from tests.integration.ml_helpers import (
    approved_target,
    model_version,
    settings_with_tmp_artifacts,
    training_run,
)

LENIENT = AcceptanceCriteria(
    min_relative_wape_improvement_pct=-1000.0,
    max_abs_bias_pct=1000.0,
    min_folds=1,
    min_test_rows=1,
    required_horizons=(1, 24),
)  # TEST ONLY values
CTX = RequestContext()


def S(conn: Connection) -> Session:
    return Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)


def world(seed: Seed):  # type: ignore[no-untyped-def]
    z = seed.zone()
    p = seed.pbs(z)
    u = seed.user()
    return p, u, approved_target(seed, u), settings_with_tmp_artifacts()


def feeder_of(seed: Seed, p: int) -> int:
    """GF-11: promotion and rollback apply to FEEDER models; the feeder is assigned to the world's PBS."""
    f = seed.feeder(seed.grid("GR"), "FR")
    seed.assignment(f, p, "2025-01-01")
    return f


# ---- forecasts: constraints ---------------------------------------------------------------------
FC = (
    "INSERT INTO power_forecasts (pbs_id, target_definition_id, model_version_id, forecast_origin, target_ts, "
    "horizon_hours, predicted_mw, lower_mw, upper_mw, input_cutoff, data_quality_status) VALUES "
    "(:p, :t, :m, CAST(:o AS timestamptz), CAST(:ts AS timestamptz), :h, :v, :lo, :up, now(), :q)"
)


def fc(**kw):  # type: ignore[no-untyped-def]
    base = dict(
        o="2026-01-01T10:00:00+06", ts="2026-01-01T11:00:00+06", h=1, v=10, lo=None, up=None, q="OK"
    )
    base.update(kw)
    return base


def test_forecast_constraints(seed: Seed, conn: Connection) -> None:
    p, u, t, settings = world(seed)
    m = model_version(seed, settings, t, p, u, real_artifact=False)
    base = dict(p=p, t=t, m=m)
    conn.execute(text(FC), {**base, **fc()})
    # bounds without their level are refused (FC above has no interval_level column, so they arrive without one)
    assert "ck_forecast_interval_valid" in expect_db_error(
        conn, FC, {**base, **fc(h=2, ts="2026-01-01T12:00:00+06", lo=1, up=2)}
    )
    assert "ck_forecast_target" in expect_db_error(
        conn, FC, {**base, **fc(h=2, ts="2026-01-01T11:00:00+06")}
    )  # 10:00 + 2h != 11:00
    assert "uq_forecast_idempotent" in expect_db_error(conn, FC, {**base, **fc()})  # idempotent key
    expect_db_error(conn, FC, {**base, **fc(h=3, ts="2026-01-01T13:00:00+06", v=-1)})
    expect_db_error(conn, FC, {**base, **fc(h=25, ts="2026-01-02T11:00:00+06")})
    expect_db_error(conn, FC, {**base, **fc(h=4, ts="2026-01-01T14:00:00+06", q="GREAT")})
    conn.execute(
        text(FC), {**base, **fc(h=24, ts="2026-01-02T10:00:00+06")}
    )  # absolute-hour arithmetic ok


def test_model_version_constraints_and_lifecycle(seed: Seed, conn: Connection) -> None:
    p, u, t, settings = world(seed)
    a = model_version(seed, settings, t, p, u, real_artifact=False)
    run = training_run(seed, t, p, u)
    bad_path = (
        "INSERT INTO ml_model_versions (target_definition_id, pbs_id, training_run_id, algorithm, artifact_path, "
        "artifact_sha256, artifact_format, feature_spec, hyperparameters, dataset_hash, data_cutoff, evaluation) "
        "VALUES (:t, :p, :r, 'hist_gbr', :path, :sha, 'joblib_sklearn', CAST('{}' AS jsonb), CAST('{}' AS jsonb), "
        ":dh, now(), CAST('{}' AS jsonb))"
    )
    args = dict(t=t, p=p, r=run, sha="a" * 64, dh="b" * 64)
    for path in ("/etc/passwd", "../outside.joblib", "a/../../b"):
        expect_db_error(conn, bad_path, {**args, "path": path})
    expect_db_error(conn, bad_path, {**args, "path": "ok/model.joblib", "sha": "short"})
    # lifecycle
    assert "CANDIDATE to ARCHIVED" in expect_db_error(
        conn, "UPDATE ml_model_versions SET status='ARCHIVED' WHERE id=:a", {"a": a}
    )
    assert "ck_model_active_fields" in expect_db_error(
        conn, "UPDATE ml_model_versions SET status='ACTIVE' WHERE id=:a", {"a": a}
    )  # needs promotion fields
    conn.execute(
        text(
            "UPDATE ml_model_versions SET status='ACTIVE', promoted_by=:u, promoted_at=now(), "
            "acceptance=CAST('{\"passed\": true}' AS jsonb) WHERE id=:a"
        ),
        {"a": a, "u": u},
    )
    assert "evidence" in expect_db_error(
        conn, "UPDATE ml_model_versions SET artifact_sha256=:s WHERE id=:a", {"a": a, "s": "c" * 64}
    )
    expect_db_error(
        conn, "UPDATE ml_model_versions SET evaluation=CAST('{}' AS jsonb) WHERE id=:a", {"a": a}
    )
    expect_db_error(
        conn, "UPDATE ml_model_versions SET acceptance=CAST('{}' AS jsonb) WHERE id=:a", {"a": a}
    )  # only at promotion
    expect_db_error(conn, "DELETE FROM ml_model_versions WHERE id=:a", {"a": a})
    b = model_version(seed, settings, t, p, u, real_artifact=False)
    expect_db_error(
        conn,
        "UPDATE ml_model_versions SET status='ACTIVE', promoted_by=:u, promoted_at=now(), "
        "acceptance=CAST('{}' AS jsonb) WHERE id=:b",
        {"b": b, "u": u},
    )  # second ACTIVE
    conn.execute(text("UPDATE ml_model_versions SET status='REJECTED' WHERE id=:b"), {"b": b})
    expect_db_error(
        conn, "UPDATE ml_model_versions SET status='CANDIDATE' WHERE id=:b", {"b": b}
    )  # terminal


def test_open_training_run_is_unique_per_target_and_pbs(seed: Seed, conn: Connection) -> None:
    p, u, t, _ = world(seed)
    training_run(seed, t, p, u, status="QUEUED")
    expect_db_error(
        conn,
        "INSERT INTO ml_training_runs (target_definition_id, pbs_id, requested_by, date_from, date_to, "
        "model_name) VALUES (:t, :p, :u, '2026-01-01', '2026-02-01', 'hist_gbr')",
        {"t": t, "p": p, "u": u},
    )
    training_run(seed, t, p, u, status="SUCCEEDED")  # finished runs do not block new ones


# ---- registry service ------------------------------------------------------------------------------
def principal(conn: Connection, seed: Seed, role: str, email: str):  # type: ignore[no-untyped-def]
    uid = make_user(
        conn,
        seed,
        email,
        role,
        seed.pbs(seed.zone("ZX" + email[:3]), "X" + email[:3]) if role != "SUPER_ADMIN" else None,
    )
    with S(conn) as db:
        return load_principal(db, uid)


def test_promotion_requires_permission_target_artifact_and_passing_criteria(
    seed: Seed, conn: Connection
) -> None:
    p, u, t, settings = world(seed)
    su = principal(conn, seed, "SUPER_ADMIN", "su@example.test")
    admin = principal(conn, seed, "PBS_ADMIN", "ad@example.test")
    m = model_version(seed, settings, t, None, u, feeder_id=feeder_of(seed, p))
    with S(conn) as db:
        with pytest.raises(Forbidden):
            reg.promote_model(db, CTX, admin, settings, m, LENIENT)
        strict = AcceptanceCriteria(1000.0, 1000.0, 1, 1, (1,))
        with pytest.raises(Conflict) as e:
            reg.promote_model(db, CTX, su, settings, m, strict)
        assert "Acceptance criteria not met" in e.value.message and "improvement" in e.value.message
        too_few = AcceptanceCriteria(
            -1000.0, 1000.0, min_folds=99, min_test_rows=1, required_horizons=()
        )
        with pytest.raises(Conflict):
            reg.promote_model(db, CTX, su, settings, m, too_few)
        assert (
            db.execute(
                text("SELECT status FROM ml_model_versions WHERE id=:m"), {"m": m}
            ).scalar_one()
            == "CANDIDATE"
        )
        mv = reg.promote_model(db, CTX, su, settings, m, LENIENT)
        assert (
            mv.status == "ACTIVE"
            and mv.promoted_by == su.user_id
            and mv.acceptance["passed"] is True
        )
        with pytest.raises(Conflict):
            reg.promote_model(db, CTX, su, settings, m, LENIENT)  # already ACTIVE
    assert (
        conn.execute(
            text("SELECT count(*) FROM audit_logs WHERE action='model.promote'")
        ).scalar_one()
        == 1
    )


def test_promotion_is_blocked_by_retired_target_and_tampered_artifact(
    seed: Seed, conn: Connection
) -> None:
    from pathlib import Path

    p, u, t, settings = world(seed)
    su = principal(conn, seed, "SUPER_ADMIN", "su@example.test")
    m = model_version(seed, settings, t, None, u, feeder_id=feeder_of(seed, p))
    path = (
        Path(settings.artifact_dir)
        / conn.execute(
            text("SELECT artifact_path FROM ml_model_versions WHERE id=:m"), {"m": m}
        ).scalar_one()
    )
    original = path.read_bytes()
    path.write_bytes(original + b"tamper")
    with S(conn) as db:
        with pytest.raises(Conflict) as e:
            reg.promote_model(db, CTX, su, settings, m, LENIENT)
        assert "verification" in e.value.message
    path.write_bytes(original)
    conn.execute(
        text("UPDATE ml_target_definitions SET status='RETIRED', retired_at=now() WHERE id=:t"),
        {"t": t},
    )
    with S(conn) as db:
        with pytest.raises(Conflict) as e:
            reg.promote_model(db, CTX, su, settings, m, LENIENT)
        assert "RETIRED" in e.value.message


def test_supersede_and_rollback(seed: Seed, conn: Connection) -> None:
    p, u, t, settings = world(seed)
    su = principal(conn, seed, "SUPER_ADMIN", "su@example.test")
    f = feeder_of(seed, p)
    m1 = model_version(seed, settings, t, None, u, feeder_id=f)
    m2 = model_version(seed, settings, t, None, u, feeder_id=f)
    with S(conn) as db:
        with pytest.raises(Conflict):
            reg.rollback_model(db, CTX, su, settings, m1)  # not ACTIVE
        reg.promote_model(db, CTX, su, settings, m1, LENIENT)
        with pytest.raises(Conflict) as e:
            reg.rollback_model(db, CTX, su, settings, m1)
        assert "no previous version" in e.value.message
        reg.promote_model(db, CTX, su, settings, m2, LENIENT)  # supersedes m1 atomically
        rows = dict(
            db.execute(
                text("SELECT id, status FROM ml_model_versions WHERE id IN (:a, :b)"),
                {"a": m1, "b": m2},
            ).all()
        )
        assert rows == {m1: "ARCHIVED", m2: "ACTIVE"}
        assert (
            db.execute(
                text("SELECT supersedes_id FROM ml_model_versions WHERE id=:m"), {"m": m2}
            ).scalar_one()
            == m1
        )
        restored = reg.rollback_model(db, CTX, su, settings, m2)
        assert restored.id == m1 and restored.status == "ACTIVE" and restored.archive_reason is None
        rows = dict(
            db.execute(
                text("SELECT id, status FROM ml_model_versions WHERE id IN (:a, :b)"),
                {"a": m1, "b": m2},
            ).all()
        )
        assert rows == {m1: "ACTIVE", m2: "ARCHIVED"}
        assert (
            db.execute(
                text("SELECT archive_reason FROM ml_model_versions WHERE id=:m"), {"m": m2}
            ).scalar_one()
            == "ROLLED_BACK"
        )
    actions = {
        r[0]
        for r in conn.execute(
            text("SELECT action FROM audit_logs WHERE entity_type='ml_model_version'")
        )
    }
    assert {"model.promote", "model.rollback"} <= actions


def test_reject_and_cross_scope_reads(seed: Seed, conn: Connection) -> None:
    p, u, t, settings = world(seed)
    su = principal(conn, seed, "SUPER_ADMIN", "su@example.test")
    other_pbs_user = principal(
        conn, seed, "PBS_ADMIN", "ad@example.test"
    )  # belongs to a different PBS
    m = model_version(seed, settings, t, p, u)
    with S(conn) as db:
        with pytest.raises(Invalid):
            reg.reject_model(db, CTX, su, m, "no")
        assert reg.reject_model(db, CTX, su, m, "worse than baseline").status == "REJECTED"
        with pytest.raises(Conflict):
            reg.promote_model(db, CTX, su, settings, m, LENIENT)  # rejected models stay rejected
        assert reg.get_model(db, su, m).id == m
        with pytest.raises(NotFound):
            reg.get_model(db, other_pbs_user, m)  # another PBS cannot see it


def test_gf11_pbs_models_are_retired_refused_and_kept_unchanged(
    seed: Seed, conn: Connection
) -> None:
    """GF-11: no new PBS training, promotion or rollback; existing PBS models and their history stay exactly as they were."""
    p, u, t, settings = world(seed)
    su = principal(conn, seed, "SUPER_ADMIN", "su@example.test")
    cand = model_version(seed, settings, t, p, u)
    active = model_version(seed, settings, t, p, u, status="ACTIVE")
    before = conn.execute(
        text(
            "SELECT id, status, promoted_at, acceptance FROM ml_model_versions WHERE id IN (:a, :b) ORDER BY id"
        ),
        {"a": cand, "b": active},
    ).all()
    with S(conn) as db:
        with pytest.raises(Conflict, match="GF-11"):
            reg.promote_model(db, CTX, su, settings, cand, LENIENT)
        with pytest.raises(Conflict, match="GF-11"):
            reg.rollback_model(db, CTX, su, settings, active)
        with pytest.raises(Conflict, match="GF-11"):
            reg.request_training(
                db,
                CTX,
                su,
                settings,
                target_definition_id=t,
                pbs_id=p,
                date_from=date(2026, 1, 1),
                date_to=date(2026, 2, 1),
            )
        assert reg.get_model(db, su, active).status == "ACTIVE"  # still readable as history
    after = conn.execute(
        text(
            "SELECT id, status, promoted_at, acceptance FROM ml_model_versions WHERE id IN (:a, :b) ORDER BY id"
        ),
        {"a": cand, "b": active},
    ).all()
    assert before == after
    assert (
        conn.execute(
            text("SELECT count(*) FROM ml_training_runs WHERE pbs_id = :p AND status = 'QUEUED'"),
            {"p": p},
        ).scalar_one()
        == 0
    )
