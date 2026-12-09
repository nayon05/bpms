"""D-04: extra PBS for report viewers (read-only, individually granted, auditable, immediately revocable, optional end date).

* `report_viewer_pbs_grants` is the grant history. A row is never deleted; only its revocation (revoked_at / revoked_by /
  revoke_reason) may be written, once. At most one ACTIVE (not revoked) grant per (viewer, PBS). `valid_to` is an optional
  INCLUSIVE end date in Asia/Dhaka; after it the grant no longer applies (it stays unrevoked history until re-granted).
* Recipient rules (trigger, at grant time): an active account whose ONLY role is REPORT_VIEWER, with a home PBS, never its own
  home PBS; `valid_to` not in the past. Whether the account is read-only is decided again on every request by the application
  (`app.core.permissions.extra_scope_allowed`): a viewer holding any non-read permission gets no extra PBS.
* Automatic revocation (owner decision): changing the home PBS, deactivating the account, or removing its REPORT_VIEWER role
  revokes every active grant in the same transaction; so does giving the REPORT_VIEWER role a permission outside the read-only
  set (all viewers). revoked_by NULL = automatic. Nothing comes back by itself.
* `report_access:manage` is granted to SUPER_ADMIN only; the service also requires the SUPER_ADMIN role.
"""
from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None

