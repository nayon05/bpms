"""D-05: configurable delegated administration (what a PBS admin may do to accounts of their own PBS).

* `admin_delegation_versions` holds immutable versions of ONE global matrix of 'ROLE:ACTION' pairs. The newest version is in
  force (owner decision: changes apply IMMEDIATELY, versioned, with a reason). The database stamps `effective_from` itself
  (clock_timestamp); a client cannot backdate or schedule a change. No version is ever updated or deleted.
* Only these 10 pairs can ever appear: roles PBS_OPERATOR and REPORT_VIEWER x actions CREATE, EDIT, DEACTIVATE,
  RESET_PASSWORD, UNLOCK. PBS_ADMIN and SUPER_ADMIN accounts are never delegable (owner decision), by CHECK.
* Baseline version 1 = all 10 pairs = the behaviour before D-05. An empty matrix (nothing delegated) is allowed.
* The hard limits (own PBS only, no PBS moves, nothing on oneself, last super admin protected) stay in application code and
  are not part of the matrix.
* `admin_delegation:manage` is granted to SUPER_ADMIN only; the service also requires the SUPER_ADMIN role.
"""
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("""CREATE TABLE admin_delegation_versions (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      version_no integer NOT NULL,
      grants text[] NOT NULL,
      effective_from timestamptz NOT NULL DEFAULT clock_timestamp(),
      reason text NOT NULL,
      created_by bigint REFERENCES users (id),
      created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      CONSTRAINT uq_admin_delegation_version_no UNIQUE (version_no),
      CONSTRAINT ck_admin_delegation_version_no CHECK (version_no >= 1),
      CONSTRAINT ck_admin_delegation_reason CHECK (char_length(btrim(reason)) BETWEEN 3 AND 500),
      CONSTRAINT ck_admin_delegation_grants CHECK (array_position(grants, NULL) IS NULL AND grants <@ ARRAY[
        'PBS_OPERATOR:CREATE', 'PBS_OPERATOR:EDIT', 'PBS_OPERATOR:DEACTIVATE', 'PBS_OPERATOR:RESET_PASSWORD',
        'PBS_OPERATOR:UNLOCK', 'REPORT_VIEWER:CREATE', 'REPORT_VIEWER:EDIT', 'REPORT_VIEWER:DEACTIVATE',
        'REPORT_VIEWER:RESET_PASSWORD', 'REPORT_VIEWER:UNLOCK']::text[]))""")
    c.exec_driver_sql("""CREATE FUNCTION trg_admin_delegation_guard() RETURNS trigger AS $$
    DECLARE last_no integer;
    BEGIN
      IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'admin delegation versions are immutable' USING ERRCODE = 'restrict_violation';
      ELSIF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'admin delegation versions are history and cannot be deleted' USING ERRCODE = 'restrict_violation';
      END IF;
      IF (SELECT count(DISTINCT g) <> count(g) FROM unnest(NEW.grants) AS g) THEN
        RAISE EXCEPTION 'admin delegation grants must be unique' USING ERRCODE = 'check_violation';
      END IF;
      SELECT max(version_no) INTO last_no FROM admin_delegation_versions;
      IF last_no IS NOT NULL THEN
        IF NEW.version_no <> last_no + 1 THEN
          RAISE EXCEPTION 'an admin delegation version must follow the latest one' USING ERRCODE = 'check_violation';
        END IF;
        NEW.effective_from := clock_timestamp();     -- immediate: the database decides when a change takes effect
      END IF;
      RETURN NEW;
    END $$ LANGUAGE plpgsql""")
    c.exec_driver_sql("""CREATE TRIGGER trg_admin_delegation_guard BEFORE INSERT OR UPDATE OR DELETE ON admin_delegation_versions
      FOR EACH ROW EXECUTE FUNCTION trg_admin_delegation_guard()""")
    c.exec_driver_sql("""INSERT INTO admin_delegation_versions (version_no, grants, effective_from, reason) VALUES (1, ARRAY[
      'PBS_OPERATOR:CREATE', 'PBS_OPERATOR:EDIT', 'PBS_OPERATOR:DEACTIVATE', 'PBS_OPERATOR:RESET_PASSWORD', 'PBS_OPERATOR:UNLOCK',
      'REPORT_VIEWER:CREATE', 'REPORT_VIEWER:EDIT', 'REPORT_VIEWER:DEACTIVATE', 'REPORT_VIEWER:RESET_PASSWORD',
      'REPORT_VIEWER:UNLOCK']::text[], '2000-01-01 00:00:00+00', 'Baseline: the behaviour before D-05')""")
    c.exec_driver_sql("INSERT INTO permissions (code) VALUES ('admin_delegation:manage')")
    c.exec_driver_sql("INSERT INTO role_permissions (role_id, permission_id) "
                      "SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code = 'admin_delegation:manage' "
                      "WHERE r.name = 'SUPER_ADMIN'")


def downgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("DELETE FROM role_permissions WHERE permission_id IN "
                      "(SELECT id FROM permissions WHERE code = 'admin_delegation:manage')")
    c.exec_driver_sql("DELETE FROM permissions WHERE code = 'admin_delegation:manage'")
    c.exec_driver_sql("DROP TABLE admin_delegation_versions")
    c.exec_driver_sql("DROP FUNCTION trg_admin_delegation_guard()")
