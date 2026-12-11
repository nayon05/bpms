"""GF: per-feeder forecasting subjects and the `forecast:grid_read` permission.

Owner-approved (GF-1..GF-9, plan docs/reports/gf-feeder-forecasting-plan.md, 2026-12-11):

* A training run, a model version and a forecast now have exactly ONE subject: a PBS (`pbs_id`, as before) or a feeder
  (`feeder_id`, new). `pbs_id` becomes nullable and `ck_*_one_subject` requires exactly one of the two. Existing rows are all PBS
  rows and are not rewritten. Every PBS read filters on `pbs_id`, which a feeder row (pbs_id NULL) never matches.
* Uniqueness for feeder subjects: one open run and one ACTIVE model per (target, feeder); forecast idempotency per (feeder,
  model, origin, horizon). The PBS indexes stay as they are (a NULL pbs_id never collides).
* The model guard compares the subject with IS DISTINCT FROM (a NULL-safe comparison), so a model's subject stays immutable.
* `model_drift_checks` is NOT changed: the scheduled drift check covers PBS models only in this phase (plan section 2.3).
* New permission `forecast:grid_read` (GF-7) for SUPER_ADMIN, REB_ADMIN, REB_OPERATOR and REB_REPORT_VIEWER. The 0039 trigger
  that revokes report-viewer grants when their role gets a non-read permission is replaced FIRST with a read-only list that
  includes `forecast:grid_read`, so granting it never revokes a viewer's grants.

Downgrade REFUSES while any feeder run, model or forecast exists (it never deletes them); otherwise it restores 0039 exactly.

Revision ID: 0040
Revises: 0039
"""

from alembic import op

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None

READ_ONLY_0039 = (
    "master_data:read",
    "entries:read",
    "reports:read",
    "forecast:read",
    "forecast:zone_read",
)
READ_ONLY_0040 = (*READ_ONLY_0039, "forecast:grid_read")
GRID_ROLES = ("SUPER_ADMIN", "REB_ADMIN", "REB_OPERATOR", "REB_REPORT_VIEWER")
TABLES = ("ml_training_runs", "ml_model_versions", "power_forecasts")
SHORT = {"ml_training_runs": "run", "ml_model_versions": "model", "power_forecasts": "forecast"}


