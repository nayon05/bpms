"""Task 10 stage 10b: the database accepts every GATE-1 profile; an entry's period must lie on ITS schedule version's grid.

Decisions (docs/decisions.md): U-5 (a profile change applies from a future operational day; no TRANSITION period), GATE-1 (every
profile value may change; ENDING changes only the label), GATE-2 (periods lie inside one clock hour).

Schedule versions:
* ck_schedule_profile_gate (only 00:00 / 60 / BEGINNING) is replaced by ck_schedule_profile_values: timezone Asia/Dhaka; periods
  of 15, 30 or 60 minutes; the day start a multiple of the period length; BEGINNING or ENDING. Grace stays pinned to 15 (B1: the
  grace is one global setting; the column is legacy) and the late-entry policy to ALLOW_REASON. The application still refuses
  non-standard profiles (operational_time.require_standard) until stage 10f opens the gate.

Entries:
* The fixed-grid CHECKs ck_entry_period_gate and ck_entry_period_legacy are replaced by the trigger trg_entries_period_validate
  (BEFORE INSERT OR UPDATE; named to run after trg_entries_period_provenance, which derives a legacy-only insert's period): the
  period is period_number of operational_date on the grid of schedule_version_id (start = operational date + day start +
  (number - 1) x length, in the version's timezone; end = start + length; 1 <= number <= periods per day); entry_date equals
  operational_date; entry_hour equals period_number - 1 on the 00:00/60-minute grid and is NULL on any other grid (a label there
  would mislead: hour 0 of a 06:00 day is 06:00); period_kind REGULAR.
* entry_hour becomes nullable (ck_entry_hour still bounds it when set).
* Identity: the partial unique index on (assignment_id, period_start_at) becomes the UNIQUE constraint uq_entry_assignment_period,
  and the legacy UNIQUE (assignment_id, entry_date, entry_hour) is dropped (last, as planned). On the standard grid the two are
  equivalent (the trigger ties the label to the instant); off it only the instant identifies a period. The same instant can
  therefore never be entered twice for one feeder assignment, even where two grids overlap at a profile switch.
* The state guard compares identity NULL-safely (IS DISTINCT FROM), since entry_hour can now be NULL.
* Attribution: an entry belongs to the feeder assignment covering its OPERATIONAL date (the existing within-assignment trigger
  checks entry_date = operational_date), so one operational day of a feeder belongs to one PBS.

Downgrade refuses while any version is non-standard or any entry has no legacy hour; otherwise it restores the 0022/0035 objects.

No percent signs: statements go through exec_driver_sql verbatim.

Revision ID: 0036
Revises: 0035
"""
from alembic import op

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None

_VALIDATE_FN = """CREATE FUNCTION trg_entry_period_validate() RETURNS trigger AS $$
DECLARE tz text; ds integer; pm integer; expect timestamptz;
BEGIN
  IF NEW.schedule_version_id IS NULL OR NEW.period_start_at IS NULL OR NEW.period_end_at IS NULL
     OR NEW.operational_date IS NULL OR NEW.period_number IS NULL THEN
    RETURN NEW;    -- the NOT NULL constraints (0035) refuse an incomplete period with their own names
  END IF;
  SELECT timezone, day_start_minute, period_minutes INTO tz, ds, pm
    FROM operational_schedule_versions WHERE id = NEW.schedule_version_id;
  IF tz IS NULL THEN
    RETURN NEW;    -- unknown version: fk_entry_schedule_version refuses it by name
  END IF;
  IF NEW.period_number < 1 OR NEW.period_number > 1440 / pm THEN
    RAISE EXCEPTION USING MESSAGE = 'entry period: period_number is outside the operational day of its schedule version',
                          ERRCODE = 'check_violation';
  END IF;
  expect := ((NEW.operational_date::timestamp + make_interval(mins => ds + (NEW.period_number - 1) * pm)) AT TIME ZONE tz);
  IF NEW.period_start_at <> expect OR NEW.period_end_at <> expect + make_interval(mins => pm) THEN
    RAISE EXCEPTION USING MESSAGE = 'entry period: start and end are not on the grid of its schedule version',
                          ERRCODE = 'check_violation';
  END IF;
  IF NEW.period_kind <> 'REGULAR' THEN
    RAISE EXCEPTION USING MESSAGE = 'entry period: only REGULAR periods exist (U-5: no TRANSITION period)',
                          ERRCODE = 'check_violation';
  END IF;
  IF NEW.entry_date IS DISTINCT FROM NEW.operational_date THEN
    RAISE EXCEPTION USING MESSAGE = 'entry period: entry_date must equal operational_date', ERRCODE = 'check_violation';
  END IF;
  IF ds = 0 AND pm = 60 THEN
    IF NEW.entry_hour IS DISTINCT FROM NEW.period_number - 1 THEN
      RAISE EXCEPTION USING MESSAGE = 'entry period: entry_hour must equal period_number - 1 on the standard grid',
                            ERRCODE = 'check_violation';
    END IF;
  ELSIF NEW.entry_hour IS NOT NULL THEN
    RAISE EXCEPTION USING MESSAGE = 'entry period: entry_hour has no meaning off the 00:00/60-minute grid and must be NULL',
                          ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql"""

