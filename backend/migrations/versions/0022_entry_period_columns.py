"""canonical period columns on hourly_power_entries - additive, NULL for every existing row (Task 3, part 2)

Proposed design: docs/operational-time-tou-data-model.md (Task 0A). EXPAND step only:

* Nine columns are ADDED. The five identity columns (period_start_at, period_end_at, operational_date, period_number,
  schedule_version_id) and first_recorded_at stay NULL for existing rows; they are filled by new writes (a later task) and by an
  assessed, separately approved backfill (U-1). period_kind and is_late have constant defaults, so adding them rewrites nothing.
* NOTHING existing changes: the legacy key (entry_date, entry_hour), uq_entry_assignment_date_hour, ck_entry_hour, the
  within-assignment, state-guard and revision triggers, and every index stay exactly as they are. No row is updated.
* Consistency is enforced by CHECK constraints: the identity columns are all-or-none; end after start; the legacy fields
  agree (entry_date = operational_date, entry_hour = period_number - 1); and, for the only supported profile, the period
  equals the legacy hour (ck_entry_period_gate, replaced when a capability is relaxed): start = entry_date + entry_hour in
  Asia/Dhaka, end = start + 1 hour.
* New identity: a PARTIAL unique index on (assignment_id, period_start_at) where it is set (it becomes plain once every row
  is backfilled). Duplicates against not-yet-backfilled rows are still stopped by the retained legacy unique constraint.
* A separate BEFORE UPDATE trigger keeps the period identity, is_late and late_reason immutable once set (a NULL identity may
  be filled once, for the backfill). The existing triggers are not replaced.

Not here (later tasks): revision-table columns for late writes, population of the columns by the service, reports, ML.

No percent signs: statements go through exec_driver_sql verbatim.

Revision ID: 0022
Revises: 0021
"""
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

