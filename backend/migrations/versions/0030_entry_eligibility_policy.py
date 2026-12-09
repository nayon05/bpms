"""D-02: the ONE global, versioned entry-eligibility policy (which statuses count as evidence in reports and ML).

* `statuses` is a non-empty set drawn from SUBMITTED, APPROVED, CORRECTED, LOCKED; DRAFT never (owner decision 2026-12-09).
  The register's PENDING/REJECTED are SUBMITTED / returned-to-DRAFT; the include-list excludes everything it does not name.
* Seeded baseline version 1 = APPROVED, CORRECTED, LOCKED from 2000-01-01 (the approved default and the former
  `report_default_statuses` setting), so a version is always in force.
* Same guard as 0026/0029: immutable, a new version strictly in the future and after every other one, DELETE only for a
  version that has not taken effect and is not the baseline. The trigger also refuses duplicate statuses (a CHECK cannot).
* eligibility:configure is granted to SUPER_ADMIN only; the service also requires the SUPER_ADMIN role.
* `ml_training_runs.dataset_policy` (JSONB, NULL for runs before this revision = not recorded): the policy version in force at
  extraction, the statuses the target actually used, and how many extracted entries each other status excluded.

No percent signs: statements go through exec_driver_sql verbatim.

Revision ID: 0030
Revises: 0029
"""
from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("""CREATE TABLE entry_eligibility_policy_versions (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      version_no integer NOT NULL,
      statuses text[] NOT NULL,
      effective_from timestamptz NOT NULL,
      reason text NOT NULL,
      created_by bigint REFERENCES users(id),
      created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      CONSTRAINT uq_eligibility_version_no UNIQUE (version_no),
      CONSTRAINT uq_eligibility_effective_from UNIQUE (effective_from),
      CONSTRAINT ck_eligibility_statuses CHECK (cardinality(statuses) >= 1
        AND array_position(statuses, NULL) IS NULL
        AND statuses <@ ARRAY['SUBMITTED', 'APPROVED', 'CORRECTED', 'LOCKED']::text[]),
      CONSTRAINT ck_eligibility_version_no CHECK (version_no >= 1),
      CONSTRAINT ck_eligibility_reason CHECK (char_length(btrim(reason)) >= 3))""")
    c.exec_driver_sql("""CREATE FUNCTION trg_eligibility_version_guard() RETURNS trigger AS $$
    BEGIN
      IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'eligibility policy versions are immutable' USING ERRCODE = 'restrict_violation';
      ELSIF TG_OP = 'DELETE' THEN
        IF OLD.version_no = 1 OR OLD.effective_from <= clock_timestamp() THEN
          RAISE EXCEPTION 'only an eligibility policy version that has not taken effect yet can be removed' USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN OLD;
      END IF;
      IF (SELECT count(DISTINCT s) <> count(s) FROM unnest(NEW.statuses) AS s) THEN
        RAISE EXCEPTION 'eligibility policy statuses must be unique' USING ERRCODE = 'check_violation';
      END IF;
      IF NEW.version_no > 1 THEN
        IF NEW.effective_from <= clock_timestamp() THEN
          RAISE EXCEPTION 'an eligibility policy version must take effect in the future' USING ERRCODE = 'check_violation';
        END IF;
        IF EXISTS (SELECT 1 FROM entry_eligibility_policy_versions v WHERE v.effective_from >= NEW.effective_from OR v.version_no >= NEW.version_no) THEN
          RAISE EXCEPTION 'an eligibility policy version must come after every existing version' USING ERRCODE = 'check_violation';
        END IF;
      END IF;
      RETURN NEW;
    END $$ LANGUAGE plpgsql""")
    c.exec_driver_sql("""CREATE TRIGGER trg_eligibility_version_guard BEFORE INSERT OR UPDATE OR DELETE ON entry_eligibility_policy_versions
      FOR EACH ROW EXECUTE FUNCTION trg_eligibility_version_guard()""")
    c.exec_driver_sql("""INSERT INTO entry_eligibility_policy_versions (version_no, statuses, effective_from, reason)
      VALUES (1, ARRAY['APPROVED', 'CORRECTED', 'LOCKED']::text[], '2000-01-01 00:00:00+00', 'Approved baseline (D-02 default)')""")
    c.exec_driver_sql("ALTER TABLE ml_training_runs ADD COLUMN dataset_policy jsonb")
    c.exec_driver_sql("INSERT INTO permissions (code) VALUES ('eligibility:configure')")
    c.exec_driver_sql("INSERT INTO role_permissions (role_id, permission_id) "
                      "SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code = 'eligibility:configure' "
                      "WHERE r.name = 'SUPER_ADMIN'")


def downgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("DELETE FROM role_permissions WHERE permission_id IN "
                      "(SELECT id FROM permissions WHERE code = 'eligibility:configure')")
    c.exec_driver_sql("DELETE FROM permissions WHERE code = 'eligibility:configure'")
    c.exec_driver_sql("ALTER TABLE ml_training_runs DROP COLUMN dataset_policy")
    c.exec_driver_sql("DROP TABLE entry_eligibility_policy_versions")
    c.exec_driver_sql("DROP FUNCTION trg_eligibility_version_guard()")