_STATE_GUARD_HEAD_OLD = """IF NEW.assignment_id <> OLD.assignment_id OR NEW.feeder_id <> OLD.feeder_id
     OR NEW.pbs_id <> OLD.pbs_id OR NEW.entry_date <> OLD.entry_date
     OR NEW.entry_hour <> OLD.entry_hour THEN"""
_STATE_GUARD_HEAD_NEW = """IF NEW.assignment_id IS DISTINCT FROM OLD.assignment_id OR NEW.feeder_id IS DISTINCT FROM OLD.feeder_id
     OR NEW.pbs_id IS DISTINCT FROM OLD.pbs_id OR NEW.entry_date IS DISTINCT FROM OLD.entry_date
     OR NEW.entry_hour IS DISTINCT FROM OLD.entry_hour THEN"""


def _replace_state_guard(c, old: str, new: str) -> None:  # type: ignore[no-untyped-def]
    src = c.exec_driver_sql("SELECT prosrc FROM pg_proc WHERE proname = 'trg_entry_state_guard'").scalar()
    if old not in src:
        raise RuntimeError("0036: trg_entry_state_guard does not have the expected identity check; refusing to rewrite it")
    c.exec_driver_sql("CREATE OR REPLACE FUNCTION trg_entry_state_guard() RETURNS trigger AS $$" + src.replace(old, new)
                      + "$$ LANGUAGE plpgsql")


def upgrade() -> None:
    c = op.get_bind()
    # schedule versions: GATE-1 values
    c.exec_driver_sql("ALTER TABLE operational_schedule_versions DROP CONSTRAINT ck_schedule_profile_gate")
    c.exec_driver_sql("""ALTER TABLE operational_schedule_versions ADD CONSTRAINT ck_schedule_profile_values CHECK (
      timezone = 'Asia/Dhaka' AND period_minutes IN (15, 30, 60) AND mod(day_start_minute, period_minutes) = 0
      AND period_convention IN ('BEGINNING', 'ENDING') AND grace_minutes = 15 AND late_entry_policy = 'ALLOW_REASON')""")

    # entries: the grid comes from the entry's own schedule version
    c.exec_driver_sql("ALTER TABLE hourly_power_entries DROP CONSTRAINT ck_entry_period_gate")
    c.exec_driver_sql("ALTER TABLE hourly_power_entries DROP CONSTRAINT ck_entry_period_legacy")
    c.exec_driver_sql(_VALIDATE_FN)
    c.exec_driver_sql("""CREATE TRIGGER trg_entries_period_validate BEFORE INSERT OR UPDATE ON hourly_power_entries
      FOR EACH ROW EXECUTE FUNCTION trg_entry_period_validate()""")
    c.exec_driver_sql("ALTER TABLE hourly_power_entries ALTER COLUMN entry_hour DROP NOT NULL")
    _replace_state_guard(c, _STATE_GUARD_HEAD_OLD, _STATE_GUARD_HEAD_NEW)

    # identity: the period instant; the legacy key goes last
    c.exec_driver_sql("DROP INDEX uq_entry_assignment_period")
    c.exec_driver_sql("""ALTER TABLE hourly_power_entries ADD CONSTRAINT uq_entry_assignment_period
      UNIQUE (assignment_id, period_start_at)""")
    c.exec_driver_sql("ALTER TABLE hourly_power_entries DROP CONSTRAINT uq_entry_assignment_date_hour")

    # every existing row must satisfy the new trigger: re-check them all (no value changes; the UPDATE is a no-op touch)
    bad = c.exec_driver_sql("""SELECT count(*) FROM hourly_power_entries e JOIN operational_schedule_versions v
      ON v.id = e.schedule_version_id
      WHERE e.period_start_at <> ((e.operational_date::timestamp
              + make_interval(mins => v.day_start_minute + (e.period_number - 1) * v.period_minutes)) AT TIME ZONE v.timezone)
         OR e.period_end_at <> e.period_start_at + make_interval(mins => v.period_minutes)
         OR e.entry_date <> e.operational_date
         OR (v.day_start_minute = 0 AND v.period_minutes = 60 AND e.entry_hour IS DISTINCT FROM e.period_number - 1)""").scalar()
    if bad:
        raise RuntimeError(f"0036: {bad} entries are not on their schedule version's grid")


