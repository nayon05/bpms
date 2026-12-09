"""Task 9: backfill the canonical period of legacy entries as hour-beginning (decision U-1, docs/decisions.md).

U-1 (owner decision, 2026-12-09): a legacy `entry_hour` H is the period H:00 to (H+1):00 Asia/Dhaka, the same as new data. So
every entry whose period columns are still NULL gets exactly the period the existing CHECK ck_entry_period_gate allows:

* period_start_at = (entry_date + entry_hour hours) AT TIME ZONE 'Asia/Dhaka', period_end_at = start + 1 hour,
  operational_date = entry_date, period_number = entry_hour + 1, period_kind REGULAR;
* schedule_version_id = STANDARD-60-BEGINNING version 1 (the profile under which the interpretation holds; seeded by 0021).
  This stamps the INTERPRETATION on history. It assigns no schedule to any PBS (U-7: nothing is assigned automatically);
* first_recorded_at = created_at (the row's own insert time; never the migration time); is_late stays false: lateness was
  never measured for legacy rows, and no late reason is invented.

Provenance: the new column `period_backfilled` is true exactly for these rows, so the interpretation stays visible and the
downgrade can undo it precisely. It is false for every row a service writes, can only become true together with the first
filling of the period (this backfill), and never changes afterwards (trigger trg_entry_period_guard, replaced below; an INSERT
claiming it is refused by trg_entries_period_provenance).

Nothing else changes: values, statuses, legacy fields, the legacy unique constraint and the guard triggers stay in force while
the rows are updated (the state guard and the period guard still check every row; the revision trigger writes nothing because
no value or status changes). Only the `updated_at` stamping trigger is switched off for the duration of the UPDATE, inside this
transaction, so `updated_at` keeps meaning "last changed by a person or service". The partial unique index is kept: rows written
later by a legacy-only writer (seed scripts, old code) still have NULL periods and are not made NOT NULL here (gate relaxation).

The migration refuses to finish if any row is left without a period. One UPDATE in the migration transaction: the expected volume
(3 to 12 months of hourly feeder data) is a few million rows at most; state the row count when running it in production.

No percent signs: statements go through exec_driver_sql verbatim (the backfill UPDATE uses a bound parameter).

Revision ID: 0034
Revises: 0033
"""
import sqlalchemy as sa
from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None

_GUARD_0022 = """CREATE OR REPLACE FUNCTION trg_entry_period_guard() RETURNS trigger AS $$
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

_GUARD_0034 = """CREATE OR REPLACE FUNCTION trg_entry_period_guard() RETURNS trigger AS $$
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
  -- U-1 provenance: may only become true together with the first filling of the period (the backfill), never change after.
  IF NEW.period_backfilled IS DISTINCT FROM OLD.period_backfilled
     AND NOT (OLD.period_start_at IS NULL AND NEW.period_start_at IS NOT NULL
              AND NOT OLD.period_backfilled AND NEW.period_backfilled) THEN
    RAISE EXCEPTION USING MESSAGE = 'entry period provenance cannot change', ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql"""

_PROVENANCE_FN = """CREATE FUNCTION trg_entry_period_provenance() RETURNS trigger AS $$
BEGIN
  IF NEW.period_backfilled THEN
    RAISE EXCEPTION USING MESSAGE = 'a new entry cannot be marked as backfilled', ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql"""


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("ALTER TABLE hourly_power_entries ADD COLUMN period_backfilled boolean NOT NULL DEFAULT false")
    c.exec_driver_sql("""ALTER TABLE hourly_power_entries ADD CONSTRAINT ck_entry_backfill_has_period CHECK (
      NOT period_backfilled OR period_start_at IS NOT NULL)""")
    c.exec_driver_sql(_GUARD_0034)
    c.exec_driver_sql(_PROVENANCE_FN)
    c.exec_driver_sql("""CREATE TRIGGER trg_entries_period_provenance BEFORE INSERT ON hourly_power_entries
      FOR EACH ROW EXECUTE FUNCTION trg_entry_period_provenance()""")

    version_id = c.exec_driver_sql("""SELECT v.id FROM operational_schedule_versions v
      JOIN operational_schedules s ON s.id = v.schedule_id
      WHERE s.schedule_key = 'STANDARD-60-BEGINNING' AND v.version_no = 1
        AND v.timezone = 'Asia/Dhaka' AND v.day_start_minute = 0 AND v.period_minutes = 60
        AND v.period_convention = 'BEGINNING'""").scalar()
    if version_id is None:
        raise RuntimeError("0034: schedule STANDARD-60-BEGINNING v1 (Asia/Dhaka, 00:00, 60 min, BEGINNING) is missing; "
                           "the U-1 backfill cannot state which profile it applied")

    c.exec_driver_sql("ALTER TABLE hourly_power_entries DISABLE TRIGGER trg_entries_updated_at")
    c.execute(sa.text("""UPDATE hourly_power_entries SET
        period_start_at = (entry_date::timestamp + (entry_hour::integer * interval '1 hour')) AT TIME ZONE 'Asia/Dhaka',
        period_end_at = ((entry_date::timestamp + (entry_hour::integer * interval '1 hour')) AT TIME ZONE 'Asia/Dhaka')
                        + interval '1 hour',
        operational_date = entry_date,
        period_number = entry_hour + 1,
        schedule_version_id = :version_id,
        first_recorded_at = coalesce(first_recorded_at, created_at),
        period_backfilled = true
      WHERE period_start_at IS NULL"""), {"version_id": int(version_id)})
    c.exec_driver_sql("ALTER TABLE hourly_power_entries ENABLE TRIGGER trg_entries_updated_at")

    left = c.exec_driver_sql("SELECT count(*) FROM hourly_power_entries WHERE period_start_at IS NULL").scalar()
    if left:
        raise RuntimeError(f"0034: {left} entries still have no period after the backfill")


def downgrade() -> None:
    # Undo exactly the backfilled rows (period_backfilled = true); rows written by the services keep their periods. The period
    # guard refuses clearing a period, so it is switched off for this UPDATE only, inside the migration transaction.
    c = op.get_bind()
    c.exec_driver_sql("ALTER TABLE hourly_power_entries DISABLE TRIGGER trg_entries_period_guard")
    c.exec_driver_sql("ALTER TABLE hourly_power_entries DISABLE TRIGGER trg_entries_updated_at")
    c.exec_driver_sql("""UPDATE hourly_power_entries SET period_start_at = NULL, period_end_at = NULL, operational_date = NULL,
        period_number = NULL, schedule_version_id = NULL, first_recorded_at = NULL, period_backfilled = false
      WHERE period_backfilled""")
    c.exec_driver_sql("ALTER TABLE hourly_power_entries ENABLE TRIGGER trg_entries_updated_at")
    c.exec_driver_sql("ALTER TABLE hourly_power_entries ENABLE TRIGGER trg_entries_period_guard")
    c.exec_driver_sql("DROP TRIGGER trg_entries_period_provenance ON hourly_power_entries")
    c.exec_driver_sql("DROP FUNCTION trg_entry_period_provenance()")
    c.exec_driver_sql(_GUARD_0022)
    c.exec_driver_sql("ALTER TABLE hourly_power_entries DROP CONSTRAINT ck_entry_backfill_has_period")
    c.exec_driver_sql("ALTER TABLE hourly_power_entries DROP COLUMN period_backfilled")
