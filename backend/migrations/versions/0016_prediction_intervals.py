"""power_forecasts: allow evaluated prediction intervals (and record their level).

Until now `ck_forecast_no_intervals` forced lower_mw and upper_mw to be NULL because no interval method existed. A method now
exists (app.ml.intervals: split-conformal, coverage measured forward in time) but it is OFF unless FORECAST_INTERVALS_ENABLED is set and
the model's own evaluation passed the publication rule. This migration only makes the database ABLE to hold such a row, and it still
refuses nonsense: bounds come together with their level, are ordered, and are never negative.

Downgrade removes any stored interval (bounds and level are set to NULL) so that the old constraint can be restored; the point
forecasts themselves are untouched. No '%' characters: statements go through exec_driver_sql verbatim.

Revision ID: 0016
Revises: 0015
"""
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("ALTER TABLE power_forecasts ADD COLUMN interval_level numeric(4, 3)")
    c.exec_driver_sql("ALTER TABLE power_forecasts DROP CONSTRAINT ck_forecast_no_intervals")
    c.exec_driver_sql(
        "ALTER TABLE power_forecasts ADD CONSTRAINT ck_forecast_interval_valid CHECK ("
        "(lower_mw IS NULL AND upper_mw IS NULL AND interval_level IS NULL) "
        "OR (lower_mw IS NOT NULL AND upper_mw IS NOT NULL AND interval_level IS NOT NULL "
        "AND lower_mw >= 0 AND lower_mw <= predicted_mw AND predicted_mw <= upper_mw "
        "AND interval_level >= 0.5 AND interval_level < 1))"
    )


def downgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql(
        "UPDATE power_forecasts SET lower_mw = NULL, upper_mw = NULL, interval_level = NULL "
        "WHERE lower_mw IS NOT NULL OR upper_mw IS NOT NULL OR interval_level IS NOT NULL"
    )
    c.exec_driver_sql("ALTER TABLE power_forecasts DROP CONSTRAINT ck_forecast_interval_valid")
    c.exec_driver_sql("ALTER TABLE power_forecasts DROP COLUMN interval_level")
    c.exec_driver_sql(
        "ALTER TABLE power_forecasts ADD CONSTRAINT ck_forecast_no_intervals CHECK (lower_mw IS NULL AND upper_mw IS NULL)"
    )
