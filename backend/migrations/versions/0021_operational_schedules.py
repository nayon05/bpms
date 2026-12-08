"""operational schedules: identity, immutable versions, effective-dated PBS assignments (Task 3, part 1)

Proposed design: docs/operational-time-tou-data-model.md (Task 0A). This revision only ADDS three tables and seeds the
approved initial profile; it does not touch any existing table or row.

* operational_schedules          stable identity (schedule_key); the key can never change.
* operational_schedule_versions  IMMUTABLE parameter sets (no UPDATE, DELETE or TRUNCATE, enforced by trigger). The initial
                                 profile is the only one the database accepts (CHECK ck_schedule_profile_gate): Asia/Dhaka,
                                 day start 00:00, 60-minute periods, BEGINNING, grace 15, ALLOW_REASON - the same values the pure
                                 engine app/shared/operational_time.py supports. Relaxing a capability means replacing that one
                                 constraint in a later, separately approved migration.
* pbs_operational_schedule_assignments  effective-dated, inclusive [effective_from, effective_to], NULL = open-ended, no overlap
                                 per PBS (GiST exclusion), same pattern as feeder_pbs_assignments.

Seed: schedule STANDARD-60-BEGINNING, version 1. NO assignment rows are created: assigning a PBS to a schedule is an explicit,
audited administrator action (open decision U-7), so until it happens a PBS has no operational schedule.

Deliberately NOT here (documented in the data-model document): derived instant columns on assignments, the "no backdating"
trigger and the abutment trigger (needed only when day start or duration can change, or when the service rules are final).

No percent signs: statements go through exec_driver_sql verbatim (hence mod(), not the percent operator).

Revision ID: 0021
Revises: 0020
"""
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("""CREATE TABLE operational_schedules (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      schedule_key varchar(60) NOT NULL,
      description text,
      created_by bigint REFERENCES users(id),
      created_at timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT uq_operational_schedule_key UNIQUE (schedule_key),
      CONSTRAINT ck_operational_schedule_key CHECK (schedule_key <> '' AND schedule_key = btrim(schedule_key)))""")
    c.exec_driver_sql("""CREATE FUNCTION trg_schedule_key_immutable() RETURNS trigger AS $$
    BEGIN
      IF NEW.schedule_key IS DISTINCT FROM OLD.schedule_key THEN
        RAISE EXCEPTION USING MESSAGE = 'operational schedule key cannot change', ERRCODE = 'restrict_violation';
      END IF;
      RETURN NEW;
    END $$ LANGUAGE plpgsql""")
    c.exec_driver_sql("""CREATE TRIGGER trg_operational_schedules_key BEFORE UPDATE ON operational_schedules
      FOR EACH ROW EXECUTE FUNCTION trg_schedule_key_immutable()""")

    c.exec_driver_sql("""CREATE TABLE operational_schedule_versions (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      schedule_id bigint NOT NULL REFERENCES operational_schedules(id) ON DELETE RESTRICT,
      version_no integer NOT NULL,
      timezone varchar(64) NOT NULL,
      day_start_minute smallint NOT NULL,
      period_minutes smallint NOT NULL,
      period_convention varchar(10) NOT NULL,
      grace_minutes smallint NOT NULL,
      late_entry_policy varchar(20) NOT NULL,
      description text,
      created_by bigint REFERENCES users(id),
      created_at timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT uq_operational_schedule_version UNIQUE (schedule_id, version_no),
      CONSTRAINT ck_schedule_version_no CHECK (version_no >= 1),
      CONSTRAINT ck_schedule_version_valid CHECK (
        day_start_minute BETWEEN 0 AND 1439
        AND period_minutes >= 1 AND mod(1440, period_minutes) = 0
        AND period_convention IN ('BEGINNING', 'ENDING')
        AND grace_minutes >= 0
        AND late_entry_policy IN ('ALLOW_REASON')),
      CONSTRAINT ck_schedule_profile_gate CHECK (
        timezone = 'Asia/Dhaka' AND day_start_minute = 0 AND period_minutes = 60
        AND period_convention = 'BEGINNING' AND grace_minutes = 15 AND late_entry_policy = 'ALLOW_REASON'))""")
    c.exec_driver_sql("""CREATE TRIGGER trg_schedule_versions_immutable BEFORE UPDATE OR DELETE ON operational_schedule_versions
      FOR EACH ROW EXECUTE FUNCTION forbid_modification()""")
    c.exec_driver_sql("""CREATE TRIGGER trg_schedule_versions_no_truncate BEFORE TRUNCATE ON operational_schedule_versions
      FOR EACH STATEMENT EXECUTE FUNCTION forbid_modification()""")

    c.exec_driver_sql("""CREATE TABLE pbs_operational_schedule_assignments (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      pbs_id bigint NOT NULL REFERENCES pbs(id) ON DELETE RESTRICT,
      schedule_version_id bigint NOT NULL REFERENCES operational_schedule_versions(id) ON DELETE RESTRICT,
      effective_from date NOT NULL,
      effective_to date,
      created_by bigint REFERENCES users(id),
      updated_by bigint REFERENCES users(id),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT ck_pbs_schedule_assignment_dates CHECK (effective_to IS NULL OR effective_to >= effective_from),
      CONSTRAINT ex_pbs_schedule_assignment_no_overlap EXCLUDE USING gist (
        pbs_id WITH =, daterange(effective_from, effective_to, '[]') WITH &&))""")
    c.exec_driver_sql("""CREATE INDEX ix_pbs_schedule_assignments_pbs_from
      ON pbs_operational_schedule_assignments (pbs_id, effective_from)""")
    c.exec_driver_sql("""CREATE TRIGGER trg_pbs_schedule_assignments_updated_at BEFORE UPDATE ON pbs_operational_schedule_assignments
      FOR EACH ROW EXECUTE FUNCTION set_updated_at()""")

    c.exec_driver_sql("""INSERT INTO operational_schedules (schedule_key, description)
      VALUES ('STANDARD-60-BEGINNING', 'Approved initial operational profile: Asia/Dhaka, day starts 00:00, 60-minute periods, hour-beginning, 15-minute grace, late entries allowed with a reason')""")
    c.exec_driver_sql("""INSERT INTO operational_schedule_versions
      (schedule_id, version_no, timezone, day_start_minute, period_minutes, period_convention, grace_minutes, late_entry_policy, description)
      SELECT id, 1, 'Asia/Dhaka', 0, 60, 'BEGINNING', 15, 'ALLOW_REASON', 'Initial approved profile (Task 0A)'
      FROM operational_schedules WHERE schedule_key = 'STANDARD-60-BEGINNING'""")


def downgrade() -> None:
    # Requires 0022 to have been downgraded first (alembic does that): entries reference the versions.
    c = op.get_bind()
    c.exec_driver_sql("DROP TABLE pbs_operational_schedule_assignments")
    c.exec_driver_sql("DROP TABLE operational_schedule_versions")
    c.exec_driver_sql("DROP TABLE operational_schedules")
    c.exec_driver_sql("DROP FUNCTION trg_schedule_key_immutable()")
