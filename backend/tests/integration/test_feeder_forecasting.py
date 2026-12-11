"""GF (0040): per-feeder training runs, models and forecasts on a real PostgreSQL, with SYNTHETIC entries created by the test.

A feeder is reassigned between two PBS inside its history; the worker trains ONE feeder model over both assignments, the model is
promoted (test-only lenient criteria), the scheduler forecasts it, and the PBS paths never see any of it."""

import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.exceptions import Conflict, Invalid, NotFound
from app.features.forecasting import forecast_service, models_service
from app.features.forecasting import registry_service as reg
from app.features.users.repository import load_principal
from app.jobs.scheduler import schedule_forecasts
from app.jobs.states import JobType
from app.ml.acceptance import AcceptanceCriteria
from app.shared.pagination import PageParams
from tests.integration.conftest import Seed, expect_db_error
from tests.integration.helpers import make_user
from tests.integration.ml_helpers import (
    approved_target,
    declare_holiday_coverage,
    model_version,
    settings_with_tmp_artifacts,
    training_run,
)
from tests.unit.synth import make_series
from workers.main import process_one

CTX = RequestContext()
OVERRIDES = {"max_folds": 2, "horizons": [1, 6, 24], "min_train_rows": 200}
LENIENT = AcceptanceCriteria(-1000.0, 1000.0, 1, 1, (1, 24))  # TEST ONLY values


def S(conn: Connection) -> Session:
    return Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)


def sf(conn: Connection):  # type: ignore[no-untyped-def]
    return lambda: S(conn)


def principal(conn: Connection, seed: Seed, email: str, role: str, pbs: int | None = None):  # type: ignore[no-untyped-def]
    uid = make_user(conn, seed, email, role, pbs)
    with S(conn) as db:
        return uid, load_principal(db, uid)


