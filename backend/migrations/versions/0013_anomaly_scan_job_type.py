"""Allow the ANOMALY_SCAN job type in background_jobs.

Downgrade deletes queued/finished ANOMALY_SCAN job rows (queue bookkeeping, not business data), because the
older constraint would reject them. No '%' characters: statements go through exec_driver_sql verbatim.

Revision ID: 0013
Revises: 0012
"""
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("ALTER TABLE background_jobs DROP CONSTRAINT ck_job_type")
    c.exec_driver_sql(
        "ALTER TABLE background_jobs ADD CONSTRAINT ck_job_type "
        "CHECK (job_type IN ('TRAIN', 'FORECAST', 'ANOMALY_SCAN'))"
    )


def downgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("DELETE FROM background_jobs WHERE job_type = 'ANOMALY_SCAN'")
    c.exec_driver_sql("ALTER TABLE background_jobs DROP CONSTRAINT ck_job_type")
    c.exec_driver_sql(
        "ALTER TABLE background_jobs ADD CONSTRAINT ck_job_type CHECK (job_type IN ('TRAIN', 'FORECAST'))"
    )