_GUARD_FN = """CREATE FUNCTION trg_entry_period_guard() RETURNS trigger AS $$
BEGIN
  IF OLD.period_start_at IS NOT NULL AND (
       NEW.period_start_at IS DISTINCT FROM OLD.period_start_at
    OR NEW.period_end_at IS DISTINCT FROM OLD.period_end_at
    OR NEW.operational_date IS DISTINCT FROM OLD.operational_date
    OR NEW.period_number IS DISTINCT FROM OLD.period_number
    OR NEW.schedule_version_id IS DISTINCT FROM OLD.schedule_version_id
    OR NEW.period_kind IS DISTINCT FROM OLD.period_kind) THEN
    RAISE EXCEPTION USING MESSAGE = 'entry period identity cannot change', ERRCODE = 'restrict_violation';
  END IF;
  IF NEW.is_late IS DISTINCT FROM OLD.is_late
     OR (OLD.late_reason IS NOT NULL AND NEW.late_reason IS DISTINCT FROM OLD.late_reason) THEN
    RAISE EXCEPTION USING MESSAGE = 'entry lateness and late reason cannot change', ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql"""


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("""ALTER TABLE hourly_power_entries
      ADD COLUMN period_start_at timestamptz,
      ADD COLUMN period_end_at timestamptz,
      ADD COLUMN operational_date date,
      ADD COLUMN period_number smallint,
      ADD COLUMN schedule_version_id bigint,
      ADD COLUMN period_kind varchar(12) NOT NULL DEFAULT 'REGULAR',
      ADD COLUMN is_late boolean NOT NULL DEFAULT false,
      ADD COLUMN late_reason text,
      ADD COLUMN first_recorded_at timestamptz""")
    c.exec_driver_sql("""ALTER TABLE hourly_power_entries ADD CONSTRAINT fk_entry_schedule_version
      FOREIGN KEY (schedule_version_id) REFERENCES operational_schedule_versions(id) ON DELETE RESTRICT""")
    c.exec_driver_sql("""ALTER TABLE hourly_power_entries ADD CONSTRAINT ck_entry_period_complete CHECK (
      (period_start_at IS NULL) = (period_end_at IS NULL)
      AND (period_start_at IS NULL) = (operational_date IS NULL)
      AND (period_start_at IS NULL) = (period_number IS NULL)
      AND (period_start_at IS NULL) = (schedule_version_id IS NULL))""")
    c.exec_driver_sql("""ALTER TABLE hourly_power_entries ADD CONSTRAINT ck_entry_period_order CHECK (
      period_end_at IS NULL OR period_end_at > period_start_at)""")
    c.exec_driver_sql("""ALTER TABLE hourly_power_entries ADD CONSTRAINT ck_entry_period_number CHECK (
      period_number IS NULL OR period_number >= 1)""")
    c.exec_driver_sql("""ALTER TABLE hourly_power_entries ADD CONSTRAINT ck_entry_period_kind CHECK (
      period_kind IN ('REGULAR', 'TRANSITION'))""")
    c.exec_driver_sql("""ALTER TABLE hourly_power_entries ADD CONSTRAINT ck_entry_period_legacy CHECK (
      period_start_at IS NULL OR (entry_date = operational_date AND entry_hour = period_number - 1))""")
    c.exec_driver_sql("""ALTER TABLE hourly_power_entries ADD CONSTRAINT ck_entry_period_gate CHECK (
      period_start_at IS NULL OR (
        period_start_at = ((entry_date::timestamp + (entry_hour::integer * interval '1 hour')) AT TIME ZONE 'Asia/Dhaka')
        AND period_end_at = period_start_at + interval '1 hour'
        AND period_kind = 'REGULAR'))""")
    c.exec_driver_sql("""ALTER TABLE hourly_power_entries ADD CONSTRAINT ck_entry_late_reason CHECK (
      NOT is_late OR (late_reason IS NOT NULL AND btrim(late_reason) <> '' AND length(late_reason) <= 500))""")
    c.exec_driver_sql("""CREATE UNIQUE INDEX uq_entry_assignment_period ON hourly_power_entries (assignment_id, period_start_at)
      WHERE period_start_at IS NOT NULL""")
    c.exec_driver_sql("""CREATE INDEX ix_entries_pbs_period ON hourly_power_entries (pbs_id, period_start_at)
      WHERE period_start_at IS NOT NULL""")
    c.exec_driver_sql("""CREATE INDEX ix_entries_feeder_period ON hourly_power_entries (feeder_id, period_start_at)
      WHERE period_start_at IS NOT NULL""")
    c.exec_driver_sql(_GUARD_FN)
    c.exec_driver_sql("""CREATE TRIGGER trg_entries_period_guard BEFORE UPDATE ON hourly_power_entries
      FOR EACH ROW EXECUTE FUNCTION trg_entry_period_guard()""")


def downgrade() -> None:
    # The legacy fields were never altered and agree with these columns (ck_entry_period_legacy / _gate), so dropping them
    # loses no information that is not derivable from entry_date and entry_hour under the supported profile.
    c = op.get_bind()
    c.exec_driver_sql("DROP TRIGGER trg_entries_period_guard ON hourly_power_entries")
    c.exec_driver_sql("DROP FUNCTION trg_entry_period_guard()")
    c.exec_driver_sql("DROP INDEX ix_entries_feeder_period")
    c.exec_driver_sql("DROP INDEX ix_entries_pbs_period")
    c.exec_driver_sql("DROP INDEX uq_entry_assignment_period")
    for name in ("ck_entry_late_reason", "ck_entry_period_gate", "ck_entry_period_legacy", "ck_entry_period_kind",
                 "ck_entry_period_number", "ck_entry_period_order", "ck_entry_period_complete", "fk_entry_schedule_version"):
        c.exec_driver_sql(f"ALTER TABLE hourly_power_entries DROP CONSTRAINT {name}")
    c.exec_driver_sql("""ALTER TABLE hourly_power_entries
      DROP COLUMN first_recorded_at, DROP COLUMN late_reason, DROP COLUMN is_late, DROP COLUMN period_kind,
      DROP COLUMN schedule_version_id, DROP COLUMN period_number, DROP COLUMN operational_date,
      DROP COLUMN period_end_at, DROP COLUMN period_start_at""")
