"""TOU data model: schedules, lifecycle-controlled versions, bands, holiday calendar, PBS assignments (Task 4)

Proposed design: docs/operational-time-tou-data-model.md (Task 0A) and the pure engine app/shared/tou.py (Task 2). This revision
only ADDS five tables; it touches no existing table or row and seeds NOTHING: the Super Admin enters every band range, so
no default Peak / Off-Peak / Super-Off-Peak times exist anywhere.

* tou_schedules           stable identity (schedule_key); the key can never change.
* tou_schedule_versions   lifecycle DRAFT -> ACTIVE -> RETIRED (nothing else). Bands may change only while DRAFT. Activation is
                          refused unless the NORMAL bands cover the 24 hours exactly once and, when HOLIDAY bands exist, those
                          cover them exactly once too (tou_version_is_covered: the same minute-cell rule the pure engine and its
                          tests use). ACTIVE/RETIRED versions are frozen; only a DRAFT version can be deleted.
* tou_time_bands          [start_minute, start_minute + duration_minutes) modulo 1440, so a band may cross midnight.
* tou_holiday_calendar_entries   append-only holiday dates (one active row per date); only the revoke columns may be set, once.
                          The calendar is a single national list for now (open decision U-9).
* pbs_tou_schedule_assignments   effective-dated, inclusive [effective_from, effective_to], NULL = open-ended, no overlap per PBS
                          (GiST exclusion); only an ACTIVE version can be assigned.

Open decisions NOT encoded here: which date governs a midnight-crossing band on a holiday (U-4: the engine takes it as a
parameter), holiday-calendar ownership (U-9), and the "no backdating" rule for assignments (a service rule, Task 5).

No percent signs: statements go through exec_driver_sql verbatim (mod() is used, not the percent operator).

Revision ID: 0023
Revises: 0022
"""
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

_COVERED_FN = """CREATE FUNCTION tou_version_is_covered(p_version bigint, p_day_type varchar) RETURNS boolean AS $$
  SELECT NOT EXISTS (
    SELECT 1 FROM generate_series(0, 1439) AS m
    WHERE (SELECT count(*) FROM tou_time_bands b
           WHERE b.tou_schedule_version_id = p_version AND b.day_type = p_day_type
             AND mod(m - b.start_minute + 1440, 1440) < b.duration_minutes) <> 1)
$$ LANGUAGE sql STABLE"""

_VERSION_GUARD_FN = """CREATE FUNCTION trg_tou_version_guard() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.status <> 'DRAFT' THEN
      RAISE EXCEPTION USING MESSAGE = 'only a DRAFT TOU schedule version can be deleted', ERRCODE = 'restrict_violation';
    END IF;
    RETURN OLD;
  END IF;
  IF NEW.tou_schedule_id IS DISTINCT FROM OLD.tou_schedule_id OR NEW.version_no IS DISTINCT FROM OLD.version_no
     OR NEW.timezone IS DISTINCT FROM OLD.timezone OR NEW.created_by IS DISTINCT FROM OLD.created_by THEN
    RAISE EXCEPTION USING MESSAGE = 'TOU schedule version identity cannot change', ERRCODE = 'restrict_violation';
  END IF;
  IF OLD.status <> 'DRAFT' AND (NEW.description IS DISTINCT FROM OLD.description
     OR NEW.activated_by IS DISTINCT FROM OLD.activated_by OR NEW.activated_at IS DISTINCT FROM OLD.activated_at) THEN
    RAISE EXCEPTION USING MESSAGE = 'an ACTIVE or RETIRED TOU schedule version is immutable', ERRCODE = 'restrict_violation';
  END IF;
  IF NEW.status IS DISTINCT FROM OLD.status THEN
    IF NOT ((OLD.status = 'DRAFT' AND NEW.status = 'ACTIVE') OR (OLD.status = 'ACTIVE' AND NEW.status = 'RETIRED')) THEN
      RAISE EXCEPTION USING MESSAGE = 'illegal TOU schedule version status transition', ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.status = 'ACTIVE' THEN
      IF NOT tou_version_is_covered(OLD.id, 'NORMAL') THEN
        RAISE EXCEPTION USING MESSAGE = 'NORMAL bands must cover the 24 hours exactly once (no gap, no overlap)', ERRCODE = 'check_violation';
      END IF;
      IF EXISTS (SELECT 1 FROM tou_time_bands WHERE tou_schedule_version_id = OLD.id AND day_type = 'HOLIDAY')
         AND NOT tou_version_is_covered(OLD.id, 'HOLIDAY') THEN
        RAISE EXCEPTION USING MESSAGE = 'HOLIDAY bands must cover the 24 hours exactly once (no gap, no overlap)', ERRCODE = 'check_violation';
      END IF;
    END IF;
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql"""

