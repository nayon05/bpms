"""ml_target_definitions with approval gate; target permissions; strictly ordered revision timestamps

* No definition is seeded: the business has not confirmed how demand is measured or derived.
* Approved definitions are immutable (trigger); approval requires hour convention, approver, sign-off note.
* hourly_power_entry_revisions.recorded_at now defaults to clock_timestamp() so revisions made inside one
  transaction still get distinct, correctly ordered times (needed for 'as known at cutoff' reconstruction).

Revision ID: 0010
Revises: 0009
"""
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

_STATUSES = "'DRAFT','SUBMITTED','APPROVED','CORRECTED','LOCKED'"

_TABLE = f"""
CREATE TABLE ml_target_definitions (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name varchar(100) NOT NULL,
  version integer NOT NULL,
  description text NOT NULL,
  source_semantics varchar(20) NOT NULL,
  spec jsonb NOT NULL,
  feeder_aggregation varchar(10) NOT NULL,
  eligible_statuses text[] NOT NULL,
  hour_convention varchar(16),
  timezone varchar(64) NOT NULL DEFAULT 'Asia/Dhaka',
  status varchar(10) NOT NULL DEFAULT 'DRAFT',
  created_by bigint NOT NULL REFERENCES users(id),
  approved_by bigint REFERENCES users(id),
  approved_at timestamptz,
  approval_note text,
  retired_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_target_name_version UNIQUE (name, version),
  CONSTRAINT ck_target_version CHECK (version >= 1),
  CONSTRAINT ck_target_status CHECK (status IN ('DRAFT','APPROVED','RETIRED')),
  CONSTRAINT ck_target_semantics CHECK (source_semantics IN ('MEASURED','OPERATOR_ENTERED','DERIVED')),
  CONSTRAINT ck_target_aggregation CHECK (feeder_aggregation IN ('SUM','MEAN','MAX')),
  CONSTRAINT ck_target_hour_convention CHECK (hour_convention IS NULL OR hour_convention IN ('HOUR_BEGINNING','HOUR_ENDING')),
  CONSTRAINT ck_target_eligible CHECK (cardinality(eligible_statuses) > 0
        AND eligible_statuses <@ ARRAY[{_STATUSES}]::text[]),
  CONSTRAINT ck_target_approved_fields CHECK (status = 'DRAFT' OR (
        hour_convention IS NOT NULL AND approved_by IS NOT NULL AND approved_at IS NOT NULL
        AND approval_note IS NOT NULL AND length(btrim(approval_note)) >= 10)),
  CONSTRAINT ck_target_retired CHECK ((status = 'RETIRED') = (retired_at IS NOT NULL)))
"""

_GUARD = """
CREATE FUNCTION trg_target_guard() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.status <> 'DRAFT' THEN
      RAISE EXCEPTION USING MESSAGE = 'approved or retired target definitions cannot be deleted',
        ERRCODE = 'restrict_violation';
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.status = 'DRAFT' THEN
    IF NEW.status NOT IN ('DRAFT', 'APPROVED') THEN
      RAISE EXCEPTION USING MESSAGE = 'a DRAFT target definition can only be approved (or deleted)',
        ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  IF NEW.name <> OLD.name OR NEW.version <> OLD.version OR NEW.description <> OLD.description
     OR NEW.source_semantics <> OLD.source_semantics OR NEW.spec IS DISTINCT FROM OLD.spec
     OR NEW.feeder_aggregation <> OLD.feeder_aggregation
     OR NEW.eligible_statuses IS DISTINCT FROM OLD.eligible_statuses
     OR NEW.hour_convention IS DISTINCT FROM OLD.hour_convention OR NEW.timezone <> OLD.timezone
     OR NEW.created_by <> OLD.created_by OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
     OR NEW.approved_at IS DISTINCT FROM OLD.approved_at
     OR NEW.approval_note IS DISTINCT FROM OLD.approval_note THEN
    RAISE EXCEPTION USING
      MESSAGE = 'approved target definitions are immutable; create a new version instead',
      ERRCODE = 'check_violation';
  END IF;
  IF OLD.status = 'RETIRED' AND (NEW.status <> 'RETIRED' OR NEW.retired_at IS DISTINCT FROM OLD.retired_at) THEN
    RAISE EXCEPTION USING MESSAGE = 'retired target definitions cannot be changed',
      ERRCODE = 'check_violation';
  END IF;
  IF OLD.status = 'APPROVED' AND NEW.status NOT IN ('APPROVED', 'RETIRED') THEN
    RAISE EXCEPTION USING MESSAGE = 'an APPROVED target definition can only be retired',
      ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql
"""

_NEW_PERMS = "('forecast:target_manage'), ('forecast:target_approve')"


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql(_TABLE)
    c.exec_driver_sql(_GUARD)
    c.exec_driver_sql("CREATE TRIGGER trg_target_guard BEFORE UPDATE OR DELETE ON ml_target_definitions "
                      "FOR EACH ROW EXECUTE FUNCTION trg_target_guard()")
    c.exec_driver_sql("CREATE TRIGGER trg_target_updated_at BEFORE UPDATE ON ml_target_definitions "
                      "FOR EACH ROW EXECUTE FUNCTION set_updated_at()")
    c.exec_driver_sql(f"INSERT INTO permissions (code) VALUES {_NEW_PERMS}")
    c.exec_driver_sql("INSERT INTO role_permissions (role_id, permission_id) "
                      "SELECT r.id, p.id FROM roles r JOIN permissions p "
                      "ON p.code IN ('forecast:target_manage', 'forecast:target_approve') WHERE r.name = 'SUPER_ADMIN'")
    c.exec_driver_sql("ALTER TABLE hourly_power_entry_revisions ALTER COLUMN recorded_at SET DEFAULT clock_timestamp()")


def downgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("ALTER TABLE hourly_power_entry_revisions ALTER COLUMN recorded_at SET DEFAULT now()")
    c.exec_driver_sql("DELETE FROM role_permissions WHERE permission_id IN "
                      "(SELECT id FROM permissions WHERE code IN ('forecast:target_manage', 'forecast:target_approve'))")
    c.exec_driver_sql("DELETE FROM permissions WHERE code IN ('forecast:target_manage', 'forecast:target_approve')")
    c.exec_driver_sql("DROP TABLE ml_target_definitions")
    c.exec_driver_sql("DROP FUNCTION trg_target_guard()")