def reassigned_feeder(conn: Connection, seed: Seed, uid: int, days: int = 70):  # type: ignore[no-untyped-def]
    """One feeder of Grid G, assigned to PBS A, then (from the middle of its history) to PBS B, with `days` of hourly APPROVED
    entries ending at the last completed local hour, each under the assignment in force on its date."""
    zone = seed.zone("ZF")
    pa, pb = seed.pbs(zone, "PA"), seed.pbs(zone, "PB")
    feeder = seed.feeder(seed.grid("GF"), "FX")
    end = datetime.now(ZoneInfo("Asia/Dhaka")).replace(
        minute=0, second=0, microsecond=0
    ) - timedelta(hours=1)
    idx = pd.date_range(end=end, periods=days * 24, freq="h")
    switch = idx[0].date() + timedelta(days=days // 2)
    a1 = seed.assignment(feeder, pa, "2020-01-01", str(switch - timedelta(days=1)))
    a2 = seed.assignment(feeder, pb, str(switch))
    values = make_series(days=days, seed=37).to_numpy()
    rows = [
        dict(
            a=a1 if ts.date() < switch else a2,
            f=feeder,
            p=pa if ts.date() < switch else pb,
            d=ts.date(),
            h=ts.hour,
            u=uid,
            v=round(float(v), 3),
        )
        for ts, v in zip(idx, values, strict=True)
    ]
    conn.execute(
        text(
            "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, "
            "entered_by, received_from_grid_mw, status) VALUES (:a, :f, :p, :d, :h, :u, :v, 'APPROVED')"
        ),
        rows,
    )
    return pa, pb, feeder, switch, idx


def test_a_row_names_exactly_one_subject_and_feeder_uniqueness_holds(
    seed: Seed, conn: Connection
) -> None:
    settings = settings_with_tmp_artifacts()
    uid = make_user(conn, seed, "s@example.test", "SUPER_ADMIN")
    pbs = seed.pbs(seed.zone("Z1"), "P1")
    feeder = seed.feeder(seed.grid("G1"), "F1")
    target = approved_target(seed, uid)
    ins = (
        "INSERT INTO ml_training_runs (target_definition_id, pbs_id, feeder_id, status, requested_by, date_from, "
        "date_to, model_name) VALUES (:t, :p, :f, 'QUEUED', :u, '2026-01-01', '2026-02-01', 'hist_gbr')"
    )
    p = {"t": target, "u": uid}
    assert "ck_run_one_subject" in expect_db_error(conn, ins, {**p, "p": None, "f": None})
    assert "ck_run_one_subject" in expect_db_error(conn, ins, {**p, "p": pbs, "f": feeder})
    conn.execute(text(ins), {**p, "p": None, "f": feeder})
    assert "uq_one_open_feeder_run" in expect_db_error(conn, ins, {**p, "p": None, "f": feeder})
    conn.execute(
        text(ins), {**p, "p": pbs, "f": None}
    )  # a PBS run of the same target is independent

    # one ACTIVE model per (target, feeder); a feeder model's subject is immutable (model guard, NULL-safe)
    m1 = model_version(seed, settings, target, pbs, uid)
    conn.execute(
        text(
            "UPDATE ml_training_runs SET pbs_id = NULL, feeder_id = :f WHERE id = (SELECT training_run_id FROM ml_model_versions WHERE id = :m)"
        ),
        {"f": feeder, "m": m1},
    )
    assert "immutable" in expect_db_error(
        conn,
        "UPDATE ml_model_versions SET pbs_id = NULL, feeder_id = :f WHERE id = :m",
        {"f": feeder, "m": m1},
    )
    fm = (
        "INSERT INTO ml_model_versions (target_definition_id, feeder_id, training_run_id, algorithm, artifact_path, "
        "artifact_sha256, artifact_format, feature_spec, hyperparameters, dataset_hash, data_cutoff, evaluation, status, "
        "promoted_by, promoted_at, acceptance) VALUES (:t, :f, :r, 'hist_gbr', 'x/y.joblib', :sha, 'joblib_sklearn', "
        "CAST('{}' AS jsonb), CAST('{}' AS jsonb), :dh, now(), CAST('{}' AS jsonb), 'ACTIVE', :u, now(), "
        "CAST('{\"passed\": true}' AS jsonb)) RETURNING id"
    )
    r1, r2 = training_run(seed, target, pbs, uid), training_run(seed, target, pbs, uid)
    conn.execute(
        text("UPDATE ml_training_runs SET pbs_id = NULL, feeder_id = :f WHERE id IN (:a, :b)"),
        {"f": feeder, "a": r1, "b": r2},
    )
    fid = conn.execute(
        text(fm), {"t": target, "f": feeder, "r": r1, "sha": "c" * 64, "dh": "d" * 64, "u": uid}
    ).scalar_one()
    assert "uq_one_active_feeder_model" in expect_db_error(
        conn, fm, {"t": target, "f": feeder, "r": r2, "sha": "c" * 64, "dh": "d" * 64, "u": uid}
    )
    # forecasts: one subject, and idempotent per (feeder, model, origin, horizon)
    fc = (
        "INSERT INTO power_forecasts (pbs_id, feeder_id, target_definition_id, model_version_id, forecast_origin, target_ts, "
        "horizon_hours, predicted_mw, input_cutoff, data_quality_status) VALUES (:p, :f, :t, :m, "
        "'2026-01-01T00:00:00+00', '2026-01-01T01:00:00+00', 1, 5, now(), 'OK')"
    )
    q = {"t": target, "m": fid}
    assert "ck_forecast_one_subject" in expect_db_error(conn, fc, {**q, "p": pbs, "f": feeder})
    conn.execute(text(fc), {**q, "p": None, "f": feeder})
    assert "uq_feeder_forecast_idempotent" in expect_db_error(
        conn, fc, {**q, "p": None, "f": feeder}
    )


def test_granting_grid_read_to_the_viewer_role_never_revokes_its_pbs_grants(
    seed: Seed, conn: Connection
) -> None:
    """0040 replaced the 0039 revocation trigger with a read-only list that includes forecast:grid_read."""
    pbs = seed.pbs(seed.zone("Z1"), "P1")
    vid = make_user(conn, seed, "v@example.test", "REB_REPORT_VIEWER")
    conn.execute(
        text(
            "INSERT INTO report_viewer_pbs_grants (user_id, pbs_id, reason) VALUES (:u, :p, 'regional audit')"
        ),
        {"u": vid, "p": pbs},
    )
    link = (
        "FROM role_permissions rp USING roles r, permissions p WHERE rp.role_id = r.id AND rp.permission_id = p.id "
        "AND r.name = 'REB_REPORT_VIEWER' AND p.code = :c"
    )
    conn.execute(text("DELETE " + link), {"c": "forecast:grid_read"})
    conn.execute(
        text(
            "INSERT INTO role_permissions (role_id, permission_id) SELECT r.id, p.id FROM roles r, permissions p "
            "WHERE r.name = 'REB_REPORT_VIEWER' AND p.code = 'forecast:grid_read'"
        )
    )
    open_grants = (
        "SELECT count(*) FROM report_viewer_pbs_grants WHERE user_id = :u AND revoked_at IS NULL"
    )
    assert conn.execute(text(open_grants), {"u": vid}).scalar_one() == 1
    conn.execute(  # control: a write permission still revokes them
        text(
            "INSERT INTO role_permissions (role_id, permission_id) SELECT r.id, p.id FROM roles r, permissions p "
            "WHERE r.name = 'REB_REPORT_VIEWER' AND p.code = 'entries:write'"
        )
    )
    assert conn.execute(text(open_grants), {"u": vid}).scalar_one() == 0


def test_a_feeder_is_trained_across_its_reassignment_and_forecasts_only_for_the_pbs_it_serves_now(
    seed: Seed, conn: Connection
) -> None:
    settings = settings_with_tmp_artifacts()
    uid, su = principal(conn, seed, "su@example.test", "SUPER_ADMIN")
    pa, pb, feeder, switch, idx = reassigned_feeder(conn, seed, uid)
    target = approved_target(seed, uid)
    declare_holiday_coverage(conn)

    with S(conn) as db:
        with pytest.raises(Invalid):  # exactly one subject
            reg.request_training(
                db, CTX, su, settings, target_definition_id=target, pbs_id=pa, feeder_id=feeder
            )
        with pytest.raises(Invalid):
            reg.request_training(db, CTX, su, settings, target_definition_id=target, pbs_id=None)
        with pytest.raises(NotFound):
            reg.request_training(
                db, CTX, su, settings, target_definition_id=target, pbs_id=None, feeder_id=10**9
            )
        run = reg.request_training(
            db,
            CTX,
            su,
            settings,
            target_definition_id=target,
            pbs_id=None,
            feeder_id=feeder,
            eval_overrides=OVERRIDES,
        )
        run_id = run.id
        with pytest.raises(Conflict):  # one open run per (target, feeder)
            reg.request_training(
                db, CTX, su, settings, target_definition_id=target, pbs_id=None, feeder_id=feeder
            )
    audit = conn.execute(
        text(
            "SELECT new_values FROM audit_logs WHERE action = 'model.train_requested' AND entity_id = :r"
        ),
        {"r": str(run_id)},
    ).scalar_one()
    assert audit["feeder_id"] == feeder and audit["pbs_id"] is None

    assert process_one(sf(conn), "w-train", settings, [JobType.TRAIN], heartbeat=False) is True
    status, error, quality = conn.execute(
        text("SELECT status, error, quality FROM ml_training_runs WHERE id = :r"), {"r": run_id}
    ).one()
    assert status == "SUCCEEDED", f"training run {status}: {error}"
    assert len(quality) == 1 and quality[0]["feeder_id"] == feeder
    assert quality[0]["coverage_change_dates"] == [
        switch.isoformat()
    ]  # the reassignment is visible, not hidden
    mid, mpbs, mfeeder, rel = conn.execute(
        text(
            "SELECT id, pbs_id, feeder_id, artifact_path FROM ml_model_versions WHERE training_run_id = :r"
        ),
        {"r": run_id},
    ).one()
    assert (mpbs, mfeeder) == (None, feeder) and rel.startswith(f"{target}/feeder-{feeder}/")

    with S(conn) as db:
        assert reg.promote_model(db, CTX, su, settings, mid, LENIENT).status == "ACTIVE"
        assert schedule_forecasts(db, datetime.now(UTC)) == 1
        db.commit()
    assert process_one(sf(conn), "w-fc", settings, [JobType.FORECAST], heartbeat=False) is True
    rows = conn.execute(
        text(
            "SELECT pbs_id, feeder_id, horizon_hours, forecast_origin FROM power_forecasts ORDER BY horizon_hours"
        )
    ).all()
    assert [(r[0], r[1], r[2]) for r in rows] == [
        (None, feeder, 1),
        (None, feeder, 6),
        (None, feeder, 24),
    ]
    assert all(
        r[3] == idx[-1] for r in rows
    )  # origin = the last observed hour of the FEEDER (under PBS B)

    # GF-10 / GF-11: the forecast hours fall after the switch, so they belong to PBS B only; PBS A (its former PBS) gets nothing
    with S(conn) as db:
        now_b = forecast_service.get_pbs_forecast(
            db, su, settings, pb, target_definition_id=None, horizon=None
        )
        assert now_b.availability == "OK" and [p.horizon_hours for p in now_b.points] == [1, 6, 24]
        assert all(
            p.status == "COMPLETE"
            and [(x.feeder_id, x.pbs_id) for x in p.sources] == [(feeder, pb)]
            for p in now_b.points
        )
        before_a = forecast_service.get_pbs_forecast(
            db, su, settings, pa, target_definition_id=None, horizon=None
        )
        assert before_a.availability == "NO_ACTIVE_MODEL" and before_a.points == []
        # PBS model listings (retired PBS-level models) never include the feeder model
        listed, total = models_service.list_models(
            db,
            su,
            PageParams(limit=50, offset=0),
            pbs_id=pa,
            status=None,
            target_definition_id=None,
        )
        assert total == 0 and listed == []
        everything, _ = models_service.list_models(
            db,
            su,
            PageParams(limit=50, offset=0),
            pbs_id=None,
            status=None,
            target_definition_id=None,
        )
        assert [(m.pbs_id, m.feeder_id) for m in everything] == [
            (None, feeder)
        ]  # ALL scope: listed with its subject

    # a non-ALL account never sees a feeder model or run (GF-8 reasoning)
    _, viewer = principal(conn, seed, "pv@example.test", "PBS_REPORT_VIEWER", pb)
    with S(conn) as db:
        with pytest.raises(NotFound):
            reg.get_model(db, viewer, mid)
        with pytest.raises(NotFound):
            reg.get_run(db, viewer, run_id)
        listed, total = models_service.list_models(
            db,
            viewer,
            PageParams(limit=50, offset=0),
            pbs_id=None,
            status=None,
            target_definition_id=None,
        )
        assert total == 0


def test_promoting_a_feeder_model_archives_only_that_feeders_active_model(
    seed: Seed, conn: Connection
) -> None:
    """The ACTIVE model to supersede is looked up by the SAME subject (a NULL pbs_id must not match every feeder model)."""
    settings = settings_with_tmp_artifacts()
    uid, su = principal(conn, seed, "su@example.test", "SUPER_ADMIN")
    pbs = seed.pbs(seed.zone("Z1"), "P1")
    g = seed.grid("G1")
    f1, f2 = seed.feeder(g, "F1"), seed.feeder(g, "F2")
    target = approved_target(seed, uid)

    def feeder_model(feeder: int, status: str) -> int:
        mid = model_version(seed, settings, target, pbs, uid, status="CANDIDATE")
        # move run + model to the feeder subject (test setup only; the guard forbids it for models, so disable it briefly)
        conn.execute(text("ALTER TABLE ml_model_versions DISABLE TRIGGER trg_model_guard"))
        conn.execute(
            text("UPDATE ml_model_versions SET pbs_id = NULL, feeder_id = :f WHERE id = :m"),
            {"f": feeder, "m": mid},
        )
        conn.execute(text("ALTER TABLE ml_model_versions ENABLE TRIGGER trg_model_guard"))
        if status == "ACTIVE":
            with S(conn) as db:
                reg.promote_model(db, CTX, su, settings, mid, LENIENT)
        return mid

    active_f1 = feeder_model(f1, "ACTIVE")
    candidate_f2 = feeder_model(f2, "CANDIDATE")
    with S(conn) as db:
        promoted = reg.promote_model(db, CTX, su, settings, candidate_f2, LENIENT)
        assert promoted.supersedes_id is None
    statuses = dict(
        conn.execute(
            text("SELECT id, status FROM ml_model_versions WHERE id IN (:a, :b)"),
            {"a": active_f1, "b": candidate_f2},
        ).all()
    )
    assert statuses == {active_f1: "ACTIVE", candidate_f2: "ACTIVE"}  # f1's model untouched
    assert json.dumps(sorted(statuses.values())) == '["ACTIVE", "ACTIVE"]'
