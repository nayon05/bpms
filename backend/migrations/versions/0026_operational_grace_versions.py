"""B1 (U-5, U-10): the globally configurable, versioned grace period.

* ONE global setting, no PBS or schedule scope: the table has no such column. The grace stored on schedule versions (0021, pinned
  to 15) is no longer consulted for a write; it stays untouched (versions are immutable) and is documented as legacy.
* Bounds 5 to 60 minutes inclusive (CHECK). The seeded baseline (version 1, 15 minutes) takes effect from 2000-01-01 so a
  version is always in force.
* Versions are immutable (UPDATE refused). A new version must take effect strictly in the future and after every existing
  version, so effective ranges can never overlap. DELETE is allowed only for a version that has not taken effect yet and is
  not the baseline (cancelling a mistake); an effective version is history and is never removed.
* The grace that applies to a period is the version in force at the period's END (see app/shared/grace.py), so nothing already
  decided is recalculated. No entry column is added.
* No new permission: schedules:read / schedules:manage (SUPER_ADMIN only, migration 0024) cover it.

No percent signs: statements go through exec_driver_sql verbatim.

Revision ID: 0026
Revises: 0025
"""
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("""CREATE TABLE operational_grace_versions (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      version_no integer NOT NULL,
      grace_minutes smallint NOT NULL,
      effective_from timestamptz NOT NULL,
      reason text NOT NULL,
      created_by bigint REFERENCES users(id),
      created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      CONSTRAINT uq_grace_version_no UNIQUE (version_no),
      CONSTRAINT uq_grace_effective_from UNIQUE (effective_from),
      CONSTRAINT ck_grace_minutes CHECK (grace_minutes BETWEEN 5 AND 60),
      CONSTRAINT ck_grace_version_no CHECK (version_no >= 1),
      CONSTRAINT ck_grace_reason CHECK (char_length(btrim(reason)) >= 3))""")
    c.exec_driver_sql("""CREATE FUNCTION trg_grace_version_guard() RETURNS trigger AS $$
    BEGIN
      IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'grace versions are immutable' USING ERRCODE = 'restrict_violation';
      ELSIF TG_OP = 'DELETE' THEN
        IF OLD.version_no = 1 OR OLD.effective_from <= clock_timestamp() THEN
          RAISE EXCEPTION 'only a grace version that has not taken effect yet can be removed' USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN OLD;
      END IF;
      IF NEW.version_no > 1 THEN
        IF NEW.effective_from <= clock_timestamp() THEN
          RAISE EXCEPTION 'a grace version must take effect in the future' USING ERRCODE = 'check_violation';
        END IF;
        IF EXISTS (SELECT 1 FROM operational_grace_versions g WHERE g.effective_from >= NEW.effective_from OR g.version_no >= NEW.version_no) THEN
          RAISE EXCEPTION 'a grace version must come after every existing version' USING ERRCODE = 'check_violation';
        END IF;
      END IF;
      RETURN NEW;
    END $$ LANGUAGE plpgsql""")
    c.exec_driver_sql("""CREATE TRIGGER trg_grace_version_guard BEFORE INSERT OR UPDATE OR DELETE ON operational_grace_versions
      FOR EACH ROW EXECUTE FUNCTION trg_grace_version_guard()""")
    c.exec_driver_sql("""INSERT INTO operational_grace_versions (version_no, grace_minutes, effective_from, reason)
      VALUES (1, 15, '2000-01-01 00:00:00+00', 'Approved baseline (U-10 default 15 minutes)')""")


def downgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("DROP TABLE operational_grace_versions")
    c.exec_driver_sql("DROP FUNCTION trg_grace_version_guard()")