def _sql_list(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _widened(read_only: tuple[str, ...]) -> str:
    return f"""CREATE OR REPLACE FUNCTION trg_rvg_revoke_on_role_widened() RETURNS trigger AS $$
    BEGIN
      IF EXISTS (SELECT 1 FROM roles r WHERE r.id = NEW.role_id AND r.name = 'REB_REPORT_VIEWER')
         AND NOT EXISTS (SELECT 1 FROM permissions p WHERE p.id = NEW.permission_id AND p.code IN ({_sql_list(read_only)})) THEN
        UPDATE report_viewer_pbs_grants SET revoked_at = clock_timestamp(),
          revoke_reason = 'automatic: REB_REPORT_VIEWER role given a non-read permission'
        WHERE revoked_at IS NULL AND user_id IN (SELECT ur.user_id FROM user_roles ur WHERE ur.role_id = NEW.role_id);
      END IF;
      RETURN NULL;
    END $$ LANGUAGE plpgsql"""  # noqa: S608 - constant permission codes defined above


def _model_guard(subject_check: str) -> str:
    return f"""CREATE OR REPLACE FUNCTION trg_model_guard() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION USING MESSAGE = 'model versions cannot be deleted', ERRCODE = 'restrict_violation';
  END IF;
  IF NEW.target_definition_id <> OLD.target_definition_id OR {subject_check}
     OR NEW.training_run_id <> OLD.training_run_id OR NEW.algorithm <> OLD.algorithm
     OR NEW.artifact_path <> OLD.artifact_path OR NEW.artifact_sha256 <> OLD.artifact_sha256
     OR NEW.artifact_format <> OLD.artifact_format OR NEW.feature_spec IS DISTINCT FROM OLD.feature_spec
     OR NEW.hyperparameters IS DISTINCT FROM OLD.hyperparameters OR NEW.dataset_hash <> OLD.dataset_hash
     OR NEW.data_cutoff <> OLD.data_cutoff OR NEW.evaluation IS DISTINCT FROM OLD.evaluation THEN
    RAISE EXCEPTION USING MESSAGE = 'model version evidence (artifact, data, evaluation) is immutable',
      ERRCODE = 'check_violation';
  END IF;
  IF NEW.status <> OLD.status AND (OLD.status, NEW.status) NOT IN (
             ('ACTIVE', 'ARCHIVED'),
             ('ARCHIVED', 'ACTIVE'),
             ('CANDIDATE', 'ACTIVE'),
             ('CANDIDATE', 'REJECTED')) THEN
    RAISE EXCEPTION USING
      MESSAGE = 'model status transition ' || OLD.status || ' to ' || NEW.status || ' is not allowed',
      ERRCODE = 'check_violation';
  END IF;
  IF NEW.acceptance IS DISTINCT FROM OLD.acceptance AND NOT (OLD.status = 'CANDIDATE' AND NEW.status = 'ACTIVE') THEN
    RAISE EXCEPTION USING MESSAGE = 'acceptance can only be recorded at promotion', ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql"""


def upgrade() -> None:
    c = op.get_bind()
    for t in TABLES:
        c.exec_driver_sql(
            f"ALTER TABLE {t} ADD COLUMN feeder_id bigint REFERENCES feeders(id) ON DELETE RESTRICT"
        )
        c.exec_driver_sql(f"ALTER TABLE {t} ALTER COLUMN pbs_id DROP NOT NULL")
        c.exec_driver_sql(
            f"ALTER TABLE {t} ADD CONSTRAINT ck_{SHORT[t]}_one_subject CHECK ((pbs_id IS NULL) <> (feeder_id IS NULL))"
        )
    c.exec_driver_sql(
        "CREATE UNIQUE INDEX uq_one_open_feeder_run ON ml_training_runs (target_definition_id, feeder_id) "
        "WHERE feeder_id IS NOT NULL AND status IN ('QUEUED', 'RUNNING')"
    )
    c.exec_driver_sql(
        "CREATE UNIQUE INDEX uq_one_active_feeder_model ON ml_model_versions (target_definition_id, feeder_id) "
        "WHERE feeder_id IS NOT NULL AND status = 'ACTIVE'"
    )
    c.exec_driver_sql(
        "CREATE INDEX ix_models_feeder ON ml_model_versions (feeder_id, status) WHERE feeder_id IS NOT NULL"
    )
    c.exec_driver_sql(
        "CREATE UNIQUE INDEX uq_feeder_forecast_idempotent ON power_forecasts "
        "(feeder_id, model_version_id, forecast_origin, horizon_hours) WHERE feeder_id IS NOT NULL"
    )
    c.exec_driver_sql(
        "CREATE INDEX ix_forecasts_feeder_target ON power_forecasts (feeder_id, target_ts) WHERE feeder_id IS NOT NULL"
    )
    c.exec_driver_sql(
        _model_guard(
            "NEW.pbs_id IS DISTINCT FROM OLD.pbs_id OR NEW.feeder_id IS DISTINCT FROM OLD.feeder_id"
        )
    )

    # GF-7: the read-only list first, so the grants below never revoke a report viewer's PBS grants
    c.exec_driver_sql(_widened(READ_ONLY_0040))
    c.exec_driver_sql(
        "INSERT INTO permissions (code, description) VALUES "
        "('forecast:grid_read', 'Read Grid forecasts (sum of the feeder forecasts of a Grid; all-PBS accounts only)')"
    )
    c.exec_driver_sql(
        "INSERT INTO role_permissions (role_id, permission_id) SELECT r.id, p.id FROM roles r "  # noqa: S608
        f"JOIN permissions p ON p.code = 'forecast:grid_read' WHERE r.name IN ({_sql_list(GRID_ROLES)})"
    )


def downgrade() -> None:
    c = op.get_bind()
    for t in TABLES:
        n = c.exec_driver_sql(f"SELECT count(*) FROM {t} WHERE feeder_id IS NOT NULL").scalar_one()  # noqa: S608
        if n:
            raise RuntimeError(
                f"0040 refused: {t} holds {n} feeder row(s); feeder runs, models and forecasts are never deleted by a "
                "downgrade. Nothing was changed."
            )
    c.exec_driver_sql(
        "DELETE FROM role_permissions WHERE permission_id = (SELECT id FROM permissions WHERE code = 'forecast:grid_read')"
    )
    c.exec_driver_sql("DELETE FROM permissions WHERE code = 'forecast:grid_read'")
    c.exec_driver_sql(_widened(READ_ONLY_0039))
    c.exec_driver_sql(_model_guard("NEW.pbs_id <> OLD.pbs_id"))
    for idx in (
        "ix_forecasts_feeder_target",
        "uq_feeder_forecast_idempotent",
        "ix_models_feeder",
        "uq_one_active_feeder_model",
        "uq_one_open_feeder_run",
    ):
        c.exec_driver_sql(f"DROP INDEX {idx}")
    for t in TABLES:
        c.exec_driver_sql(f"ALTER TABLE {t} DROP CONSTRAINT ck_{SHORT[t]}_one_subject")
        c.exec_driver_sql(f"ALTER TABLE {t} DROP COLUMN feeder_id")
        c.exec_driver_sql(f"ALTER TABLE {t} ALTER COLUMN pbs_id SET NOT NULL")
