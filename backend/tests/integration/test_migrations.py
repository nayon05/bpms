"""Run on a THROWAWAY database: downgrades to base then upgrades again."""

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect

from app.database import Base
from app.models import *  # noqa: F403 - registers every ORM table on Base.metadata
from tests.integration.conftest import URL, alembic_config


def test_upgrade_downgrade_upgrade(migrated: None) -> None:
    cfg = alembic_config()
    command.downgrade(cfg, "base")
    engine = create_engine(URL)  # type: ignore[arg-type]
    assert "zones" not in inspect(engine).get_table_names()
    command.upgrade(cfg, "head")
    assert "audit_logs" in inspect(engine).get_table_names()
    engine.dispose()


def test_orm_matches_database_columns(migrated: None) -> None:
    engine = create_engine(URL)  # type: ignore[arg-type]
    insp = inspect(engine)
    for table in Base.metadata.sorted_tables:
        db_cols = {c["name"] for c in insp.get_columns(table.name)}
        assert {c.name for c in table.columns} == db_cols, f"drift in {table.name}"
    engine.dispose()


def test_0039_downgrade_refuses_while_a_reb_account_exists_and_never_deletes_it(
    migrated: None,
) -> None:
    """Rollback never silently removes users or access: with a committed REB account, downgrading below 0039 is refused."""
    import pytest
    from sqlalchemy import text

    cfg = alembic_config()
    engine = create_engine(URL)  # type: ignore[arg-type]
    try:
        with engine.begin() as c:
            uid = c.execute(
                text(
                    "INSERT INTO users (email, full_name, password_hash, organization_id) SELECT "
                    "'reb.downgrade@example.test', 'T', 'h', id FROM organizations WHERE code = 'BREB' RETURNING id"
                )
            ).scalar_one()
            c.execute(
                text(
                    "INSERT INTO user_roles (user_id, role_id) SELECT :u, id FROM roles WHERE name = 'REB_OPERATOR'"
                ),
                {"u": uid},
            )
        with pytest.raises(RuntimeError, match="REB role"):
            command.downgrade(cfg, "0038")
        with engine.connect() as c:
            head = ScriptDirectory.from_config(cfg).get_current_head()
            assert (  # refused as a whole: the database is still at the head it started from
                c.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == head
            )
            assert (
                c.execute(text("SELECT count(*) FROM users WHERE id = :u"), {"u": uid}).scalar_one()
                == 1
            )
    finally:
        with engine.begin() as c:
            c.execute(text("DELETE FROM users WHERE email = 'reb.downgrade@example.test'"))
    command.downgrade(cfg, "0038")  # without REB accounts the downgrade is clean ...
    with engine.connect() as c:
        assert (
            c.execute(text("SELECT count(*) FROM roles WHERE name = 'REPORT_VIEWER'")).scalar_one()
            == 1
        )
        assert "organizations" not in inspect(engine).get_table_names()
    command.upgrade(cfg, "head")  # ... and repeatable
    engine.dispose()


def test_0039_refuses_to_upgrade_while_another_role_holds_a_permission_that_becomes_reserved(
    migrated: None,
) -> None:
    """Marking a permission reserved would silently take it away from that role: 0039 refuses and changes nothing."""
    import pytest
    from sqlalchemy import text

    cfg = alembic_config()
    command.downgrade(cfg, "0038")
    engine = create_engine(URL)  # type: ignore[arg-type]
    sql = (
        "FROM role_permissions WHERE role_id = (SELECT id FROM roles WHERE name = 'PBS_ADMIN') "
        "AND permission_id = (SELECT id FROM permissions WHERE code = 'audit:read')"
    )
    try:
        with engine.begin() as c:
            c.execute(
                text(
                    "INSERT INTO role_permissions (role_id, permission_id) SELECT r.id, p.id FROM roles r, permissions p "
                    "WHERE r.name = 'PBS_ADMIN' AND p.code = 'audit:read'"
                )
            )
        with pytest.raises(RuntimeError, match="becomes Super Admin reserved"):
            command.upgrade(cfg, "0039")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0038"
            assert (
                c.execute(text("SELECT count(*) " + sql)).scalar_one() == 1
            )  # nothing was taken away
    finally:
        with engine.begin() as c:
            c.execute(text("DELETE " + sql))
        command.upgrade(cfg, "head")
        engine.dispose()


