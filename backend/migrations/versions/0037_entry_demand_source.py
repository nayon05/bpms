"""DEM-1: demand_mw becomes derived and read-only for new data; history keeps its entered values, labelled ENTERED.

Decisions (docs/decisions.md): DEM-1 (the server derives demand from the official formula, NULL when a component is missing,
history is never rewritten), DEM-1a (editing a component of an ENTERED row switches it to DERIVED; the typed value stays in the
revision log), DEM-1b (reports' entered-demand columns count ENTERED rows only; read side, no schema change).

Entries:
* demand_source varchar(8) NOT NULL, CHECK IN ('ENTERED', 'DERIVED'). ADD COLUMN ... DEFAULT 'ENTERED' is a catalogue-only change
  in PostgreSQL 11+: every existing row reads ENTERED without being rewritten, no trigger fires, updated_at and demand_mw are
  untouched. The default then becomes 'DERIVED', so every row inserted from now on (services, legacy-only writers) is derived
  unless the writer explicitly states ENTERED (only fixtures modelling history do; the application never does).
* trg_entries_demand_derive (BEFORE INSERT OR UPDATE; the name sorts before trg_entries_period_* and trg_entry_state_guard, so
  the state guard checks the final values). The ONE place the formula lives for stored entries:
    demand_mw = local_generation_mw + received_from_grid_mw + loadshed_mw + loss_mw
  SQL NULL arithmetic makes it NULL when any component is NULL (never computed with a zero).
  - INSERT DERIVED: a non-NULL demand_mw from the writer is refused; demand is computed.
  - INSERT ENTERED: kept as given (models historical data).
  - UPDATE: demand_source and demand_mw are never written directly (refused). When a component of an ENTERED row changes, the row
    switches to DERIVED (DEM-1a). A DERIVED row's demand is recomputed on every update, so it can never go stale.
  Errors use SQLSTATE check_violation with a message (mapped to 409 by app.core.db_errors).

Revisions:
* demand_source varchar(8) NOT NULL DEFAULT 'ENTERED' (catalogue-only; every existing revision was entered, and the append-only
  table is never UPDATEd). The revision trigger copies NEW.demand_source, so the as-of reconstruction can tell entered from derived.

Downgrade refuses while any entry or revision is DERIVED (dropping the column would lose provenance); otherwise it restores 0025.

No percent signs: statements go through exec_driver_sql verbatim.

Revision ID: 0037
Revises: 0036
"""
from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None

_DERIVE_FN = """CREATE OR REPLACE FUNCTION trg_entry_demand_derive() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.demand_source = 'DERIVED' THEN
      IF NEW.demand_mw IS NOT NULL THEN
        RAISE EXCEPTION USING MESSAGE = 'demand_mw is derived by the server (DEM-1) and cannot be written',
          ERRCODE = 'check_violation';
      END IF;
      NEW.demand_mw := NEW.local_generation_mw + NEW.received_from_grid_mw + NEW.loadshed_mw + NEW.loss_mw;
    END IF;
    RETURN NEW;
  END IF;
  IF NEW.demand_source IS DISTINCT FROM OLD.demand_source THEN
    RAISE EXCEPTION USING MESSAGE = 'demand_source is maintained by the database (DEM-1) and cannot be written',
      ERRCODE = 'check_violation';
  END IF;
  IF NEW.demand_mw IS DISTINCT FROM OLD.demand_mw THEN
    RAISE EXCEPTION USING MESSAGE = 'demand_mw is derived by the server (DEM-1) and cannot be written',
      ERRCODE = 'check_violation';
  END IF;
  IF OLD.demand_source = 'ENTERED' AND (
       NEW.received_from_grid_mw IS DISTINCT FROM OLD.received_from_grid_mw
    OR NEW.local_generation_mw IS DISTINCT FROM OLD.local_generation_mw
    OR NEW.loadshed_mw IS DISTINCT FROM OLD.loadshed_mw
    OR NEW.loss_mw IS DISTINCT FROM OLD.loss_mw) THEN
    NEW.demand_source := 'DERIVED';
  END IF;
  IF NEW.demand_source = 'DERIVED' THEN
    NEW.demand_mw := NEW.local_generation_mw + NEW.received_from_grid_mw + NEW.loadshed_mw + NEW.loss_mw;
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql"""

