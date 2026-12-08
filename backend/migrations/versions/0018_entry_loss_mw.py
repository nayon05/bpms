"""C10: add loss_mw (system loss) to hourly entries and their revisions.

Official demand (approved by the business 2026-11-25):
    Demand = Local Generation + Received from Grid + Load Shed + Loss.

* loss_mw is recorded per feeder-hour (NUMERIC(12,3), non-negative). Feeder losses are summed to PBS-hour by the dataset layer
  under a versioned target definition; that aggregation is NOT decided here.
* Historical rows and revisions are NOT rewritten: the new column is added as NULL for them (unknown, never silently 0).
  Only rows inserted AFTER this migration get the column DEFAULT 0 (the approved default for new entries).
* The revision trigger and the state guard are replaced so that loss_mw is revisioned and protected exactly like the other
  value columns. Their other logic is copied unchanged from 0005 and 0009.
* demand_mw is untouched (it remains an operator-entered raw value; deriving it is a separate, unconfirmed decision).

Downgrade refuses while any entry or revision holds a non-NULL loss_mw (dropping the column would destroy recorded values).
No percent signs: statements go through exec_driver_sql verbatim.

Revision ID: 0018
Revises: 0017
"""
from alembic import op

revision = "0018"
down_revision = "0017"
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
     demand_mw, loss_mw, status, changed_by, change_reason)
  VALUES (NEW.id, next_no, NEW.received_from_grid_mw, NEW.local_generation_mw,
     NEW.loadshed_mw, NEW.demand_mw, NEW.loss_mw, NEW.status, coalesce(NEW.updated_by, NEW.entered_by),
     nullif(current_setting('app.change_reason', true), ''));
  RETURN NEW;
END $$ LANGUAGE plpgsql"""

_REVISION_FN_OLD = _REVISION_FN.replace("    OR NEW.loss_mw IS DISTINCT FROM OLD.loss_mw\n", "") \
    .replace("demand_mw, loss_mw, status", "demand_mw, status") \
    .replace("NEW.demand_mw, NEW.loss_mw, NEW.status", "NEW.demand_mw, NEW.status")

_GUARD_FN = """CREATE OR REPLACE FUNCTION trg_entry_state_guard() RETURNS trigger AS $$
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
               OR NEW.demand_mw IS DISTINCT FROM OLD.demand_mw
               OR NEW.loss_mw IS DISTINCT FROM OLD.loss_mw;
  IF vals_changed AND NOT (
       (OLD.status = 'DRAFT' AND NEW.status = 'DRAFT')
    OR (OLD.status = 'CORRECTED' AND NEW.status = 'CORRECTED')
    OR (OLD.status = 'APPROVED' AND NEW.status = 'CORRECTED')) THEN
    RAISE EXCEPTION USING
      MESSAGE = 'values can only change while DRAFT or through a correction of an approved entry',
      ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql"""

_GUARD_FN_OLD = _GUARD_FN.replace("\n               OR NEW.loss_mw IS DISTINCT FROM OLD.loss_mw;", ";")


def upgrade() -> None:
    c = op.get_bind()
    # NULL for every existing row (unknown); the DEFAULT below applies only to rows inserted afterwards.
    c.exec_driver_sql("ALTER TABLE hourly_power_entries ADD COLUMN loss_mw numeric(12,3)")
    c.exec_driver_sql("ALTER TABLE hourly_power_entries ALTER COLUMN loss_mw SET DEFAULT 0")
    c.exec_driver_sql("ALTER TABLE hourly_power_entries ADD CONSTRAINT ck_entry_loss_nonneg "
                      "CHECK (loss_mw IS NULL OR loss_mw >= 0)")
    c.exec_driver_sql("ALTER TABLE hourly_power_entry_revisions ADD COLUMN loss_mw numeric(12,3)")
    c.exec_driver_sql(_REVISION_FN)
    c.exec_driver_sql(_GUARD_FN)


def downgrade() -> None:
    c = op.get_bind()
    held = c.exec_driver_sql(
        "SELECT (SELECT count(*) FROM hourly_power_entries WHERE loss_mw IS NOT NULL) "
        "+ (SELECT count(*) FROM hourly_power_entry_revisions WHERE loss_mw IS NOT NULL)").scalar_one()
    if held:
        raise RuntimeError("Refusing to drop loss_mw: it holds recorded values. Export them first.")
    c.exec_driver_sql(_REVISION_FN_OLD)
    c.exec_driver_sql(_GUARD_FN_OLD)
    c.exec_driver_sql("ALTER TABLE hourly_power_entries DROP CONSTRAINT ck_entry_loss_nonneg")
    c.exec_driver_sql("ALTER TABLE hourly_power_entry_revisions DROP COLUMN loss_mw")
    c.exec_driver_sql("ALTER TABLE hourly_power_entries DROP COLUMN loss_mw")
