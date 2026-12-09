"""D-07: forecasting uses the central holiday calendar; a declared coverage says for which dates it is complete.

* `holiday_coverage_versions`: immutable versions of ONE declared range [covered_from, covered_to] (inclusive, business dates) for
  which the Super Admin states the national holiday calendar is complete. Both NULL = nothing declared complete. The newest
  version is in force; changes apply IMMEDIATELY (the trigger stamps `effective_from` with clock_timestamp), carry a reason, are
  never updated or deleted, and are numbered without gaps. Empty table = no coverage. Managed with the holiday-calendar rights
  (`schedules:manage` AND the SUPER_ADMIN role); no new permission.
* `power_forecasts.holiday_calendar_revision` / `holiday_coverage_version`: the calendar revision and coverage version a forecast of
  a holiday-aware model used (both or neither; NULL for models trained without the holiday feature).
"""
from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("""CREATE TABLE holiday_coverage_versions (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      version_no integer NOT NULL,
      covered_from date,
      covered_to date,
      effective_from timestamptz NOT NULL DEFAULT clock_timestamp(),
      reason text NOT NULL,
      created_by bigint REFERENCES users (id),
      created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      CONSTRAINT uq_holiday_coverage_version_no UNIQUE (version_no),
      CONSTRAINT ck_holiday_coverage_version_no CHECK (version_no >= 1),
      CONSTRAINT ck_holiday_coverage_reason CHECK (char_length(btrim(reason)) BETWEEN 3 AND 500),
      CONSTRAINT ck_holiday_coverage_range CHECK ((covered_from IS NULL) = (covered_to IS NULL) AND covered_from <= covered_to))""")
    c.exec_driver_sql("""CREATE FUNCTION trg_holiday_coverage_guard() RETURNS trigger AS $$
    BEGIN
      IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'holiday coverage versions are immutable' USING ERRCODE = 'restrict_violation';
      ELSIF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'holiday coverage versions are history and cannot be deleted' USING ERRCODE = 'restrict_violation';
      END IF;
      IF NEW.version_no <> coalesce((SELECT max(version_no) FROM holiday_coverage_versions), 0) + 1 THEN
        RAISE EXCEPTION 'a holiday coverage version must follow the latest one' USING ERRCODE = 'check_violation';
      END IF;
      NEW.effective_from := clock_timestamp();       -- immediate: the database decides when a change takes effect
      RETURN NEW;
    END $$ LANGUAGE plpgsql""")
    c.exec_driver_sql("""CREATE TRIGGER trg_holiday_coverage_guard BEFORE INSERT OR UPDATE OR DELETE ON holiday_coverage_versions
      FOR EACH ROW EXECUTE FUNCTION trg_holiday_coverage_guard()""")
    c.exec_driver_sql("ALTER TABLE power_forecasts ADD COLUMN holiday_calendar_revision integer, "
                      "ADD COLUMN holiday_coverage_version integer, "
                      "ADD CONSTRAINT ck_forecast_holiday_pin CHECK ((holiday_calendar_revision IS NULL) = "
                      "(holiday_coverage_version IS NULL) AND holiday_calendar_revision >= 0)")


def downgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("ALTER TABLE power_forecasts DROP CONSTRAINT ck_forecast_holiday_pin, "
                      "DROP COLUMN holiday_coverage_version, DROP COLUMN holiday_calendar_revision")
    c.exec_driver_sql("DROP TABLE holiday_coverage_versions")
    c.exec_driver_sql("DROP FUNCTION trg_holiday_coverage_guard()")