def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("""CREATE TABLE report_viewer_pbs_grants (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      user_id bigint NOT NULL REFERENCES users (id),
      pbs_id bigint NOT NULL REFERENCES pbs (id),
      valid_to date,
      reason text NOT NULL,
      granted_by bigint REFERENCES users (id),
      granted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      revoked_at timestamptz,
      revoked_by bigint REFERENCES users (id),
      revoke_reason text,
      CONSTRAINT ck_rvg_reason CHECK (char_length(btrim(reason)) BETWEEN 3 AND 500),
      CONSTRAINT ck_rvg_revocation CHECK ((revoked_at IS NULL) = (revoke_reason IS NULL)
        AND (revoked_at IS NOT NULL OR revoked_by IS NULL)),
      CONSTRAINT ck_rvg_revoke_reason CHECK (revoke_reason IS NULL OR char_length(btrim(revoke_reason)) BETWEEN 3 AND 500))""")
    c.exec_driver_sql("CREATE UNIQUE INDEX uq_rvg_active ON report_viewer_pbs_grants (user_id, pbs_id) WHERE revoked_at IS NULL")
    c.exec_driver_sql("CREATE INDEX ix_rvg_pbs ON report_viewer_pbs_grants (pbs_id)")
    c.exec_driver_sql("""CREATE FUNCTION trg_rvg_guard() RETURNS trigger AS $$
    DECLARE home bigint; active boolean; viewer boolean;
    BEGIN
      IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'report viewer grants are history and cannot be deleted (revoke instead)' USING ERRCODE = 'restrict_violation';
      ELSIF TG_OP = 'UPDATE' THEN
        IF OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL
           OR NEW.id <> OLD.id OR NEW.user_id <> OLD.user_id OR NEW.pbs_id <> OLD.pbs_id
           OR NEW.valid_to IS DISTINCT FROM OLD.valid_to OR NEW.reason <> OLD.reason
           OR NEW.granted_by IS DISTINCT FROM OLD.granted_by OR NEW.granted_at <> OLD.granted_at THEN
          RAISE EXCEPTION 'a report viewer grant is immutable; only its revocation may be recorded, once' USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
      END IF;
      IF NEW.revoked_at IS NOT NULL THEN
        RAISE EXCEPTION 'a report viewer grant cannot be created already revoked' USING ERRCODE = 'check_violation';
      END IF;
      SELECT u.pbs_id, u.is_active INTO home, active FROM users u WHERE u.id = NEW.user_id;
      SELECT bool_and(r.name = 'REPORT_VIEWER') AND count(*) = 1 INTO viewer
        FROM user_roles ur JOIN roles r ON r.id = ur.role_id WHERE ur.user_id = NEW.user_id;
      IF NOT coalesce(viewer, false) OR NOT coalesce(active, false) OR home IS NULL THEN
        RAISE EXCEPTION 'extra PBS can only be granted to an active REPORT_VIEWER with a home PBS' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.pbs_id = home THEN
        RAISE EXCEPTION 'the home PBS of a report viewer cannot be granted as an extra PBS' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.valid_to IS NOT NULL AND NEW.valid_to < (clock_timestamp() AT TIME ZONE 'Asia/Dhaka')::date THEN
        RAISE EXCEPTION 'a report viewer grant cannot end in the past' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END $$ LANGUAGE plpgsql""")
    c.exec_driver_sql("""CREATE TRIGGER trg_rvg_guard BEFORE INSERT OR UPDATE OR DELETE ON report_viewer_pbs_grants
      FOR EACH ROW EXECUTE FUNCTION trg_rvg_guard()""")
    # automatic revocation: home PBS changed or account deactivated
    c.exec_driver_sql("""CREATE FUNCTION trg_rvg_revoke_on_user_change() RETURNS trigger AS $$
    BEGIN
      IF NEW.pbs_id IS DISTINCT FROM OLD.pbs_id OR (OLD.is_active AND NOT NEW.is_active) THEN
        UPDATE report_viewer_pbs_grants SET revoked_at = clock_timestamp(),
          revoke_reason = CASE WHEN NEW.pbs_id IS DISTINCT FROM OLD.pbs_id THEN 'automatic: home PBS changed'
                               ELSE 'automatic: account deactivated' END
        WHERE user_id = NEW.id AND revoked_at IS NULL;
      END IF;
      RETURN NULL;
    END $$ LANGUAGE plpgsql""")
    c.exec_driver_sql("""CREATE TRIGGER trg_rvg_revoke_on_user_change AFTER UPDATE OF pbs_id, is_active ON users
      FOR EACH ROW EXECUTE FUNCTION trg_rvg_revoke_on_user_change()""")
    # automatic revocation: REPORT_VIEWER role removed from the account
    c.exec_driver_sql("""CREATE FUNCTION trg_rvg_revoke_on_role_removed() RETURNS trigger AS $$
    BEGIN
      IF EXISTS (SELECT 1 FROM roles r WHERE r.id = OLD.role_id AND r.name = 'REPORT_VIEWER') THEN
        UPDATE report_viewer_pbs_grants SET revoked_at = clock_timestamp(), revoke_reason = 'automatic: REPORT_VIEWER role removed'
        WHERE user_id = OLD.user_id AND revoked_at IS NULL;
      END IF;
      RETURN NULL;
    END $$ LANGUAGE plpgsql""")
    c.exec_driver_sql("""CREATE TRIGGER trg_rvg_revoke_on_role_removed AFTER DELETE ON user_roles
      FOR EACH ROW EXECUTE FUNCTION trg_rvg_revoke_on_role_removed()""")
    # automatic revocation: the REPORT_VIEWER role is given a permission outside the read-only set (every viewer)
    c.exec_driver_sql("""CREATE FUNCTION trg_rvg_revoke_on_role_widened() RETURNS trigger AS $$
    BEGIN
      IF EXISTS (SELECT 1 FROM roles r WHERE r.id = NEW.role_id AND r.name = 'REPORT_VIEWER')
         AND NOT EXISTS (SELECT 1 FROM permissions p WHERE p.id = NEW.permission_id AND p.code IN ('master_data:read', 'entries:read', 'reports:read', 'forecast:read')) THEN
        UPDATE report_viewer_pbs_grants SET revoked_at = clock_timestamp(),
          revoke_reason = 'automatic: REPORT_VIEWER role given a non-read permission'
        WHERE revoked_at IS NULL;
      END IF;
      RETURN NULL;
    END $$ LANGUAGE plpgsql""")
    c.exec_driver_sql("""CREATE TRIGGER trg_rvg_revoke_on_role_widened AFTER INSERT ON role_permissions
      FOR EACH ROW EXECUTE FUNCTION trg_rvg_revoke_on_role_widened()""")
    c.exec_driver_sql("INSERT INTO permissions (code) VALUES ('report_access:manage')")
    c.exec_driver_sql("INSERT INTO role_permissions (role_id, permission_id) "
                      "SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code = 'report_access:manage' "
                      "WHERE r.name = 'SUPER_ADMIN'")


def downgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("DELETE FROM role_permissions WHERE permission_id IN "
                      "(SELECT id FROM permissions WHERE code = 'report_access:manage')")
    c.exec_driver_sql("DELETE FROM permissions WHERE code = 'report_access:manage'")
    c.exec_driver_sql("DROP TRIGGER trg_rvg_revoke_on_role_widened ON role_permissions")
    c.exec_driver_sql("DROP FUNCTION trg_rvg_revoke_on_role_widened()")
    c.exec_driver_sql("DROP TRIGGER trg_rvg_revoke_on_role_removed ON user_roles")
    c.exec_driver_sql("DROP FUNCTION trg_rvg_revoke_on_role_removed()")
    c.exec_driver_sql("DROP TRIGGER trg_rvg_revoke_on_user_change ON users")
    c.exec_driver_sql("DROP FUNCTION trg_rvg_revoke_on_user_change()")
    c.exec_driver_sql("DROP TABLE report_viewer_pbs_grants")
    c.exec_driver_sql("DROP FUNCTION trg_rvg_guard()")
