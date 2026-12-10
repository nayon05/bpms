"""R1: BREB/PBS organization hierarchy, seven roles, reserved Super Admin permissions, REB report viewer grants.

Owner-approved design (RBAC Phase 0 / R1 plan, 2026-12-10):

* `organizations` holds exactly ONE row, the parent organization BREB. A PBS row IS its PBS organization: `pbs.organization_id`
  (NOT NULL) points at BREB, is set by the database on insert and can never change. No API writes `organizations`.
* `users.organization_id`: BREB for the three REB roles, NULL for everyone else. Enforced at COMMIT (deferred constraint
  triggers, because a role change deletes then inserts `user_roles`) together with EXACTLY ONE ROLE per account:
      SUPER_ADMIN                         organization NULL, pbs NULL
      REB_ADMIN / REB_OPERATOR / REB_REPORT_VIEWER   organization BREB, pbs NULL
      PBS_ADMIN / PBS_OPERATOR / PBS_REPORT_VIEWER (and any custom role)   organization NULL, pbs required
  Organization membership never grants anything: data scope comes from the role only (app.core.permissions).
* Roles: REPORT_VIEWER is RENAMED to PBS_REPORT_VIEWER (same id, so user_roles is untouched); REB_ADMIN, REB_OPERATOR and
  REB_REPORT_VIEWER are added. No role may be renamed to or from SUPER_ADMIN, and SUPER_ADMIN cannot be deleted.
* `permissions.reserved` marks the Super-Admin-reserved permissions (= app.core.permissions.SUPER_ADMIN_RESERVED, parity-tested).
  A reserved permission can never be mapped to a role other than SUPER_ADMIN, and a permission cannot become reserved while
  another role holds it.
* New permission `forecast:zone_read` (SUPER_ADMIN, REB_ADMIN, REB_OPERATOR, REB_REPORT_VIEWER). The REB roles get exactly the
  owner-approved R1 matrix (SEEDS); the PBS roles are unchanged.
* D-04 amended: only an active REB_REPORT_VIEWER of BREB without a PBS can receive a PBS grant; grants are revoked automatically
  on deactivation, ANY role change, an organization or PBS change, or when the REB_REPORT_VIEWER role gets a non-read permission.
* D-05: the delegation matrix names PBS_REPORT_VIEWER. Stored versions are immutable history and are NOT rewritten: the CHECK
  accepts both names, new versions may not use the old one, and one version with the renamed matrix is appended.

Upgrade REFUSES (nothing is changed) when access would silently change: a grant in force, an account with zero or several
roles, a SUPER_ADMIN with a PBS, a PBS-level account without one, a role other than SUPER_ADMIN holding a permission that
becomes reserved, or a role name it would create already exists.
Downgrade REFUSES while any account holds a REB role or an organization, or a later delegation version names PBS_REPORT_VIEWER;
it never deletes users or grants.

Revision ID: 0039
Revises: 0038
"""
from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None

# Owner approval of R1 (2026-12-10): the nine permissions no role but SUPER_ADMIN may ever hold.
RESERVED = ("audit:read", "forecast:promote", "forecast:target_approve", "entries:unlock", "schedules:read", "schedules:manage",
            "anomalies:configure", "eligibility:configure", "admin_delegation:manage")
READ_ONLY = ("master_data:read", "entries:read", "reports:read", "forecast:read", "forecast:zone_read")
REB_ROLES = ("REB_ADMIN", "REB_OPERATOR", "REB_REPORT_VIEWER")
NEW_ROLES = {
    "REB_ADMIN": "BREB: administration across all PBS (never Super Admin reserved capabilities)",
    "REB_OPERATOR": "BREB: approved operational activities across all PBS",
    "REB_REPORT_VIEWER": "BREB: reports and forecasts of explicitly granted PBS only",
}
# The owner-approved R1 matrix (2026-12-10). REB_ADMIN's users:manage authority over other accounts is decided by the service
# (app.features.users.rules), never by the permission alone.
SEEDS = {
    "SUPER_ADMIN": ("forecast:zone_read",),
    "REB_ADMIN": ("users:read", "users:manage", "master_data:read", "master_data:manage", "entries:read", "entries:approve",
                  "entries:correct", "entries:lock", "reports:read", "forecast:read", "forecast:zone_read", "forecast:train",
                  "forecast:target_manage", "anomalies:review", "report_access:manage"),
    "REB_OPERATOR": ("master_data:read", "entries:read", "reports:read", "forecast:read", "forecast:zone_read",
                     "anomalies:review"),
    "REB_REPORT_VIEWER": ("master_data:read", "reports:read", "forecast:read", "forecast:zone_read"),
}
_RENAME_REASON = "0039: role REPORT_VIEWER renamed to PBS_REPORT_VIEWER (same matrix)"
_OLD_VIEWER_DESCRIPTION = "Read-only reporting (scope pending business decision)"
_NEW_VIEWER_DESCRIPTION = "PBS: read-only reports and forecasts of its own PBS"