def test_0041_feeder_drift_checks_keep_their_subject_and_block_a_downgrade(migrated: None) -> None:
    """0041: a feeder drift check has exactly one subject, its feeder can never change, and while one exists the downgrade is
    refused as a whole (drift history is never deleted)."""
    import pytest
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    cfg = alembic_config()
    engine = create_engine(URL)  # type: ignore[arg-type]
    made: dict[str, int] = {}
    try:
        with engine.begin() as c:
            made["user"] = c.execute(
                text(
                    "INSERT INTO users (email, full_name, password_hash) VALUES ('drift.0041@example.test', 'T', 'h') "
                    "RETURNING id"
                )
            ).scalar_one()
            c.execute(  # every account holds exactly one role (B9)
                text(
                    "INSERT INTO user_roles (user_id, role_id) SELECT :u, id FROM roles WHERE name = 'SUPER_ADMIN'"
                ),
                {"u": made["user"]},
            )
            made["grid"] = c.execute(
                text("INSERT INTO grids (code, name) VALUES ('G0041', 'G0041') RETURNING id")
            ).scalar_one()
            made["feeder"] = c.execute(
                text(
                    "INSERT INTO feeders (grid_id, code, name) VALUES (:g, 'F0041', 'F0041') RETURNING id"
                ),
                {"g": made["grid"]},
            ).scalar_one()
            made["target"] = c.execute(
                text(
                    "INSERT INTO ml_target_definitions (name, version, description, source_semantics, spec, "
                    "feeder_aggregation, eligible_statuses, created_by) VALUES ('t0041', 1, 'a long enough description', "
                    '\'OPERATOR_ENTERED\', CAST(\'{"type": "COLUMN", "column": "received_from_grid_mw"}\' AS jsonb), '
                    "'SUM', ARRAY['APPROVED'], :u) RETURNING id"
                ),
                {"u": made["user"]},
            ).scalar_one()
            made["run"] = c.execute(
                text(
                    "INSERT INTO ml_training_runs (target_definition_id, feeder_id, status, requested_by, date_from, "
                    "date_to, model_name) VALUES (:t, :f, 'SUCCEEDED', :u, '2026-01-01', '2026-02-01', 'hist_gbr') "
                    "RETURNING id"
                ),
                {"t": made["target"], "f": made["feeder"], "u": made["user"]},
            ).scalar_one()
            made["model"] = c.execute(
                text(
                    "INSERT INTO ml_model_versions (target_definition_id, feeder_id, training_run_id, algorithm, "
                    "artifact_path, artifact_sha256, artifact_format, feature_spec, hyperparameters, dataset_hash, "
                    "data_cutoff, evaluation) VALUES (:t, :f, :r, 'hist_gbr', 'x/fake.joblib', :sha, 'joblib_sklearn', "
                    "CAST('{}' AS jsonb), CAST('{}' AS jsonb), :dh, now(), CAST('{}' AS jsonb)) RETURNING id"
                ),
                {
                    "t": made["target"],
                    "f": made["feeder"],
                    "r": made["run"],
                    "sha": "a" * 64,
                    "dh": "b" * 64,
                },
            ).scalar_one()
            ins = (
                "INSERT INTO model_drift_checks (model_version_id, target_definition_id, pbs_id, feeder_id, check_date, "
                "window_start, window_end, result_status, policy, detector_version, error) VALUES (:m, :t, NULL, :f, "
                "'2026-03-15', '2026-03-02', '2026-03-15', 'CHECK_FAILED', CAST('{}' AS jsonb), 'v', 'boom')"
            )
            c.execute(text(ins), {"m": made["model"], "t": made["target"], "f": made["feeder"]})
        with engine.begin() as c, pytest.raises(DBAPIError, match="ck_drift_one_subject"):
            c.execute(text(ins.replace(":f,", "NULL,")), {"m": made["model"], "t": made["target"]})
        with (
            engine.begin() as c,
            pytest.raises(DBAPIError, match="identity of a check cannot change"),
        ):
            c.execute(
                text(
                    "UPDATE model_drift_checks SET feeder_id = NULL, pbs_id = NULL WHERE model_version_id = :m"
                ),
                {"m": made["model"]},
            )
        with pytest.raises(RuntimeError, match="0041 refused"):
            command.downgrade(cfg, "0040")
        with engine.connect() as c:
            head = ScriptDirectory.from_config(cfg).get_current_head()
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == head
            assert (
                c.execute(
                    text("SELECT count(*) FROM model_drift_checks WHERE feeder_id IS NOT NULL")
                ).scalar_one()
                == 1
            )
    finally:  # test-only cleanup of this throwaway database (the guards forbid deleting drift checks and models)
        with engine.begin() as c:
            c.execute(text("ALTER TABLE model_drift_checks DISABLE TRIGGER trg_drift_check_guard"))
            c.execute(
                text("DELETE FROM model_drift_checks WHERE model_version_id = :m"),
                {"m": made.get("model", 0)},
            )
            c.execute(text("ALTER TABLE model_drift_checks ENABLE TRIGGER trg_drift_check_guard"))
            c.execute(text("ALTER TABLE ml_model_versions DISABLE TRIGGER trg_model_guard"))
            c.execute(
                text("DELETE FROM ml_model_versions WHERE id = :m"), {"m": made.get("model", 0)}
            )
            c.execute(text("ALTER TABLE ml_model_versions ENABLE TRIGGER trg_model_guard"))
            c.execute(text("DELETE FROM ml_training_runs WHERE id = :r"), {"r": made.get("run", 0)})
            c.execute(
                text("DELETE FROM ml_target_definitions WHERE id = :t"),
                {"t": made.get("target", 0)},
            )
            c.execute(text("DELETE FROM feeders WHERE id = :f"), {"f": made.get("feeder", 0)})
            c.execute(text("DELETE FROM grids WHERE id = :g"), {"g": made.get("grid", 0)})
            c.execute(text("DELETE FROM users WHERE id = :u"), {"u": made.get("user", 0)})
    command.downgrade(cfg, "0039")  # without feeder rows both GF migrations step down cleanly ...
    with engine.connect() as c:
        assert "feeder_id" not in {
            col["name"] for col in inspect(c).get_columns("model_drift_checks")
        }
    command.upgrade(cfg, "head")  # ... and back up
    engine.dispose()
