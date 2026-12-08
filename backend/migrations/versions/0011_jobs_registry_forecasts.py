"""background_jobs, worker_status, ml_training_runs, ml_model_versions, power_forecasts

* Queue: SKIP LOCKED claiming; unique partial index allows ONE running TRAIN job; leases for crash recovery.
* Model versions: one ACTIVE per (target, pbs); lifecycle trigger (pairs generated from
  app.ml.registry_states.ALLOWED_MODEL_TRANSITIONS, parity-tested); evidence columns are immutable.
* Forecasts: unique per (pbs, model, origin, horizon) so retries cannot duplicate; target_ts = origin + horizon;
  lower/upper bounds MUST be NULL (no validated interval method exists; relax only in a later, evaluated revision).
No '%' characters are used: statements are sent verbatim via exec_driver_sql.

Revision ID: 0011
Revises: 0010
"""
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

_JOBS = """
CREATE TABLE background_jobs (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  job_type varchar(20) NOT NULL,
  payload jsonb NOT NULL DEFAULT CAST('{}' AS jsonb),
  status varchar(12) NOT NULL DEFAULT 'QUEUED',
  attempts integer NOT NULL DEFAULT 0,
  max_attempts integer NOT NULL DEFAULT 1,
  locked_by varchar(200),
  heartbeat_at timestamptz,
  lease_expires_at timestamptz,
  scheduled_for timestamptz NOT NULL DEFAULT now(),
  idempotency_key varchar(200),
  result jsonb,
  error text,
  created_by bigint REFERENCES users(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  started_at timestamptz,
  finished_at timestamptz,
  CONSTRAINT uq_job_idempotency_key UNIQUE (idempotency_key),
  CONSTRAINT ck_job_type CHECK (job_type IN ('TRAIN', 'FORECAST')),
  CONSTRAINT ck_job_status CHECK (status IN ('QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED', 'CANCELLED')),
  CONSTRAINT ck_job_attempts CHECK (attempts >= 0 AND max_attempts >= 1),
  CONSTRAINT ck_job_running_has_lease CHECK (status <> 'RUNNING' OR (locked_by IS NOT NULL AND lease_expires_at IS NOT NULL)))
"""

_WORKERS = """
CREATE TABLE worker_status (
  worker_id varchar(200) PRIMARY KEY,
  job_types varchar(100) NOT NULL,
  last_seen_at timestamptz NOT NULL DEFAULT now(),
  current_job_id bigint,
  started_at timestamptz NOT NULL DEFAULT now(),
  info jsonb)
"""

_RUNS = """
CREATE TABLE ml_training_runs (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  target_definition_id bigint NOT NULL REFERENCES ml_target_definitions(id) ON DELETE RESTRICT,
  pbs_id bigint NOT NULL REFERENCES pbs(id) ON DELETE RESTRICT,
  status varchar(12) NOT NULL DEFAULT 'QUEUED',
  requested_by bigint NOT NULL REFERENCES users(id),
  job_id bigint REFERENCES background_jobs(id) ON DELETE RESTRICT,
  date_from date NOT NULL,
  date_to date NOT NULL,
  model_name varchar(30) NOT NULL,
  data_cutoff timestamptz,
  dataset_hash varchar(64),
  config jsonb,
  quality jsonb,
  metrics jsonb,
  error text,
  created_at timestamptz NOT NULL DEFAULT now(),
  started_at timestamptz,
  finished_at timestamptz,
  CONSTRAINT uq_run_job UNIQUE (job_id),
  CONSTRAINT ck_run_status CHECK (status IN ('QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED')),
  CONSTRAINT ck_run_model CHECK (model_name IN ('hist_gbr', 'xgboost')),
  CONSTRAINT ck_run_dates CHECK (date_to >= date_from))
"""

_MODELS = """
CREATE TABLE ml_model_versions (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  target_definition_id bigint NOT NULL REFERENCES ml_target_definitions(id) ON DELETE RESTRICT,
  pbs_id bigint NOT NULL REFERENCES pbs(id) ON DELETE RESTRICT,
  training_run_id bigint NOT NULL REFERENCES ml_training_runs(id) ON DELETE RESTRICT,
  algorithm varchar(30) NOT NULL,
  artifact_path varchar(500) NOT NULL,
  artifact_sha256 varchar(64) NOT NULL,
  artifact_format varchar(30) NOT NULL,
  feature_spec jsonb NOT NULL,
  hyperparameters jsonb NOT NULL,
  dataset_hash varchar(64) NOT NULL,
  data_cutoff timestamptz NOT NULL,
  evaluation jsonb NOT NULL,
  acceptance jsonb,
  status varchar(12) NOT NULL DEFAULT 'CANDIDATE',
  supersedes_id bigint REFERENCES ml_model_versions(id) ON DELETE RESTRICT,
  promoted_by bigint REFERENCES users(id),
  promoted_at timestamptz,
  archived_at timestamptz,
  archive_reason varchar(200),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_model_training_run UNIQUE (training_run_id),
  CONSTRAINT ck_model_status CHECK (status IN ('CANDIDATE', 'ACTIVE', 'ARCHIVED', 'REJECTED')),
  CONSTRAINT ck_model_algorithm CHECK (algorithm IN ('hist_gbr', 'xgboost')),
  CONSTRAINT ck_model_format CHECK (artifact_format IN ('joblib_sklearn', 'xgboost_json')),
  CONSTRAINT ck_model_sha CHECK (length(artifact_sha256) = 64),
  CONSTRAINT ck_model_path_relative CHECK (left(artifact_path, 1) <> '/' AND position('..' in artifact_path) = 0),
  CONSTRAINT ck_model_active_fields CHECK (status <> 'ACTIVE' OR (
        promoted_by IS NOT NULL AND promoted_at IS NOT NULL AND acceptance IS NOT NULL)))
"""