_BAND_GUARD_FN = """CREATE FUNCTION trg_tou_band_guard() RETURNS trigger AS $$
DECLARE
  v_status varchar;
BEGIN
  IF TG_OP <> 'INSERT' THEN
    SELECT status INTO v_status FROM tou_schedule_versions WHERE id = OLD.tou_schedule_version_id;
    IF v_status IS DISTINCT FROM 'DRAFT' THEN
      RAISE EXCEPTION USING MESSAGE = 'TOU bands can only change while the schedule version is DRAFT', ERRCODE = 'restrict_violation';
    END IF;
  END IF;
  IF TG_OP <> 'DELETE' THEN
    SELECT status INTO v_status FROM tou_schedule_versions WHERE id = NEW.tou_schedule_version_id;
    IF v_status IS DISTINCT FROM 'DRAFT' THEN
      RAISE EXCEPTION USING MESSAGE = 'TOU bands can only change while the schedule version is DRAFT', ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
  END IF;
  RETURN OLD;
END $$ LANGUAGE plpgsql"""

_HOLIDAY_GUARD_FN = """CREATE FUNCTION trg_tou_holiday_guard() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION USING MESSAGE = 'TOU holiday calendar entries are append-only; revoke instead', ERRCODE = 'restrict_violation';
  END IF;
  IF OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL
     OR NEW.holiday_date IS DISTINCT FROM OLD.holiday_date OR NEW.name IS DISTINCT FROM OLD.name
     OR NEW.added_by IS DISTINCT FROM OLD.added_by OR NEW.added_at IS DISTINCT FROM OLD.added_at
     OR NEW.add_reason IS DISTINCT FROM OLD.add_reason THEN
    RAISE EXCEPTION USING MESSAGE = 'a holiday entry can only be revoked, once', ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql"""

_ASSIGNMENT_GUARD_FN = """CREATE FUNCTION trg_pbs_tou_assignment_guard() RETURNS trigger AS $$
DECLARE
  v_status varchar;
  v_check boolean := false;
BEGIN
  IF TG_OP = 'INSERT' THEN
    v_check := true;
  ELSIF NEW.tou_schedule_version_id IS DISTINCT FROM OLD.tou_schedule_version_id THEN
    v_check := true;
  END IF;
  IF v_check THEN
    SELECT status INTO v_status FROM tou_schedule_versions WHERE id = NEW.tou_schedule_version_id;
    IF v_status IS DISTINCT FROM 'ACTIVE' THEN
      RAISE EXCEPTION USING MESSAGE = 'only an ACTIVE TOU schedule version can be assigned', ERRCODE = 'restrict_violation';
    END IF;
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql"""

