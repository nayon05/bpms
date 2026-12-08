"""Allow the MAINTENANCE job type in background_jobs.

Downgrade deletes MAINTENANCE job rows (queue bookkeeping, not business data), because the older constraint
would reject them. No '%' characters: statements go through exec_driver_sql verbatim.

Revision ID: 0014
Revises: 0013
"""
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("ALTER TABLE background_jobs DROP CONSTRAINT ck_job_type")
    c.exec_driver_sql(
        "ALTER TABLE background_jobs ADD CONSTRAINT ck_job_type "
        "CHECK (job_type IN ('TRAIN', 'FORECAST', 'ANOMALY_SCAN', 'MAINTENANCE'))"
    )


def downgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("DELETE FROM background_jobs WHERE job_type = 'MAINTENANCE'")
    c.exec_driver_sql("ALTER TABLE background_jobs DROP CONSTRAINT ck_job_type")
    c.exec_driver_sql(
        "ALTER TABLE background_jobs ADD CONSTRAINT ck_job_type "
        "CHECK (job_type IN ('TRAIN', 'FORECAST', 'ANOMALY_SCAN'))"
    )
