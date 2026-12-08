"""hourly_power_entries, append-only revisions, integrity triggers

Revision ID: 0005
Revises: 0004
"""
from alembic import op
import sqlalchemy as sa


def _run(*statements: str) -> None:
    for s in statements:
        op.execute(sa.text(s))


revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

_VALUES = "received_from_grid_mw, local_generation_mw, loadshed_mw, demand_mw"


def upgrade() -> None:
    _run(
        # Grain: assignment + date + hour. entry_hour is 0-23; whether it means hour-beginning or
        # hour-ending is an OPEN business decision and is deliberately not encoded here.
        """CREATE TABLE hourly_power_entries (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          assignment_id bigint NOT NULL, feeder_id bigint NOT NULL, pbs_id bigint NOT NULL,
          entry_date date NOT NULL, entry_hour smallint NOT NULL,
          received_from_grid_mw numeric(12,3), local_generation_mw numeric(12,3),
          loadshed_mw numeric(12,3), demand_mw numeric(12,3),
          status varchar(16) NOT NULL DEFAULT 'DRAFT',
          version integer NOT NULL DEFAULT 1,
          entered_by bigint NOT NULL REFERENCES users(id),
          updated_by bigint REFERENCES users(id),
          submitted_by bigint REFERENCES users(id), submitted_at timestamptz,
          approved_by bigint REFERENCES users(id), approved_at timestamptz,
          created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT fk_entry_assignment FOREIGN KEY (assignment_id, feeder_id, pbs_id)
            REFERENCES feeder_pbs_assignments (id, feeder_id, pbs_id) ON DELETE RESTRICT,
          CONSTRAINT uq_entry_assignment_date_hour UNIQUE (assignment_id, entry_date, entry_hour),
          CONSTRAINT ck_entry_hour CHECK (entry_hour BETWEEN 0 AND 23),
          CONSTRAINT ck_entry_status CHECK (status IN ('DRAFT','SUBMITTED','APPROVED','CORRECTED','LOCKED')),
          -- Non-negativity is PENDING business confirmation; relax in a later revision if needed.
          CONSTRAINT ck_entry_nonneg CHECK (
            coalesce(received_from_grid_mw,0) >= 0 AND coalesce(local_generation_mw,0) >= 0
            AND coalesce(loadshed_mw,0) >= 0 AND coalesce(demand_mw,0) >= 0))""",
        "CREATE INDEX ix_entries_pbs_date_hour ON hourly_power_entries (pbs_id, entry_date, entry_hour)",
        "CREATE INDEX ix_entries_feeder_date_hour ON hourly_power_entries (feeder_id, entry_date, entry_hour)",
        "CREATE INDEX ix_entries_status ON hourly_power_entries (status)",
        """CREATE TABLE hourly_power_entry_revisions (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          entry_id bigint NOT NULL REFERENCES hourly_power_entries(id) ON DELETE RESTRICT,
          revision_no integer NOT NULL,
          received_from_grid_mw numeric(12,3), local_generation_mw numeric(12,3),
          loadshed_mw numeric(12,3), demand_mw numeric(12,3),
          status varchar(16) NOT NULL,
          changed_by bigint REFERENCES users(id), change_reason text,
          recorded_at timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT uq_revision_entry_no UNIQUE (entry_id, revision_no))""",
        "CREATE INDEX ix_revisions_recorded_at ON hourly_power_entry_revisions (recorded_at)",
        # Entry date must lie inside the assignment's inclusive range. FOR SHARE blocks a concurrent
        # assignment change until this transaction finishes.
        """CREATE FUNCTION trg_entry_within_assignment() RETURNS trigger AS $$
        DECLARE a_from date; a_to date;
        BEGIN
          SELECT effective_from, effective_to INTO a_from, a_to
            FROM feeder_pbs_assignments WHERE id = NEW.assignment_id FOR SHARE;
          IF NEW.entry_date < a_from OR (a_to IS NOT NULL AND NEW.entry_date > a_to) THEN
            RAISE EXCEPTION USING
              MESSAGE = 'entry_date is outside the effective range of the feeder assignment',
              ERRCODE = 'check_violation';
          END IF;
          RETURN NEW;
        END $$ LANGUAGE plpgsql""",
        """CREATE TRIGGER trg_entries_within_assignment
           BEFORE INSERT OR UPDATE OF assignment_id, entry_date ON hourly_power_entries
           FOR EACH ROW EXECUTE FUNCTION trg_entry_within_assignment()""",
        # Every value/status change writes an immutable revision (supports 'as known at cutoff').
        """CREATE FUNCTION trg_entry_revision() RETURNS trigger AS $$
        DECLARE next_no integer;
        BEGIN
          IF TG_OP = 'UPDATE' AND NOT (
               NEW.received_from_grid_mw IS DISTINCT FROM OLD.received_from_grid_mw
            OR NEW.local_generation_mw IS DISTINCT FROM OLD.local_generation_mw
            OR NEW.loadshed_mw IS DISTINCT FROM OLD.loadshed_mw
            OR NEW.demand_mw IS DISTINCT FROM OLD.demand_mw
            OR NEW.status IS DISTINCT FROM OLD.status) THEN
            RETURN NEW;
          END IF;
          SELECT coalesce(max(revision_no), 0) + 1 INTO next_no
            FROM hourly_power_entry_revisions WHERE entry_id = NEW.id;
          INSERT INTO hourly_power_entry_revisions
            (entry_id, revision_no, received_from_grid_mw, local_generation_mw, loadshed_mw,
             demand_mw, status, changed_by, change_reason)
          VALUES (NEW.id, next_no, NEW.received_from_grid_mw, NEW.local_generation_mw,
             NEW.loadshed_mw, NEW.demand_mw, NEW.status, coalesce(NEW.updated_by, NEW.entered_by),
             nullif(current_setting('app.change_reason', true), ''));
          RETURN NEW;
        END $$ LANGUAGE plpgsql""",
        """CREATE TRIGGER trg_entries_revision AFTER INSERT OR UPDATE ON hourly_power_entries
           FOR EACH ROW EXECUTE FUNCTION trg_entry_revision()""",
        "CREATE TRIGGER trg_entries_updated_at BEFORE UPDATE ON hourly_power_entries "
        "FOR EACH ROW EXECUTE FUNCTION set_updated_at()",
        """CREATE TRIGGER trg_revisions_append_only BEFORE UPDATE OR DELETE ON hourly_power_entry_revisions
           FOR EACH ROW EXECUTE FUNCTION forbid_modification()""",
        """CREATE TRIGGER trg_revisions_no_truncate BEFORE TRUNCATE ON hourly_power_entry_revisions
           FOR EACH STATEMENT EXECUTE FUNCTION forbid_modification()""",
        # Attach the assignment guard now that the entries table exists.
        """CREATE TRIGGER trg_assignments_guard BEFORE UPDATE OR DELETE ON feeder_pbs_assignments
           FOR EACH ROW EXECUTE FUNCTION trg_assignment_guard()""",
    )


def downgrade() -> None:
    _run(
        "DROP TRIGGER trg_assignments_guard ON feeder_pbs_assignments",
        "DROP TABLE hourly_power_entry_revisions",
        "DROP TABLE hourly_power_entries",
        "DROP FUNCTION trg_entry_revision()",
        "DROP FUNCTION trg_entry_within_assignment()",
    )
