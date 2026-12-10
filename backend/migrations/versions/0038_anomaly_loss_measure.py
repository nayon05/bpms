"""Anomaly scan: loss_mw becomes a scanned measure (decision 2026-12-10, DEM-1 follow-up).

ck_anomaly_measure (0012) is widened to allow 'loss_mw'. 'demand_mw' stays allowed: the scan no longer produces it (derived demand
repeats its four components), but flags already stored for it remain valid history. Constraint only: no row is read or written.

Downgrade refuses while any loss_mw flag exists (it would violate the narrower constraint); otherwise restores the 0012 check.

Revision ID: 0038
Revises: 0037
"""
from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None

_OLD = "('received_from_grid_mw', 'local_generation_mw', 'loadshed_mw', 'demand_mw')"
_NEW = "('received_from_grid_mw', 'local_generation_mw', 'loadshed_mw', 'demand_mw', 'loss_mw')"


def _check(values: str) -> str:
    return f"ALTER TABLE anomaly_detections ADD CONSTRAINT ck_anomaly_measure CHECK (measure IN {values})"


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("ALTER TABLE anomaly_detections DROP CONSTRAINT ck_anomaly_measure")
    c.exec_driver_sql(_check(_NEW))


def downgrade() -> None:
    c = op.get_bind()
    held = c.exec_driver_sql("SELECT count(*) FROM anomaly_detections WHERE measure = 'loss_mw'").scalar_one()
    if held:
        raise RuntimeError("Refusing to narrow ck_anomaly_measure: loss_mw anomaly flags exist.")
    c.exec_driver_sql("ALTER TABLE anomaly_detections DROP CONSTRAINT ck_anomaly_measure")
    c.exec_driver_sql(_check(_OLD))