def downgrade() -> None:
    c = op.get_bind()
    off = c.exec_driver_sql("""SELECT (SELECT count(*) FROM operational_schedule_versions
        WHERE NOT (timezone = 'Asia/Dhaka' AND day_start_minute = 0 AND period_minutes = 60 AND period_convention = 'BEGINNING'))
      + (SELECT count(*) FROM hourly_power_entries WHERE entry_hour IS NULL)""").scalar()
    if off:
        raise RuntimeError("Refusing to restore the fixed 00:00/60-minute gate: non-standard schedule versions or entries "
                           "without a legacy hour exist")
    c.exec_driver_sql("""ALTER TABLE hourly_power_entries ADD CONSTRAINT uq_entry_assignment_date_hour
      UNIQUE (assignment_id, entry_date, entry_hour)""")
    c.exec_driver_sql("ALTER TABLE hourly_power_entries DROP CONSTRAINT uq_entry_assignment_period")
    c.exec_driver_sql("""CREATE UNIQUE INDEX uq_entry_assignment_period ON hourly_power_entries (assignment_id, period_start_at)
      WHERE period_start_at IS NOT NULL""")
    _replace_state_guard(c, _STATE_GUARD_HEAD_NEW, _STATE_GUARD_HEAD_OLD)
    c.exec_driver_sql("ALTER TABLE hourly_power_entries ALTER COLUMN entry_hour SET NOT NULL")
    c.exec_driver_sql("DROP TRIGGER trg_entries_period_validate ON hourly_power_entries")
    c.exec_driver_sql("DROP FUNCTION trg_entry_period_validate()")
    c.exec_driver_sql("""ALTER TABLE hourly_power_entries ADD CONSTRAINT ck_entry_period_legacy CHECK (
      period_start_at IS NULL OR (entry_date = operational_date AND entry_hour = period_number - 1))""")
    c.exec_driver_sql("""ALTER TABLE hourly_power_entries ADD CONSTRAINT ck_entry_period_gate CHECK (
      period_start_at IS NULL OR (
        period_start_at = ((entry_date::timestamp + (entry_hour::integer * interval '1 hour')) AT TIME ZONE 'Asia/Dhaka')
        AND period_end_at = period_start_at + interval '1 hour'
        AND period_kind = 'REGULAR'))""")
    c.exec_driver_sql("ALTER TABLE operational_schedule_versions DROP CONSTRAINT ck_schedule_profile_values")
    c.exec_driver_sql("""ALTER TABLE operational_schedule_versions ADD CONSTRAINT ck_schedule_profile_gate CHECK (
      timezone = 'Asia/Dhaka' AND day_start_minute = 0 AND period_minutes = 60 AND period_convention = 'BEGINNING'
      AND grace_minutes = 15 AND late_entry_policy = 'ALLOW_REASON')""")