_KEY_FN = """CREATE FUNCTION trg_tou_key_immutable() RETURNS trigger AS $$
BEGIN
  IF NEW.schedule_key IS DISTINCT FROM OLD.schedule_key THEN
    RAISE EXCEPTION USING MESSAGE = 'TOU schedule key cannot change', ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql"""


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("""CREATE TABLE tou_schedules (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      schedule_key varchar(60) NOT NULL,
      description text,
      created_by bigint REFERENCES users(id),
      created_at timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT uq_tou_schedule_key UNIQUE (schedule_key),
      CONSTRAINT ck_tou_schedule_key CHECK (schedule_key <> '' AND schedule_key = btrim(schedule_key)))""")
    c.exec_driver_sql(_KEY_FN)
    c.exec_driver_sql("""CREATE TRIGGER trg_tou_schedules_key BEFORE UPDATE ON tou_schedules
      FOR EACH ROW EXECUTE FUNCTION trg_tou_key_immutable()""")

    c.exec_driver_sql("""CREATE TABLE tou_schedule_versions (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      tou_schedule_id bigint NOT NULL REFERENCES tou_schedules(id) ON DELETE RESTRICT,
      version_no integer NOT NULL,
      timezone varchar(64) NOT NULL,
      status varchar(10) NOT NULL DEFAULT 'DRAFT',
      description text,
      activated_by bigint REFERENCES users(id),
      activated_at timestamptz,
      created_by bigint REFERENCES users(id),
      created_at timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT uq_tou_schedule_version UNIQUE (tou_schedule_id, version_no),
      CONSTRAINT ck_tou_version_no CHECK (version_no >= 1),
      CONSTRAINT ck_tou_version_timezone CHECK (timezone = 'Asia/Dhaka'),
      CONSTRAINT ck_tou_version_status CHECK (status IN ('DRAFT', 'ACTIVE', 'RETIRED')),
      CONSTRAINT ck_tou_version_activation CHECK (
        (status = 'DRAFT' AND activated_at IS NULL AND activated_by IS NULL)
        OR (status IN ('ACTIVE', 'RETIRED') AND activated_at IS NOT NULL)))""")

    c.exec_driver_sql("""CREATE TABLE tou_time_bands (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      tou_schedule_version_id bigint NOT NULL REFERENCES tou_schedule_versions(id) ON DELETE RESTRICT,
      day_type varchar(10) NOT NULL,
      category varchar(20) NOT NULL,
      start_minute smallint NOT NULL,
      duration_minutes smallint NOT NULL,
      CONSTRAINT ck_tou_band_day_type CHECK (day_type IN ('NORMAL', 'HOLIDAY')),
      CONSTRAINT ck_tou_band_category CHECK (category IN ('PEAK', 'OFF_PEAK', 'SUPER_OFF_PEAK')),
      CONSTRAINT ck_tou_band_start CHECK (start_minute BETWEEN 0 AND 1439),
      CONSTRAINT ck_tou_band_duration CHECK (duration_minutes BETWEEN 1 AND 1440),
      CONSTRAINT uq_tou_band_start UNIQUE (tou_schedule_version_id, day_type, start_minute))""")
    c.exec_driver_sql(_COVERED_FN)
    c.exec_driver_sql(_VERSION_GUARD_FN)
    c.exec_driver_sql("""CREATE TRIGGER trg_tou_versions_guard BEFORE UPDATE OR DELETE ON tou_schedule_versions
      FOR EACH ROW EXECUTE FUNCTION trg_tou_version_guard()""")
    c.exec_driver_sql("""CREATE TRIGGER trg_tou_versions_no_truncate BEFORE TRUNCATE ON tou_schedule_versions
      FOR EACH STATEMENT EXECUTE FUNCTION forbid_modification()""")
    c.exec_driver_sql(_BAND_GUARD_FN)
    c.exec_driver_sql("""CREATE TRIGGER trg_tou_bands_guard BEFORE INSERT OR UPDATE OR DELETE ON tou_time_bands
      FOR EACH ROW EXECUTE FUNCTION trg_tou_band_guard()""")
    c.exec_driver_sql("""CREATE TRIGGER trg_tou_bands_no_truncate BEFORE TRUNCATE ON tou_time_bands
      FOR EACH STATEMENT EXECUTE FUNCTION forbid_modification()""")

    c.exec_driver_sql("""CREATE TABLE tou_holiday_calendar_entries (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      holiday_date date NOT NULL,
      name varchar(200) NOT NULL,
      added_by bigint REFERENCES users(id),
      added_at timestamptz NOT NULL DEFAULT now(),
      add_reason text,
      revoked_by bigint REFERENCES users(id),
      revoked_at timestamptz,
      revoke_reason text,
      CONSTRAINT ck_tou_holiday_name CHECK (btrim(name) <> ''),
      CONSTRAINT ck_tou_holiday_revoked CHECK (
        (revoked_at IS NULL AND revoked_by IS NULL AND revoke_reason IS NULL)
        OR (revoked_at IS NOT NULL AND revoke_reason IS NOT NULL AND btrim(revoke_reason) <> '')))""")
    c.exec_driver_sql("""CREATE UNIQUE INDEX uq_tou_holiday_active_date ON tou_holiday_calendar_entries (holiday_date)
      WHERE revoked_at IS NULL""")
    c.exec_driver_sql(_HOLIDAY_GUARD_FN)
    c.exec_driver_sql("""CREATE TRIGGER trg_tou_holidays_guard BEFORE UPDATE OR DELETE ON tou_holiday_calendar_entries
      FOR EACH ROW EXECUTE FUNCTION trg_tou_holiday_guard()""")
    c.exec_driver_sql("""CREATE TRIGGER trg_tou_holidays_no_truncate BEFORE TRUNCATE ON tou_holiday_calendar_entries
      FOR EACH STATEMENT EXECUTE FUNCTION forbid_modification()""")

    c.exec_driver_sql("""CREATE TABLE pbs_tou_schedule_assignments (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      pbs_id bigint NOT NULL REFERENCES pbs(id) ON DELETE RESTRICT,
      tou_schedule_version_id bigint NOT NULL REFERENCES tou_schedule_versions(id) ON DELETE RESTRICT,
      effective_from date NOT NULL,
      effective_to date,
      created_by bigint REFERENCES users(id),
      updated_by bigint REFERENCES users(id),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT ck_pbs_tou_assignment_dates CHECK (effective_to IS NULL OR effective_to >= effective_from),
      CONSTRAINT ex_pbs_tou_assignment_no_overlap EXCLUDE USING gist (
        pbs_id WITH =, daterange(effective_from, effective_to, '[]') WITH &&))""")
    c.exec_driver_sql("""CREATE INDEX ix_pbs_tou_assignments_pbs_from ON pbs_tou_schedule_assignments (pbs_id, effective_from)""")
    c.exec_driver_sql(_ASSIGNMENT_GUARD_FN)
    c.exec_driver_sql("""CREATE TRIGGER trg_pbs_tou_assignments_guard BEFORE INSERT OR UPDATE ON pbs_tou_schedule_assignments
      FOR EACH ROW EXECUTE FUNCTION trg_pbs_tou_assignment_guard()""")
    c.exec_driver_sql("""CREATE TRIGGER trg_pbs_tou_assignments_updated_at BEFORE UPDATE ON pbs_tou_schedule_assignments
      FOR EACH ROW EXECUTE FUNCTION set_updated_at()""")


def downgrade() -> None:
    # Nothing outside these objects was created or changed by upgrade(); dropping tables drops their triggers and indexes.
    c = op.get_bind()
    c.exec_driver_sql("DROP TABLE pbs_tou_schedule_assignments")
    c.exec_driver_sql("DROP TABLE tou_holiday_calendar_entries")
    c.exec_driver_sql("DROP TABLE tou_time_bands")
    c.exec_driver_sql("DROP TABLE tou_schedule_versions")
    c.exec_driver_sql("DROP TABLE tou_schedules")
    for fn in ("trg_pbs_tou_assignment_guard()", "trg_tou_holiday_guard()", "trg_tou_band_guard()", "trg_tou_version_guard()",
               "tou_version_is_covered(bigint, varchar)", "trg_tou_key_immutable()"):
        c.exec_driver_sql(f"DROP FUNCTION {fn}")
