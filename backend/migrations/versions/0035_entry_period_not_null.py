"""Task 9, part 2: every entry has a period from now on; consumers may rely on `period_start_at`.

After 0034 every existing row has a period. Two writers remain that insert without one: the data-entry service never does (it
fails closed without a schedule, Task 6), but legacy-only writers do (the demo seed script, SQL fixtures, old code during a
rollback). For them the BEFORE INSERT trigger derives the period from `entry_date`/`entry_hour` exactly as 0034 did (decision U-1:
hour-beginning, Asia/Dhaka, STANDARD-60-BEGINNING v1, the only profile ck_entry_period_gate accepts) and marks the row
`period_backfilled` = "period derived from the legacy fields, not resolved through the PBS's schedule". This assigns no schedule
to any PBS (U-7): the services still refuse to write for a PBS without one; the flag keeps the difference visible.

A row that brings its own period may not claim the flag (as in 0034); a writer that omits `first_recorded_at` gets the row's
`created_at` (the services always set it). Then the six period columns become NOT NULL.

The flag also matters to the entry service: a derived row's stamped version is the interpretation, not a schedule the PBS had,
so editing it is still gated by the PBS's own schedule in force on its date (data_entry.service._profile_for_entry).

Downgrade: the columns become nullable again and the 0034 trigger function returns (rows derived here keep their flag, so 0034's
downgrade still clears them exactly).

No percent signs: statements go through exec_driver_sql verbatim.

Revision ID: 0035
Revises: 0034
"""
from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None

_COLUMNS = ("period_start_at", "period_end_at", "operational_date", "period_number", "schedule_version_id", "first_recorded_at")

_FN_0034 = """CREATE OR REPLACE FUNCTION trg_entry_period_provenance() RETURNS trigger AS $$
BEGIN
  IF NEW.period_backfilled THEN
    RAISE EXCEPTION USING MESSAGE = 'a new entry cannot be marked as backfilled', ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql"""

_FN_0035 = """CREATE OR REPLACE FUNCTION trg_entry_period_provenance() RETURNS trigger AS $$
DECLARE v bigint;
BEGIN
  IF NEW.period_start_at IS NOT NULL THEN
    IF NEW.period_backfilled THEN
      RAISE EXCEPTION USING MESSAGE = 'a new entry cannot be marked as backfilled', ERRCODE = 'check_violation';
    END IF;
    NEW.first_recorded_at := coalesce(NEW.first_recorded_at, NEW.created_at, clock_timestamp());
    RETURN NEW;
  END IF;
  -- legacy-only writer: derive the period under U-1 (the only profile ck_entry_period_gate accepts)
  SELECT sv.id INTO v FROM operational_schedule_versions sv JOIN operational_schedules s ON s.id = sv.schedule_id
   WHERE s.schedule_key = 'STANDARD-60-BEGINNING' AND sv.version_no = 1;
  IF v IS NULL THEN
    RAISE EXCEPTION USING MESSAGE = 'schedule STANDARD-60-BEGINNING v1 is missing; cannot derive the entry period',
                          ERRCODE = 'foreign_key_violation';
  END IF;
  NEW.period_start_at := (NEW.entry_date::timestamp + (NEW.entry_hour::integer * interval '1 hour')) AT TIME ZONE 'Asia/Dhaka';
  NEW.period_end_at := NEW.period_start_at + interval '1 hour';
  NEW.operational_date := NEW.entry_date;
  NEW.period_number := NEW.entry_hour + 1;
  NEW.schedule_version_id := v;
  NEW.first_recorded_at := coalesce(NEW.first_recorded_at, NEW.created_at, clock_timestamp());
  NEW.period_backfilled := true;
  RETURN NEW;
END $$ LANGUAGE plpgsql"""


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql(_FN_0035)
    missing = c.exec_driver_sql("SELECT count(*) FROM hourly_power_entries WHERE period_start_at IS NULL "
                                "OR first_recorded_at IS NULL").scalar()
    if missing:
        raise RuntimeError(f"0035: {missing} entries have no period or no first_recorded_at; run 0034 first")
    c.exec_driver_sql("ALTER TABLE hourly_power_entries " + ", ".join(f"ALTER COLUMN {col} SET NOT NULL" for col in _COLUMNS))


def downgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("ALTER TABLE hourly_power_entries " + ", ".join(f"ALTER COLUMN {col} DROP NOT NULL" for col in _COLUMNS))
    c.exec_driver_sql(_FN_0034)
