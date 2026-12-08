"""DB-level guard for hourly entries: identity is immutable, status pairs are restricted,
values may only change in DRAFT or through a correction.

The pair list is generated from app.features.data_entry.workflow.ALLOWED_STATUS_PAIRS; a unit test
asserts they stay identical. Defense in depth only: the service layer enforces the same rules with
permissions. A table owner/superuser can still bypass triggers.

Revision ID: 0009
Revises: 0008
"""
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

# exec_driver_sql sends the text verbatim (no bind-parameter parsing of ':=').
_FUNCTION = """
CREATE FUNCTION trg_entry_state_guard() RETURNS trigger AS $$
DECLARE vals_changed boolean;
BEGIN
  IF NEW.assignment_id <> OLD.assignment_id OR NEW.feeder_id <> OLD.feeder_id
     OR NEW.pbs_id <> OLD.pbs_id OR NEW.entry_date <> OLD.entry_date
     OR NEW.entry_hour <> OLD.entry_hour THEN
    RAISE EXCEPTION USING
      MESSAGE = 'entry identity (assignment, date, hour) cannot be changed',
      ERRCODE = 'check_violation';
  END IF;
  IF NEW.status <> OLD.status AND (OLD.status, NEW.status) NOT IN (
             ('APPROVED', 'CORRECTED'),
             ('APPROVED', 'LOCKED'),
             ('CORRECTED', 'APPROVED'),
             ('CORRECTED', 'LOCKED'),
             ('DRAFT', 'SUBMITTED'),
             ('LOCKED', 'CORRECTED'),
             ('SUBMITTED', 'APPROVED'),
             ('SUBMITTED', 'DRAFT')) THEN
    RAISE EXCEPTION USING
      MESSAGE = 'status transition ' || OLD.status || ' to ' || NEW.status || ' is not allowed',
      ERRCODE = 'check_violation';
  END IF;
  vals_changed := NEW.received_from_grid_mw IS DISTINCT FROM OLD.received_from_grid_mw
               OR NEW.local_generation_mw IS DISTINCT FROM OLD.local_generation_mw
               OR NEW.loadshed_mw IS DISTINCT FROM OLD.loadshed_mw
               OR NEW.demand_mw IS DISTINCT FROM OLD.demand_mw;
  IF vals_changed AND NOT (
       (OLD.status = 'DRAFT' AND NEW.status = 'DRAFT')
    OR (OLD.status = 'CORRECTED' AND NEW.status = 'CORRECTED')
    OR (OLD.status = 'APPROVED' AND NEW.status = 'CORRECTED')) THEN
    RAISE EXCEPTION USING
      MESSAGE = 'values can only change while DRAFT or through a correction of an approved entry',
      ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql
"""


def upgrade() -> None:
    conn = op.get_bind()
    conn.exec_driver_sql(_FUNCTION)
    conn.exec_driver_sql(
        "CREATE TRIGGER trg_entry_state_guard BEFORE UPDATE ON hourly_power_entries "
        "FOR EACH ROW EXECUTE FUNCTION trg_entry_state_guard()")


def downgrade() -> None:
    conn = op.get_bind()
    conn.exec_driver_sql("DROP TRIGGER trg_entry_state_guard ON hourly_power_entries")
    conn.exec_driver_sql("DROP FUNCTION trg_entry_state_guard()")