# The 0025 revision function plus demand_source (in the change test and the copied columns).
_REVISION_FN = """CREATE OR REPLACE FUNCTION trg_entry_revision() RETURNS trigger AS $$
DECLARE next_no integer;
BEGIN
  IF TG_OP = 'UPDATE' AND NOT (
       NEW.received_from_grid_mw IS DISTINCT FROM OLD.received_from_grid_mw
    OR NEW.local_generation_mw IS DISTINCT FROM OLD.local_generation_mw
    OR NEW.loadshed_mw IS DISTINCT FROM OLD.loadshed_mw
    OR NEW.demand_mw IS DISTINCT FROM OLD.demand_mw
    OR NEW.loss_mw IS DISTINCT FROM OLD.loss_mw
    OR NEW.demand_source IS DISTINCT FROM OLD.demand_source
    OR NEW.status IS DISTINCT FROM OLD.status) THEN
    RETURN NEW;
  END IF;
  SELECT coalesce(max(revision_no), 0) + 1 INTO next_no
    FROM hourly_power_entry_revisions WHERE entry_id = NEW.id;
  INSERT INTO hourly_power_entry_revisions
    (entry_id, revision_no, received_from_grid_mw, local_generation_mw, loadshed_mw,
     demand_mw, loss_mw, demand_source, status, changed_by, change_reason, is_late_write)
  VALUES (NEW.id, next_no, NEW.received_from_grid_mw, NEW.local_generation_mw,
     NEW.loadshed_mw, NEW.demand_mw, NEW.loss_mw, NEW.demand_source, NEW.status, coalesce(NEW.updated_by, NEW.entered_by),
     nullif(current_setting('app.change_reason', true), ''),
     coalesce(current_setting('bpms.late_write', true), '') = 'on');
  RETURN NEW;
END $$ LANGUAGE plpgsql"""

# The 0025 definition, restored on downgrade.
_REVISION_FN_0025 = _REVISION_FN.replace(
    "    OR NEW.demand_source IS DISTINCT FROM OLD.demand_source\n", "").replace(
    "demand_mw, loss_mw, demand_source, status,", "demand_mw, loss_mw, status,").replace(
    "NEW.loss_mw, NEW.demand_source, NEW.status,", "NEW.loss_mw, NEW.status,")


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("ALTER TABLE hourly_power_entries ADD COLUMN demand_source varchar(8) NOT NULL DEFAULT 'ENTERED'")
    c.exec_driver_sql("ALTER TABLE hourly_power_entries ALTER COLUMN demand_source SET DEFAULT 'DERIVED'")
    c.exec_driver_sql("ALTER TABLE hourly_power_entries ADD CONSTRAINT ck_entry_demand_source "
                      "CHECK (demand_source IN ('ENTERED', 'DERIVED'))")
    c.exec_driver_sql("ALTER TABLE hourly_power_entry_revisions ADD COLUMN demand_source varchar(8) NOT NULL DEFAULT 'ENTERED'")
    c.exec_driver_sql("ALTER TABLE hourly_power_entry_revisions ADD CONSTRAINT ck_entry_revision_demand_source "
                      "CHECK (demand_source IN ('ENTERED', 'DERIVED'))")
    c.exec_driver_sql(_DERIVE_FN)
    c.exec_driver_sql("CREATE TRIGGER trg_entries_demand_derive BEFORE INSERT OR UPDATE ON hourly_power_entries "
                      "FOR EACH ROW EXECUTE FUNCTION trg_entry_demand_derive()")
    c.exec_driver_sql(_REVISION_FN)


def downgrade() -> None:
    c = op.get_bind()
    held = c.exec_driver_sql(
        "SELECT (SELECT count(*) FROM hourly_power_entries WHERE demand_source = 'DERIVED') "
        "+ (SELECT count(*) FROM hourly_power_entry_revisions WHERE demand_source = 'DERIVED')").scalar_one()
    if held:
        raise RuntimeError("Refusing to drop demand_source: entries or revisions hold server-derived demand (DEM-1).")
    c.exec_driver_sql(_REVISION_FN_0025)
    c.exec_driver_sql("DROP TRIGGER trg_entries_demand_derive ON hourly_power_entries")
    c.exec_driver_sql("DROP FUNCTION trg_entry_demand_derive()")
    c.exec_driver_sql("ALTER TABLE hourly_power_entry_revisions DROP COLUMN demand_source")
    c.exec_driver_sql("ALTER TABLE hourly_power_entries DROP COLUMN demand_source")
