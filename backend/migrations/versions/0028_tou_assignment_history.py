"""B7 (U-12): a dedicated, append-only history of PBS TOU schedule assignments.

`pbs_tou_schedule_assignments` is edited in place (a change ends the current row, a not-yet-started row can be cancelled), so who
did what and when, and what the assignments looked like at an earlier moment, lived only in `audit_logs`. This adds a history table
written by TRIGGER (no application path can change an assignment without leaving a row), one row per INSERT, per change of dates
or schedule version, and per DELETE:

* `event`: SNAPSHOT (rows that existed when this migration ran), CREATED, ENDED (an open-ended assignment got an end date),
  MODIFIED (any other change) or CANCELLED (a not-yet-started assignment was removed). The values stored are the values AFTER the
  change (for CANCELLED the last values) plus `previous_effective_to`.
* `changed_by` and `reason` come from the transaction settings `bpms.assign_actor` and `bpms.assign_reason` set by the service
  BEFORE it mutates (a delete cannot know its actor otherwise: OLD.updated_by is the previous editor); without them the row's own
  created_by / updated_by is used and the reason is NULL.
* No foreign key to the assignment, so a cancelled assignment keeps its history. The table is append-only (row and TRUNCATE).
* The SNAPSHOT is stamped with the migration time: history BEFORE that moment was never recorded and cannot be recovered (same
  limit as migration 0020). No assignment row is modified.

No percent signs: statements go through exec_driver_sql verbatim.

Revision ID: 0028
Revises: 0027
"""
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None

_FN = """CREATE FUNCTION trg_tou_assignment_history() RETURNS trigger AS $$
DECLARE
  v_id bigint; v_pbs bigint; v_ver bigint; v_from date; v_to date; v_prev date; v_event text; v_who bigint; v_no integer;
BEGIN
  IF TG_OP = 'DELETE' THEN
    v_id := OLD.id; v_pbs := OLD.pbs_id; v_ver := OLD.tou_schedule_version_id; v_from := OLD.effective_from; v_to := OLD.effective_to;
    v_prev := OLD.effective_to; v_event := 'CANCELLED'; v_who := OLD.updated_by;
  ELSE
    v_id := NEW.id; v_pbs := NEW.pbs_id; v_ver := NEW.tou_schedule_version_id; v_from := NEW.effective_from; v_to := NEW.effective_to;
    IF TG_OP = 'INSERT' THEN
      v_prev := NULL; v_event := 'CREATED'; v_who := NEW.created_by;
    ELSE
      IF NOT (NEW.pbs_id IS DISTINCT FROM OLD.pbs_id OR NEW.tou_schedule_version_id IS DISTINCT FROM OLD.tou_schedule_version_id
              OR NEW.effective_from IS DISTINCT FROM OLD.effective_from OR NEW.effective_to IS DISTINCT FROM OLD.effective_to) THEN
        RETURN NEW;
      END IF;
      v_prev := OLD.effective_to; v_who := NEW.updated_by;
      IF NEW.pbs_id = OLD.pbs_id AND NEW.tou_schedule_version_id = OLD.tou_schedule_version_id
         AND NEW.effective_from = OLD.effective_from AND OLD.effective_to IS NULL AND NEW.effective_to IS NOT NULL THEN
        v_event := 'ENDED';
      ELSE
        v_event := 'MODIFIED';
      END IF;
    END IF;
  END IF;
  v_who := coalesce(nullif(current_setting('bpms.assign_actor', true), '')::bigint, v_who);
  PERFORM pg_advisory_xact_lock(20261206);
  SELECT coalesce(max(revision_no), 0) + 1 INTO v_no FROM pbs_tou_assignment_history WHERE assignment_id = v_id;
  INSERT INTO pbs_tou_assignment_history
    (assignment_id, revision_no, event, pbs_id, tou_schedule_version_id, effective_from, effective_to, previous_effective_to,
     changed_by, reason)
  VALUES (v_id, v_no, v_event, v_pbs, v_ver, v_from, v_to, v_prev, v_who, nullif(btrim(current_setting('bpms.assign_reason', true)), ''));
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql"""


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("""CREATE TABLE pbs_tou_assignment_history (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      assignment_id bigint NOT NULL,
      revision_no integer NOT NULL,
      event varchar(16) NOT NULL,
      pbs_id bigint NOT NULL,
      tou_schedule_version_id bigint NOT NULL,
      effective_from date NOT NULL,
      effective_to date,
      previous_effective_to date,
      recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      changed_by bigint,
      reason text,
      CONSTRAINT ck_tou_assignment_history_event CHECK (event IN ('SNAPSHOT', 'CREATED', 'ENDED', 'MODIFIED', 'CANCELLED')),
      CONSTRAINT uq_tou_assignment_history UNIQUE (assignment_id, revision_no))""")
    c.exec_driver_sql("CREATE INDEX ix_tou_assignment_history_pbs ON pbs_tou_assignment_history (pbs_id, recorded_at)")
    c.exec_driver_sql("""INSERT INTO pbs_tou_assignment_history
      (assignment_id, revision_no, event, pbs_id, tou_schedule_version_id, effective_from, effective_to, recorded_at, changed_by)
      SELECT id, 1, 'SNAPSHOT', pbs_id, tou_schedule_version_id, effective_from, effective_to, clock_timestamp(), updated_by
      FROM pbs_tou_schedule_assignments""")
    c.exec_driver_sql("""CREATE TRIGGER trg_tou_assignment_history_append_only BEFORE UPDATE OR DELETE ON pbs_tou_assignment_history
      FOR EACH ROW EXECUTE FUNCTION forbid_modification()""")
    c.exec_driver_sql("""CREATE TRIGGER trg_tou_assignment_history_no_truncate BEFORE TRUNCATE ON pbs_tou_assignment_history
      FOR EACH STATEMENT EXECUTE FUNCTION forbid_modification()""")
    c.exec_driver_sql(_FN)
    c.exec_driver_sql("""CREATE TRIGGER trg_tou_assignments_history AFTER INSERT OR UPDATE OR DELETE ON pbs_tou_schedule_assignments
      FOR EACH ROW EXECUTE FUNCTION trg_tou_assignment_history()""")


def downgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("DROP TRIGGER trg_tou_assignments_history ON pbs_tou_schedule_assignments")
    c.exec_driver_sql("DROP FUNCTION trg_tou_assignment_history()")
    c.exec_driver_sql("DROP TABLE pbs_tou_assignment_history")
