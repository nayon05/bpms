"""U-8: the global, versioned elapsed-time threshold for FLAT_RUN anomaly flags, and the permission to administer it.

* ONE global setting (no PBS, feeder or measure column). Bounds 60 minutes to 7 days inclusive (CHECK). The seeded baseline
  (version 1, 1440 minutes = 24 hours, the owner-approved default and the former fixed rule) takes effect from 2000-01-01 so
  a version is always in force.
* Versions are immutable (UPDATE refused). A new version must take effect strictly in the future and after every existing
  version, so effective ranges never overlap. DELETE only for a version that has not taken effect yet and is not the
  baseline. Same guard as operational_grace_versions (0026).
* A scan uses the version in force at the scan instant; every flag records the version number and threshold in its
  `parameters` (no change to anomaly_detections).
* anomalies:configure is granted to SUPER_ADMIN only; the service also requires the SUPER_ADMIN role. Never edit 0007/0019/0024.

No percent signs: statements go through exec_driver_sql verbatim.

Revision ID: 0029
Revises: 0028
"""
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("""CREATE TABLE anomaly_flat_run_versions (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      version_no integer NOT NULL,
      threshold_minutes integer NOT NULL,
      effective_from timestamptz NOT NULL,
      reason text NOT NULL,
      created_by bigint REFERENCES users(id),
      created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      CONSTRAINT uq_flat_run_version_no UNIQUE (version_no),
      CONSTRAINT uq_flat_run_effective_from UNIQUE (effective_from),
      CONSTRAINT ck_flat_run_threshold CHECK (threshold_minutes BETWEEN 60 AND 10080),
      CONSTRAINT ck_flat_run_version_no CHECK (version_no >= 1),
      CONSTRAINT ck_flat_run_reason CHECK (char_length(btrim(reason)) >= 3))""")
    c.exec_driver_sql("""CREATE FUNCTION trg_flat_run_version_guard() RETURNS trigger AS $$
    BEGIN
      IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'flat-run threshold versions are immutable' USING ERRCODE = 'restrict_violation';
      ELSIF TG_OP = 'DELETE' THEN
        IF OLD.version_no = 1 OR OLD.effective_from <= clock_timestamp() THEN
          RAISE EXCEPTION 'only a flat-run threshold version that has not taken effect yet can be removed' USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN OLD;
      END IF;
      IF NEW.version_no > 1 THEN
        IF NEW.effective_from <= clock_timestamp() THEN
          RAISE EXCEPTION 'a flat-run threshold version must take effect in the future' USING ERRCODE = 'check_violation';
        END IF;
        IF EXISTS (SELECT 1 FROM anomaly_flat_run_versions v WHERE v.effective_from >= NEW.effective_from OR v.version_no >= NEW.version_no) THEN
          RAISE EXCEPTION 'a flat-run threshold version must come after every existing version' USING ERRCODE = 'check_violation';
        END IF;
      END IF;
      RETURN NEW;
    END $$ LANGUAGE plpgsql""")
    c.exec_driver_sql("""CREATE TRIGGER trg_flat_run_version_guard BEFORE INSERT OR UPDATE OR DELETE ON anomaly_flat_run_versions
      FOR EACH ROW EXECUTE FUNCTION trg_flat_run_version_guard()""")
    c.exec_driver_sql("""INSERT INTO anomaly_flat_run_versions (version_no, threshold_minutes, effective_from, reason)
      VALUES (1, 1440, '2000-01-01 00:00:00+00', 'Approved baseline (U-8 default 24 hours)')""")
    c.exec_driver_sql("INSERT INTO permissions (code) VALUES ('anomalies:configure')")
    c.exec_driver_sql("INSERT INTO role_permissions (role_id, permission_id) "
                      "SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code = 'anomalies:configure' "
                      "WHERE r.name = 'SUPER_ADMIN'")


def downgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("DELETE FROM role_permissions WHERE permission_id IN "
                      "(SELECT id FROM permissions WHERE code = 'anomalies:configure')")
    c.exec_driver_sql("DELETE FROM permissions WHERE code = 'anomalies:configure'")
    c.exec_driver_sql("DROP TABLE anomaly_flat_run_versions")
    c.exec_driver_sql("DROP FUNCTION trg_flat_run_version_guard()")
