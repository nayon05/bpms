"""B5 (U-9): versioned national holiday calendar.

The calendar (0023) already keeps every holiday ever added and who revoked it, but "the calendar as it was when a result was
computed" had no stable name. This adds an APPEND-ONLY revision log, filled by a TRIGGER so that no path (API, script, DBA) can
change the calendar without a revision:

* every holiday INSERT writes an ADD revision, every revoke writes a REVOKE revision; `revision_no` is gapless and strictly
  increasing (assigned under an advisory lock inside the trigger);
* the calendar as of revision N = entries whose ADD revision is <= N and whose REVOKE revision is absent or > N (see
  app/shared/holiday_calendar.py); reports echo N so a historical result can be reproduced and is never silently rewritten;
* `retroactive` records whether the change touched a date that is today or already past in Asia/Dhaka. The API requires an
  explicit reason for those (service rule); the database records the flag and the reason it was given (a direct SQL change
  without a reason is therefore visible as retroactive with a NULL reason, never hidden);
* existing entries are given revisions from their own timestamps (lossless, in time order; `retroactive` false because the
  original context is unknown). No entry row is modified. This is NOT a historical backfill of entries (U-1 untouched).

Official holiday source and ownership (U-9) are business inputs, not encoded here. No percent signs (exec_driver_sql).

Revision ID: 0027
Revises: 0026
"""
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

_FN = """CREATE FUNCTION trg_tou_holiday_revision() RETURNS trigger AS $$
DECLARE
  v_no integer;
BEGIN
  PERFORM pg_advisory_xact_lock(20261205);
  SELECT coalesce(max(revision_no), 0) + 1 INTO v_no FROM tou_holiday_calendar_revisions;
  IF TG_OP = 'INSERT' THEN
    INSERT INTO tou_holiday_calendar_revisions (revision_no, action, holiday_entry_id, holiday_date, changed_by, reason, retroactive)
    VALUES (v_no, 'ADD', NEW.id, NEW.holiday_date, NEW.added_by, NEW.add_reason,
            NEW.holiday_date <= (clock_timestamp() AT TIME ZONE 'Asia/Dhaka')::date);
  ELSIF OLD.revoked_at IS NULL AND NEW.revoked_at IS NOT NULL THEN
    INSERT INTO tou_holiday_calendar_revisions (revision_no, action, holiday_entry_id, holiday_date, changed_by, reason, retroactive)
    VALUES (v_no, 'REVOKE', NEW.id, NEW.holiday_date, NEW.revoked_by, NEW.revoke_reason,
            NEW.holiday_date <= (clock_timestamp() AT TIME ZONE 'Asia/Dhaka')::date);
  END IF;
  RETURN NULL;
END $$ LANGUAGE plpgsql"""


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("""CREATE TABLE tou_holiday_calendar_revisions (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      revision_no integer NOT NULL,
      action varchar(10) NOT NULL,
      holiday_entry_id bigint NOT NULL REFERENCES tou_holiday_calendar_entries(id) ON DELETE RESTRICT,
      holiday_date date NOT NULL,
      changed_by bigint REFERENCES users(id),
      changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      reason text,
      retroactive boolean NOT NULL DEFAULT false,
      CONSTRAINT uq_holiday_revision_no UNIQUE (revision_no),
      CONSTRAINT uq_holiday_revision_event UNIQUE (holiday_entry_id, action),
      CONSTRAINT ck_holiday_revision_no CHECK (revision_no >= 1),
      CONSTRAINT ck_holiday_revision_action CHECK (action IN ('ADD', 'REVOKE')))""")
    c.exec_driver_sql("""CREATE TRIGGER trg_holiday_revisions_append_only BEFORE UPDATE OR DELETE ON tou_holiday_calendar_revisions
      FOR EACH ROW EXECUTE FUNCTION forbid_modification()""")
    c.exec_driver_sql("""CREATE TRIGGER trg_holiday_revisions_no_truncate BEFORE TRUNCATE ON tou_holiday_calendar_revisions
      FOR EACH STATEMENT EXECUTE FUNCTION forbid_modification()""")
    # existing entries, in time order (an ADD before a REVOKE at the same instant); retroactive is unknown for them: false
    c.exec_driver_sql("""INSERT INTO tou_holiday_calendar_revisions
        (revision_no, action, holiday_entry_id, holiday_date, changed_by, changed_at, reason, retroactive)
      SELECT row_number() OVER (ORDER BY e.t, e.ord, e.id), e.action, e.id, e.holiday_date, e.who, e.t, e.why, false
      FROM (SELECT id, 'ADD' AS action, 0 AS ord, holiday_date, added_by AS who, added_at AS t, add_reason AS why
              FROM tou_holiday_calendar_entries
            UNION ALL
            SELECT id, 'REVOKE', 1, holiday_date, revoked_by, revoked_at, revoke_reason
              FROM tou_holiday_calendar_entries WHERE revoked_at IS NOT NULL) e""")
    c.exec_driver_sql(_FN)
    c.exec_driver_sql("""CREATE TRIGGER trg_tou_holidays_revision AFTER INSERT OR UPDATE ON tou_holiday_calendar_entries
      FOR EACH ROW EXECUTE FUNCTION trg_tou_holiday_revision()""")


def downgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("DROP TRIGGER trg_tou_holidays_revision ON tou_holiday_calendar_entries")
    c.exec_driver_sql("DROP FUNCTION trg_tou_holiday_revision()")
    c.exec_driver_sql("DROP TABLE tou_holiday_calendar_revisions")
