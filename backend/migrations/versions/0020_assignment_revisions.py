"""C8: versioned assignment edits, so a past data cutoff can be reconstructed exactly.

Until now the ML dataset read the CURRENT assignments with created_at <= cutoff, so an edit made after the cutoff (for example a
reassignment truncating effective_to) leaked into an "as of cutoff" reconstruction. This adds an append-only history:

* feeder_pbs_assignment_revisions: one row per INSERT/UPDATE/DELETE of an assignment (values AFTER the change; for DELETE the
  last values), written by trigger with clock_timestamp(). No foreign key to the assignment, so a deleted assignment keeps its history.
* A SNAPSHOT row is written for every assignment that exists when this migration runs, stamped with the migration time. History
  BEFORE that moment was never recorded and cannot be recovered; the application treats cutoffs earlier than the snapshot as
  not exactly reconstructable (it falls back to today's behaviour and says so).
* Only changes to feeder, PBS or dates create a revision (set_updated_at style touches do not).

No percent signs: statements go through exec_driver_sql verbatim.

Revision ID: 0020
Revises: 0019
"""
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

_FN = """CREATE FUNCTION trg_assignment_revision() RETURNS trigger AS $$
DECLARE v_id bigint; v_feeder bigint; v_pbs bigint; v_from date; v_to date; next_no integer; who bigint;
BEGIN
  IF TG_OP = 'DELETE' THEN
    v_id := OLD.id; v_feeder := OLD.feeder_id; v_pbs := OLD.pbs_id; v_from := OLD.effective_from; v_to := OLD.effective_to;
    who := OLD.updated_by;
  ELSE
    v_id := NEW.id; v_feeder := NEW.feeder_id; v_pbs := NEW.pbs_id; v_from := NEW.effective_from; v_to := NEW.effective_to;
    who := CASE WHEN TG_OP = 'INSERT' THEN NEW.created_by ELSE NEW.updated_by END;
  END IF;
  IF TG_OP = 'UPDATE' AND NOT (NEW.feeder_id IS DISTINCT FROM OLD.feeder_id OR NEW.pbs_id IS DISTINCT FROM OLD.pbs_id
       OR NEW.effective_from IS DISTINCT FROM OLD.effective_from OR NEW.effective_to IS DISTINCT FROM OLD.effective_to) THEN
    RETURN NEW;
  END IF;
  SELECT coalesce(max(revision_no), 0) + 1 INTO next_no FROM feeder_pbs_assignment_revisions WHERE assignment_id = v_id;
  INSERT INTO feeder_pbs_assignment_revisions
    (assignment_id, revision_no, operation, feeder_id, pbs_id, effective_from, effective_to, changed_by)
  VALUES (v_id, next_no, TG_OP, v_feeder, v_pbs, v_from, v_to, who);
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql"""


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("""CREATE TABLE feeder_pbs_assignment_revisions (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      assignment_id bigint NOT NULL,
      revision_no integer NOT NULL,
      operation varchar(16) NOT NULL,
      feeder_id bigint NOT NULL,
      pbs_id bigint NOT NULL,
      effective_from date NOT NULL,
      effective_to date,
      recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      changed_by bigint,
      CONSTRAINT ck_assignment_revision_op CHECK (operation IN ('SNAPSHOT', 'INSERT', 'UPDATE', 'DELETE')),
      CONSTRAINT uq_assignment_revision UNIQUE (assignment_id, revision_no))""")
    c.exec_driver_sql("CREATE INDEX ix_assignment_revisions_recorded ON feeder_pbs_assignment_revisions (recorded_at)")
    c.exec_driver_sql("""INSERT INTO feeder_pbs_assignment_revisions
      (assignment_id, revision_no, operation, feeder_id, pbs_id, effective_from, effective_to, recorded_at, changed_by)
      SELECT id, 1, 'SNAPSHOT', feeder_id, pbs_id, effective_from, effective_to, clock_timestamp(), updated_by
      FROM feeder_pbs_assignments""")
    c.exec_driver_sql("""CREATE TRIGGER trg_assignment_revisions_append_only
      BEFORE UPDATE OR DELETE ON feeder_pbs_assignment_revisions
      FOR EACH ROW EXECUTE FUNCTION forbid_modification()""")
    c.exec_driver_sql("""CREATE TRIGGER trg_assignment_revisions_no_truncate
      BEFORE TRUNCATE ON feeder_pbs_assignment_revisions
      FOR EACH STATEMENT EXECUTE FUNCTION forbid_modification()""")
    c.exec_driver_sql(_FN)
    c.exec_driver_sql("""CREATE TRIGGER trg_assignments_revision AFTER INSERT OR UPDATE OR DELETE ON feeder_pbs_assignments
      FOR EACH ROW EXECUTE FUNCTION trg_assignment_revision()""")


def downgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("DROP TRIGGER trg_assignments_revision ON feeder_pbs_assignments")
    c.exec_driver_sql("DROP FUNCTION trg_assignment_revision()")
    c.exec_driver_sql("DROP TABLE feeder_pbs_assignment_revisions")