_MODEL_GUARD = """
CREATE FUNCTION trg_model_guard() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION USING MESSAGE = 'model versions cannot be deleted', ERRCODE = 'restrict_violation';
  END IF;
  IF NEW.target_definition_id <> OLD.target_definition_id OR NEW.pbs_id <> OLD.pbs_id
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
END $$ LANGUAGE plpgsql
"""

_FORECASTS = """
CREATE TABLE power_forecasts (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  pbs_id bigint NOT NULL REFERENCES pbs(id) ON DELETE RESTRICT,
  target_definition_id bigint NOT NULL REFERENCES ml_target_definitions(id) ON DELETE RESTRICT,
  model_version_id bigint NOT NULL REFERENCES ml_model_versions(id) ON DELETE RESTRICT,
  generated_at timestamptz NOT NULL DEFAULT now(),
  forecast_origin timestamptz NOT NULL,
  target_ts timestamptz NOT NULL,
  horizon_hours smallint NOT NULL,
  predicted_mw numeric(12,3) NOT NULL,
  lower_mw numeric(12,3),
  upper_mw numeric(12,3),
  input_cutoff timestamptz NOT NULL,
  data_quality_status varchar(24) NOT NULL,
  CONSTRAINT uq_forecast_idempotent UNIQUE (pbs_id, model_version_id, forecast_origin, horizon_hours),
  CONSTRAINT ck_forecast_horizon CHECK (horizon_hours BETWEEN 1 AND 24),
  CONSTRAINT ck_forecast_target CHECK (target_ts = forecast_origin + CAST(horizon_hours AS integer) * INTERVAL '1 hour'),
  CONSTRAINT ck_forecast_nonneg CHECK (predicted_mw >= 0),
  CONSTRAINT ck_forecast_no_intervals CHECK (lower_mw IS NULL AND upper_mw IS NULL),
  CONSTRAINT ck_forecast_quality CHECK (data_quality_status IN ('OK', 'DEGRADED_COMPLETENESS', 'STALE_INPUT')))
"""


def upgrade() -> None:
    c = op.get_bind()
    for sql in (_JOBS, _WORKERS, _RUNS, _MODELS, _FORECASTS):
        c.exec_driver_sql(sql)
    for sql in (
        "CREATE INDEX ix_jobs_claim ON background_jobs (scheduled_for, id) WHERE status = 'QUEUED'",
        "CREATE INDEX ix_jobs_status_type ON background_jobs (job_type, status, finished_at)",
        "CREATE UNIQUE INDEX uq_one_running_train ON background_jobs (job_type) "
        "WHERE job_type = 'TRAIN' AND status = 'RUNNING'",
        "CREATE UNIQUE INDEX uq_one_open_run ON ml_training_runs (target_definition_id, pbs_id) "
        "WHERE status IN ('QUEUED', 'RUNNING')",
        "CREATE UNIQUE INDEX uq_one_active_model ON ml_model_versions (target_definition_id, pbs_id) "
        "WHERE status = 'ACTIVE'",
        "CREATE INDEX ix_models_pbs ON ml_model_versions (pbs_id, status)",
        "CREATE INDEX ix_forecasts_pbs_target ON power_forecasts (pbs_id, target_ts)",
        "CREATE INDEX ix_forecasts_pbs_origin ON power_forecasts (pbs_id, forecast_origin)",
        "CREATE INDEX ix_forecasts_model ON power_forecasts (model_version_id)",
    ):
        c.exec_driver_sql(sql)
    c.exec_driver_sql(_MODEL_GUARD)
    c.exec_driver_sql("CREATE TRIGGER trg_model_guard BEFORE UPDATE OR DELETE ON ml_model_versions "
                      "FOR EACH ROW EXECUTE FUNCTION trg_model_guard()")
    c.exec_driver_sql("CREATE TRIGGER trg_model_updated_at BEFORE UPDATE ON ml_model_versions "
                      "FOR EACH ROW EXECUTE FUNCTION set_updated_at()")


def downgrade() -> None:
    c = op.get_bind()
    for sql in ("DROP TABLE power_forecasts", "DROP TABLE ml_model_versions", "DROP FUNCTION trg_model_guard()",
                "DROP TABLE ml_training_runs", "DROP TABLE worker_status", "DROP TABLE background_jobs"):
        c.exec_driver_sql(sql)
