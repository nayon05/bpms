"""block changing a PBS's Zone once it has measurements

Zone history is not stored (open decision #6), so changing pbs.zone_id after data exists would silently
rewrite historical Zone reports. Replace this with effective-dated Zone membership if the business needs moves.

Revision ID: 0008
Revises: 0007
"""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("""CREATE FUNCTION trg_pbs_zone_guard() RETURNS trigger AS $$
        BEGIN
          IF NEW.zone_id IS DISTINCT FROM OLD.zone_id
             AND EXISTS (SELECT 1 FROM hourly_power_entries WHERE pbs_id = OLD.id) THEN
            RAISE EXCEPTION USING
              MESSAGE = 'PBS has measurements; its Zone cannot change because Zone history is not stored',
              ERRCODE = 'check_violation';
          END IF;
          RETURN NEW;
        END $$ LANGUAGE plpgsql"""))
    op.execute(sa.text("""CREATE TRIGGER trg_pbs_zone_guard BEFORE UPDATE OF zone_id ON pbs
        FOR EACH ROW EXECUTE FUNCTION trg_pbs_zone_guard()"""))


def downgrade() -> None:
    op.execute(sa.text("DROP TRIGGER trg_pbs_zone_guard ON pbs"))
    op.execute(sa.text("DROP FUNCTION trg_pbs_zone_guard()"))
