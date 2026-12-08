"""revision columns for late writes (Task 6)

Every value or status change already writes an append-only revision (trigger trg_entry_revision). Two columns are added so a
revision records WHEN the server received the write and whether that particular write was late:

* server_received_at timestamptz: default clock_timestamp() for rows inserted from now on. Existing revisions stay NULL
  (unknown; never back-filled with the migration time, which would be a false statement).
* is_late_write boolean NOT NULL DEFAULT false: existing revisions are false = "not flagged"; lateness of historical writes was
  never recorded. The trigger sets it from the transaction-local setting bpms.late_write = 'on', which the service sets
  BEFORE the first mutation of every value-writing operation (autoflush pitfall; the reason travels the same way through
  app.change_reason).

The trigger body is copied unchanged from 0018 except for the new column. No percent signs: statements go through
exec_driver_sql verbatim. Nothing else changes: no constraint, no other trigger, no grant (the revision table already accepts
the trigger's INSERT).

Downgrade refuses while any revision holds a recorded late write or a server receive time (dropping the columns would destroy
that evidence).

Revision ID: 0025
Revises: 0024
"""
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

_REVISION_FN = """CREATE OR REPLACE FUNCTION trg_entry_revision() RETURNS trigger AS $$
DECLARE next_no integer;
BEGIN
  IF TG_OP = 'UPDATE' AND NOT (
       NEW.received_from_grid_mw IS DISTINCT FROM OLD.received_from_grid_mw
    OR NEW.local_generation_mw IS DISTINCT FROM OLD.local_generation_mw
    OR NEW.loadshed_mw IS DISTINCT FROM OLD.loadshed_mw
    OR NEW.demand_mw IS DISTINCT FROM OLD.demand_mw
    OR NEW.loss_mw IS DISTINCT FROM OLD.loss_mw
    OR NEW.status IS DISTINCT FROM OLD.status) THEN
    RETURN NEW;
  END IF;
  SELECT coalesce(max(revision_no), 0) + 1 INTO next_no
    FROM hourly_power_entry_revisions WHERE entry_id = NEW.id;
  INSERT INTO hourly_power_entry_revisions
    (entry_id, revision_no, received_from_grid_mw, local_generation_mw, loadshed_mw,
     demand_mw, loss_mw, status, changed_by, change_reason, is_late_write)
  VALUES (NEW.id, next_no, NEW.received_from_grid_mw, NEW.local_generation_mw,
     NEW.loadshed_mw, NEW.demand_mw, NEW.loss_mw, NEW.status, coalesce(NEW.updated_by, NEW.entered_by),
     nullif(current_setting('app.change_reason', true), ''),
     coalesce(current_setting('bpms.late_write', true), '') = 'on');
  RETURN NEW;
END $$ LANGUAGE plpgsql"""

# The 0018 definition, restored on downgrade.
_REVISION_FN_0018 = _REVISION_FN.replace(
    "demand_mw, loss_mw, status, changed_by, change_reason, is_late_write)",
    "demand_mw, loss_mw, status, changed_by, change_reason)").replace(
    "     nullif(current_setting('app.change_reason', true), ''),\n     coalesce(current_setting('bpms.late_write', true), '') = 'on');",
    "     nullif(current_setting('app.change_reason', true), ''));")


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("ALTER TABLE hourly_power_entry_revisions ADD COLUMN server_received_at timestamptz")
    c.exec_driver_sql("ALTER TABLE hourly_power_entry_revisions ALTER COLUMN server_received_at SET DEFAULT clock_timestamp()")
    c.exec_driver_sql("ALTER TABLE hourly_power_entry_revisions ADD COLUMN is_late_write boolean NOT NULL DEFAULT false")
    c.exec_driver_sql(_REVISION_FN)


def downgrade() -> None:
    c = op.get_bind()
    held = c.exec_driver_sql(
        "SELECT count(*) FROM hourly_power_entry_revisions WHERE is_late_write OR server_received_at IS NOT NULL").scalar_one()
    if held:
        raise RuntimeError("Refusing to drop the late-write columns: revisions hold recorded receive times or late writes.")
    c.exec_driver_sql(_REVISION_FN_0018)
    c.exec_driver_sql("ALTER TABLE hourly_power_entry_revisions DROP COLUMN is_late_write")
    c.exec_driver_sql("ALTER TABLE hourly_power_entry_revisions DROP COLUMN server_received_at")
