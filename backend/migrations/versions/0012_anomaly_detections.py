"""anomaly_detections: statistical flags for human review (foundation only)

* A row is a flag produced by app.ml.anomaly, NOT a finding that a measurement is wrong. Nothing
  reads these rows to change, exclude or correct data.
* pbs_id is the PBS the entry was attributed to AT THAT TIME (via the effective-dated assignment),
  like hourly_power_entries; it is never rewritten from the current assignment.
* Idempotent: re-running a detector cannot duplicate a flag (unique per scope, measure, rule,
  start time and detector version).
* Immutable evidence: only the review columns (status, reviewed_by, reviewed_at, review_note) and
  updated_at may change after insert; rows are never deleted by the application.
No '%' characters are used: statements are sent verbatim via exec_driver_sql.

Revision ID: 0012
Revises: 0011
"""
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

_TABLE = """
CREATE TABLE anomaly_detections (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  pbs_id bigint NOT NULL REFERENCES pbs(id) ON DELETE RESTRICT,
  feeder_id bigint REFERENCES feeders(id) ON DELETE RESTRICT,
  measure varchar(30) NOT NULL,
  rule varchar(20) NOT NULL,
  ts_start timestamptz NOT NULL,
  ts_end timestamptz NOT NULL,
  observed numeric(14, 3) NOT NULL,
  expected numeric(14, 3),
  score numeric(12, 3) NOT NULL,
  detector_version varchar(40) NOT NULL,
  parameters jsonb NOT NULL,
  detail jsonb NOT NULL DEFAULT CAST('{}' AS jsonb),
  status varchar(12) NOT NULL DEFAULT 'OPEN',
  reviewed_by bigint REFERENCES users(id),
  reviewed_at timestamptz,
  review_note text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT ck_anomaly_measure CHECK (measure IN
    ('received_from_grid_mw', 'local_generation_mw', 'loadshed_mw', 'demand_mw')),
  CONSTRAINT ck_anomaly_rule CHECK (rule IN ('SPIKE', 'FLAT_RUN')),
  CONSTRAINT ck_anomaly_period CHECK (ts_end >= ts_start),
  CONSTRAINT ck_anomaly_score CHECK (score >= 0),
  CONSTRAINT ck_anomaly_status CHECK (status IN ('OPEN', 'DISMISSED', 'CONFIRMED')),
  CONSTRAINT ck_anomaly_review CHECK (
    (status = 'OPEN' AND reviewed_by IS NULL AND reviewed_at IS NULL)
    OR (status <> 'OPEN' AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)))
"""

_GUARD = """
CREATE FUNCTION trg_anomaly_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'anomaly_detections rows cannot be deleted';
  END IF;
  IF NEW.id IS DISTINCT FROM OLD.id
     OR NEW.pbs_id IS DISTINCT FROM OLD.pbs_id
     OR NEW.feeder_id IS DISTINCT FROM OLD.feeder_id
     OR NEW.measure IS DISTINCT FROM OLD.measure
     OR NEW.rule IS DISTINCT FROM OLD.rule
     OR NEW.ts_start IS DISTINCT FROM OLD.ts_start
     OR NEW.ts_end IS DISTINCT FROM OLD.ts_end
     OR NEW.observed IS DISTINCT FROM OLD.observed
     OR NEW.expected IS DISTINCT FROM OLD.expected
     OR NEW.score IS DISTINCT FROM OLD.score
     OR NEW.detector_version IS DISTINCT FROM OLD.detector_version
     OR NEW.parameters IS DISTINCT FROM OLD.parameters
     OR NEW.detail IS DISTINCT FROM OLD.detail
     OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
    RAISE EXCEPTION 'anomaly_detections evidence is immutable; only the review fields may change';
  END IF;
  RETURN NEW;
END
$$
"""


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql(_TABLE)
    for sql in (
        "CREATE UNIQUE INDEX uq_anomaly_idempotent ON anomaly_detections "
        "(pbs_id, COALESCE(feeder_id, 0), measure, rule, ts_start, detector_version)",
        "CREATE INDEX ix_anomaly_pbs_time ON anomaly_detections (pbs_id, ts_start)",
        "CREATE INDEX ix_anomaly_feeder_time ON anomaly_detections (feeder_id, ts_start) "
        "WHERE feeder_id IS NOT NULL",
        "CREATE INDEX ix_anomaly_open ON anomaly_detections (pbs_id, ts_start) "
        "WHERE status = 'OPEN'",
    ):
        c.exec_driver_sql(sql)
    c.exec_driver_sql(_GUARD)
    c.exec_driver_sql(
        "CREATE TRIGGER trg_anomaly_guard BEFORE UPDATE OR DELETE ON anomaly_detections "
        "FOR EACH ROW EXECUTE FUNCTION trg_anomaly_guard()"
    )
    c.exec_driver_sql(
        "CREATE TRIGGER trg_anomaly_updated_at BEFORE UPDATE ON anomaly_detections "
        "FOR EACH ROW EXECUTE FUNCTION set_updated_at()"
    )


def downgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("DROP TABLE anomaly_detections")
    c.exec_driver_sql("DROP FUNCTION trg_anomaly_guard()")
