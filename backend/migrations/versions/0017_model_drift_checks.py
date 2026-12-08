"""Scheduled model drift checks: the DRIFT_CHECK job type and the model_drift_checks result table.

* One row per (model version, check_date): the result of the scheduled, ADVISORY comparison of a model's live behaviour with its own
  training-time evaluation (app.ml.drift). check_date is the UTC day the job was scheduled for (taken from the job payload), so a retry,
  a duplicate job or a second worker computes the same key and cannot add a second row (uq_drift_check_model_date).
* result_status separates "drift detected", "no drift" and every way a model can be UNASSESSED (insufficient data, no scored forecasts,
  no training baseline, no training range, check failed). An unassessed model is never stored as NO_DRIFT.
* Evidence is protected: rows are never deleted, and a row can only be rewritten while it is a CHECK_FAILED placeholder (a successful
  retry replaces a failure record; an assessment is final).
* Nothing reads this table to change a model, block a forecast or start training.

Downgrade refuses while the table holds rows (it would delete monitoring evidence); export or remove them deliberately first. It also
removes DRIFT_CHECK rows from background_jobs (queue bookkeeping), as 0014 does, because the older constraint would reject them.
No '%' characters: statements go through exec_driver_sql verbatim.

Revision ID: 0017
Revises: 0016
"""
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

_TABLE = """
CREATE TABLE model_drift_checks (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  model_version_id bigint NOT NULL REFERENCES ml_model_versions(id) ON DELETE RESTRICT,
  target_definition_id bigint NOT NULL REFERENCES ml_target_definitions(id) ON DELETE RESTRICT,
  pbs_id bigint NOT NULL REFERENCES pbs(id) ON DELETE RESTRICT,
  job_id bigint REFERENCES background_jobs(id) ON DELETE SET NULL,
  check_date date NOT NULL,
  window_start date NOT NULL,
  window_end date NOT NULL,
  checked_at timestamptz NOT NULL DEFAULT now(),
  result_status varchar(24) NOT NULL,
  n_forecasts integer NOT NULL DEFAULT 0,
  n_matched integer NOT NULL DEFAULT 0,
  n_interval integer NOT NULL DEFAULT 0,
  live_metrics jsonb NOT NULL DEFAULT CAST('{}' AS jsonb),
  findings jsonb NOT NULL DEFAULT CAST('[]' AS jsonb),
  policy jsonb NOT NULL,
  detector_version varchar(40) NOT NULL,
  error varchar(300),
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_drift_check_model_date UNIQUE (model_version_id, check_date),
  CONSTRAINT ck_drift_status CHECK (result_status IN ('DRIFT_DETECTED', 'NO_DRIFT', 'INSUFFICIENT_LIVE_DATA',
    'NO_SCORED_FORECASTS', 'NO_TRAINING_BASELINE', 'NO_TRAINING_RANGE', 'CHECK_FAILED')),
  CONSTRAINT ck_drift_window CHECK (window_end >= window_start AND check_date >= window_start),
  CONSTRAINT ck_drift_counts CHECK (n_forecasts >= 0 AND n_matched >= 0 AND n_interval >= 0 AND n_matched <= n_forecasts
    AND n_interval <= n_matched),
  CONSTRAINT ck_drift_findings_array CHECK (jsonb_typeof(findings) = 'array'),
  CONSTRAINT ck_drift_error CHECK ((result_status = 'CHECK_FAILED') = (error IS NOT NULL)),
  CONSTRAINT ck_drift_warning_has_findings CHECK (result_status <> 'DRIFT_DETECTED' OR jsonb_array_length(findings) > 0))
"""

_GUARD = """
CREATE FUNCTION trg_drift_check_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'model_drift_checks rows cannot be deleted';
  END IF;
  IF OLD.result_status <> 'CHECK_FAILED' THEN
    RAISE EXCEPTION 'model_drift_checks: an assessed result is final';
  END IF;
  IF NEW.id IS DISTINCT FROM OLD.id
     OR NEW.model_version_id IS DISTINCT FROM OLD.model_version_id
     OR NEW.target_definition_id IS DISTINCT FROM OLD.target_definition_id
     OR NEW.pbs_id IS DISTINCT FROM OLD.pbs_id
     OR NEW.check_date IS DISTINCT FROM OLD.check_date THEN
    RAISE EXCEPTION 'model_drift_checks: the identity of a check cannot change';
  END IF;
  RETURN NEW;
END $$
"""


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("ALTER TABLE background_jobs DROP CONSTRAINT ck_job_type")
    c.exec_driver_sql(
        "ALTER TABLE background_jobs ADD CONSTRAINT ck_job_type "
        "CHECK (job_type IN ('TRAIN', 'FORECAST', 'ANOMALY_SCAN', 'MAINTENANCE', 'DRIFT_CHECK'))"
    )
    c.exec_driver_sql(_TABLE)
    c.exec_driver_sql("CREATE INDEX ix_drift_checks_checked_at ON model_drift_checks (checked_at DESC)")
    c.exec_driver_sql("CREATE INDEX ix_drift_checks_status_date ON model_drift_checks (result_status, check_date DESC)")
    c.exec_driver_sql("CREATE INDEX ix_drift_checks_pbs ON model_drift_checks (pbs_id, check_date DESC)")
    c.exec_driver_sql(_GUARD)
    c.exec_driver_sql(
        "CREATE TRIGGER trg_drift_check_guard BEFORE UPDATE OR DELETE ON model_drift_checks "
        "FOR EACH ROW EXECUTE FUNCTION trg_drift_check_guard()"
    )


def downgrade() -> None:
    c = op.get_bind()
    n = c.exec_driver_sql("SELECT count(*) FROM model_drift_checks").scalar_one()
    if n:
        raise RuntimeError(
            f"model_drift_checks holds {n} row(s) of monitoring evidence; downgrade refused. Export or remove them deliberately, then retry."
        )
    c.exec_driver_sql("DROP TABLE model_drift_checks")
    c.exec_driver_sql("DROP FUNCTION trg_drift_check_guard()")
    c.exec_driver_sql("DELETE FROM background_jobs WHERE job_type = 'DRIFT_CHECK'")
    c.exec_driver_sql("ALTER TABLE background_jobs DROP CONSTRAINT ck_job_type")
    c.exec_driver_sql(
        "ALTER TABLE background_jobs ADD CONSTRAINT ck_job_type "
        "CHECK (job_type IN ('TRAIN', 'FORECAST', 'ANOMALY_SCAN', 'MAINTENANCE'))"
    )