_DELEGATION_ACTIONS = ("CREATE", "EDIT", "DEACTIVATE", "RESET_PASSWORD", "UNLOCK")


def _pairs(*roles: str) -> str:
    return ", ".join(f"'{r}:{a}'" for r in roles for a in _DELEGATION_ACTIONS)


def _sql_list(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


# ------------------------------------------------------------------------------------------------ 0031 / 0032 originals
# Restored verbatim by the downgrade.
_RVG_GUARD_0031 = """CREATE OR REPLACE FUNCTION trg_rvg_guard() RETURNS trigger AS $$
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
    END $$ LANGUAGE plpgsql"""

_RVG_USER_CHANGE_0031 = """CREATE OR REPLACE FUNCTION trg_rvg_revoke_on_user_change() RETURNS trigger AS $$
    BEGIN
      IF NEW.pbs_id IS DISTINCT FROM OLD.pbs_id OR (OLD.is_active AND NOT NEW.is_active) THEN
        UPDATE report_viewer_pbs_grants SET revoked_at = clock_timestamp(),
          revoke_reason = CASE WHEN NEW.pbs_id IS DISTINCT FROM OLD.pbs_id THEN 'automatic: home PBS changed'
                               ELSE 'automatic: account deactivated' END
        WHERE user_id = NEW.id AND revoked_at IS NULL;
      END IF;
      RETURN NULL;
    END $$ LANGUAGE plpgsql"""

_RVG_ROLE_REMOVED_0031 = """CREATE OR REPLACE FUNCTION trg_rvg_revoke_on_role_removed() RETURNS trigger AS $$
    BEGIN
      IF EXISTS (SELECT 1 FROM roles r WHERE r.id = OLD.role_id AND r.name = 'REPORT_VIEWER') THEN
        UPDATE report_viewer_pbs_grants SET revoked_at = clock_timestamp(), revoke_reason = 'automatic: REPORT_VIEWER role removed'
        WHERE user_id = OLD.user_id AND revoked_at IS NULL;
      END IF;
      RETURN NULL;
    END $$ LANGUAGE plpgsql"""

_RVG_ROLE_WIDENED_0031 = """CREATE OR REPLACE FUNCTION trg_rvg_revoke_on_role_widened() RETURNS trigger AS $$
    BEGIN
      IF EXISTS (SELECT 1 FROM roles r WHERE r.id = NEW.role_id AND r.name = 'REPORT_VIEWER')
         AND NOT EXISTS (SELECT 1 FROM permissions p WHERE p.id = NEW.permission_id AND p.code IN ('master_data:read', 'entries:read', 'reports:read', 'forecast:read')) THEN
        UPDATE report_viewer_pbs_grants SET revoked_at = clock_timestamp(),
          revoke_reason = 'automatic: REPORT_VIEWER role given a non-read permission'
        WHERE revoked_at IS NULL;
      END IF;
      RETURN NULL;
    END $$ LANGUAGE plpgsql"""

_DELEGATION_GUARD_0032 = """CREATE OR REPLACE FUNCTION trg_admin_delegation_guard() RETURNS trigger AS $$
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
    END $$ LANGUAGE plpgsql"""

# ------------------------------------------------------------------------------------------------ 0039 versions
_RVG_GUARD_0039 = """CREATE OR REPLACE FUNCTION trg_rvg_guard() RETURNS trigger AS $$
    DECLARE home bigint; org bigint; active boolean; viewer boolean; breb bigint;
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
      SELECT id INTO breb FROM organizations WHERE code = 'BREB';
      SELECT u.pbs_id, u.organization_id, u.is_active INTO home, org, active FROM users u WHERE u.id = NEW.user_id;
      SELECT bool_and(r.name = 'REB_REPORT_VIEWER') AND count(*) = 1 INTO viewer
        FROM user_roles ur JOIN roles r ON r.id = ur.role_id WHERE ur.user_id = NEW.user_id;
      IF NOT coalesce(viewer, false) OR NOT coalesce(active, false) OR home IS NOT NULL OR org IS DISTINCT FROM breb THEN
        RAISE EXCEPTION 'PBS can only be granted to an active REB_REPORT_VIEWER of BREB without a PBS' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.valid_to IS NOT NULL AND NEW.valid_to < (clock_timestamp() AT TIME ZONE 'Asia/Dhaka')::date THEN
        RAISE EXCEPTION 'a report viewer grant cannot end in the past' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END $$ LANGUAGE plpgsql"""

_RVG_USER_CHANGE_0039 = """CREATE OR REPLACE FUNCTION trg_rvg_revoke_on_user_change() RETURNS trigger AS $$
    BEGIN
      IF NEW.pbs_id IS DISTINCT FROM OLD.pbs_id OR NEW.organization_id IS DISTINCT FROM OLD.organization_id
         OR (OLD.is_active AND NOT NEW.is_active) THEN
        UPDATE report_viewer_pbs_grants SET revoked_at = clock_timestamp(),
          revoke_reason = CASE WHEN OLD.is_active AND NOT NEW.is_active THEN 'automatic: account deactivated'
                               ELSE 'automatic: organization or PBS changed' END
        WHERE user_id = NEW.id AND revoked_at IS NULL;
      END IF;
      RETURN NULL;
    END $$ LANGUAGE plpgsql"""

_RVG_ROLE_REMOVED_0039 = """CREATE OR REPLACE FUNCTION trg_rvg_revoke_on_role_removed() RETURNS trigger AS $$
    BEGIN
      -- any role removal is a role change (one role per account): every grant of the account ends in the same transaction
      UPDATE report_viewer_pbs_grants SET revoked_at = clock_timestamp(), revoke_reason = 'automatic: role changed'
      WHERE user_id = OLD.user_id AND revoked_at IS NULL;
      RETURN NULL;
    END $$ LANGUAGE plpgsql"""

_RVG_ROLE_WIDENED_0039 = f"""CREATE OR REPLACE FUNCTION trg_rvg_revoke_on_role_widened() RETURNS trigger AS $$
    BEGIN
      IF EXISTS (SELECT 1 FROM roles r WHERE r.id = NEW.role_id AND r.name = 'REB_REPORT_VIEWER')
         AND NOT EXISTS (SELECT 1 FROM permissions p WHERE p.id = NEW.permission_id AND p.code IN ({_sql_list(READ_ONLY)})) THEN
        UPDATE report_viewer_pbs_grants SET revoked_at = clock_timestamp(),
          revoke_reason = 'automatic: REB_REPORT_VIEWER role given a non-read permission'
        WHERE revoked_at IS NULL AND user_id IN (SELECT ur.user_id FROM user_roles ur WHERE ur.role_id = NEW.role_id);
      END IF;
      RETURN NULL;
    END $$ LANGUAGE plpgsql"""  # noqa: S608

_DELEGATION_GUARD_0039 = """CREATE OR REPLACE FUNCTION trg_admin_delegation_guard() RETURNS trigger AS $$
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
      IF EXISTS (SELECT 1 FROM unnest(NEW.grants) AS g WHERE g LIKE 'REPORT\\_VIEWER:%') THEN
        RAISE EXCEPTION 'the role REPORT_VIEWER was renamed to PBS_REPORT_VIEWER (0039)' USING ERRCODE = 'check_violation';
      END IF;
      SELECT max(version_no) INTO last_no FROM admin_delegation_versions;
      IF last_no IS NOT NULL THEN
        IF NEW.version_no <> last_no + 1 THEN
          RAISE EXCEPTION 'an admin delegation version must follow the latest one' USING ERRCODE = 'check_violation';
        END IF;
        NEW.effective_from := clock_timestamp();     -- immediate: the database decides when a change takes effect
      END IF;
      RETURN NEW;
    END $$ LANGUAGE plpgsql"""


def _delegation_check(roles: tuple[str, ...]) -> str:
    return ("ALTER TABLE admin_delegation_versions ADD CONSTRAINT ck_admin_delegation_grants CHECK "
            f"(array_position(grants, NULL) IS NULL AND grants <@ ARRAY[{_pairs(*roles)}]::text[])")


class _Bind:
    """exec_driver_sql with no parameters: psycopg still parses '%', so every literal '%' (RAISE placeholders, LIKE patterns) is
    doubled here, once, instead of in each statement."""

    def __init__(self, conn) -> None:  # type: ignore[no-untyped-def]
        self._conn = conn

    def exec_driver_sql(self, sql: str):  # type: ignore[no-untyped-def]
        return self._conn.exec_driver_sql(sql.replace("%", "%%"))


def _refuse(c, sql: str, message: str) -> None:  # type: ignore[no-untyped-def]
    if c.exec_driver_sql(sql).scalar_one():
        raise RuntimeError(f"0039 refused: {message}. Nothing was changed.")


def upgrade() -> None:
    c = _Bind(op.get_bind())
    # ---------------------------------------------------------------- preconditions: never change anyone's access silently
    _refuse(c, f"SELECT count(*) FROM roles WHERE name IN ({_sql_list(REB_ROLES + ('PBS_REPORT_VIEWER',))})",  # noqa: S608
            "a role this migration creates already exists")
    _refuse(c, "SELECT count(*) FROM report_viewer_pbs_grants WHERE revoked_at IS NULL AND (valid_to IS NULL OR "
               "valid_to >= (clock_timestamp() AT TIME ZONE 'Asia/Dhaka')::date)",
            "report viewer grants are in force; revoke them (or decide them case by case) first")
    _refuse(c, "SELECT count(*) FROM users u WHERE (SELECT count(*) FROM user_roles ur WHERE ur.user_id = u.id) <> 1",
            "an account has zero or several roles")
    _refuse(c, "SELECT count(*) FROM users u JOIN user_roles ur ON ur.user_id = u.id JOIN roles r ON r.id = ur.role_id "
               "WHERE (r.name = 'SUPER_ADMIN' AND u.pbs_id IS NOT NULL) OR (r.name <> 'SUPER_ADMIN' AND u.pbs_id IS NULL)",
            "a SUPER_ADMIN has a PBS or a PBS-level account has none")
    _refuse(c, "SELECT count(*) FROM role_permissions rp JOIN roles r ON r.id = rp.role_id JOIN permissions p "  # noqa: S608
               f"ON p.id = rp.permission_id WHERE r.name <> 'SUPER_ADMIN' AND p.code IN ({_sql_list(RESERVED)})",
            "a role other than SUPER_ADMIN holds a permission that becomes Super Admin reserved")

    # ---------------------------------------------------------------- organizations: exactly one row, BREB
    c.exec_driver_sql("""CREATE TABLE organizations (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      code varchar(32) NOT NULL,
      name varchar(200) NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT uq_organizations_code UNIQUE (code),
      CONSTRAINT ck_organizations_code CHECK (code = 'BREB'))""")
    c.exec_driver_sql("CREATE UNIQUE INDEX uq_organizations_single ON organizations ((true))")
    c.exec_driver_sql("""CREATE FUNCTION trg_organizations_guard() RETURNS trigger AS $$
    BEGIN
      IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'the organization hierarchy cannot be deleted' USING ERRCODE = 'restrict_violation';
      END IF;
      IF NEW.id <> OLD.id OR NEW.code <> OLD.code THEN
        RAISE EXCEPTION 'an organization''s identity cannot change' USING ERRCODE = 'restrict_violation';
      END IF;
      RETURN NEW;
    END $$ LANGUAGE plpgsql""")
    c.exec_driver_sql("""CREATE TRIGGER trg_organizations_guard BEFORE UPDATE OR DELETE ON organizations
      FOR EACH ROW EXECUTE FUNCTION trg_organizations_guard()""")
    breb = c.exec_driver_sql("INSERT INTO organizations (code, name) VALUES ('BREB', 'Bangladesh Rural Electrification Board') "
                             "RETURNING id").scalar_one()

    # ---------------------------------------------------------------- every PBS belongs to BREB (set by the database, immutable)
    # ADD COLUMN with a constant default fills existing rows without firing row triggers: updated_at of PBS rows is untouched.
    c.exec_driver_sql(f"ALTER TABLE pbs ADD COLUMN organization_id bigint NOT NULL DEFAULT {int(breb)} "
                      "REFERENCES organizations (id) ON DELETE RESTRICT")
    c.exec_driver_sql("CREATE INDEX ix_pbs_organization_id ON pbs (organization_id)")
    c.exec_driver_sql("""CREATE FUNCTION trg_pbs_organization() RETURNS trigger AS $$
    BEGIN
      IF TG_OP = 'INSERT' THEN
        NEW.organization_id := (SELECT id FROM organizations WHERE code = 'BREB');   -- never chosen by a client
      ELSIF NEW.organization_id IS DISTINCT FROM OLD.organization_id THEN
        RAISE EXCEPTION 'a PBS always belongs to BREB; its organization cannot change' USING ERRCODE = 'restrict_violation';
      END IF;
      RETURN NEW;
    END $$ LANGUAGE plpgsql""")
    c.exec_driver_sql("""CREATE TRIGGER trg_pbs_organization BEFORE INSERT OR UPDATE OF organization_id ON pbs
      FOR EACH ROW EXECUTE FUNCTION trg_pbs_organization()""")

    # ---------------------------------------------------------------- user organization (BREB for REB roles, otherwise NULL)
    c.exec_driver_sql("ALTER TABLE users ADD COLUMN organization_id bigint REFERENCES organizations (id) ON DELETE RESTRICT")
    c.exec_driver_sql("CREATE INDEX ix_users_organization_id ON users (organization_id)")

    # ---------------------------------------------------------------- roles
    c.exec_driver_sql(f"UPDATE roles SET name = 'PBS_REPORT_VIEWER', description = '{_NEW_VIEWER_DESCRIPTION}' "  # noqa: S608
                      "WHERE name = 'REPORT_VIEWER'")
    for name, description in NEW_ROLES.items():
        c.exec_driver_sql(f"INSERT INTO roles (name, description) VALUES ('{name}', '{description}')")  # noqa: S608
    c.exec_driver_sql("""CREATE FUNCTION trg_roles_guard() RETURNS trigger AS $$
    BEGIN
      IF TG_OP = 'DELETE' AND OLD.name = 'SUPER_ADMIN' THEN
        RAISE EXCEPTION 'the SUPER_ADMIN role cannot be deleted' USING ERRCODE = 'restrict_violation';
      ELSIF TG_OP = 'UPDATE' AND NEW.name IS DISTINCT FROM OLD.name AND 'SUPER_ADMIN' IN (OLD.name, NEW.name) THEN
        RAISE EXCEPTION 'no role may be renamed to or from SUPER_ADMIN' USING ERRCODE = 'restrict_violation';
      END IF;
      RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
    END $$ LANGUAGE plpgsql""")
    c.exec_driver_sql("""CREATE TRIGGER trg_roles_guard BEFORE UPDATE OR DELETE ON roles
      FOR EACH ROW EXECUTE FUNCTION trg_roles_guard()""")

    # ---------------------------------------------------------------- reserved permissions (three layers; this is the database one)
    c.exec_driver_sql("ALTER TABLE permissions ADD COLUMN reserved boolean NOT NULL DEFAULT false")
    c.exec_driver_sql(f"UPDATE permissions SET reserved = true WHERE code IN ({_sql_list(RESERVED)})")  # noqa: S608
    held = c.exec_driver_sql(f"SELECT count(*) FROM permissions WHERE code IN ({_sql_list(RESERVED)})").scalar_one()  # noqa: S608
    if held != len(RESERVED):
        raise RuntimeError("0039 refused: a reserved permission is missing from the permissions table. Nothing was changed.")
    c.exec_driver_sql("""CREATE FUNCTION trg_role_permissions_reserved() RETURNS trigger AS $$
    BEGIN
      IF EXISTS (SELECT 1 FROM permissions p WHERE p.id = NEW.permission_id AND p.reserved)
         AND NOT EXISTS (SELECT 1 FROM roles r WHERE r.id = NEW.role_id AND r.name = 'SUPER_ADMIN') THEN
        RAISE EXCEPTION 'a Super Admin reserved permission can only be held by SUPER_ADMIN' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END $$ LANGUAGE plpgsql""")
    c.exec_driver_sql("""CREATE TRIGGER trg_role_permissions_reserved BEFORE INSERT OR UPDATE ON role_permissions
      FOR EACH ROW EXECUTE FUNCTION trg_role_permissions_reserved()""")
    c.exec_driver_sql("""CREATE FUNCTION trg_permissions_reserved() RETURNS trigger AS $$
    BEGIN
      IF NEW.reserved AND NOT OLD.reserved AND EXISTS (
          SELECT 1 FROM role_permissions rp JOIN roles r ON r.id = rp.role_id
          WHERE rp.permission_id = NEW.id AND r.name <> 'SUPER_ADMIN') THEN
        RAISE EXCEPTION 'a permission held by a role other than SUPER_ADMIN cannot become reserved' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END $$ LANGUAGE plpgsql""")
    c.exec_driver_sql("""CREATE TRIGGER trg_permissions_reserved BEFORE UPDATE OF reserved ON permissions
      FOR EACH ROW EXECUTE FUNCTION trg_permissions_reserved()""")
    c.exec_driver_sql("INSERT INTO permissions (code, description) VALUES "
                      "('forecast:zone_read', 'Read Zone forecasts (sum of the accessible PBS forecasts of a Zone)')")
    for role, perms in SEEDS.items():
        c.exec_driver_sql("INSERT INTO role_permissions (role_id, permission_id) SELECT r.id, p.id FROM roles r "  # noqa: S608
                          f"JOIN permissions p ON p.code IN ({_sql_list(perms)}) WHERE r.name = '{role}'")

    # ---------------------------------------------------------------- one role per account + organization/PBS consistency (at COMMIT)
    c.exec_driver_sql(f"""CREATE FUNCTION bpms_check_user_affiliation(uid bigint) RETURNS void AS $$
    DECLARE upbs bigint; uorg bigint; n integer; rname text; breb bigint;
    BEGIN
      SELECT pbs_id, organization_id INTO upbs, uorg FROM users WHERE id = uid;
      IF NOT FOUND THEN RETURN; END IF;
      SELECT count(*), min(r.name) INTO n, rname FROM user_roles ur JOIN roles r ON r.id = ur.role_id WHERE ur.user_id = uid;
      IF n <> 1 THEN
        RAISE EXCEPTION 'account % must have exactly one role (has %)', uid, n USING ERRCODE = 'check_violation';
      END IF;
      SELECT id INTO breb FROM organizations WHERE code = 'BREB';
      IF rname = 'SUPER_ADMIN' THEN
        IF upbs IS NOT NULL OR uorg IS NOT NULL THEN
          RAISE EXCEPTION 'a SUPER_ADMIN belongs to no organization and no PBS (account %)', uid USING ERRCODE = 'check_violation';
        END IF;
      ELSIF rname IN ({_sql_list(REB_ROLES)}) THEN
        IF upbs IS NOT NULL OR uorg IS DISTINCT FROM breb THEN
          RAISE EXCEPTION 'a % account belongs to BREB and has no PBS (account %)', rname, uid USING ERRCODE = 'check_violation';
        END IF;
      ELSIF upbs IS NULL OR uorg IS NOT NULL THEN       -- PBS roles and any custom role: exactly one PBS, no organization
        RAISE EXCEPTION 'a % account belongs to exactly one PBS and to no other organization (account %)', rname, uid
          USING ERRCODE = 'check_violation';
      END IF;
    END $$ LANGUAGE plpgsql""")  # noqa: S608
    c.exec_driver_sql("""CREATE FUNCTION trg_users_affiliation() RETURNS trigger AS $$
    BEGIN
      PERFORM bpms_check_user_affiliation(NEW.id);
      RETURN NULL;
    END $$ LANGUAGE plpgsql""")
    c.exec_driver_sql("""CREATE FUNCTION trg_user_roles_affiliation() RETURNS trigger AS $$
    BEGIN
      PERFORM bpms_check_user_affiliation(CASE WHEN TG_OP = 'DELETE' THEN OLD.user_id ELSE NEW.user_id END);
      IF TG_OP = 'UPDATE' AND OLD.user_id <> NEW.user_id THEN
        PERFORM bpms_check_user_affiliation(OLD.user_id);
      END IF;
      RETURN NULL;
    END $$ LANGUAGE plpgsql""")
    c.exec_driver_sql("""CREATE CONSTRAINT TRIGGER trg_users_affiliation AFTER INSERT OR UPDATE OF pbs_id, organization_id ON users
      DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION trg_users_affiliation()""")
    c.exec_driver_sql("""CREATE CONSTRAINT TRIGGER trg_user_roles_affiliation AFTER INSERT OR UPDATE OR DELETE ON user_roles
      DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION trg_user_roles_affiliation()""")

    # ---------------------------------------------------------------- D-04 amended: grants for REB_REPORT_VIEWER only
    c.exec_driver_sql(_RVG_GUARD_0039)
    c.exec_driver_sql(_RVG_USER_CHANGE_0039)
    c.exec_driver_sql("DROP TRIGGER trg_rvg_revoke_on_user_change ON users")
    c.exec_driver_sql("""CREATE TRIGGER trg_rvg_revoke_on_user_change AFTER UPDATE OF pbs_id, organization_id, is_active ON users
      FOR EACH ROW EXECUTE FUNCTION trg_rvg_revoke_on_user_change()""")
    c.exec_driver_sql(_RVG_ROLE_REMOVED_0039)
    c.exec_driver_sql(_RVG_ROLE_WIDENED_0039)

    # ---------------------------------------------------------------- D-05: delegation names PBS_REPORT_VIEWER (history untouched)
    c.exec_driver_sql("ALTER TABLE admin_delegation_versions DROP CONSTRAINT ck_admin_delegation_grants")
    c.exec_driver_sql(_delegation_check(("PBS_OPERATOR", "REPORT_VIEWER", "PBS_REPORT_VIEWER")))
    c.exec_driver_sql(_DELEGATION_GUARD_0039)
    c.exec_driver_sql(f"""INSERT INTO admin_delegation_versions (version_no, grants, reason)
      SELECT v.version_no + 1,
             ARRAY(SELECT regexp_replace(g, '^REPORT_VIEWER:', 'PBS_REPORT_VIEWER:') FROM unnest(v.grants) WITH ORDINALITY AS t(g, i)
                   ORDER BY i)::text[],
             '{_RENAME_REASON}'
      FROM admin_delegation_versions v
      WHERE v.version_no = (SELECT max(version_no) FROM admin_delegation_versions)
        AND EXISTS (SELECT 1 FROM unnest(v.grants) AS g WHERE g LIKE 'REPORT\\_VIEWER:%')""")  # noqa: S608


def downgrade() -> None:
    c = _Bind(op.get_bind())
    _refuse(c, f"SELECT count(*) FROM user_roles ur JOIN roles r ON r.id = ur.role_id WHERE r.name IN ({_sql_list(REB_ROLES)})",  # noqa: S608
            "accounts hold a REB role; reassign or remove them first (users are never deleted by a downgrade)")
    _refuse(c, "SELECT count(*) FROM users WHERE organization_id IS NOT NULL", "accounts belong to an organization")
    _refuse(c, f"SELECT count(*) FROM admin_delegation_versions WHERE reason <> '{_RENAME_REASON}' "  # noqa: S608
               "AND EXISTS (SELECT 1 FROM unnest(grants) AS g WHERE g LIKE 'PBS\\_REPORT\\_VIEWER:%')",
            "a delegation version made after 0039 names PBS_REPORT_VIEWER")
    _refuse(c, f"SELECT count(*) FROM admin_delegation_versions WHERE version_no > (SELECT coalesce(max(version_no), 0) "  # noqa: S608
               f"FROM admin_delegation_versions WHERE reason = '{_RENAME_REASON}') "
               f"AND EXISTS (SELECT 1 FROM admin_delegation_versions WHERE reason = '{_RENAME_REASON}')",
            "a delegation version was made after the one 0039 appended")

    # D-05: remove exactly the version 0039 appended (the immutability guard is suspended for this one statement only)
    c.exec_driver_sql("ALTER TABLE admin_delegation_versions DISABLE TRIGGER trg_admin_delegation_guard")
    c.exec_driver_sql(f"DELETE FROM admin_delegation_versions WHERE reason = '{_RENAME_REASON}'")  # noqa: S608
    c.exec_driver_sql("ALTER TABLE admin_delegation_versions ENABLE TRIGGER trg_admin_delegation_guard")
    c.exec_driver_sql(_DELEGATION_GUARD_0032)
    c.exec_driver_sql("ALTER TABLE admin_delegation_versions DROP CONSTRAINT ck_admin_delegation_grants")
    c.exec_driver_sql(_delegation_check(("PBS_OPERATOR", "REPORT_VIEWER")))

    # D-04: original functions and trigger columns
    c.exec_driver_sql(_RVG_GUARD_0031)
    c.exec_driver_sql(_RVG_ROLE_REMOVED_0031)
    c.exec_driver_sql(_RVG_ROLE_WIDENED_0031)
    c.exec_driver_sql("DROP TRIGGER trg_rvg_revoke_on_user_change ON users")
    c.exec_driver_sql(_RVG_USER_CHANGE_0031)
    c.exec_driver_sql("""CREATE TRIGGER trg_rvg_revoke_on_user_change AFTER UPDATE OF pbs_id, is_active ON users
      FOR EACH ROW EXECUTE FUNCTION trg_rvg_revoke_on_user_change()""")

    c.exec_driver_sql("DROP TRIGGER trg_user_roles_affiliation ON user_roles")
    c.exec_driver_sql("DROP TRIGGER trg_users_affiliation ON users")
    c.exec_driver_sql("DROP FUNCTION trg_user_roles_affiliation()")
    c.exec_driver_sql("DROP FUNCTION trg_users_affiliation()")
    c.exec_driver_sql("DROP FUNCTION bpms_check_user_affiliation(bigint)")

    c.exec_driver_sql("DROP TRIGGER trg_role_permissions_reserved ON role_permissions")
    c.exec_driver_sql("DROP FUNCTION trg_role_permissions_reserved()")
    c.exec_driver_sql("DROP TRIGGER trg_permissions_reserved ON permissions")
    c.exec_driver_sql("DROP FUNCTION trg_permissions_reserved()")
    c.exec_driver_sql(f"DELETE FROM role_permissions WHERE role_id IN (SELECT id FROM roles WHERE name IN ({_sql_list(REB_ROLES)}))")  # noqa: S608
    c.exec_driver_sql("DELETE FROM role_permissions WHERE permission_id IN (SELECT id FROM permissions WHERE code = 'forecast:zone_read')")
    c.exec_driver_sql("DELETE FROM permissions WHERE code = 'forecast:zone_read'")
    c.exec_driver_sql("ALTER TABLE permissions DROP COLUMN reserved")

    c.exec_driver_sql("DROP TRIGGER trg_roles_guard ON roles")
    c.exec_driver_sql("DROP FUNCTION trg_roles_guard()")
    c.exec_driver_sql(f"DELETE FROM roles WHERE name IN ({_sql_list(REB_ROLES)})")  # noqa: S608
    c.exec_driver_sql(f"UPDATE roles SET name = 'REPORT_VIEWER', description = '{_OLD_VIEWER_DESCRIPTION}' "  # noqa: S608
                      "WHERE name = 'PBS_REPORT_VIEWER'")

    c.exec_driver_sql("DROP INDEX ix_users_organization_id")
    c.exec_driver_sql("ALTER TABLE users DROP COLUMN organization_id")
    c.exec_driver_sql("DROP TRIGGER trg_pbs_organization ON pbs")
    c.exec_driver_sql("DROP FUNCTION trg_pbs_organization()")
    c.exec_driver_sql("DROP INDEX ix_pbs_organization_id")
    c.exec_driver_sql("ALTER TABLE pbs DROP COLUMN organization_id")
    c.exec_driver_sql("DROP TABLE organizations")
    c.exec_driver_sql("DROP FUNCTION trg_organizations_guard()")
